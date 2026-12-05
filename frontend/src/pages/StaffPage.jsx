import { useEffect, useState } from 'react'

import { getStations } from '../api/menu.js'
import ReviewsPanel from '../components/ReviewsPanel.jsx'
import StationOne from '../components/StationOne.jsx'
import StationTwo from '../components/StationTwo.jsx'
import { useAuth } from '../context/AuthContext.jsx'

// Mỗi trạm một tài khoản riêng: trạm 1 (STAFF) tiếp nhận đơn, thu tiền; trạm 2 (DELIVERY) chỉ giao món
const TABS_BY_ROLE = {
  STAFF: [
    { key: 'station1', label: 'Trạm 1 · Xác nhận & thanh toán' },
    { key: 'reviews', label: 'Đánh giá' },
  ],
  DELIVERY: [{ key: 'station2', label: 'Trạm 2 · Giao món' }],
}
const TITLE_BY_ROLE = { STAFF: 'Nhân viên trạm 1', DELIVERY: 'Nhân viên trạm 2' }

/** Màn hình nhân viên trạm 1 hoặc trạm 2 (theo vai trò của tài khoản). Chỉ thấy chi nhánh mình. */
export default function StaffPage() {
  const { user } = useAuth()
  const tabs = TABS_BY_ROLE[user?.role] || []
  const [saved, setTab] = useState(() => {
    try {
      return localStorage.getItem('golane_staff_tab') || ''
    } catch {
      return ''
    }
  })
  const tab = tabs.some((t) => t.key === saved) ? saved : tabs[0]?.key

  function pick(key) {
    setTab(key)
    try {
      localStorage.setItem('golane_staff_tab', key)
    } catch {
      /* không lưu được thì thôi */
    }
  }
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
        <p>Tài khoản của bạn chưa được gán cửa hàng. Hãy liên hệ quản trị viên.</p>
      </div>
    )
  }

  return (
    <div className="dash">
      <header className="dash-head">
        <div>
          <p className="dash-eyebrow">{TITLE_BY_ROLE[user?.role]} · Ca trực: {user?.full_name}</p>
          <h1>{stationName || `Cửa hàng #${stationId}`}</h1>
        </div>
        <div className="dash-live-pill">
          <span className="live-dot" /> Tự cập nhật mỗi 5 giây
        </div>
      </header>

      {tabs.length > 1 && (
        <nav className="category-tabs dash-tabs">
          {tabs.map((t) => (
            <button
              key={t.key}
              type="button"
              className={tab === t.key ? 'tab active' : 'tab'}
              onClick={() => pick(t.key)}
            >
              {t.label}
            </button>
          ))}
        </nav>
      )}

      {tab === 'station1' && <StationOne />}
      {tab === 'station2' && <StationTwo />}
      {tab === 'reviews' && <ReviewsPanel stationId={stationId} />}
    </div>
  )
}
