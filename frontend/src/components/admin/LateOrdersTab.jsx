import { useCallback, useEffect, useState } from 'react'

import { getLateStarts } from '../../api/admin.js'
import { errorMessage } from '../../api/client.js'
import { getOrderDetail } from '../../api/staff.js'
import { formatDuration, formatPrice, formatTime, METHOD_LABEL, STATUS_LABEL } from '../../format.js'
import LicensePlate from '../LicensePlate.jsx'
import OrderTimeline from '../OrderTimeline.jsx'

const POLL_MS = 30000
const vnDate = (offsetDays = 0) => {
  const d = new Date(Date.now() + 7 * 3600 * 1000 - offsetDays * 86400 * 1000)
  return d.toISOString().slice(0, 10) // YYYY-MM-DD theo giờ VN
}
const PRESETS = [
  { key: 'today', label: 'Hôm nay', from: 0 },
  { key: '7d', label: '7 ngày qua', from: 6 },
  { key: '30d', label: '30 ngày qua', from: 29 },
]

function formatDay(iso) {
  return new Date(iso).toLocaleDateString('vi-VN', { day: '2-digit', month: '2-digit' })
}

/** Giờ kèm ngày khi xem nhiều ngày. */
function stamp(iso, withDay) {
  if (!iso) return '–'
  return withDay ? `${formatTime(iso)} ${formatDay(iso)}` : formatTime(iso)
}

/**
 * Đơn bị bếp nhận làm trễ: từ lúc đơn vào bếp (đã trả tiền) tới lúc bếp bấm "Bắt đầu làm"
 * mất từ ngưỡng phút trở lên. Mod xem từng đơn trễ ở cửa hàng mình (bấm xem hành trình);
 * admin quản lý cả chuỗi chỉ thấy số liệu tổng theo từng cửa hàng, không thấy từng đơn.
 */
