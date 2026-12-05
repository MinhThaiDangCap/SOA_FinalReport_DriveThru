import { useCallback, useEffect, useRef, useState } from 'react'

import { errorMessage } from '../api/client.js'
import { getSoldOutReports, getStationMenu } from '../api/menu.js'
import { updatePlate } from '../api/orders.js'
import {
  cancelOrderByStaff,
  checkIn,
  confirmCash,
  editUnpaidItem,
  getHolds,
  getStationIssues,
  lookupOrders,
  resolveOrderIssue,
} from '../api/staff.js'
import { beep } from '../beep.js'
import { useAuth } from '../context/AuthContext.jsx'
import { formatPrice, formatTime, METHOD_LABEL, PAYMENT_METHODS, STATUS_LABEL } from '../format.js'
import ConfirmDialog from './ConfirmDialog.jsx'
import Icon from './Icon.jsx'
import LicensePlate from './LicensePlate.jsx'
import { CashDialog } from './OrderBoard.jsx'

const POLL_MS = 5000

/**
 * Món đang có vấn đề ở cửa hàng: bếp vừa báo hết (chờ quản lý duyệt) hoặc đã tắt trên menu.
 * Trả về {item_id: {name, state: 'pending' | 'off', at}}.
 */
async function loadSoldOut(stationId) {
  const [menu, pending] = await Promise.all([getStationMenu(stationId), getSoldOutReports('PENDING')])
  const map = {}
  menu.categories.forEach((c) =>
    c.items.forEach((i) => {
      if (!i.available) map[i.id] = { name: i.name, state: 'off' }
    }),
  )
  pending.forEach((r) => {
    if (!map[r.item_id]) map[r.item_id] = { name: r.item_name, state: 'pending', at: r.reported_at, id: r.id }
  })
  return map
}

/** "báo 5 phút trước", báo từ hôm trước thì kèm ngày. */
function reportedAgo(iso) {
  const mins = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 60000))
  if (mins < 1) return 'vừa báo'
  if (mins < 60) return `báo ${mins} phút trước`
  if (mins < 24 * 60) return `báo lúc ${formatTime(iso)}`
  return `báo ${new Date(iso).toLocaleDateString('vi-VN', { day: '2-digit', month: '2-digit' })}`
}

/** Banner trên đầu trạm 1: món đang hết, để báo khách đổi món TRƯỚC khi thu tiền. */
function SoldOutAlert({ soldOut }) {
  // Bếp vừa báo (chưa chắc) lên trước, món đã xác nhận hết xếp sau
  const items = Object.values(soldOut).sort((a, b) => (a.state === b.state ? 0 : a.state === 'pending' ? -1 : 1))
  if (items.length === 0) return null
  return (
    <div className="station-soldout" role="alert">
      <Icon name="alert" size={20} />
      <div>
        <p>
          <strong>Món đang hết ({items.length}):</strong>
        </p>
        <ul className="soldout-chips">
          {items.map((i) => (
            <li key={i.name} className={i.state === 'off' ? 'chip-off' : 'chip-pending'}>
              <strong>{i.name}</strong>
              <span>
                {i.state === 'off' ? 'Đã hết, quản lý đã xác nhận' : `Bếp ${reportedAgo(i.at)}, chờ quản lý xác nhận`}
              </span>
            </li>
          ))}
        </ul>
        <p className="muted">Khách đặt món này: mời khách đổi món hoặc hủy đơn trước khi thu tiền.</p>
      </div>
    </div>
  )
}

