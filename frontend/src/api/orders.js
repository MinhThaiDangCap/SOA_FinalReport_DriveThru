import client from './client.js'

export const createOrder = (body) => client.post('/orders', body).then((r) => r.data)

export const getOrder = (orderId) => client.get(`/orders/${orderId}`).then((r) => r.data)

export const getMyOrders = () => client.get('/orders/me').then((r) => r.data)

/** Công khai: số đơn đang chờ và thời gian chờ ước tính của từng cửa hàng. */
export const getWaitTimes = () => client.get('/orders/wait-times').then((r) => r.data)

/** Mã giảm giá đang dùng được, kèm số tiền giảm cho giỏ hàng (giảm nhiều nhất xếp trước). */
export const getAvailableCoupons = (subtotal, stationId) =>
  client
    .get('/orders/coupons/available', { params: { subtotal, station_id: stationId || undefined } })
    .then((r) => r.data)

export const cancelOrder = (orderId) =>
  client.post(`/orders/${orderId}/cancel`).then((r) => r.data)

/** Khách sửa biển số khi đơn còn đang giữ chỗ (nhân viên trạm 1 cũng dùng API này). */
export const updatePlate = (orderId, licensePlate) =>
  client.patch(`/orders/${orderId}/plate`, { license_plate: licensePlate }).then((r) => r.data)
