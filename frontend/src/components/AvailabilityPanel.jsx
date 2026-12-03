import { useCallback, useEffect, useState } from 'react'

import { errorMessage } from '../api/client.js'
import { getSoldOutReports, getStationMenu, resolveSoldOutReport, setItemAvailability } from '../api/menu.js'
import { formatDuration, formatPrice, formatTime } from '../format.js'
import Icon from './Icon.jsx'

const POLL_MS = 10000
// Báo chờ quá lâu thì tô đỏ (khách vẫn đang đặt được món đã hết)
export const LATE_REPORT_MINUTES = 5

function minutesSince(iso) {
  return Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 60000))
}

/**
 * Quản lý cửa hàng (mod) / admin bật tắt "hết món" của một cửa hàng.
 * Trên cùng là các báo hết món bếp gửi lên, chờ duyệt.
 */
export default function AvailabilityPanel({ stationId, onReportsChanged }) {
  const [menu, setMenu] = useState(null)
  const [reports, setReports] = useState([])
  const [error, setError] = useState('')
  const [busyId, setBusyId] = useState(null)

  const loadReports = useCallback(() => {
    getSoldOutReports('PENDING')
      .then((list) => setReports(list.filter((r) => r.station_id === stationId)))
      .catch((err) => setError(errorMessage(err)))
  }, [stationId])

  const load = useCallback(() => {
    setError('')
    getStationMenu(stationId)
      .then(setMenu)
      .catch((err) => setError(errorMessage(err)))
    loadReports()
  }, [stationId, loadReports])

  useEffect(() => {
    setMenu(null)
    load()
    const timer = setInterval(() => {
      if (document.visibilityState === 'visible') loadReports()
    }, POLL_MS)
    return () => clearInterval(timer)
  }, [load, loadReports])

  async function resolve(report, approve) {
    setBusyId(`r${report.id}`)
    setError('')
    try {
      await resolveSoldOutReport(report.id, approve)
      load()
      onReportsChanged?.()
    } catch (err) {
      setError(errorMessage(err))
      loadReports()
    } finally {
      setBusyId(null)
    }
  }

  async function toggle(item) {
    setBusyId(item.id)
    setError('')
    try {
      await setItemAvailability(stationId, item.id, !item.available)
      if (item.available) {
        // Tắt món: báo đang chờ của món này coi như đã duyệt
        loadReports()
        onReportsChanged?.()
      }
      setMenu((m) => ({
        ...m,
        categories: m.categories.map((c) => ({
          ...c,
          items: c.items.map((i) => (i.id === item.id ? { ...i, available: !i.available } : i)),
        })),
      }))
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusyId(null)
    }
  }

  if (!menu) {
    return error ? <p className="form-error">{error}</p> : <div className="state">Đang tải món...</div>
  }

  const soldOut = menu.categories.flatMap((c) => c.items).filter((i) => !i.available).length

  return (
    <div>
      <p className="panel-hint">
        Món tắt sẽ hiện "Hết món" với khách và không đặt được. Hiện có <strong>{soldOut}</strong> món đang hết.
      </p>
      {error && <div className="form-error" role="alert">{error}</div>}

      {reports.length > 0 && (
        <section className="soldout-inbox" aria-live="polite">
          <h3>
            <Icon name="alert" size={18} /> Bếp báo hết món · {reports.length} báo chờ bạn duyệt
          </h3>
          <ul>
            {reports.map((r) => {
              const waited = minutesSince(r.reported_at)
              return (
                <li key={r.id} className={waited >= LATE_REPORT_MINUTES ? 'inbox-late' : ''}>
                  <div>
                    <strong>{r.item_name}</strong>
                    <span className="muted">
                      {' '}· báo lúc {formatTime(r.reported_at)} (đã {formatDuration(waited)})
                      {r.note ? ` · "${r.note}"` : ''}
                    </span>
                  </div>
                  <div className="inbox-actions">
                    <button
                      type="button"
                      className="btn btn-small"
                      disabled={busyId === `r${r.id}`}
                      onClick={() => resolve(r, true)}
                    >
                      Tắt món
                    </button>
                    <button
                      type="button"
                      className="btn btn-ghost btn-small"
                      disabled={busyId === `r${r.id}`}
                      onClick={() => resolve(r, false)}
                    >
                      Vẫn còn
                    </button>
                  </div>
                </li>
              )
            })}
          </ul>
        </section>
      )}

      {menu.categories.map((cat) => (
        <section key={cat.id} className="panel-section">
          <h3>{cat.name}</h3>
          <ul className="avail-list">
            {cat.items.map((item) => (
              <li key={item.id} className={item.available ? '' : 'avail-off'}>
                <div>
                  <strong>{item.name}</strong>
                  <span className="muted"> · {formatPrice(item.price)}</span>
                </div>
                <label className="switch">
                  <input
                    type="checkbox"
                    checked={item.available}
                    disabled={busyId === item.id}
                    onChange={() => toggle(item)}
                  />
                  <span>{item.available ? 'Còn món' : 'Hết món'}</span>
                </label>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  )
}