/** Thẻ đơn ở trạm 1: mã, biển số (đối chiếu với camera), SĐT, món, nút xử lý. */
function HoldCard({ order, soldOut, busy, onCheckIn, onCash, onCancel, onEditPlate, onEditItems }) {
  const awaiting = order.status === 'AWAITING_PAYMENT'
  const missing = order.items.filter((i) => soldOut[i.menu_item_id])
  return (
    <li className={`ticket${order.is_overdue ? ' ticket-overdue' : ''}${awaiting ? ' ticket-arrived' : ''}${missing.length ? ' ticket-soldout' : ''}`}>
      <div className="ticket-head">
        <span className="pickup-chip">Mã {order.pickup_code}</span>
        <LicensePlate value={order.license_plate} size="md" />
      </div>
      {awaiting && (
        <div className="ticket-flag">
          <Icon name="car" size={18} /> Xe đang ở quầy · chờ thanh toán
        </div>
      )}
      {order.is_overdue && (
        <div className="ticket-flag flag-overdue">
          <Icon name="clock" size={18} />
          <span>
            <strong>Quá giờ hẹn tới</strong> ({formatTime(order.hold_expires_at)}) · gọi {order.contact_phone}, khách
            không tới thì hủy đơn
          </span>
        </div>
      )}
      {missing.length > 0 && (
        <div className="ticket-flag flag-soldout">
          <Icon name="alert" size={18} /> Có món đang hết: {missing.map((i) => i.item_name).join(', ')} · mời khách
          đổi hoặc bỏ món rồi mới thu tiền
        </div>
      )}
      {missing.length > 0 && (
        <div className="ticket-actions">
          <button type="button" className="btn btn-small" disabled={busy} onClick={() => onEditItems(order)}>
            Đổi / bỏ món đang hết
          </button>
        </div>
      )}
      <ul className="ticket-items">
        {order.items.map((i) => (
          <li key={i.menu_item_id} className={soldOut[i.menu_item_id] ? 'item-soldout' : undefined}>
            <strong>{i.quantity}×</strong> {i.item_name}
            {soldOut[i.menu_item_id] && (
              <span className="item-soldout-tag">
                {soldOut[i.menu_item_id].state === 'off' ? 'Đã hết' : 'Bếp báo hết, chờ xác nhận'}
              </span>
            )}
          </li>
        ))}
      </ul>
      <div className="ticket-meta">
        {formatPrice(order.total_amount)} · SĐT {order.contact_phone || '—'}
        {order.status === 'HOLD' && order.expected_arrival_at && ` · hẹn ${formatTime(order.expected_arrival_at)}`}
        {awaiting && ` · ${STATUS_LABEL.AWAITING_PAYMENT} (${METHOD_LABEL[order.payment_method]})`}
      </div>

      {order.status === 'HOLD' && (
        <div className="ticket-actions">
          {PAYMENT_METHODS.map((m) => (
            <button
              key={m.value}
              type="button"
              className="btn btn-small"
              disabled={busy || missing.length > 0}
              title={missing.length ? 'Đổi hoặc bỏ món đang hết trước khi thu tiền' : undefined}
              onClick={() => onCheckIn(order, m.value)}
            >
              <Icon name={m.icon} size={16} /> Tiếp nhận đơn · {m.title}
            </button>
          ))}
        </div>
      )}
      {awaiting && order.payment_method === 'CASH' && (
        <div className="ticket-actions">
          <button
            type="button"
            className="btn btn-small"
            disabled={busy || missing.length > 0}
            title={missing.length ? 'Đổi hoặc bỏ món đang hết trước khi thu tiền' : undefined}
            onClick={() => onCash(order)}
          >
            Thu {formatPrice(order.total_amount)} · đưa vào bếp
          </button>
          <button type="button" className="btn btn-ghost btn-small" disabled={busy} onClick={() => onCheckIn(order, 'ZALOPAY')}>
            Đổi sang ZaloPay
          </button>
        </div>
      )}
      {awaiting && order.payment_method === 'ZALOPAY' && (
        <div className="ticket-actions">
          <span className="muted">Khách đang trả trên điện thoại. Trả xong đơn tự vào bếp.</span>
          <button type="button" className="btn btn-ghost btn-small" disabled={busy} onClick={() => onCheckIn(order, 'CASH')}>
            Đổi sang tiền mặt
          </button>
        </div>
      )}
      <div className="ticket-actions ticket-actions-minor">
        <button type="button" className="btn btn-ghost btn-small" disabled={busy} onClick={() => onEditPlate(order)}>
          Sửa biển số
        </button>
        {missing.length === 0 && (
          <button type="button" className="btn btn-ghost btn-small" disabled={busy} onClick={() => onEditItems(order)}>
            Sửa món
          </button>
        )}
        {order.is_overdue && (
          <button type="button" className="btn btn-ghost btn-small" disabled={busy} onClick={() => onCancel(order)}>
            Hủy đơn (khách không tới)
          </button>
        )}
      </div>
    </li>
  )
}

/** "Thu thêm 10.000đ" / "Trả lại 15.000đ" / "Không chênh lệch" (amount: + thu, - trả). */
export function settleLabel(amount) {
  if (amount > 0) return `Thu thêm ${formatPrice(amount)}`
  if (amount < 0) return `Trả lại ${formatPrice(-amount)}`
  return 'Không chênh lệch tiền'
}

