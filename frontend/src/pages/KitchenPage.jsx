import { useCallback, useEffect, useRef, useState } from 'react'

import { errorMessage } from '../api/client.js'
import { getStations, reportSoldOut } from '../api/menu.js'
import { ackOrderChanges, getKitchenQueue, reportOrderIssue, updateOrderStatus } from '../api/staff.js'
import { beep } from '../beep.js'
import ConfirmDialog from '../components/ConfirmDialog.jsx'
import KitchenSoldOutPanel from '../components/KitchenSoldOutPanel.jsx'
import Icon from '../components/Icon.jsx'
import LicensePlate from '../components/LicensePlate.jsx'
import { useAuth } from '../context/AuthContext.jsx'
import { formatDuration, formatPrice, formatTime, minutesUntil } from '../format.js'

const POLL_MS = 5000
const AGING_MINUTES = 10 // khớp order-service: chờ quá 10 phút thì được đẩy lên đầu
const PACKING_MINUTES = 2 // khớp order-service: 2 phút đóng gói chỉ cộng vào giờ hẹn báo khách
// Đơn nhanh xét theo thời gian làm THẬT của món (không cộng đóng gói): 2 phút trở xuống,
// tức đơn chỉ có đồ uống / tráng miệng. Bếp làm chen được ngay cả khi đang làm đơn lâu.
const FAST_MINUTES = 2

/** Thời gian làm món lâu nhất trong đơn, chưa cộng 2 phút đóng gói. */
function cookMinutes(order) {
  return Math.max((order.prep_minutes || 0) - PACKING_MINUTES, 0)
}
const HINT_LIMIT = 3

function minutesSince(iso) {
  const t = new Date(iso).getTime()
  return Number.isNaN(t) ? 0 : Math.max(0, Math.floor((Date.now() - t) / 60000))
}

function waited(order) {
  return minutesSince(order.confirmed_at || order.created_at)
}

/** Còn bao nhiêu phút tới giờ hẹn xong (âm = đã quá giờ), null nếu chưa có giờ hẹn. */
function minutesLeft(order) {
  return order.estimated_ready_at ? minutesUntil(order.estimated_ready_at) : null
}

/** Loại của đơn, tách rõ 2 loại trễ (giống báo cáo đơn trễ của quản lý):
 * - late: NHẬN TRỄ, vào bếp từ AGING_MINUTES phút mà chưa bấm Bắt đầu làm
 * - overdue: LÀM QUÁ GIỜ HẸN, đang làm nhưng đã qua giờ hẹn xong */
function kind(order) {
  if (order.status === 'PREPARING') {
    const left = minutesLeft(order)
    return left !== null && left < 0 ? 'overdue' : 'doing'
  }
  if (waited(order) >= AGING_MINUTES) return 'late'
  if (cookMinutes(order) <= FAST_MINUTES) return 'fast'
  return 'normal'
}

const FLAG = {
  doing: {
    icon: 'flame',
    text: (o) =>
      o.estimated_ready_at
        ? `Đang làm · hẹn xong ${formatTime(o.estimated_ready_at)}, còn ${formatDuration(minutesLeft(o))}`
        : 'Đang làm',
  },
  overdue: {
    icon: 'alert',
    title: 'Làm quá giờ hẹn',
    text: (o) => `hẹn xong ${formatTime(o.estimated_ready_at)}, đã trễ ${formatDuration(-minutesLeft(o))}`,
  },
  late: {
    icon: 'clock',
    title: 'Nhận trễ',
    text: (o) => `vào bếp ${formatDuration(waited(o))} trước, chưa bắt đầu làm · làm trước`,
  },
  fast: { icon: 'zap', text: (o) => `Đơn nhanh · món làm khoảng ${cookMinutes(o)} phút` },
  normal: { icon: 'timer', text: (o) => `Làm khoảng ${o.prep_minutes} phút` },
}

/** Cuộn tới thẻ đơn và nháy viền để bếp thấy ngay. */
function focusTicket(orderId) {
  const el = document.getElementById(`kt-${orderId}`)
  if (!el) return
  el.scrollIntoView({ behavior: 'smooth', block: 'center' })
  el.classList.remove('ticket-flash')
  void el.offsetWidth // khởi động lại hiệu ứng
  el.classList.add('ticket-flash')
}