export default function LateOrdersTab({ stations, ownStation = null }) {
  const isManager = !!ownStation
  const stationName = Object.fromEntries(stations.map((s) => [s.id, s.name]))
  const [preset, setPreset] = useState('today')
  const [range, setRange] = useState({ from: vnDate(), to: vnDate() })
  const [threshold, setThreshold] = useState(10)
  const [station, setStation] = useState('')
  const [report, setReport] = useState(null)
  const [error, setError] = useState('')
  const [timeline, setTimeline] = useState(null)
  const closeTimeline = useCallback(() => setTimeline(null), [])

  const load = useCallback(() => {
    getLateStarts({
      date_from: range.from,
      date_to: range.to,
      threshold,
      station_id: isManager ? undefined : station || undefined,
    })
      .then((r) => {
        setReport(r)
        setError('')
      })
      .catch((err) => setError(errorMessage(err)))
  }, [range, threshold, station, isManager])

  useEffect(() => {
    load()
    const timer = setInterval(() => {
      if (document.visibilityState === 'visible') load()
    }, POLL_MS)
    return () => clearInterval(timer)
  }, [load])

  function pickPreset(p) {
    setPreset(p.key)
    setRange({ from: vnDate(p.from), to: vnDate() })
  }

  async function openTimeline(row) {
    try {
      setTimeline(await getOrderDetail(row.order_id))
    } catch (err) {
      setError(errorMessage(err))
    }
  }

  const multiDay = report && report.date_from !== report.date_to
  const cards = report
    ? [
        { label: 'Đơn vào bếp', value: report.kitchen_orders },
        { label: `Nhận làm trễ (từ ${report.threshold_minutes} phút)`, value: report.late_orders },
        { label: 'Tỉ lệ nhận trễ', value: `${Math.round(report.late_rate * 100)}%` },
        { label: 'Chờ bếp nhận trung bình', value: formatDuration(Math.round(report.avg_wait_minutes)) },
        { label: 'Chờ lâu nhất', value: formatDuration(report.max_wait_minutes) },
        { label: 'Đang chờ quá ngưỡng', value: report.waiting_late_now, alert: report.waiting_late_now > 0 },
      ]
    : []

  return (
    <div>
      <div className="late-toolbar">
        <div className="station-filter" role="tablist" aria-label="Khoảng thời gian">
          {PRESETS.map((p) => (
            <button
              key={p.key}
              type="button"
              role="tab"
              aria-selected={preset === p.key}
              className={`station-chip${preset === p.key ? ' on' : ''}`}
              onClick={() => pickPreset(p)}
            >
              {p.label}
            </button>
          ))}
        </div>
        <label className="picker">
          Từ{' '}
          <input
            type="date"
            value={range.from}
            max={range.to}
            onChange={(e) => {
              setPreset('')
              setRange((r) => ({ ...r, from: e.target.value }))
            }}
          />
        </label>
        <label className="picker">
          Đến{' '}
          <input
            type="date"
            value={range.to}
            min={range.from}
            onChange={(e) => {
              setPreset('')
              setRange((r) => ({ ...r, to: e.target.value }))
            }}
          />
        </label>
        <label className="picker">
          Trễ khi chờ từ{' '}
          <select value={threshold} onChange={(e) => setThreshold(Number(e.target.value))}>
            {[5, 10, 15, 20].map((m) => (
              <option key={m} value={m}>{m} phút</option>
            ))}
          </select>
        </label>
        {!isManager && (
          <label className="picker">
            Cửa hàng{' '}
            <select value={station} onChange={(e) => setStation(e.target.value ? Number(e.target.value) : '')}>
              <option value="">Tất cả</option>
              {stations.map((s) => (
                <option key={s.id} value={s.id}>{s.name}</option>
              ))}
            </select>
          </label>
        )}
      </div>
      <p className="panel-hint">
        Đơn <strong>nhận làm trễ</strong>: từ lúc khách trả tiền ở trạm 1 (đơn vào bếp) tới lúc bếp bấm
        "Bắt đầu làm" mất từ ngưỡng trên trở lên. Đơn bếp vẫn chưa nhận mà đã chờ quá ngưỡng cũng được tính.
        {isManager
          ? ' Bấm một dòng để xem hành trình đầy đủ của đơn.'
          : ' Admin chỉ xem số liệu tổng theo từng cửa hàng; chi tiết từng đơn do quản lý cửa hàng theo dõi.'}
      </p>
      {error && <div className="form-error" role="alert">{error}</div>}

      {!report ? (
        <div className="state">Đang tải...</div>
      ) : (
        <>
          <div className="stat-grid">
            {cards.map((c) => (
              <div key={c.label} className={`stat-card${c.alert ? ' stat-alert' : ''}`}>
                <span>{c.label}</span>
                <strong>{c.value}</strong>
              </div>
            ))}
          </div>

          {!isManager ? (
            <StationTotals rows={report.stations} stationName={stationName} />
          ) : report.rows.length === 0 ? (
            <p className="board-empty">Không có đơn nào bị nhận làm trễ trong khoảng thời gian này.</p>
          ) : (
            <div className="table-scroll">
              <table className="table late-table">
                <thead>
                  <tr>
                    <th>Đơn</th>
                    <th>Món</th>
                    <th>Vào bếp</th>
                    <th>Bếp nhận làm</th>
                    <th>Chờ bếp</th>
                    <th>Hẹn xong</th>
                    <th>Món xong</th>
                    <th>Đã giao</th>
                    <th>Trạng thái</th>
                  </tr>
                </thead>
                <tbody>
                  {report.rows.map((r) => (
                    <tr key={r.order_id} className="row-click" onClick={() => openTimeline(r)}>
                      <td>
                        <strong>{r.pickup_code ? `Mã ${r.pickup_code}` : `#${r.order_id}`}</strong>
                        <div><LicensePlate value={r.license_plate} size="sm" /></div>
                        <span className="muted">
                          {[r.payment_method && METHOD_LABEL[r.payment_method], formatPrice(r.total_amount)]
                            .filter(Boolean)
                            .join(' · ')}
                        </span>
                      </td>
                      <td>
                        {r.items.join(', ')}
                        <div className="muted">làm khoảng {r.prep_minutes} phút</div>
                      </td>
                      <td>{stamp(r.confirmed_at, multiDay)}</td>
                      <td>
                        {r.still_waiting ? <span className="late-pill">Chưa nhận</span> : stamp(r.started_at, multiDay)}
                      </td>
                      <td><strong className="late-wait">{formatDuration(r.wait_minutes)}</strong></td>
                      <td>{stamp(r.estimated_ready_at, multiDay)}</td>
                      <td>
                        {stamp(r.ready_at, multiDay)}
                        {r.finished_late && <div className="late-pill">Trễ hẹn</div>}
                      </td>
                      <td>{stamp(r.completed_at, multiDay)}</td>
                      <td>
                        <span className={`status-pill status-${r.status.toLowerCase()}`}>{STATUS_LABEL[r.status]}</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}

      {timeline && (
        <OrderTimeline
          order={timeline}
          stationName={stationName[timeline.station_id] || ''}
          onClose={closeTimeline}
        />
      )}
    </div>
  )
}

/** Admin: tổng theo cửa hàng, cửa hàng nhiều đơn trễ nhất lên đầu. */
function StationTotals({ rows, stationName }) {
  if (!rows.length) return <p className="board-empty">Chưa có đơn nào vào bếp trong khoảng thời gian này.</p>
  const sorted = [...rows].sort((a, b) => b.late_rate - a.late_rate || b.late_orders - a.late_orders)
  return (
    <div className="table-scroll">
      <table className="table late-table">
        <thead>
          <tr>
            <th>Cửa hàng</th>
            <th>Đơn vào bếp</th>
            <th>Nhận làm trễ</th>
            <th>Tỉ lệ trễ</th>
            <th>Chờ bếp trung bình</th>
            <th>Chờ lâu nhất</th>
            <th>Đang chờ quá ngưỡng</th>
          </tr>
        </thead>
        <tbody>
          {sorted.map((s) => (
            <tr key={s.station_id}>
              <td><strong>{stationName[s.station_id] || `#${s.station_id}`}</strong></td>
              <td>{s.kitchen_orders}</td>
              <td>{s.late_orders > 0 ? <strong className="late-wait">{s.late_orders}</strong> : 0}</td>
              <td>{Math.round(s.late_rate * 100)}%</td>
              <td>{formatDuration(Math.round(s.avg_wait_minutes))}</td>
              <td>{formatDuration(s.max_wait_minutes)}</td>
              <td>{s.waiting_late_now > 0 ? <span className="late-pill">{s.waiting_late_now}</span> : 0}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