/**
 * Hộp "Đơn cần gọi khách": bếp không làm được món trong đơn ĐÃ THANH TOÁN.
 * Nhân viên gọi số điện thoại của đơn rồi ghi lại khách chọn gì.
 */
function IssueBox({ orders, onResolve }) {
  if (orders.length === 0) return null
  return (
    <section className="issue-box" role="alert">
      <h3>
        <Icon name="alert" size={20} /> Đơn cần gọi khách ({orders.length}): bếp không làm được món
      </h3>
      <ul className="ticket-list ticket-grid">
        {orders.map((o) =>
          o.issues
            .filter((i) => i.status === 'OPEN')
            .map((issue) => (
              <li key={issue.id} className="ticket ticket-soldout">
                <div className="ticket-head">
                  <span className="pickup-chip">Mã {o.pickup_code}</span>
                  <LicensePlate value={o.license_plate} size="sm" />
                </div>
                <div className="issue-phone">
                  <Icon name="phone" size={18} /> {o.contact_phone || 'Không có số'}
                </div>
                <div className="ticket-flag flag-soldout">
                  {shortText(o, issue)}
                  {issue.note ? ` (${issue.note})` : ''} · {reportedAgo(issue.reported_at)}
                </div>
                <p className="muted">
                  Đơn đã trả {formatPrice(o.total_amount - o.settle_amount)} ({METHOD_LABEL[o.payment_method] || o.payment_method}):{' '}
                  {o.items.map((i) => `${i.quantity}× ${i.item_name}`).join(', ')}
                </p>
                <div className="ticket-actions">
                  <button type="button" className="btn btn-small" onClick={() => onResolve(o, issue)}>
                    Đã gọi · ghi lựa chọn của khách
                  </button>
                </div>
              </li>
            )),
        )}
      </ul>
    </section>
  )
}

/** Các món còn hàng của cửa hàng, bỏ món đang hết / bếp vừa báo hết và món cần thay. */
function useAvailableMenu(stationId, excludeId, soldOut = {}) {
  const [menu, setMenu] = useState(null)
  useEffect(() => {
    getStationMenu(stationId)
      .then((m) => setMenu(m.categories.flatMap((c) => c.items).filter((i) => i.available && i.id !== excludeId)))
      .catch(() => setMenu([]))
  }, [stationId, excludeId])
  return menu && menu.filter((i) => !soldOut[i.id])
}

/** Dòng món thay thế đã chọn đủ: [{ item, qty }]. */
function pickedRows(rows, menu) {
  return rows
    .map((r) => ({ item: menu?.find((m) => m.id === Number(r.id)), qty: Number(r.qty) }))
    .filter((r) => r.item && r.qty >= 1 && r.qty <= 20)
}

/** Chọn một hoặc nhiều món thay thế, mỗi món một số lượng (dùng cho UC13 và UC16). */
function SwapRows({ menu, rows, setRows, ready }) {
  const setRow = (k, patch) => setRows((rs) => rs.map((r, i) => (i === k ? { ...r, ...patch } : r)))
  return (
    <div className="swap-rows">
      {rows.map((r, k) => {
        const m = menu?.find((x) => x.id === Number(r.id))
        const qty = Number(r.qty) || 0
        return (
          <div className="swap-row" key={k}>
            <select value={r.id} onChange={(e) => setRow(k, { id: e.target.value })} aria-label="Món thay thế">
              <option value="">{menu === null ? 'Đang tải thực đơn...' : 'Chọn món còn hàng'}</option>
              {(menu || []).map((x) => (
                <option key={x.id} value={x.id}>
                  {x.name} · {formatPrice(x.price)}
                </option>
              ))}
            </select>
            <div className="qty-stepper" role="group" aria-label="Số lượng">
              <button type="button" disabled={qty <= 1} onClick={() => setRow(k, { qty: qty - 1 })} aria-label="Bớt">
                −
              </button>
              <span>{qty}</span>
              <button type="button" disabled={qty >= 20} onClick={() => setRow(k, { qty: qty + 1 })} aria-label="Thêm">
                +
              </button>
            </div>
            <span className="swap-sub">{m ? formatPrice(m.price * qty) : ''}</span>
            <button
              type="button"
              className="swap-remove"
              disabled={rows.length === 1}
              onClick={() => setRows((rs) => rs.filter((_, i) => i !== k))}
              aria-label="Bỏ dòng này"
              title="Bỏ dòng này"
            >
              ×
            </button>
          </div>
        )
      })}
      {!ready && menu !== null && (
        <p className="swap-hint">Chọn món cho từng dòng, hoặc bấm × để bỏ dòng còn trống.</p>
      )}
      {rows.length < 10 && (
        <button type="button" className="swap-add" onClick={() => setRows((rs) => [...rs, { id: '', qty: 1 }])}>
          + Thêm món khác
        </button>
      )}
    </div>
  )
}

