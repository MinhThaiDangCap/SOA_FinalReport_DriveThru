import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import { errorMessage } from '../api/client.js'
import { getAllStations, getSoldOutReports, getStations } from '../api/menu.js'
import AvailabilityPanel from '../components/AvailabilityPanel.jsx'
import CouponsTab from '../components/admin/CouponsTab.jsx'
import LateOrdersTab from '../components/admin/LateOrdersTab.jsx'
import Icon from '../components/Icon.jsx'
import MenuTab from '../components/admin/MenuTab.jsx'
import OverviewTab from '../components/admin/OverviewTab.jsx'
import StaffTab from '../components/admin/StaffTab.jsx'
import StationsTab from '../components/admin/StationsTab.jsx'
import OrderBoard from '../components/OrderBoard.jsx'
import ReviewsPanel from '../components/ReviewsPanel.jsx'
import { useAuth } from '../context/AuthContext.jsx'

// Admin quản lý cả chuỗi. Mod (MANAGER) chỉ quản lý cửa hàng của mình: không sửa thực đơn chung,
// không tạo / xóa mã giảm giá (chỉ bật tắt mã ở cửa hàng mình), không thêm / đóng cửa hàng
// (backend cũng chặn các việc này). Bếp báo hết món, mod duyệt và tắt món ở tab "Báo hết món".
const TABS = [
  { key: 'overview', label: 'Tổng quan' },
  { key: 'orders', label: 'Đơn hàng', managerOnly: true }, // admin chỉ xem số liệu tổng
  { key: 'late', label: 'Đơn nhận trễ' },
  { key: 'stations', label: 'Cửa hàng' },
  { key: 'menu', label: 'Thực đơn', adminOnly: true },
  { key: 'soldout', label: 'Báo hết món' },
  { key: 'staff', label: 'Nhân viên' },
  { key: 'coupons', label: 'Mã giảm giá' },
  { key: 'reviews', label: 'Đánh giá' },
]

/** Chọn cửa hàng cho các tab xem theo từng cửa hàng. allowAll = có lựa chọn "Tất cả". */
function StationPicker({ stations, value, onChange, allowAll }) {
  return (
    <label className="picker">
      Cửa hàng:{' '}
      <select value={value} onChange={(e) => onChange(e.target.value ? Number(e.target.value) : '')}>
        {allowAll && <option value="">Tất cả cửa hàng</option>}
        {stations.map((s) => (
          <option key={s.id} value={s.id}>{s.name}</option>
        ))}
      </select>
    </label>
  )
}

/** Tiếng báo ngắn khi bếp gửi báo hết món mới (trình duyệt có thể chặn nếu chưa bấm vào trang). */
function beep() {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)()
    const osc = ctx.createOscillator()
    const gain = ctx.createGain()
    osc.frequency.value = 880
    gain.gain.setValueAtTime(0.15, ctx.currentTime)
    gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.4)
    osc.connect(gain).connect(ctx.destination)
    osc.start()
    osc.stop(ctx.currentTime + 0.4)
  } catch {
    /* không có âm thanh thì vẫn còn số trên tab */
  }
}

