"""Kiểm tra nhanh toàn bộ hệ thống đang chạy thật (Docker + PostgreSQL), đi qua gateway.

Chạy sau khi `docker compose up -d --build` (chỉ cần Python 3, không cần cài thêm gì):

    python scripts/smoke_test.py
    python scripts/smoke_test.py --base-url https://<domain>.ngrok-free.app   # qua ngrok

Script đi hết một vòng nghiệp vụ như người dùng thật và dừng ở bước đầu tiên bị sai:
đăng nhập 6 vai trò -> xem menu -> đặt trước, nhận mã -> trạm 1 đọc mã, thu tiền mặt
-> bếp làm món (đơn nhanh trước) -> trạm 2 giao món -> khách đánh giá
-> trạm 1 tiếp nhận đơn trả ZaloPay, tạo giao dịch -> kiểm tra bảo mật (token, phân quyền, /internal)
-> quản lý cửa hàng: duyệt báo hết món của bếp, bật tắt mã giảm giá ở cửa hàng mình.
Dữ liệu tạo ra là đơn và đánh giá thật trong database (tài khoản mẫu, cửa hàng 1).
"""

import argparse
import json
import random
import sys
import urllib.error
import urllib.request
from datetime import date

PASSWORD = "Password123"  # mật khẩu của tài khoản mẫu (auth-service tự tạo)


class Api:
    def __init__(self, base_url: str):
        self.base = base_url.rstrip("/")

    def call(self, method, path, token=None, body=None, headers=None):
        """Trả về (status, json hoặc text). Không ném lỗi với mã 4xx/5xx."""
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        req.add_header("ngrok-skip-browser-warning", "1")  # bỏ trang cảnh báo của ngrok
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                status, raw = resp.status, resp.read()
        except urllib.error.HTTPError as e:
            status, raw = e.code, e.read()
        try:
            return status, json.loads(raw) if raw else None
        except ValueError:
            return status, raw.decode(errors="replace")


passed = 0


def check(name, ok, detail=""):
    global passed
    if not ok:
        print(f"  ✘ {name}")
        if detail:
            print(f"    -> {str(detail)[:300]}")
        print("\nKHÔNG ĐẠT. Xem log: docker compose logs <tên-service>")
        sys.exit(1)
    passed += 1
    print(f"  ✔ {name}")