/** "Bếp không làm được 3× Burger bò" hoặc "Bếp chỉ làm được 2/3 Burger bò, thiếu 1". */
function shortText(order, issue) {
  const line = order.items.find((i) => i.menu_item_id === issue.menu_item_id)
  if (!line || issue.quantity >= line.quantity) return `Bếp không làm được ${issue.quantity}× ${issue.item_name}`
  return `Bếp chỉ làm được ${line.quantity - issue.quantity}/${line.quantity} ${issue.item_name}, thiếu ${issue.quantity}`
}

/**
 * UC13: đơn CHƯA thanh toán có món đang hết (hoặc khách muốn đổi): trạm 1 đổi món đó sang
 * một / nhiều món khác, hoặc bỏ món. Chưa trả tiền nên chỉ tính lại tổng, thu đúng số mới.
 */
function EditItemDialog({ order, soldOut, stationId, busy, onConfirm, onCancel }) {
  const first = order.items.find((i) => soldOut[i.menu_item_id]) || order.items[0]
  const [itemId, setItemId] = useState(first.menu_item_id)
  const line = order.items.find((i) => i.menu_item_id === itemId)
  const [action, setAction] = useState('SWAP')
  const [rows, setRows] = useState([{ id: '', qty: first.quantity }])
  const [note, setNote] = useState('')
  const menu = useAvailableMenu(stationId, itemId, soldOut)
  const onlyItem = order.items.length === 1
  const picked = pickedRows(rows, menu)
  const swapReady = picked.length > 0 && picked.length === rows.length
  const newTotal =
    order.total_amount -
    line.unit_price * line.quantity +
    (action === 'SWAP' ? picked.reduce((s, r) => s + r.item.price * r.qty, 0) : 0)
  const choose = (i) => {
    setItemId(i.menu_item_id)
    setRows([{ id: '', qty: i.quantity }])
  }

  return (
    <ConfirmDialog
      title={`Mã ${order.pickup_code}: khách chọn gì?`}
      confirmLabel={action === 'CANCEL' ? 'Hủy đơn' : 'Lưu'}
      wide
      confirmDisabled={(action === 'SWAP' && !swapReady) || (action === 'DROP' && onlyItem)}
      busy={busy}
      onConfirm={() =>
        onConfirm(
          action,
          itemId,
          action === 'SWAP' ? picked.map((r) => ({ menu_item_id: r.item.id, quantity: r.qty })) : [],
          note.trim(),
        )
      }
      onCancel={onCancel}
    >
      <p>
        {order.status === 'HOLD' ? 'Khách chưa tới trạm 1: gọi' : 'Hỏi khách tại trạm, hoặc gọi'}{' '}
        <strong>{order.contact_phone || 'khách'}</strong> rồi ghi lựa chọn: đổi món, bỏ món hay hủy đơn. Đơn chưa
        trả tiền nên sửa xong thu theo tổng tiền mới (trang đơn trên điện thoại khách cũng cập nhật ngay).
      </p>
      <div className="issue-choices">
        {order.items.map((i) => (
          <label key={i.menu_item_id} className="radio-row">
            <input type="radio" name="edit-item" checked={itemId === i.menu_item_id} onChange={() => choose(i)} />
            {i.quantity}× {i.item_name} · {formatPrice(i.unit_price * i.quantity)}
            {soldOut[i.menu_item_id] && <span className="item-soldout-tag">Đang hết</span>}
          </label>
        ))}
      </div>
      <div className="issue-choices">
        <label className="radio-row">
          <input type="radio" name="edit-act" checked={action === 'SWAP'} onChange={() => setAction('SWAP')} />
          Đổi {line.quantity}× {line.item_name} sang món khác (một hoặc nhiều món)
        </label>
        {action === 'SWAP' && <SwapRows menu={menu} rows={rows} setRows={setRows} ready={swapReady} />}
        <label className="radio-row">
          <input type="radio" name="edit-act" checked={action === 'DROP'} disabled={onlyItem} onChange={() => setAction('DROP')} />
          Bỏ {line.quantity}× {line.item_name}
          {onlyItem ? ' (đơn chỉ có món này: đổi món hoặc hủy đơn)' : ''}
        </label>
        <label className="radio-row">
          <input type="radio" name="edit-act" checked={action === 'CANCEL'} onChange={() => setAction('CANCEL')} />
          Khách hủy cả đơn (chưa trả tiền nên không phải hoàn tiền)
        </label>
      </div>
      <label className="field">
        Ghi chú (không bắt buộc)
        <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={200} placeholder="Ví dụ: khách đổi vì hết bò" />
      </label>
      {(action === 'DROP' || (action === 'SWAP' && swapReady)) && (
        <p>
          <span className="settle-chip settle-collect">
            Tổng mới khoảng {formatPrice(newTotal)} (đang là {formatPrice(order.total_amount)})
          </span>
        </p>
      )}
    </ConfirmDialog>
  )
}

