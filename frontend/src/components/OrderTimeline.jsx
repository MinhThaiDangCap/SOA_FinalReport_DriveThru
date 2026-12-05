import { useEffect, useState } from 'react'

import { getStaff } from '../api/admin.js'
import { formatDuration, formatPrice, formatTime, METHOD_LABEL, STATUS_LABEL } from '../format.js'
import Icon from './Icon.jsx'
import LicensePlate from './LicensePlate.jsx'

// Các mốc của một đơn, theo đúng thứ tự khách đi qua
const STEPS = [
  { key: 'created', label: 'Khách đặt trước, nhận mã', who: 'Khách' },
  { key: 'checkin', label: 'Trạm 1 tiếp nhận đơn (check-in)', who: 'Trạm 1' },
  { key: 'paid', label: 'Đã thanh toán, đơn vào bếp', who: 'Trạm 1' },
  { key: 'preparing', label: 'Bếp bắt đầu làm', who: 'Bếp' },
  { key: 'ready', label: 'Món xong, mời ra trạm 2', who: 'Bếp' },
  { key: 'completed', label: 'Trạm 2 giao món thành công', who: 'Trạm 2' },
]

// Tên nhân viên theo id (tải một lần cho cả trang; lỗi thì chỉ hiện vai trò)
let staffPromise = null
function loadStaffNames() {
  if (!staffPromise) {
    staffPromise = getStaff()
      .then((list) => Object.fromEntries(list.map((s) => [s.id, s.full_name])))
      .catch(() => {
        staffPromise = null
        return {}
      })
  }
  return staffPromise
}

function minutesBetween(a, b) {
  return Math.max(0, Math.round((new Date(b) - new Date(a)) / 60000))
}

/** Lần đầu đơn chuyển sang trạng thái này (theo lịch sử trạng thái). */
function firstChange(order, status) {
  return order.history.find((h) => h.to_status === status)
}

/** Ghép các mốc từ trường thời gian của đơn và lịch sử trạng thái. */
export function buildSteps(order) {
  const at = (status) => firstChange(order, status)
  const marks = {
    created: { time: order.created_at },
    checkin: at('AWAITING_PAYMENT') || (order.checked_in_at && { changed_at: order.checked_in_at }),
    paid: at('CONFIRMED') || (order.confirmed_at && { changed_at: order.confirmed_at }),
    preparing: at('PREPARING'),
    ready: at('READY'),
    completed: at('COMPLETED'),
  }
  return STEPS.map((s) => {
    const m = marks[s.key]
    if (!m) return { ...s, time: null }
    return { ...s, time: m.time || m.changed_at, by: m.changed_by ?? null, note: m.note }
  })
}

/** Hộp xem hành trình một đơn: từ lúc đặt, trạm 1 nhận, bếp làm tới lúc trạm 2 giao. */
export default function OrderTimeline({ order, stationName, onClose }) {
  const [names, setNames] = useState({})

  useEffect(() => {
    loadStaffNames().then(setNames)
    function onKey(e) {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const steps = buildSteps(order)
  const cancelled = firstChange(order, 'CANCELLED')
  const reached = steps.filter((s) => s.time)
  const checkin = steps.find((s) => s.key === 'checkin').time
  const done = steps.find((s) => s.key === 'completed').time
  const now = new Date().toISOString()

  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal modal-wide" role="dialog" aria-modal="true" aria-labelledby="timeline-title">
        <div className="modal-head">
          <h2 id="timeline-title">
            Hành trình đơn {order.pickup_code ? `mã ${order.pickup_code}` : ''} (#{order.id})
          </h2>
          <button type="button" className="modal-close" onClick={onClose}>
            <Icon name="x" size={18} label="Đóng" />
          </button>
        </div>
        <div className="modal-body">
          <div className="timeline-summary">
            <LicensePlate value={order.license_plate} size="md" />
            <div>
              <span className={`status-pill status-${order.status.toLowerCase()}`}>{STATUS_LABEL[order.status]}</span>
              <p className="muted">
                {[stationName, order.payment_method && METHOD_LABEL[order.payment_method], formatPrice(order.total_amount)]
                  .filter(Boolean)
                  .join(' · ')}
              </p>
            </div>
            {checkin && (
              <div className="timeline-total">
                <span className="muted">
                  {done ? 'Check-in → giao xong' : cancelled ? 'Check-in → hủy' : 'Từ lúc check-in'}
                </span>
                <strong>{formatDuration(minutesBetween(checkin, done || cancelled?.changed_at || now))}</strong>
              </div>
            )}
          </div>

          <ol className="timeline">
            {steps.map((s, i) => {
              const prev = reached.filter((r) => STEPS.findIndex((x) => x.key === r.key) < i).pop()
              const current = !s.time && reached.length === i && !cancelled
              return (
                <li key={s.key} className={s.time ? 'tl-done' : current ? 'tl-current' : 'tl-todo'}>
                  <span className="tl-dot">{s.time ? <Icon name="check" size={12} strokeWidth={3} /> : null}</span>
                  <div className="tl-body">
                    <strong>{s.label}</strong>
                    <span className="muted">
                      {s.time
                        ? [
                            formatTime(s.time),
                            s.by ? names[s.by] || s.who : s.key === 'paid' && order.payment_method === 'ZALOPAY' ? 'Khách trả ZaloPay' : s.who,
                            prev && `sau ${formatDuration(minutesBetween(prev.time, s.time))}`,
                          ]
                            .filter(Boolean)
                            .join(' · ')
                        : current
                          ? `Đang chờ${prev ? ` · đã ${formatDuration(minutesBetween(prev.time, now))}` : ''}`
                          : 'Chưa tới bước này'}
                    </span>
                  </div>
                </li>
              )
            })}
            {cancelled && (
              <li className="tl-cancel">
                <span className="tl-dot"><Icon name="x" size={12} strokeWidth={3} /></span>
                <div className="tl-body">
                  <strong>Đơn đã hủy</strong>
                  <span className="muted">
                    {[formatTime(cancelled.changed_at), cancelled.changed_by && names[cancelled.changed_by], cancelled.note]
                      .filter(Boolean)
                      .join(' · ')}
                  </span>
                </div>
              </li>
            )}
          </ol>

          <ul className="cash-items">
            {order.items.map((i) => (
              <li key={i.menu_item_id}>
                <span>{i.quantity} × {i.item_name}</span>
                <span>{formatPrice(i.unit_price * i.quantity)}</span>
              </li>
            ))}
          </ul>
        </div>
        <div className="modal-actions">
          <button type="button" className="btn" onClick={onClose}>Đóng</button>
        </div>
      </div>
    </div>
  )
}