def expect(api, name, method, path, status, **kw):
    code, data = api.call(method, path, **kw)
    check(f"{name} ({method} {path} -> {code})", code == status, data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default="http://localhost:8080")
    args = parser.parse_args()
    api = Api(args.base_url)
    print(f"Kiểm tra hệ thống tại {api.base}\n")

    print("1. Đăng nhập (auth-service)")
    tokens = {}
    for role, email in (("khách", "khachhang@drivethru.vn"),
                        ("nhân viên trạm 1", "staff1@drivethru.vn"),
                        ("nhân viên trạm 2", "delivery1@drivethru.vn"),
                        ("bếp", "kitchen1@drivethru.vn"),
                        ("quản lý cửa hàng", "manager1@drivethru.vn"),
                        ("admin", "admin@drivethru.vn")):
        data = expect(api, f"Đăng nhập {role}", "POST", "/api/auth/login", 200,
                      body={"email": email, "password": PASSWORD})
        tokens[role] = data["access_token"]
    customer, staff, delivery, kitchen, admin = (
        tokens["khách"], tokens["nhân viên trạm 1"], tokens["nhân viên trạm 2"],
        tokens["bếp"], tokens["admin"])
    manager = tokens["quản lý cửa hàng"]
    expect(api, "Sai mật khẩu bị từ chối", "POST", "/api/auth/login", 401,
           body={"email": "khachhang@drivethru.vn", "password": "SaiMatKhau1"})

    print("\n2. Xem menu (menu-service)")
    stations = expect(api, "Danh sách cửa hàng", "GET", "/api/menu/stations", 200)
    check("Có cửa hàng đang hoạt động", any(s["id"] == 1 for s in stations), stations)
    menu = expect(api, "Menu cửa hàng 1", "GET", "/api/menu/stations/1/menu", 200)
    items = [i for c in menu["categories"] for i in c["items"] if i["available"]]
    check("Có món còn hàng", len(items) >= 1, menu)
    item = items[0]

    def place(qty):
        return expect(api, f"Đặt trước {qty} phần", "POST", "/api/orders", 201, token=customer, body={
            "station_id": 1, "license_plate": "51A-999.99", "contact_phone": "0909999999",
            "arrival_minutes": 15, "items": [{"menu_item_id": item["id"], "quantity": qty}],
        })

    print("\n3. Đặt trước trên web (order-service gọi menu-service)")
    order = place(2)
    oid, code = order["id"], order["pickup_code"]
    check("Giá tính ở server", order["total_amount"] == item["price"] * 2, order)
    check(f"Có mã nhận món 4 số ({code}), đơn đang giữ chỗ (HOLD)",
          order["status"] == "HOLD" and len(code or "") == 4, order)
    check("Chưa vào bếp nên chưa có giờ xong", order.get("estimated_ready_at") is None, order)

    print("\n4. Trạm 1: đọc mã, thu tiền mặt (order-service, payment-service)")
    found = expect(api, "Tìm đơn theo mã", "GET", f"/api/orders/station/lookup?q={code}", 200, token=staff)
    check("Tìm đúng đơn", [o["id"] for o in found] == [oid], found)
    expect(api, "Bếp không tiếp nhận đơn ở trạm 1 -> 403", "POST", f"/api/orders/{oid}/check-in", 403,
           token=kitchen, body={"payment_method": "CASH"})
    expect(api, "Chưa tiếp nhận đơn thì chưa thu tiền", "POST", "/api/payments/cash/confirm", 409,
           token=staff, body={"order_id": oid})
    expect(api, "Tiếp nhận đơn, khách trả tiền mặt", "POST", f"/api/orders/{oid}/check-in", 200,
           token=staff, body={"payment_method": "CASH"})
    expect(api, "Đã thu tiền mặt, đơn vào bếp", "POST", "/api/payments/cash/confirm", 200,
           token=staff, body={"order_id": oid})
    order = expect(api, "Xem đơn", "GET", f"/api/orders/{oid}", 200, token=customer)
    check("Đơn đã vào bếp (CONFIRMED), bếp chưa làm nên chưa có giờ hẹn", order["status"] == "CONFIRMED"
          and order.get("estimated_ready_at") is None, order)

    print("\n5. Bếp làm món, trạm 2 giao")
    quick = place(1)
    expect(api, "Tiếp nhận đơn thứ 2", "POST", f"/api/orders/{quick['id']}/check-in", 200,
           token=staff, body={"payment_method": "CASH"})
    expect(api, "Thu tiền đơn thứ 2", "POST", "/api/payments/cash/confirm", 200,
           token=staff, body={"order_id": quick["id"]})
    queue = expect(api, "Hàng đợi bếp", "GET", "/api/orders/kitchen", 200, token=kitchen)
    ids = [o["id"] for o in queue]
    check("Bếp thấy cả 2 đơn đã trả tiền", oid in ids and quick["id"] in ids, ids)
    expect(api, "Nhân viên trạm 1 không làm việc của bếp -> 403", "PATCH", f"/api/orders/{oid}/status",
           403, token=staff, body={"status": "PREPARING"})
    started = expect(api, "Bếp bắt đầu làm (PREPARING)", "PATCH", f"/api/orders/{oid}/status", 200,
                     token=kitchen, body={"status": "PREPARING"})
    check("Bếp bắt đầu làm thì mới có giờ hẹn xong", bool(started.get("estimated_ready_at")), started)
    expect(api, "Bếp chuyển sang READY", "PATCH", f"/api/orders/{oid}/status", 200,
           token=kitchen, body={"status": "READY"})
    expect(api, "Nhân viên trạm 1 không xem được màn hình trạm 2 -> 403", "GET",
           "/api/orders/station/ready", 403, token=staff)
    expect(api, "Nhân viên trạm 2 không tiếp nhận đơn ở trạm 1 -> 403", "GET",
           "/api/orders/station/holds", 403, token=delivery)
    ready = expect(api, "Trạm 2 thấy đơn đã xong", "GET", "/api/orders/station/ready", 200, token=delivery)
    check("Đơn có trong danh sách trạm 2", any(o["id"] == oid for o in ready), ready)
    expect(api, "Bếp không giao món -> 403", "PATCH", f"/api/orders/{oid}/status", 403,
           token=kitchen, body={"status": "COMPLETED"})
    expect(api, "Nhân viên trạm 1 không giao món -> 403", "PATCH", f"/api/orders/{oid}/status", 403,
           token=staff, body={"status": "COMPLETED"})
    done = expect(api, "Trạm 2 giao món", "PATCH", f"/api/orders/{oid}/status", 200,
                  token=delivery, body={"status": "COMPLETED"})
    check("Trạng thái COMPLETED", done["status"] == "COMPLETED", done)
    for st in ("PREPARING", "READY"):
        expect(api, f"Bếp làm đơn thứ 2: {st}", "PATCH", f"/api/orders/{quick['id']}/status", 200,
               token=kitchen, body={"status": st})
    expect(api, "Trạm 2 giao đơn thứ 2", "PATCH", f"/api/orders/{quick['id']}/status", 200,
           token=delivery, body={"status": "COMPLETED"})
    expect(api, "Số đơn đang chờ các cửa hàng", "GET", "/api/orders/queue-counts", 200)

    print("\n6. Khách đánh giá (feedback-service gọi order-service)")
    expect(api, "Đánh giá 1 sao không lý do bị chặn", "POST", "/api/reviews", 422,
           token=customer, body={"order_id": oid, "rating": 1})
    expect(api, "Gửi đánh giá 5 sao", "POST", "/api/reviews", 201,
           token=customer, body={"order_id": oid, "rating": 5, "comment": "Kiểm tra tự động"})
    expect(api, "Không đánh giá lại lần 2", "POST", "/api/reviews", 400,
           token=customer, body={"order_id": oid, "rating": 4})
    expect(api, "Thống kê đánh giá cửa hàng 1", "GET", "/api/reviews/stations/1/stats", 200)

    print("\n7. Trạm 1: khách trả ZaloPay trên điện thoại (payment-service gọi ZaloPay)")
    zp = place(1)
    expect(api, "Chưa tới trạm 1 thì chưa tạo được giao dịch", "POST", "/api/payments/zalopay/create",
           409, token=customer, body={"order_id": zp["id"]})
    expect(api, "Trạm 1 tiếp nhận đơn, khách chọn ZaloPay", "POST", f"/api/orders/{zp['id']}/check-in", 200,
           token=staff, body={"payment_method": "ZALOPAY"})
    pay = expect(api, "Tạo giao dịch ZaloPay", "POST", "/api/payments/zalopay/create", 201,
                 token=customer, body={"order_id": zp["id"]})
    url = pay.get("payment_url", "")
    mode = "giả lập (PAYMENT_MOCK_MODE=true)" if "/mock/" in url else "ZaloPay sandbox"
    check(f"Có link thanh toán, chế độ: {mode}", url.startswith("http"), pay)
    expect(api, "Hủy đơn chưa trả tiền", "POST", f"/api/orders/{zp['id']}/cancel", 200, token=customer)

    print("\n8. Bảo mật")
    expect(api, "Không có token -> 401", "GET", "/api/orders/me", 401)
    expect(api, "Khách không xem được hàng đợi bếp -> 403", "GET", "/api/orders/kitchen", 403,
           token=customer)
    expect(api, "Khách không tạo được nhân viên -> 403", "POST", "/api/auth/staff", 403,
           token=customer, body={"email": "x@drivethru.vn", "password": PASSWORD,
                                 "full_name": "Nhân Viên X", "station_id": 1})
    expect(api, "Gateway chặn API nội bộ /internal", "GET", "/internal/orders/1", 404,
           headers={"X-Internal-Key": "doan-thu"})
    expect(api, "Gateway chặn /metrics", "GET", "/metrics", 404)
    expect(api, "Admin xem được thống kê đơn", "GET", "/api/orders/stats", 200, token=admin)

    print("\n9. Quản lý cửa hàng (mod) chỉ quản lý chi nhánh của mình")
    mstats = expect(api, "Mod xem thống kê", "GET", "/api/orders/stats", 200, token=manager)
    check("Thống kê của mod chỉ có chi nhánh 1", {s["station_id"] for s in mstats} <= {1}, mstats)
    mstaff = expect(api, "Mod xem nhân viên", "GET", "/api/auth/staff", 200, token=manager)
    check("Nhân viên mod thấy đều thuộc chi nhánh 1", all(u["station_id"] == 1 for u in mstaff), mstaff)
    expect(api, "Mod không tạo được mã giảm giá -> 403", "POST", "/api/orders/coupons", 403, token=manager,
           body={"code": "MODTEST", "discount_type": "PERCENT", "discount_value": 10})
    expect(api, "Mod không thêm được cửa hàng -> 403", "POST", "/api/menu/stations", 403, token=manager,
           body={"name": "Chi nhánh lậu", "address": "Không có"})
    expect(api, "Mod không tạo được tài khoản quản lý -> 403", "POST", "/api/auth/staff", 403,
           token=manager, body={"email": "mod2@drivethru.vn", "password": PASSWORD,
                                "full_name": "Mod Thứ Hai", "station_id": 1, "role": "MANAGER"})
    expect(api, "Mod không tạo được nhân viên chi nhánh khác -> 403", "POST", "/api/auth/staff", 403,
           token=manager, body={"email": "nv2@drivethru.vn", "password": PASSWORD,
                                "full_name": "Nhân Viên Khác", "station_id": 2, "role": "STAFF"})

    print("\n10. Bếp báo hết món, mod duyệt; mod bật tắt mã giảm giá ở cửa hàng mình")
    menu = expect(api, "Xem menu chi nhánh 1", "GET", "/api/menu/stations/1/menu", 200)
    item = [i for c in menu["categories"] for i in c["items"] if i["available"]][-1]
    avail = f"/api/menu/stations/1/items/{item['id']}/availability"
    expect(api, "Bếp không tự tắt món -> 403", "PUT", avail, 403, token=kitchen, body={"available": False})
    report = expect(api, f"Bếp báo hết '{item['name']}'", "POST", "/api/menu/stations/1/sold-out-reports",
                    201, token=kitchen, body={"item_id": item["id"], "note": "smoke test"})
    pending = expect(api, "Mod xem báo chờ duyệt", "GET", "/api/menu/sold-out-reports?status=PENDING",
                     200, token=manager)
    check("Báo của bếp nằm trong danh sách chờ duyệt", any(r["id"] == report["id"] for r in pending), pending)
    seen = expect(api, "Trạm 1 thấy ngay báo hết (chưa cần mod duyệt)", "GET",
                  "/api/menu/sold-out-reports?status=PENDING", 200, token=staff)
    check("Trạm 1 thấy đúng báo của bếp", any(r["id"] == report["id"] for r in seen), seen)
    expect(api, "Trạm 1 không duyệt được báo -> 403", "POST",
           f"/api/menu/sold-out-reports/{report['id']}/resolve", 403, token=staff, body={"approve": True})
    done = expect(api, "Mod duyệt báo -> tắt món", "POST",
                  f"/api/menu/sold-out-reports/{report['id']}/resolve", 200, token=manager, body={"approve": True})
    check("Báo đã chuyển sang APPROVED", done["status"] == "APPROVED", done)
    menu = expect(api, "Menu sau khi mod duyệt", "GET", "/api/menu/stations/1/menu", 200)
    off = {i["id"]: i["available"] for c in menu["categories"] for i in c["items"]}
    check("Khách thấy món đã hết", off[item["id"]] is False, off)
    expect(api, "Mod bật lại món", "PUT", avail, 200, token=manager, body={"available": True})

    code = f"SMOKE{random.randint(1000, 9999)}"
    coupon = expect(api, f"Admin tạo mã {code}", "POST", "/api/orders/coupons", 201, token=admin,
                    body={"code": code, "discount_type": "PERCENT", "discount_value": 5,
                          "valid_from": str(date.today()), "valid_to": str(date.today())})
    curl = f"/api/orders/coupons/{coupon['id']}"
    expect(api, "Mod tắt mã ở chi nhánh 1", "PUT", f"{curl}/stations/1", 200, token=manager,
           body={"enabled": False})
    codes = expect(api, "Mã dùng được ở chi nhánh 1", "GET",
                   "/api/orders/coupons/available?subtotal=100000&station_id=1", 200, token=customer)
    check("Mã đã tắt không hiện cho khách chi nhánh 1", code not in [c["code"] for c in codes], codes)
    expect(api, "Mod không tắt mã ở chi nhánh khác -> 403", "PUT", f"{curl}/stations/2", 403,
           token=manager, body={"enabled": False})
    expect(api, "Mod không xóa được mã -> 403", "DELETE", curl, 403, token=manager)
    expect(api, "Admin xóa mã", "DELETE", curl, 204, token=admin)

    late = expect(api, "Mod xem đơn bếp nhận làm trễ", "GET", "/api/orders/reports/late-starts", 200,
                  token=manager)
    check("Báo cáo nhận trễ chỉ có chi nhánh 1", all(r["station_id"] == 1 for r in late["rows"]), late)
    expect(api, "Bếp không xem được báo cáo nhận trễ -> 403", "GET", "/api/orders/reports/late-starts",
           403, token=kitchen)

    print("\n11. Admin chỉ xem số liệu tổng, không xem quá trình từng đơn")
    alate = expect(api, "Admin xem báo cáo nhận trễ", "GET", "/api/orders/reports/late-starts", 200,
                   token=admin)
    check("Admin chỉ có tổng theo cửa hàng, không có dòng từng đơn",
          alate["rows"] == [] and isinstance(alate["stations"], list), alate)
    expect(api, "Admin không xem chi tiết đơn -> 403", "GET", f"/api/orders/{oid}", 403, token=admin)
    expect(api, "Admin không xem hàng đợi bếp -> 403", "GET", "/api/orders/kitchen", 403, token=admin)
    expect(api, "Admin không xem đơn gần đây -> 403", "GET", "/api/orders/recent", 403, token=admin)
    expect(api, "Admin không thu tiền mặt -> 403", "POST", "/api/payments/cash/confirm", 403,
           token=admin, body={"order_id": oid})

    print("\n12. Bếp không làm được món trong đơn đã thanh toán: trạm 1 gọi khách, trạm 2 thu / trả")
    other = next((i for i in items if i["id"] != item["id"]), None)
    check("Menu có ít nhất 2 món còn hàng để thử đổi món", other is not None, items)

    def paid_order(qty):
        o = place(qty)
        expect(api, "Tiếp nhận đơn", "POST", f"/api/orders/{o['id']}/check-in", 200,
               token=staff, body={"payment_method": "CASH"})
        expect(api, "Thu tiền mặt", "POST", "/api/payments/cash/confirm", 200,
               token=staff, body={"order_id": o["id"]})
        return o

    o = paid_order(2)
    expect(api, "Bếp bắt đầu làm", "PATCH", f"/api/orders/{o['id']}/status", 200,
           token=kitchen, body={"status": "PREPARING"})
    expect(api, "Trạm 1 không báo thay bếp -> 403", "POST", f"/api/orders/{o['id']}/issues", 403,
           token=staff, body={"menu_item_id": item["id"], "note": "Hết nguyên liệu"})
    rep = expect(api, "Bếp báo không làm được món", "POST", f"/api/orders/{o['id']}/issues", 201,
                 token=kitchen, body={"menu_item_id": item["id"], "note": "Hết nguyên liệu"})
    issue_id = rep["issues"][0]["id"]
    expect(api, "Chưa xử lý thì bếp chưa bấm xong -> 409", "PATCH", f"/api/orders/{o['id']}/status",
           409, token=kitchen, body={"status": "READY"})
    calls = expect(api, "Trạm 1 thấy đơn cần gọi khách", "GET", "/api/orders/station/issues", 200,
                   token=staff)
    check("Có số điện thoại để gọi", any(x["id"] == o["id"] and x["contact_phone"] for x in calls), calls)
    swapped = expect(api, "Trạm 1 ghi: khách đổi món", "POST",
                     f"/api/orders/{o['id']}/issues/{issue_id}/resolve", 200, token=staff,
                     body={"action": "SWAP", "replacements": [{"menu_item_id": other["id"], "quantity": 2}]})
    diff = (other["price"] - item["price"]) * 2
    check(f"Đơn đổi sang {other['name']}, chênh lệch {diff}đ cho trạm 2",
          [i["menu_item_id"] for i in swapped["items"]] == [other["id"]]
          and swapped["settle_amount"] == diff, swapped)
    expect(api, "Bếp phải xem thay đổi trước -> 409", "PATCH", f"/api/orders/{o['id']}/status", 409,
           token=kitchen, body={"status": "READY"})
    expect(api, "Bếp bấm Đã xem thay đổi", "POST", f"/api/orders/{o['id']}/issues/ack", 200, token=kitchen)
    expect(api, "Bếp làm xong", "PATCH", f"/api/orders/{o['id']}/status", 200,
           token=kitchen, body={"status": "READY"})
    done = expect(api, "Trạm 2 giao, thu / trả chênh lệch", "PATCH", f"/api/orders/{o['id']}/status", 200,
                  token=delivery, body={"status": "COMPLETED"})
    check("Đã ghi nhận thu / trả chênh lệch", diff == 0 or done["settled_at"] is not None, done)

    o = paid_order(1)
    rep = expect(api, "Bếp báo không làm được (đơn thứ 2)", "POST", f"/api/orders/{o['id']}/issues", 201,
                 token=kitchen, body={"menu_item_id": item["id"], "note": "Hết nguyên liệu"})
    cancelled = expect(api, "Trạm 1 ghi: khách hủy đơn", "POST",
                       f"/api/orders/{o['id']}/issues/{rep['issues'][0]['id']}/resolve", 200,
                       token=staff, body={"action": "CANCEL_ORDER"})
    check("Đơn hủy, trả lại toàn bộ tiền", cancelled["status"] == "CANCELLED"
          and cancelled["settle_amount"] == -item["price"], cancelled)
    kq = expect(api, "Bếp thấy đơn vừa bị hủy", "GET", "/api/orders/kitchen", 200, token=kitchen)
    check("Đơn hủy hiện trong bếp", any(x["id"] == o["id"] and x["status"] == "CANCELLED" for x in kq), kq)
    expect(api, "Bếp đã xem", "POST", f"/api/orders/{o['id']}/issues/ack", 200, token=kitchen)
    refunds = expect(api, "Trạm 2 thấy đơn cần trả tiền", "GET", "/api/orders/station/refunds", 200,
                     token=delivery)
    check("Có đơn vừa hủy", o["id"] in [x["id"] for x in refunds], refunds)
    expect(api, "Trạm 2 đã trả lại tiền", "POST", f"/api/orders/{o['id']}/settle", 200, token=delivery)

    print(f"\nĐẠT: {passed} bước kiểm tra đều đúng.")


if __name__ == "__main__":
    main()