/** Trạm 1 ghi lựa chọn của khách: đổi món (sang một hoặc nhiều món) / bỏ món / hủy đơn. Có hiệu lực ngay. */
function ResolveDialog({ order, issue, stationId, busy, onConfirm, onCancel }) {
  const [action, setAction] = useState('SWAP')
  const menu = useAvailableMenu(stationId, issue.menu_item_id)
  const [rows, setRows] = useState([{ id: '', qty: issue.quantity }])
  const [note, setNote] = useState('')
  const line = order.items.find((i) => i.menu_item_id === issue.menu_item_id)
  const missing = Math.min(issue.quantity, line?.quantity ?? issue.quantity)
  const partial = line && missing < line.quantity
  const onlyItem = order.items.length === 1 && !partial

  const picked = pickedRows(rows, menu)
  const swapReady = picked.length > 0 && picked.length === rows.length

  const paid = order.total_amount - order.settle_amount
  // Ước tính (chưa tính lại mã giảm giá %); số chính xác do máy chủ tính khi lưu
  let diff = null
  if (action === 'SWAP' && swapReady && line)
    diff = picked.reduce((s, r) => s + r.item.price * r.qty, 0) - line.unit_price * missing
  if (action === 'DROP' && line) diff = -line.unit_price * missing
  if (action === 'CANCEL_ORDER') diff = -paid

  return (
    <ConfirmDialog
      title={`Mã ${order.pickup_code}: khách chọn gì?`}
      confirmLabel="Lưu, báo bếp"
      wide
      confirmDisabled={(action === 'SWAP' && !swapReady) || (action === 'DROP' && onlyItem)}
      busy={busy}
      onConfirm={() =>
        onConfirm(action, picked.map((r) => ({ menu_item_id: r.item.id, quantity: r.qty })), note.trim())
      }
      onCancel={onCancel}
    >
      <p>
        <strong>{shortText(order, issue)}</strong>
        {issue.note ? <> ({issue.note})</> : null}. Gọi <strong>{order.contact_phone}</strong> rồi ghi lại
        lựa chọn của khách. Lưu là bếp thấy ngay.
      </p>
      <div className="issue-choices">
        <label className="radio-row">
          <input type="radio" name="act" checked={action === 'SWAP'} onChange={() => setAction('SWAP')} />
          {partial ? `Đổi ${missing} phần thiếu sang món khác` : 'Đổi sang món khác'} (một hoặc nhiều món)
        </label>
        {action === 'SWAP' && (
          <SwapRows menu={menu} rows={rows} setRows={setRows} ready={swapReady} />
        )}
        <label className="radio-row">
          <input type="radio" name="act" checked={action === 'DROP'} disabled={onlyItem} onChange={() => setAction('DROP')} />
          {partial
            ? `Bỏ ${missing} phần thiếu, trả lại tiền (đơn còn ${line.quantity - missing}× ${issue.item_name})`
            : 'Bỏ món này, trả lại tiền món'}
          {onlyItem ? ' (đơn chỉ có món này: chọn đổi hoặc hủy)' : ''}
        </label>
        <label className="radio-row">
          <input type="radio" name="act" checked={action === 'CANCEL_ORDER'} onChange={() => setAction('CANCEL_ORDER')} />
          Hủy cả đơn, trả lại toàn bộ tiền
        </label>
      </div>
      <label className="field">
        Ghi chú (không bắt buộc)
        <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={200} placeholder="Ví dụ: khách đồng ý qua điện thoại" />
      </label>
      {diff !== null && (
        <p>
          <span className={`settle-chip ${diff > 0 ? 'settle-collect' : 'settle-refund'}`}>
            Trạm 2 {diff > 0 ? 'thu thêm' : diff < 0 ? 'trả lại' : 'không thu / trả'}
            {diff !== 0 ? ` khoảng ${formatPrice(Math.abs(diff))}` : ''} tiền mặt
          </span>
        </p>
      )}
    </ConfirmDialog>
  )
}