export default function AdminPage() {
  const { user } = useAuth()
  const isManager = user?.role === 'MANAGER'
  const ownStation = isManager ? user.station_id : null
  const tabs = TABS.filter((t) => (isManager ? !t.adminOnly : !t.managerOnly))
  const [tab, setTab] = useState('overview')
  const [stations, setStations] = useState(null)
  const [error, setError] = useState('')
  const [reviewStation, setReviewStation] = useState('')
  const [soldStation, setSoldStation] = useState('')
  const [pending, setPending] = useState([]) // báo hết món chờ duyệt
  const lastPending = useRef(null)
  // useMemo: giữ nguyên object giữa các lần render, để màn hình đơn không tải lại liên tục
  const names = useMemo(
    () => (stations ? Object.fromEntries(stations.map((s) => [s.id, s.name])) : null),
    [stations],
  )

  const loadStations = useCallback(() => {
    // Mod chỉ lấy cửa hàng của mình (API "tất cả cửa hàng" chỉ dành cho admin)
    const request = ownStation
      ? getStations().then((all) => all.filter((s) => s.id === ownStation))
      : getAllStations()
    request
      .then((list) => {
        setStations(list)
        setReviewStation((v) => v || list[0]?.id || '')
        setSoldStation((v) => v || list.find((s) => s.is_active)?.id || list[0]?.id || '')
      })
      .catch((err) => setError(errorMessage(err)))
  }, [ownStation])

  useEffect(loadStations, [loadStations])

  // Báo hết món của bếp: số trên tab + tiếng "ting" khi có báo mới, để quản lý không phải ngồi canh
  const loadPending = useCallback(() => {
    getSoldOutReports('PENDING')
      .then((list) => {
        if (lastPending.current !== null && list.some((r) => !lastPending.current.has(r.id))) beep()
        lastPending.current = new Set(list.map((r) => r.id))
        setPending(list)
      })
      .catch(() => {})
  }, [])

  useEffect(() => {
    loadPending()
    const timer = setInterval(loadPending, 15000)
    return () => clearInterval(timer)
  }, [loadPending])

  if (error) {
    return (
      <div className="state">
        <p className="error-text">{error}</p>
        <button type="button" className="btn" onClick={loadStations}>Thử lại</button>
      </div>
    )
  }
  if (!stations) return <div className="state">Đang tải...</div>

  return (
    <div className="dash">
      <header className="dash-head">
        <div>
          <p className="dash-eyebrow">
            {isManager
              ? `Quản lý cửa hàng · ${stations[0]?.name || `Cửa hàng #${ownStation}`} · ${user?.full_name}`
              : `Quản trị hệ thống · Chuỗi GoLane (${stations.length} chi nhánh)`}
          </p>
          <h1>{tabs.find((t) => t.key === tab)?.label}</h1>
        </div>
        <div className="dash-head-actions">
          {tab === 'soldout' && !isManager && (
            <StationPicker stations={stations} value={soldStation} onChange={setSoldStation} />
          )}
          {tab === 'reviews' && !isManager && (
            <StationPicker stations={stations} value={reviewStation} onChange={setReviewStation} />
          )}
          {!isManager && (
          <a
            href="http://localhost:3000"
            target="_blank"
            rel="noreferrer"
            className="btn btn-ghost btn-small"
          >
            <span className="with-icon">Giám sát Grafana <Icon name="externalLink" size={14} /></span>
          </a>
          )}
        </div>
      </header>

      <nav className="category-tabs dash-tabs">
        {tabs.map((t) => (
          <button
            key={t.key}
            type="button"
            className={tab === t.key ? 'tab active' : 'tab'}
            onClick={() => setTab(t.key)}
          >
            {t.label}
            {t.key === 'soldout' && pending.length > 0 && (
              <span className="tab-badge" title="Báo hết món chờ duyệt">{pending.length}</span>
            )}
          </button>
        ))}
      </nav>

      {pending.length > 0 && tab !== 'soldout' && (
        <button type="button" className="soldout-banner" onClick={() => setTab('soldout')}>
          <Icon name="alert" size={18} /> Bếp báo hết {pending.length} món:{' '}
          <strong>{pending.map((r) => (isManager ? r.item_name : `${r.item_name} (${names?.[r.station_id] || `#${r.station_id}`})`)).join(', ')}</strong>
          {' '}· bấm để duyệt
        </button>
      )}

      {tab === 'overview' && <OverviewTab stations={stations} />}
      {tab === 'orders' && isManager && <OrderBoard stationId={ownStation || undefined} stationNames={names} />}
      {tab === 'late' && <LateOrdersTab stations={stations} ownStation={ownStation} />}
      {tab === 'stations' && <StationsTab stations={stations} onChanged={loadStations} isManager={isManager} />}
      {tab === 'menu' && <MenuTab />}
      {tab === 'soldout' && (ownStation || soldStation) && (
        <AvailabilityPanel stationId={ownStation || soldStation} onReportsChanged={loadPending} />
      )}
      {tab === 'staff' && <StaffTab stations={stations} isManager={isManager} />}
      {tab === 'coupons' && <CouponsTab stations={stations} ownStation={ownStation} />}
      {tab === 'reviews' && reviewStation && <ReviewsPanel stationId={reviewStation} />}
    </div>
  )
}
