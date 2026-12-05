import { useCallback, useEffect, useState } from 'react'

import { createStaff, getStaff, toggleStaff } from '../../api/admin.js'
import { errorMessage } from '../../api/client.js'

const EMPTY = { full_name: '', email: '', phone: '', password: '', station_id: '', role: 'STAFF' }
const ROLE_NAME = {
  STAFF: 'Nhân viên trạm 1',
  DELIVERY: 'Nhân viên trạm 2',
  KITCHEN: 'Bếp',
  MANAGER: 'Quản lý cửa hàng',
}

/** isManager: mod chỉ tạo / khóa nhân viên cửa hàng mình, không tạo được quản lý cửa hàng. */
export default function StaffTab({ stations, isManager = false }) {
  const [staff, setStaff] = useState(null)
  const blank = isManager ? { ...EMPTY, station_id: String(stations[0]?.id || '') } : EMPTY
  const [form, setForm] = useState(blank)
  const [showForm, setShowForm] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(() => {
    getStaff()
      .then(setStaff)
      .catch((err) => setError(errorMessage(err)))
  }, [])

  useEffect(load, [load])

  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }))
  const stationName = Object.fromEntries(stations.map((s) => [s.id, s.name]))

  async function handleCreate(e) {
    e.preventDefault()
    const fullName = form.full_name.trim()
    const email = form.email.trim()
    const phone = form.phone.trim()
    if (fullName.length < 2) {
      setError('Họ và tên phải có từ 2 ký tự trở lên.')
      return
    }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
      setError('Email không đúng định dạng (ví dụ: ten@gmail.com).')
      return
    }
    if (phone && !/^0\d{9}$/.test(phone)) {
      setError('Số điện thoại phải gồm 10 chữ số và bắt đầu bằng số 0.')
      return
    }
    if (form.password.length < 6) {
      setError('Mật khẩu phải có từ 6 ký tự trở lên.')
      return
    }
    if (!form.station_id) {
      setError('Vui lòng chọn cửa hàng cho nhân viên.')
      return
    }
    setBusy(true)
    setError('')
    try {
      await createStaff({ ...form, full_name: fullName, email, phone: phone || null, station_id: Number(form.station_id) })
      setForm(blank)
      setShowForm(false)
      load()
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  async function handleToggle(s) {
    const verb = s.is_active ? 'Khóa' : 'Mở khóa'
    if (!window.confirm(`${verb} tài khoản ${s.full_name}?`)) return
    setError('')
    try {
      await toggleStaff(s.id)
      load()
    } catch (err) {
      setError(errorMessage(err))
    }
  }

  return (
    <div>
      <div className="panel-toolbar">
        <p className="panel-hint">
          {isManager
            ? 'Bạn tạo và khóa được tài khoản trạm 1, trạm 2, bếp của cửa hàng mình.'
            : 'Mỗi nhân viên được gán một cửa hàng và chỉ thấy đơn của cửa hàng đó.'}
        </p>
        {!showForm && (
          <button type="button" className="btn btn-small" onClick={() => setShowForm(true)}>+ Thêm nhân viên</button>
        )}
      </div>
      {error && <div className="form-error" role="alert">{error}</div>}

      {showForm && (
        <form className="form panel-form" onSubmit={handleCreate} noValidate>
          <div className="form-row">
            <label className="field">
              Họ và tên
              <input value={form.full_name} onChange={set('full_name')} minLength={2} required />
            </label>
            <label className="field">
              Email đăng nhập
              <input type="email" value={form.email} onChange={set('email')} required />
            </label>
          </div>
          <div className="form-row">
            <label className="field">
              Số điện thoại
              <input type="tel" value={form.phone} onChange={set('phone')} placeholder="0901234567" />
            </label>
            <label className="field">
              Mật khẩu ban đầu (tối thiểu 6 ký tự)
              <input type="password" value={form.password} onChange={set('password')} minLength={6} autoComplete="new-password" required />
            </label>
            <label className="field">
              Vai trò
              <select value={form.role} onChange={set('role')}>
                <option value="STAFF">Nhân viên trạm 1 (tiếp nhận đơn, thu tiền)</option>
                <option value="DELIVERY">Nhân viên trạm 2 (giao món)</option>
                <option value="KITCHEN">Bếp</option>
                {!isManager && <option value="MANAGER">Quản lý cửa hàng (mod)</option>}
              </select>
            </label>
            <label className="field">
              Cửa hàng
              <select value={form.station_id} onChange={set('station_id')} required disabled={isManager}>
                <option value="">-- Chọn --</option>
                {stations.filter((s) => s.is_active).map((s) => (
                  <option key={s.id} value={s.id}>{s.name}</option>
                ))}
              </select>
            </label>
          </div>
          <div className="form-actions">
            <button type="submit" className="btn" disabled={busy}>{busy ? 'Đang tạo...' : 'Tạo tài khoản'}</button>
            <button type="button" className="btn btn-ghost" onClick={() => setShowForm(false)}>Hủy</button>
          </div>
        </form>
      )}

      {!staff ? (
        <div className="state">Đang tải...</div>
      ) : (
        <div className="table-scroll">
          <table className="table">
            <thead>
              <tr>
                <th>Nhân viên</th>
                <th>Vai trò</th>
                <th>Email</th>
                <th>Điện thoại</th>
                <th>Cửa hàng</th>
                <th>Trạng thái</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {staff.map((s) => (
                <tr key={s.id} className={s.is_active ? '' : 'row-off'}>
                  <td><strong>{s.full_name}</strong></td>
                  <td>{ROLE_NAME[s.role] || s.role}</td>
                  <td>{s.email}</td>
                  <td>{s.phone || '–'}</td>
                  <td>{stationName[s.station_id] || (s.station_id ? `#${s.station_id}` : '–')}</td>
                  <td>
                    <span className={`status-pill ${s.is_active ? 'status-completed' : 'status-cancelled'}`}>
                      {s.is_active ? 'Hoạt động' : 'Đã khóa'}
                    </span>
                  </td>
                  <td>
                    {!(isManager && s.role === 'MANAGER') && (
                      <button type="button" className="btn btn-ghost btn-small" onClick={() => handleToggle(s)}>
                        {s.is_active ? 'Khóa' : 'Mở khóa'}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