/**
 * Trạm 1: khách đọc mã, nhân viên tìm đơn, nhìn camera đối chiếu biển số,
 * khách trả tiền mặt (thu tại trạm) hoặc ZaloPay (trên điện thoại khách) -> đơn vào bếp.
 */
/** Đơn có món đang hết (bếp vừa báo hoặc đã tắt): phải đổi / bỏ món trước khi thu tiền. */
function hasSoldOut(order, soldOut) {
  return order.items.some((i) => soldOut[i.menu_item_id])
}

// Tab lọc đơn đặt trước ở trạm 1. Xe đang ở quầy (đã tiếp nhận, chờ trả tiền) mỗi lúc chỉ có
// một nên không cần tab riêng: đơn đó luôn đứng đầu ở mọi tab.
const atCounter = (o) => o.status === 'AWAITING_PAYMENT'
const VIEWS = [
  { key: 'all', label: 'Tất cả', match: () => true },
  { key: 'coming', label: 'Chờ khách tới', match: (o) => o.status === 'HOLD' && !o.is_overdue },
  { key: 'overdue', label: 'Quá giờ hẹn tới', match: (o) => o.status === 'HOLD' && o.is_overdue },
  { key: 'soldout', label: 'Có món hết', match: (o, soldOut) => hasSoldOut(o, soldOut) },
]
const VIEW_KEY = 'station1_view'

function savedView() {
  try {
    const v = localStorage.getItem(VIEW_KEY)
    return VIEWS.some((x) => x.key === v) ? v : 'all'
  } catch {
    return 'all'
  }
}

