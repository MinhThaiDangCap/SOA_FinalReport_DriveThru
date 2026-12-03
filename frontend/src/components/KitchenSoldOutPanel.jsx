import { useCallback, useEffect, useState } from 'react'

import { errorMessage } from '../api/client.js'
import { getSoldOutReports, getStationMenu, reportSoldOut } from '../api/menu.js'
import { formatDuration, formatTime } from '../format.js'
import ConfirmDialog from './ConfirmDialog.jsx'

const POLL_MS = 10000
const RESULT = {
  APPROVED: ['Quản lý đã tắt món', 'status-cancelled'],
  REJECTED: ['Quản lý báo vẫn còn', 'status-completed'],
}

function minutesSince(iso) {
  return Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 60000))
}

/**
 * Bếp báo hết món: bếp không tự tắt món trên menu, chỉ gửi báo cho quản lý cửa hàng.
 * Quản lý duyệt thì món mới hiện "Hết món" với khách.
 */
export default function KitchenSoldOutPanel({ stationId }) {
  const [menu, setMenu] = useState(null)
  const [reports, setReports] = useState([])
  const [error, setError] = useState('')
  const [asking, setAsking] = useState(null) // món đang mở hộp báo hết
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState('')

  const load = useCallback(async () => {
    try {
      const [m, r] = await Promise.all([getStationMenu(stationId), getSoldOutReports()])
      setMenu(m)
      setReports(r)
      setError('')
    } catch (err) {
      setError(errorMessage(err))
    }
  }, [stationId])

  useEffect(() => {
    load()
    const timer = setInterval(() => {
      if (document.visibilityState === 'visible') load()
    }, POLL_MS)
    return () => clearInterval(timer)
  }, [load])

  async function send() {
    setBusy(true)
    setError('')
    try {
      await reportSoldOut(stationId, asking.id, note.trim())
      setDone(`Đã báo hết "${asking.name}". Quản lý cửa hàng sẽ tắt món trên menu.`)
      setAsking(null)
      setNote('')
      await load()
    } catch (err) {
      setError(errorMessage(err))
      setAsking(null)
    } finally {
      setBusy(false)
    }
  }

  if (!menu) {
    return error ? <p className="form-error">{error}</p> : <div className="state">Đang tải món...</div>
  }

  const pendingOf = Object.fromEntries(
    reports.filter((r) => r.status === 'PENDING').map((r) => [r.item_id, r]),
  )
  const history = reports.filter((r) => r.status !== 'PENDING').slice(0, 8)
  const pendingCount = Object.keys(pendingOf).length

  return (
    <div>
      <p className="panel-hint">
        Hết nguyên liệu thì bấm <strong>Báo hết</strong>. Bếp không tự tắt món: báo sẽ gửi tới
        quản lý cửa hàng, quản lý duyệt thì khách mới thấy "Hết món".
        {pendingCount > 0 && <> Đang có <strong>{pendingCount}</strong> báo chờ quản lý duyệt.</>}
      </p>
      {error && <div className="form-error" role="alert">{error}</div>}
      {done && <div className="form-success" role="status">{done}</div>}

      {asking && (
        <ConfirmDialog
          title={`Báo hết "${asking.name}"?`}
          confirmLabel="Gửi báo cho quản lý"
          busy={busy}
          onConfirm={send}
          onCancel={() => setAsking(null)}
        >
          <p>Quản lý cửa hàng sẽ nhận thông báo và tắt món này trên menu của khách.</p>
          <label className="field">
            Ghi chú (không bắt buộc)
            <input
              value={note}
              onChange={(e) => setNote(e.target.value)}
              maxLength={200}
              placeholder="Ví dụ: hết bò, còn khoảng 2 phần"
            />
          </label>
        </ConfirmDialog>
      )}

      {menu.categories.map((cat) => (
        <section key={cat.id} className="panel-section">
          <h3>{cat.name}</h3>
          <ul className="avail-list">
            {cat.items.map((item) => {
              const pending = pendingOf[item.id]
              return (
                <li key={item.id} className={item.available ? '' : 'avail-off'}>
                  <div>
                    <strong>{item.name}</strong>
                  </div>
                  {!item.available ? (
                    <span className="status-pill status-cancelled">Đã tắt trên menu</span>
                  ) : pending ? (
                    <span className="status-pill status-pending">
                      Đã báo {formatTime(pending.reported_at)} · chờ quản lý ({formatDuration(minutesSince(pending.reported_at))})
                    </span>
                  ) : (
                    <button
                      type="button"
                      className="btn btn-ghost btn-small"
                      onClick={() => {
                        setDone('')
                        setAsking(item)
                      }}
                    >
                      Báo hết
                    </button>
                  )}
                </li>
              )
            })}
          </ul>
        </section>
      ))}

      {history.length > 0 && (
        <section className="panel-section">
          <h3>Báo đã được xử lý</h3>
          <ul className="avail-list">
            {history.map((r) => (
              <li key={r.id}>
                <div>
                  <strong>{r.item_name}</strong>
                  <span className="muted"> · báo lúc {formatTime(r.reported_at)}{r.note ? ` · ${r.note}` : ''}</span>
                </div>
                <span className={`status-pill ${RESULT[r.status][1]}`}>{RESULT[r.status][0]}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  )
}
