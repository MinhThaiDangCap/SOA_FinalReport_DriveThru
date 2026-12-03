import { useCallback, useEffect, useMemo, useState } from 'react'

import { errorMessage } from '../api/client.js'
import { getAllStations, getStations } from '../api/menu.js'
import AvailabilityPanel from '../components/AvailabilityPanel.jsx'
import CouponsTab from '../components/admin/CouponsTab.jsx'
import Icon from '../components/Icon.jsx'
import MenuTab from '../components/admin/MenuTab.jsx'
import OverviewTab from '../components/admin/OverviewTab.jsx'
import StaffTab from '../components/admin/StaffTab.jsx'
import StationsTab from '../components/admin/StationsTab.jsx'
import OrderBoard from '../components/OrderBoard.jsx'
import ReviewsPanel from '../components/ReviewsPanel.jsx'
import { useAuth } from '../context/AuthContext.jsx'

// Admin quản lý cả chuỗi. Mod (MANAGER) chỉ quản lý cửa hàng của mình: không sửa thực đơn chung,
// không tạo mã giảm giá, không thêm / đóng cửa hàng (backend cũng chặn các việc này).
const TABS = [
  { key: 'overview', label: 'Tổng quan' },
  { key: 'orders', label: 'Đơn hàng' },
  { key: 'stations', label: 'Cửa hàng' },
  { key: 'menu', label: 'Thực đơn', adminOnly: true },
  { key: 'soldout', label: 'Báo hết món', managerOnly: true },
  { key: 'staff', label: 'Nhân viên' },
  { key: 'coupons', label: 'Mã giảm giá', adminOnly: true },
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

export default function AdminPage() {
  const { user } = useAuth()
  const isManager = user?.role === 'MANAGER'
  const ownStation = isManager ? user.station_id : null
  const tabs = TABS.filter((t) => (isManager ? !t.adminOnly : !t.managerOnly))
  const [tab, setTab] = useState('overview')
  const [stations, setStations] = useState(null)
  const [error, setError] = useState('')
  const [reviewStation, setReviewStation] = useState('')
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
      })
      .catch((err) => setError(errorMessage(err)))
  }, [ownStation])

  useEffect(loadStations, [loadStations])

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
          </button>
        ))}
      </nav>

      {tab === 'overview' && <OverviewTab stations={stations} />}
      {tab === 'orders' && <OrderBoard stationId={ownStation || undefined} stationNames={names} />}
      {tab === 'stations' && <StationsTab stations={stations} onChanged={loadStations} isManager={isManager} />}
      {tab === 'menu' && <MenuTab />}
      {tab === 'soldout' && ownStation && <AvailabilityPanel stationId={ownStation} />}
      {tab === 'staff' && <StaffTab stations={stations} isManager={isManager} />}
      {tab === 'coupons' && <CouponsTab />}
      {tab === 'reviews' && reviewStation && <ReviewsPanel stationId={reviewStation} />}
    </div>
  )
}