export default function StationOne() {
  const { user } = useAuth()
  const stationId = user?.station_id
  const [holds, setHolds] = useState(null)
  const [view, setView] = useState(savedView)
  const [issues, setIssues] = useState([])
  const seenIssues = useRef(null)
  const [resolveFor, setResolveFor] = useState(null)
  const [editFor, setEditFor] = useState(null)
  const [soldOut, setSoldOut] = useState({})
  const seenReports = useRef(null)
  const [query, setQuery] = useState('')
  const [results, setResults] = useState(null)
  const [busyId, setBusyId] = useState(null)
  const [notice, setNotice] = useState('')
  const [done, setDone] = useState('')
  const [cashFor, setCashFor] = useState(null)
  const [cancelFor, setCancelFor] = useState(null)
  const [plateFor, setPlateFor] = useState(null)
  const [newPlate, setNewPlate] = useState('')

  const load = useCallback(async () => {
    try {
      const [h, iss] = await Promise.all([getHolds(), getStationIssues()])
      // Kêu "ting" khi bếp vừa báo không làm được món trong một đơn đã thanh toán
      const ids = iss.flatMap((o) => o.issues.filter((i) => i.status === 'OPEN').map((i) => i.id))
      if (seenIssues.current !== null && ids.some((id) => !seenIssues.current.has(id))) beep()
      seenIssues.current = new Set(ids)
      setHolds(h)
      setIssues(iss)
      setNotice('')
    } catch (err) {
      setNotice(errorMessage(err))
    }
    if (!stationId) return
    try {
      const map = await loadSoldOut(stationId)
      // Kêu "ting" khi bếp vừa gửi báo hết mới (bỏ qua các báo đã có lúc mở màn hình)
      const ids = Object.values(map).filter((i) => i.id).map((i) => i.id)
      if (seenReports.current !== null && ids.some((id) => !seenReports.current.has(id))) beep()
      seenReports.current = new Set(ids)
      setSoldOut(map)
    } catch {
      /* lỗi tải báo hết món thì vẫn làm việc bình thường với danh sách đơn */
    }
  }, [stationId])

  useEffect(() => {
    load()
    const timer = setInterval(() => {
      if (document.visibilityState === 'visible') load()
    }, POLL_MS)
    return () => clearInterval(timer)
  }, [load])

  async function search(e) {
    e.preventDefault()
    const q = query.trim()
    if (q.length < 2) return
    try {
      setResults(await lookupOrders(q))
    } catch (err) {
      setNotice(errorMessage(err))
    }
  }

  async function run(order, action, message) {
    setBusyId(order.id)
    setNotice('')
    setDone('')
    try {
      await action()
      if (message) setDone(message)
      setResults(null)
      setQuery('')
      await load()
    } catch (err) {
      setNotice(`Mã ${order.pickup_code}: ${errorMessage(err)}`)
      await load()
    } finally {
      setBusyId(null)
      setCashFor(null)
      setCancelFor(null)
      setPlateFor(null)
      setResolveFor(null)
      setEditFor(null)
    }
  }

  const handlers = {
    onCheckIn: (o, method) =>
      run(o, () => checkIn(o.id, method),
        method === 'CASH' ? `Mã ${o.pickup_code}: thu tiền mặt rồi bấm "Thu".` : `Mã ${o.pickup_code}: khách trả ZaloPay trên điện thoại.`),
    onCash: (o) => setCashFor(o),
    onCancel: (o) => setCancelFor(o),
    onEditItems: (o) => setEditFor(o),
    onEditPlate: (o) => {
      setNewPlate(o.license_plate)
      setPlateFor(o)
    },
  }

  const list = results ?? holds ?? []
  const atStation = list.filter((o) => ['HOLD', 'AWAITING_PAYMENT'].includes(o.status))
  const others = results ? results.filter((o) => !['HOLD', 'AWAITING_PAYMENT'].includes(o.status)) : []
  // Đang tìm theo mã / biển số thì hiện hết kết quả, không lọc theo tab
  const current = (!results && VIEWS.find((v) => v.key === view)) || VIEWS[0]
  const shown = [
    ...atStation.filter(atCounter),
    ...atStation.filter((o) => !atCounter(o) && current.match(o, soldOut)),
  ]
  const countOf = (v) => atStation.filter((o) => !atCounter(o) && v.match(o, soldOut)).length

  function pickView(key) {
    setView(key)
    try {
      localStorage.setItem(VIEW_KEY, key)
    } catch {
      // trình duyệt chặn lưu: vẫn đổi tab, chỉ không nhớ lần sau
    }
  }

  return (
    <div className="board-wrap">
      <form className="station-search" onSubmit={search}>
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Khách đọc mã 4 số (hoặc nhập biển số)"
          inputMode="search"
          autoFocus
        />
        <button type="submit" className="btn">
          <Icon name="search" size={18} /> Tìm
        </button>
        {results && (
          <button type="button" className="btn btn-ghost" onClick={() => { setResults(null); setQuery('') }}>
            Xem tất cả
          </button>
        )}
      </form>
      <p className="muted station-tip">
        Luôn nhìn camera đối chiếu biển số với thẻ đơn. Không khớp: hỏi tên hoặc 3 số cuối điện
        thoại rồi bấm "Sửa biển số".
      </p>

      <IssueBox orders={issues} onResolve={(order, issue) => setResolveFor({ order, issue })} />
      <SoldOutAlert soldOut={soldOut} />
      {notice && <div className="form-error" role="alert">{notice}</div>}
      {done && (
        <div className="form-success" role="status">
          <Icon name="check" size={18} strokeWidth={2.4} /> {done}
        </div>
      )}

      {!results && holds !== null && (
        <div className="station-filter station1-views" role="tablist" aria-label="Lọc đơn trạm 1">
          {VIEWS.map((v) => {
            const count = countOf(v)
            const alert = count > 0 && (v.key === 'overdue' || v.key === 'soldout')
            return (
              <button
                key={v.key}
                type="button"
                role="tab"
                aria-selected={view === v.key}
                className={`station-chip${view === v.key ? ' on' : ''}${alert ? ` chip-${v.key}` : ''}`}
                onClick={() => pickView(v.key)}
              >
                {v.label} <span className="badge">{count}</span>
              </button>
            )
          })}
        </div>
      )}

      {holds === null ? (
        <div className="state">Đang tải đơn...</div>
      ) : shown.length === 0 ? (
        <p className="board-empty">
          {results
            ? 'Không có đơn đang chờ khớp với mã / biển số này.'
            : atStation.length === 0
              ? 'Chưa có đơn nào đang giữ chỗ.'
              : `Không có đơn nào ở mục "${current.label}".`}
        </p>
      ) : (
        <ul className="ticket-list ticket-grid">
          {shown.map((o) => (
            <HoldCard key={o.id} order={o} soldOut={soldOut} busy={busyId === o.id} {...handlers} />
          ))}
        </ul>
      )}
      {others.length > 0 && (
        <p className="muted">
          {others.map((o) => `Mã ${o.pickup_code}: ${STATUS_LABEL[o.status]}`).join(' · ')}
        </p>
      )}

      {editFor && (
        <EditItemDialog
          order={editFor}
          soldOut={soldOut}
          stationId={stationId}
          busy={busyId === editFor.id}
          onConfirm={(action, itemId, replacements, note) =>
            run(editFor, async () => {
              if (action === 'CANCEL') {
                await cancelOrderByStaff(editFor.id)
                setDone(`Đã hủy đơn mã ${editFor.pickup_code} theo lựa chọn của khách.`)
                return
              }
              const o = await editUnpaidItem(editFor.id, itemId, replacements, note)
              setDone(`Mã ${o.pickup_code}: đã sửa đơn, tổng mới ${formatPrice(o.total_amount)}. Thu tiền khi khách tới trạm 1.`)
            })}
          onCancel={() => setEditFor(null)}
        />
      )}
      {resolveFor && (
        <ResolveDialog
          order={resolveFor.order}
          issue={resolveFor.issue}
          stationId={stationId}
          busy={busyId === resolveFor.order.id}
          onConfirm={(action, replacements, note) =>
            run(resolveFor.order, async () => {
              const o = await resolveOrderIssue(resolveFor.order.id, resolveFor.issue.id, action, replacements, note)
              setDone(
                `Mã ${o.pickup_code}: ${action === 'CANCEL_ORDER' ? 'đã hủy đơn' : 'đã sửa đơn, bếp đã nhận'}. ` +
                  `${settleLabel(o.settle_amount)} tiền mặt ở trạm 2.`,
              )
            })}
          onCancel={() => setResolveFor(null)}
        />
      )}
      {cashFor && (
        <CashDialog
          order={cashFor}
          busy={busyId === cashFor.id}
          confirmLabel={`Đã thu ${formatPrice(cashFor.total_amount)} · đưa vào bếp`}
          onConfirm={() =>
            run(cashFor, () => confirmCash(cashFor.id),
              `Mã ${cashFor.pickup_code}: đã thu tiền, đơn đã vào bếp. Mời xe vào bãi chờ.`)}
          onCancel={() => setCashFor(null)}
        />
      )}
      {cancelFor && (
        <ConfirmDialog
          title={`Khách không tới, hủy đơn mã ${cancelFor.pickup_code}?`}
          confirmLabel="Đã gọi, hủy đơn"
          cancelLabel="Giữ đơn"
          busy={busyId === cancelFor.id}
          onConfirm={() => run(cancelFor, () => cancelOrderByStaff(cancelFor.id), `Đã hủy đơn mã ${cancelFor.pickup_code}.`)}
          onCancel={() => setCancelFor(null)}
        >
          <p>
            Đơn đã quá giờ hẹn tới ({formatTime(cancelFor.hold_expires_at)}). Gọi số{' '}
            <strong>{cancelFor.contact_phone}</strong> (xe <strong>{cancelFor.license_plate}</strong>) và chỉ hủy
            khi khách xác nhận không tới. Khách vẫn tới thì bấm Giữ đơn.
          </p>
          <p>Đơn chưa thanh toán nên không phải hoàn tiền.</p>
        </ConfirmDialog>
      )}
      {plateFor && (
        <ConfirmDialog
          title={`Sửa biển số đơn mã ${plateFor.pickup_code}`}
          confirmLabel="Lưu biển số"
          cancelLabel="Thôi"
          confirmDisabled={newPlate.trim().length < 4}
          busy={busyId === plateFor.id}
          onConfirm={() => run(plateFor, () => updatePlate(plateFor.id, newPlate.trim()), 'Đã sửa biển số.')}
          onCancel={() => setPlateFor(null)}
        >
          <p>Chỉ sửa sau khi đã xác minh khách bằng tên hoặc số điện thoại. Hệ thống ghi lại người sửa.</p>
          <label className="field">
            Biển số mới
            <input value={newPlate} onChange={(e) => setNewPlate(e.target.value)} maxLength={15} />
          </label>
        </ConfirmDialog>
      )}
    </div>
  )
}