/**
 * Khung gợi ý trên đầu màn hình bếp (chỉ gợi ý, bếp vẫn tự chọn đơn để làm):
 * - Đơn chờ quá lâu: đã thanh toán từ {AGING_MINUTES} phút trước mà chưa ai làm.
 * - Đơn làm nhanh: tốn ít phút nhất, làm chen được khi có người rảnh tay.
 */
function KitchenHints({ orders }) {
  const waiting = orders.filter((o) => o.status === 'CONFIRMED')
  const late = waiting
    .filter((o) => waited(o) >= AGING_MINUTES)
    .sort((a, b) => waited(b) - waited(a))
    .slice(0, HINT_LIMIT)
  // Đơn có món làm thật trong FAST_MINUTES phút trở xuống (đồ uống, kem), nhanh nhất trước
  const fast = waiting
    .filter((o) => !late.includes(o) && cookMinutes(o) <= FAST_MINUTES)
    .sort((a, b) => cookMinutes(a) - cookMinutes(b) || waited(b) - waited(a))
    .slice(0, HINT_LIMIT)
  if (waiting.length === 0) return null

  return (
    <section className="kitchen-hints" aria-label="Gợi ý cho bếp">
      <div className={`hint-box hint-late${late.length ? '' : ' hint-empty'}`}>
        <h3>
          <Icon name="clock" size={18} /> Nhận trễ (vào bếp từ {AGING_MINUTES} phút, chưa bắt đầu làm)
        </h3>
        {late.length ? (
          <ul>
            {late.map((o) => (
              <li key={o.id}>
                <button type="button" onClick={() => focusTicket(o.id)}>
                  <strong>Mã {o.pickup_code}</strong> · vào bếp {formatDuration(waited(o))} trước · làm {o.prep_minutes} phút
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p>Không có đơn nào nhận trễ.</p>
        )}
      </div>
      <div className="hint-box hint-fast">
        <h3>
          <Icon name="zap" size={18} /> Đơn nhanh, làm chen được (món làm từ {FAST_MINUTES} phút trở xuống)
        </h3>
        {fast.length ? (
          <ul>
            {fast.map((o) => (
              <li key={o.id}>
                <button type="button" onClick={() => focusTicket(o.id)}>
                  <strong>Mã {o.pickup_code}</strong> · món làm khoảng {cookMinutes(o)} phút ·{' '}
                  {o.items.map((i) => `${i.quantity}× ${i.item_name}`).join(', ')}
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p>Không có đơn đồ uống / kem nào đang chờ.</p>
        )}
      </div>
    </section>
  )
}

/** Mở trang phiếu trong tab mới; trang phiếu tự gọi lệnh in (chọn máy in hoặc "Lưu dưới dạng PDF"). */
function printTicket(orderId) {
  window.open(`/kitchen/print/${orderId}`, '_blank', 'noopener')
}

const RESOLUTION_TEXT = {
  SWAP: (i) => `Đổi ${i.quantity}× ${i.item_name} → ${i.replacement_name}`,
  DROP: (i) => `Bỏ ${i.quantity}× ${i.item_name}`,
  CANCEL_ORDER: () => 'Khách hủy cả đơn',
}

/** Đơn vừa bị hủy vì hết món: bếp bỏ các món đang làm rồi bấm "Đã xem". */
function CancelledTicket({ order, busy, onAck }) {
  return (
    <li className="ticket ticket-cancelled">
      <div className="ticket-head">
        <span className="pickup-chip">Mã {order.pickup_code}</span>
        <LicensePlate value={order.license_plate} size="sm" />
      </div>
      <div className="ticket-flag flag-cancelled">
        <Icon name="x" size={16} /> ĐÃ HỦY · khách hủy vì hết món, ngừng làm đơn này
      </div>
      <ul className="ticket-items">
        {order.items.map((i) => (
          <li key={i.menu_item_id} className="item-struck">
            <strong>{i.quantity}×</strong> {i.item_name}
          </li>
        ))}
      </ul>
      <div className="ticket-actions">
        <button type="button" className="btn btn-small" disabled={busy} onClick={() => onAck(order)}>
          Đã xem, bỏ đơn
        </button>
      </div>
    </li>
  )
}

function KitchenTicket({ order, index, busy, onAction, onIssue, onAck }) {
  const preparing = order.status === 'PREPARING'
  const k = kind(order)
  const openIssues = order.issues.filter((i) => i.status === 'OPEN')
  const unseen = order.issues.filter((i) => i.status === 'RESOLVED' && !i.kitchen_seen_at)
  const blocked = openIssues.length > 0
  const cls = [
    'ticket',
    preparing && 'ticket-arrived',
    k === 'late' && 'ticket-late-wait',
    k === 'overdue' && 'ticket-overdue',
    openIssues.length && 'ticket-soldout',
    unseen.length && 'ticket-changed',
  ].filter(Boolean).join(' ')
  return (
    <li id={`kt-${order.id}`} className={cls}>
      <div className="ticket-head">
        <span className="pickup-chip">
          {index + 1}. Mã {order.pickup_code}
        </span>
        {unseen.length > 0 && <span className="changed-badge">ĐÃ SỬA</span>}
        <LicensePlate value={order.license_plate} size="sm" />
      </div>
      <div className={`ticket-flag flag-${k}`}>
        <Icon name={FLAG[k].icon} size={16} />
        <span>
          {FLAG[k].title && <strong>{FLAG[k].title}: </strong>}
          {FLAG[k].text(order)}
        </span>
      </div>
      {openIssues.length > 0 && (
        <div className="ticket-flag flag-soldout">
          <Icon name="alert" size={16} /> Chờ trạm 1 gọi khách xử lý món không làm được
          {preparing ? ' · làm tiếp các món còn lại' : ' · chưa bắt đầu làm đơn này'}
        </div>
      )}
      {unseen.length > 0 && (
        <div className="ticket-flag flag-changed">
          <Icon name="alert" size={16} />{' '}
          {unseen.map((i) => RESOLUTION_TEXT[i.resolution](i)).join(' · ')} · in lại phiếu
        </div>
      )}
      <ul className="ticket-items">
        {order.items.map((i) => {
          const issue = openIssues.find((x) => x.menu_item_id === i.menu_item_id)
          return (
            <li key={i.menu_item_id} className={issue && issue.quantity >= i.quantity ? 'item-struck' : undefined}>
              <strong>{i.quantity}×</strong> {i.item_name}
              {issue && (
                <span className="item-soldout-tag">
                  {issue.quantity >= i.quantity
                    ? 'Không làm được'
                    : `Làm được ${i.quantity - issue.quantity}/${i.quantity}, thiếu ${issue.quantity}`}
                </span>
              )}
            </li>
          )
        })}
      </ul>
      <div className="ticket-meta">
        Vào bếp lúc {formatTime(order.confirmed_at || order.created_at)}
        {order.estimated_ready_at && ` · hẹn xong ${formatTime(order.estimated_ready_at)}`}
      </div>
      <div className="ticket-actions">
        <button type="button" className="btn btn-ghost btn-small" onClick={() => printTicket(order.id)}>
          <Icon name="printer" size={16} /> {unseen.length ? 'In lại phiếu' : 'In phiếu'}
        </button>
        <button type="button" className="btn btn-ghost btn-small" disabled={busy} onClick={() => onIssue(order)}>
          Không làm được món
        </button>
        {unseen.length > 0 ? (
          <button type="button" className="btn btn-small" disabled={busy} onClick={() => onAck(order)}>
            Đã xem thay đổi
          </button>
        ) : preparing ? (
          <button
            type="button"
            className="btn btn-small"
            disabled={busy || blocked}
            title={blocked ? 'Chờ trạm 1 gọi khách xử lý xong mới báo xong' : undefined}
            onClick={() => onAction(order, 'READY')}
          >
            Đã dán phiếu · Món đã xong
          </button>
        ) : (
          <button
            type="button"
            className="btn btn-small"
            disabled={busy || blocked}
            title={blocked ? 'Chờ trạm 1 gọi khách xử lý xong mới bắt đầu làm' : undefined}
            onClick={() => onAction(order, 'PREPARING')}
          >
            Bắt đầu làm
          </button>
        )}
      </div>
    </li>
  )
}

/** Hộp "Không làm được món": chọn món trong đơn, ghi lý do, kèm báo hết món cho quản lý. */
function IssueDialog({ order, busy, onSend, onCancel }) {
  const reported = new Set(order.issues.filter((i) => i.status === 'OPEN').map((i) => i.menu_item_id))
  const choices = order.items.filter((i) => !reported.has(i.menu_item_id))
  const [itemId, setItemId] = useState(choices[0]?.menu_item_id ?? null)
  const [note, setNote] = useState('')
  const [alsoSoldOut, setAlsoSoldOut] = useState(true)
  const [canMake, setCanMake] = useState(0)
  const line = choices.find((i) => i.menu_item_id === itemId)
  const pick = (id) => {
    setItemId(id)
    setCanMake(0)
  }
  return (
    <ConfirmDialog
      title={`Mã ${order.pickup_code}: không làm được món nào?`}
      confirmLabel="Báo trạm 1 gọi khách"
      confirmDisabled={!itemId || note.trim().length < 2}
      busy={busy}
      onConfirm={() => onSend(order, line, note.trim(), alsoSoldOut, canMake)}
      onCancel={onCancel}
    >
      {choices.length === 0 ? (
        <p>Các món của đơn này đều đã được báo, đang chờ trạm 1 gọi khách.</p>
      ) : (
        <>
          <p>Trạm 1 sẽ gọi khách ({order.contact_phone}) để đổi món, bỏ món hoặc hủy đơn.{' '}
            {order.status === 'PREPARING'
              ? 'Các món khác vẫn làm bình thường.'
              : 'Đơn chưa bắt đầu làm sẽ chờ trạm 1 xử lý xong mới làm.'}</p>
          <div className="issue-choices">
            {choices.map((i) => (
              <label key={i.menu_item_id} className="radio-row">
                <input
                  type="radio"
                  name="issue-item"
                  checked={itemId === i.menu_item_id}
                  onChange={() => pick(i.menu_item_id)}
                />
                {i.quantity}× {i.item_name} · {formatPrice(i.unit_price * i.quantity)}
              </label>
            ))}
          </div>
          {line && line.quantity > 1 && (
            <div className="can-make">
              <span>
                Còn làm được mấy phần?
                <small> (không bắt buộc, mặc định 0 = không làm được phần nào)</small>
              </span>
              <div className="qty-stepper" role="group" aria-label="Còn làm được mấy phần">
                <button type="button" disabled={canMake <= 0} onClick={() => setCanMake(canMake - 1)} aria-label="Bớt">
                  −
                </button>
                <span>{canMake}</span>
                <button type="button" disabled={canMake >= line.quantity - 1} onClick={() => setCanMake(canMake + 1)} aria-label="Thêm">
                  +
                </button>
              </div>
              <span className="muted">
                / {line.quantity} · thiếu <strong>{line.quantity - canMake}</strong>
              </span>
            </div>
          )}
          <label className="field">
            Lý do (bắt buộc, trạm 1 sẽ đọc cho khách)
            <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={200} required placeholder="Ví dụ: hết bò, rơi gà" />
          </label>
          <label className="radio-row">
            <input type="checkbox" checked={alsoSoldOut} onChange={(e) => setAlsoSoldOut(e.target.checked)} />
            Món này đã hết hẳn: gửi luôn báo hết món cho quản lý
          </label>
        </>
      )}
    </ConfirmDialog>
  )
}

/** Đơn cần bếp để ý ngay: trạm 1 chưa xử lý món không làm được, hoặc đơn vừa bị sửa chưa bấm Đã xem. */
function needsAttention(order) {
  return order.issues.some((i) => i.status === 'OPEN' || (i.status === 'RESOLVED' && !i.kitchen_seen_at))
}

// Tab lọc phiếu: bếp đông đơn thì chỉ xem đúng nhóm mình đang làm
const VIEWS = [
  { key: 'all', label: 'Tất cả', match: () => true },
  { key: 'todo', label: 'Chờ làm', match: (o) => o.status === 'CONFIRMED' },
  { key: 'doing', label: 'Đang làm', match: (o) => o.status === 'PREPARING' },
  { key: 'attention', label: 'Cần xử lý', match: needsAttention },
]
const VIEW_KEY = 'kitchen_view'

function savedView() {
  try {
    const v = localStorage.getItem(VIEW_KEY)
    return VIEWS.some((x) => x.key === v) ? v : 'all'
  } catch {
    return 'all'
  }
}

function KitchenQueue() {
  const [view, setView] = useState(savedView)
  const [orders, setOrders] = useState(null)
  const [busyId, setBusyId] = useState(null)
  const [notice, setNotice] = useState('')
  const [autoPrint, setAutoPrint] = useState(false)
  const [issueFor, setIssueFor] = useState(null)
  const printed = useRef(null)
  const seenChanges = useRef(null)

  const load = useCallback(async () => {
    try {
      const list = await getKitchenQueue()
      // Tự in phiếu cho đơn mới vào bếp (bỏ qua các đơn đã có lúc mở màn hình)
      if (printed.current === null) printed.current = new Set(list.map((o) => o.id))
      list.forEach((o) => {
        if (!printed.current.has(o.id)) {
          printed.current.add(o.id)
          if (autoPrint) printTicket(o.id)
        }
      })
      // Kêu "ting" khi trạm 1 vừa sửa một đơn (đổi / bỏ món, khách hủy)
      const changed = list.filter((o) => o.unseen_change_count > 0).map((o) => `${o.id}:${o.unseen_change_count}`)
      if (seenChanges.current !== null && changed.some((c) => !seenChanges.current.has(c))) beep()
      seenChanges.current = new Set(changed)
      setOrders(list)
      setNotice('')
    } catch (err) {
      setNotice(errorMessage(err))
    }
  }, [autoPrint])

  useEffect(() => {
    load()
    const timer = setInterval(() => {
      if (document.visibilityState === 'visible') load()
    }, POLL_MS)
    return () => clearInterval(timer)
  }, [load])

  async function act(order, status) {
    setBusyId(order.id)
    setNotice('')
    try {
      await updateOrderStatus(order.id, status)
      await load()
    } catch (err) {
      setNotice(`Mã ${order.pickup_code}: ${errorMessage(err)}`)
    } finally {
      setBusyId(null)
    }
  }

  async function sendIssue(order, item, note, alsoSoldOut, canMake) {
    setBusyId(order.id)
    setNotice('')
    try {
      await reportOrderIssue(order.id, item.menu_item_id, note, canMake)
      if (alsoSoldOut) {
        // Báo hết món cho quản lý; món đã được báo / đã tắt thì bỏ qua lỗi
        await reportSoldOut(order.station_id, item.menu_item_id, note).catch(() => {})
      }
      setIssueFor(null)
      await load()
    } catch (err) {
      setNotice(`Mã ${order.pickup_code}: ${errorMessage(err)}`)
    } finally {
      setBusyId(null)
    }
  }

  async function ack(order) {
    setBusyId(order.id)
    try {
      await ackOrderChanges(order.id)
      await load()
    } catch (err) {
      setNotice(`Mã ${order.pickup_code}: ${errorMessage(err)}`)
    } finally {
      setBusyId(null)
    }
  }

  if (orders === null) return <div className="state">Đang tải hàng đợi bếp...</div>

  const cancelled = orders.filter((o) => o.status === 'CANCELLED')
  const queue = orders.filter((o) => o.status !== 'CANCELLED')
  const lateStart = queue.filter((o) => kind(o) === 'late').length
  const overdueCount = queue.filter((o) => kind(o) === 'overdue').length
  const current = VIEWS.find((v) => v.key === view) || VIEWS[0]
  const shown = queue.filter(current.match)
  // Đơn bị hủy chờ bếp bấm Đã xem cũng là việc cần xử lý
  const showCancelled = view === 'all' || view === 'attention'
  const countOf = (v) => queue.filter(v.match).length + (v.key === 'attention' ? cancelled.length : 0)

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
      <div className="board-bar">
        <span>
          {queue.length} đơn đã thanh toán
          {lateStart > 0 && <strong className="bar-late-start"> · {lateStart} đơn nhận trễ</strong>}
          {overdueCount > 0 && <strong className="bar-overdue"> · {overdueCount} đơn làm quá giờ hẹn</strong>}
          {' '}· thứ tự gợi ý: đơn đang làm, đơn nhận trễ, rồi đơn nhanh trước (bếp vẫn tự chọn đơn để làm)
          <span className="late-legend">
            <span className="legend-late-start">Nhận trễ</span> vào bếp từ {AGING_MINUTES} phút mà chưa bắt đầu
            làm · <span className="legend-overdue">Làm quá giờ hẹn</span> đang làm nhưng đã qua giờ hẹn xong
          </span>
        </span>
        <label className="auto-print">
          <input type="checkbox" checked={autoPrint} onChange={(e) => setAutoPrint(e.target.checked)} /> Tự in
          phiếu khi có đơn mới
        </label>
      </div>
      {notice && <div className="form-error" role="alert">{notice}</div>}
      <div className="station-filter kitchen-views" role="tablist" aria-label="Lọc phiếu bếp">
        {VIEWS.map((v) => {
          const count = countOf(v)
          return (
            <button
              key={v.key}
              type="button"
              role="tab"
              aria-selected={view === v.key}
              className={`station-chip${view === v.key ? ' on' : ''}${v.key === 'attention' && count > 0 ? ' chip-attention' : ''}`}
              onClick={() => pickView(v.key)}
            >
              {v.label} <span className="badge">{count}</span>
              {v.key === 'todo' && lateStart > 0 && <span className="chip-late-start">{lateStart} nhận trễ</span>}
              {v.key === 'doing' && overdueCount > 0 && <span className="chip-overdue">{overdueCount} quá giờ hẹn</span>}
            </button>
          )
        })}
      </div>
      {showCancelled && cancelled.length > 0 && (
        <ul className="ticket-list ticket-grid">
          {cancelled.map((o) => (
            <CancelledTicket key={o.id} order={o} busy={busyId === o.id} onAck={ack} />
          ))}
        </ul>
      )}
      {(view === 'all' || view === 'todo') && <KitchenHints orders={queue} />}
      {shown.length === 0 ? (
        <p className="board-empty">
          {queue.length === 0
            ? 'Chưa có đơn nào cần làm.'
            : view === 'attention' && cancelled.length > 0
              ? 'Chỉ còn đơn bị hủy chờ bấm Đã xem ở trên.'
              : `Không có đơn nào ở mục "${current.label}".`}
        </p>
      ) : (
        <ul className="ticket-list ticket-grid">
          {shown.map((o) => (
            <KitchenTicket
              key={o.id}
              order={o}
              index={queue.indexOf(o)}
              busy={busyId === o.id}
              onAction={act}
              onIssue={setIssueFor}
              onAck={ack}
            />
          ))}
        </ul>
      )}
      {issueFor && (
        <IssueDialog order={issueFor} busy={busyId === issueFor.id} onSend={sendIssue} onCancel={() => setIssueFor(null)} />
      )}
      <p className="muted station-tip">
        Làm xong: dán phiếu lên túi, đặt ở cửa sổ trạm 2 rồi bấm "Món đã xong". Khách sẽ được mời
        ra trạm 2. Hết nguyên liệu giữa chừng: bấm "Không làm được món", trạm 1 sẽ gọi khách.
      </p>
    </div>
  )
}

const TABS = [
  { key: 'queue', label: 'Hàng đợi bếp' },
  { key: 'menu', label: 'Báo hết món' },
]

/** Màn hình bếp: chỉ thấy cửa hàng của tài khoản bếp. */
export default function KitchenPage() {
  const { user } = useAuth()
  const [tab, setTab] = useState('queue')
  const [stationName, setStationName] = useState('')
  const stationId = user?.station_id

  useEffect(() => {
    if (!stationId) return
    getStations()
      .then((list) => setStationName(list.find((s) => s.id === stationId)?.name || ''))
      .catch(() => {})
  }, [stationId])

  if (!stationId) {
    return (
      <div className="state">
        <p>Tài khoản bếp chưa được gán cửa hàng. Hãy liên hệ quản trị viên.</p>
      </div>
    )
  }

  return (
    <div className="dash">
      <header className="dash-head">
        <div>
          <p className="dash-eyebrow">Bếp · {user?.full_name}</p>
          <h1>{stationName || `Cửa hàng #${stationId}`}</h1>
        </div>
        <div className="dash-live-pill">
          <span className="live-dot" /> Tự cập nhật mỗi 5 giây
        </div>
      </header>
      <nav className="category-tabs dash-tabs">
        {TABS.map((t) => (
          <button key={t.key} type="button" className={tab === t.key ? 'tab active' : 'tab'} onClick={() => setTab(t.key)}>
            {t.label}
          </button>
        ))}
      </nav>
      {tab === 'queue' && <KitchenQueue />}
      {tab === 'menu' && <KitchenSoldOutPanel stationId={stationId} />}
    </div>
  )
}
