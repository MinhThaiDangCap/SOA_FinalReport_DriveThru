import { useCallback, useEffect, useState } from 'react'

import { errorMessage } from '../api/client.js'
import { getReadyOrders, getRefunds, settleRefund, updateOrderStatus } from '../api/staff.js'
import { formatPrice, formatTime } from '../format.js'
import ConfirmDialog from './ConfirmDialog.jsx'
import Icon from './Icon.jsx'
import LicensePlate from './LicensePlate.jsx'

const POLL_MS = 5000

/** Chênh lệch tiền do bếp không làm được món (trạm 1 đã đổi / bỏ món): + thu thêm, - trả lại. */
function SettleChip({ amount, big }) {
  if (!amount) return null
  return (
    <span className={`settle-chip ${amount > 0 ? 'settle-collect' : 'settle-refund'}${big ? ' settle-big' : ''}`}>
      {amount > 0 ? `Thu thêm ${formatPrice(amount)}` : `Trả lại ${formatPrice(-amount)}`}
    </span>
  )
}

/**
 * Trạm 2 (trang tối giản, dùng được trên điện thoại / máy tính bảng):
 * các đơn bếp đã làm xong (túi đã dán phiếu). Khách đọc mã, nhân viên chạm thẻ hoặc gõ mã,
 * nhìn camera đối chiếu biển số rồi bấm "Đã giao".
 */
export default function StationTwo() {
  const [orders, setOrders] = useState(null)
  const [refunds, setRefunds] = useState([])
  const [refundFor, setRefundFor] = useState(null)
  const [code, setCode] = useState('')
  const [picked, setPicked] = useState(null)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [done, setDone] = useState('')

  const load = useCallback(async () => {
    try {
      const [ready, cancelled] = await Promise.all([getReadyOrders(), getRefunds()])
      setOrders(ready)
      setRefunds(cancelled)
    } catch (err) {
      setNotice(errorMessage(err))
    }
  }, [])

  useEffect(() => {
    load()
    const timer = setInterval(() => {
      if (document.visibilityState === 'visible') load()
    }, POLL_MS)
    return () => clearInterval(timer)
  }, [load])

  function findByCode(e) {
    e.preventDefault()
    setNotice('')
    setDone('')
    const found = (orders || []).find((o) => o.pickup_code === code.trim())
    if (found) setPicked(found)
    else setNotice(`Không có đơn đã xong mang mã ${code.trim()}. Món có thể chưa xong hoặc khách đọc nhầm mã.`)
  }

  async function deliver() {
    setBusy(true)
    try {
      await updateOrderStatus(picked.id, 'COMPLETED', 'Trạm 2 đã giao món')
      const s = picked.settle_pending ? picked.settle_amount : 0
      const money = s > 0 ? `, đã thu thêm ${formatPrice(s)}` : s < 0 ? `, đã trả lại ${formatPrice(-s)}` : ''
      setDone(`Đã giao mã ${picked.pickup_code} cho xe ${picked.license_plate}${money}.`)
      setCode('')
      setPicked(null)
      await load()
    } catch (err) {
      setNotice(errorMessage(err))
      setPicked(null)
      await load()
    } finally {
      setBusy(false)
    }
  }

  async function refund() {
    setBusy(true)
    try {
      await settleRefund(refundFor.id)
      setDone(`Đã trả lại ${formatPrice(-refundFor.settle_amount)} cho xe ${refundFor.license_plate} (mã ${refundFor.pickup_code}).`)
      setRefundFor(null)
      await load()
    } catch (err) {
      setNotice(errorMessage(err))
      setRefundFor(null)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="board-wrap station-two">
      <form className="station-search" onSubmit={findByCode}>
        <input
          value={code}
          onChange={(e) => setCode(e.target.value.replace(/\D/g, '').slice(0, 4))}
          placeholder="Mã khách đọc"
          inputMode="numeric"
          autoFocus
        />
        <button type="submit" className="btn" disabled={code.length !== 4}>Giao</button>
      </form>

      {notice && <div className="form-error" role="alert">{notice}</div>}
      {done && (
        <div className="form-success" role="status">
          <Icon name="check" size={18} strokeWidth={2.4} /> {done}
        </div>
      )}

      {refunds.length > 0 && (
        <section className="issue-box" role="alert">
          <h3>
            <Icon name="alert" size={20} /> Đơn bị hủy vì hết món, cần trả lại tiền ({refunds.length})
          </h3>
          <ul className="ready-list">
            {refunds.map((o) => (
              <li key={o.id}>
                <button type="button" className="ready-card" onClick={() => setRefundFor(o)}>
                  <strong className="pickup-code-sm">{o.pickup_code}</strong>
                  <LicensePlate value={o.license_plate} size="md" />
                  <SettleChip amount={o.settle_amount} big />
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}

      {orders === null ? (
        <div className="state">Đang tải...</div>
      ) : orders.length === 0 ? (
        <p className="board-empty">Chưa có đơn nào làm xong.</p>
      ) : (
        <ul className="ready-list">
          {orders.map((o) => (
            <li key={o.id}>
              <button type="button" className="ready-card" onClick={() => setPicked(o)}>
                <strong className="pickup-code-sm">{o.pickup_code}</strong>
                <LicensePlate value={o.license_plate} size="md" />
                <span className="muted">
                  {o.items.map((i) => `${i.quantity}× ${i.item_name}`).join(', ')}
                  {' · xong lúc '}
                  {formatTime(o.history.at(-1)?.changed_at)}
                </span>
                {o.settle_pending && <SettleChip amount={o.settle_amount} />}
              </button>
            </li>
          ))}
        </ul>
      )}

      {picked && (
        <ConfirmDialog
          title={`Giao đơn mã ${picked.pickup_code}`}
          confirmLabel="Đã giao"
          cancelLabel="Chưa"
          tone="success"
          busy={busy}
          onConfirm={deliver}
          onCancel={() => setPicked(null)}
        >
          <p>Nhìn camera: biển số xe phải là</p>
          <LicensePlate value={picked.license_plate} size="lg" />
          {picked.settle_pending && (
            <p>
              Đơn đã được sửa vì bếp hết món:{' '}
              <SettleChip amount={picked.settle_amount} big /> tiền mặt với khách rồi mới bấm "Đã giao".
            </p>
          )}
          <p className="muted">
            Túi có phiếu mã {picked.pickup_code} · {picked.items.map((i) => `${i.quantity}× ${i.item_name}`).join(', ')}
          </p>
        </ConfirmDialog>
      )}
      {refundFor && (
        <ConfirmDialog
          title={`Trả lại tiền đơn mã ${refundFor.pickup_code}`}
          confirmLabel={`Đã trả ${formatPrice(-refundFor.settle_amount)}`}
          cancelLabel="Chưa"
          tone="success"
          busy={busy}
          onConfirm={refund}
          onCancel={() => setRefundFor(null)}
        >
          <p>Khách đã hủy đơn vì cửa hàng hết món. Đối chiếu biển số:</p>
          <LicensePlate value={refundFor.license_plate} size="lg" />
          <p>
            Trả lại <SettleChip amount={refundFor.settle_amount} big /> tiền mặt (kể cả khi khách đã trả bằng ZaloPay).
          </p>
        </ConfirmDialog>
      )}
    </div>
  )
}
