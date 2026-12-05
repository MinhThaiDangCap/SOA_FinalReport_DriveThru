import os, time
os.environ.update(MENU_MOCK="true", JWT_SECRET="test", INTERNAL_KEY="ik")

import jwt, pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.database import Base, get_db


@pytest.fixture()
def client():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    Session = sessionmaker(bind=eng, autoflush=False)

    def override():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override
    yield TestClient(app)  # không dùng "with" để khỏi chạy lifespan (kết nối Postgres)
    app.dependency_overrides.clear()


def auth(uid, role, station=None):
    p = {"sub": str(uid), "role": role, "exp": int(time.time()) + 3600}
    if station:
        p["station_id"] = station
    return {"Authorization": "Bearer " + jwt.encode(p, "test", algorithm="HS256")}


# ---------- Tiện ích ----------
from datetime import datetime, timedelta, timezone

from app import payment_client
from app.estimate import order_prep_minutes


def minutes_from_now(iso: str) -> float:
    dt = datetime.fromisoformat(iso)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return (dt - datetime.now(timezone.utc)).total_seconds() / 60


BODY = {"station_id": 1, "license_plate": "51a-12345", "contact_phone": "0901234567",
        "items": [{"menu_item_id": 1, "quantity": 2}]}
IK = {"X-Internal-Key": "ik"}
CUSTOMER = auth(10, "CUSTOMER")
STAFF1 = auth(20, "STAFF", 1)
KITCHEN1 = auth(30, "KITCHEN", 1)
DELIVERY1 = auth(40, "DELIVERY", 1)


def place(client, body=None, headers=CUSTOMER):
    r = client.post("/api/orders", json=body or BODY, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def check_in(client, oid, method="CASH", headers=STAFF1):
    return client.post(f"/api/orders/{oid}/check-in", json={"payment_method": method}, headers=headers)


def paid(client, oid, method="CASH", ref="1"):
    return client.post(f"/internal/orders/{oid}/payment-confirmed",
                       json={"transaction_ref": ref, "method": method}, headers=IK)


def in_kitchen(client, body=None, headers=CUSTOMER, method="CASH"):
    """Đơn đã qua trạm 1 và đã trả tiền: đang chờ bếp."""
    oid = place(client, body, headers)["id"]
    assert check_in(client, oid, method).status_code == 200
    assert paid(client, oid, method).json()["status"] == "CONFIRMED"
    return oid


def set_status(client, oid, status, headers):
    return client.patch(f"/api/orders/{oid}/status", json={"status": status}, headers=headers)


# ---------- Đặt trước: mã đơn, giữ đơn, chưa trả tiền ----------
def test_place_order_gets_pickup_code_and_hold(client):
    o = place(client)
    assert o["status"] == "HOLD" and o["payment_method"] is None
    assert len(o["pickup_code"]) == 4 and o["pickup_code"].isdigit()
    assert o["total_amount"] == 90000                       # 2 x 45000, giá lấy từ menu
    assert o["contact_phone"] == "0901234567"
    assert o["estimated_ready_at"] is None                  # bếp chưa thấy đơn treo
    # Hẹn tới trong 30 phút (mặc định), giữ thêm 10 phút
    assert 29.9 < minutes_from_now(o["expected_arrival_at"]) <= 30
    assert 39.9 < minutes_from_now(o["hold_expires_at"]) <= 40
    assert o["is_overdue"] is False


def test_place_order_validation(client):
    assert client.post("/api/orders", json={**BODY, "contact_phone": ""}, headers=CUSTOMER).status_code == 422
    assert client.post("/api/orders", json={**BODY, "arrival_minutes": 60}, headers=CUSTOMER).status_code == 422
    r = client.post("/api/orders", json={**BODY, "items": [{"menu_item_id": 4, "quantity": 1}]},
                    headers=CUSTOMER)
    assert r.status_code == 400                             # món đã hết
    assert client.post("/api/orders", json=BODY, headers=STAFF1).status_code == 403


def test_pickup_codes_unique_per_station_and_day(client):
    codes = {place(client)["pickup_code"] for _ in range(30)}
    assert len(codes) == 30


def test_customer_cannot_see_other_customers_order(client):
    oid = place(client)["id"]
    assert client.get(f"/api/orders/{oid}", headers=auth(11, "CUSTOMER")).status_code == 403


# ---------- Trạm 1: tìm đơn, tiếp nhận đơn, sửa biển số ----------
def test_station1_lookup_by_code_or_plate(client):
    o = place(client)
    by_code = client.get("/api/orders/station/lookup", params={"q": o["pickup_code"]}, headers=STAFF1)
    assert [x["id"] for x in by_code.json()] == [o["id"]]
    by_plate = client.get("/api/orders/station/lookup", params={"q": "51A-123.45"}, headers=STAFF1)
    assert o["id"] in [x["id"] for x in by_plate.json()]
    # Nhân viên chi nhánh khác không thấy
    other = client.get("/api/orders/station/lookup", params={"q": o["pickup_code"]},
                       headers=auth(21, "STAFF", 2))
    assert other.json() == []
    holds = client.get("/api/orders/station/holds", headers=STAFF1).json()
    assert [x["id"] for x in holds] == [o["id"]]


def test_check_in_cash_then_paid_goes_to_kitchen(client):
    oid = place(client)["id"]
    r = check_in(client, oid, "CASH")
    assert r.status_code == 200
    assert (r.json()["status"], r.json()["payment_method"]) == ("AWAITING_PAYMENT", "CASH")
    assert r.json()["checked_in_at"] is not None

    done = paid(client, oid, "CASH")
    assert done.status_code == 200 and done.json()["status"] == "CONFIRMED"
    order = client.get(f"/api/orders/{oid}", headers=CUSTOMER).json()
    assert order["confirmed_at"] is not None
    assert order["estimated_ready_at"] is None     # chưa có giờ hẹn tới khi bếp bắt đầu làm
    assert order["history"][-1]["note"] == "Đã thanh toán tiền mặt, đơn vào bếp"


def test_check_in_rules(client):
    oid = place(client)["id"]
    assert check_in(client, oid, headers=auth(21, "STAFF", 2)).status_code == 403   # chi nhánh khác
    assert check_in(client, oid, headers=KITCHEN1).status_code == 403               # bếp không tiếp nhận đơn
    assert check_in(client, oid, headers=CUSTOMER).status_code == 403
    assert check_in(client, oid, "ZALOPAY").status_code == 200
    r = check_in(client, oid, "CASH")                        # ZaloPay lỗi, đổi sang tiền mặt
    assert r.status_code == 200 and r.json()["payment_method"] == "CASH"
    assert r.json()["history"][-1]["note"] == "Đổi sang trả tiền mặt"
    paid(client, oid, "CASH")
    assert check_in(client, oid).status_code == 409          # đã vào bếp


def test_paid_before_check_in_is_rejected(client):
    oid = place(client)["id"]
    assert paid(client, oid).status_code == 409


def test_late_zalopay_after_switching_to_cash_records_zalopay(client):
    oid = place(client)["id"]
    check_in(client, oid, "ZALOPAY")
    check_in(client, oid, "CASH")                            # nhân viên đổi sang tiền mặt
    paid(client, oid, "ZALOPAY", ref="260000123")            # nhưng khách kịp trả ZaloPay
    order = client.get(f"/api/orders/{oid}", headers=CUSTOMER).json()
    assert (order["status"], order["payment_method"]) == ("CONFIRMED", "ZALOPAY")
    assert order["history"][-1]["note"] == "Đã thanh toán ZaloPay, đơn vào bếp (mã GD: 260000123)"


def test_update_plate(client):
    oid = place(client)["id"]
    r = client.patch(f"/api/orders/{oid}/plate", json={"license_plate": "59x1-123.45"}, headers=CUSTOMER)
    assert r.status_code == 200 and r.json()["license_plate"] == "59X1-123.45"
    assert r.json()["history"][-1]["note"] == "Sửa biển số 51A-12345 -> 59X1-123.45"
    assert client.patch(f"/api/orders/{oid}/plate", json={"license_plate": "51A-99999"},
                        headers=auth(11, "CUSTOMER")).status_code == 403
    check_in(client, oid)
    # Khách không sửa nữa khi đã ở trạm 1; nhân viên xác minh rồi sửa được
    assert client.patch(f"/api/orders/{oid}/plate", json={"license_plate": "51A-99999"},
                        headers=CUSTOMER).status_code == 409
    assert client.patch(f"/api/orders/{oid}/plate", json={"license_plate": "51A-99999"},
                        headers=STAFF1).status_code == 200


# ---------- Hủy: chỉ đơn chưa trả tiền, hệ thống không tự hủy ----------
def test_customer_and_station_staff_cancel_unpaid_orders(client):
    oid = place(client)["id"]
    r = client.post(f"/api/orders/{oid}/cancel", headers=CUSTOMER)
    assert r.status_code == 200 and r.json()["history"][-1]["note"] == "Khách hủy đơn"

    oid = place(client)["id"]
    assert client.post(f"/api/orders/{oid}/cancel", headers=auth(11, "CUSTOMER")).status_code == 403
    assert client.post(f"/api/orders/{oid}/cancel", headers=auth(21, "STAFF", 2)).status_code == 403
    assert client.post(f"/api/orders/{oid}/cancel", headers=KITCHEN1).status_code == 403
    r = client.post(f"/api/orders/{oid}/cancel", headers=STAFF1)
    assert r.status_code == 200 and r.json()["status"] == "CANCELLED"
    assert client.post(f"/api/orders/{oid}/cancel", headers=STAFF1).status_code == 409


def test_overdue_hold_is_flagged_not_cancelled(client):
    from app.database import get_db
    from app.models import Order

    oid = place(client)["id"]
    db = next(app.dependency_overrides[get_db]())
    order = db.get(Order, oid)
    order.hold_expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()
    db.close()

    holds = client.get("/api/orders/station/holds", headers=STAFF1).json()
    assert holds[0]["id"] == oid and holds[0]["is_overdue"] is True
    assert holds[0]["status"] == "HOLD"                       # chưa bị hủy
    r = client.post(f"/api/orders/{oid}/cancel", headers=STAFF1)
    assert r.json()["history"][-1]["note"] == "Nhân viên trạm 1 hủy đơn quá giờ hẹn: đã gọi, khách xác nhận không tới"


def test_cannot_cancel_after_payment(client):
    oid = in_kitchen(client)
    r = client.post(f"/api/orders/{oid}/cancel", headers=CUSTOMER)
    assert r.status_code == 409 and "không thể hủy" in r.json()["detail"]


def test_cancel_awaiting_zalopay_checks_payment_first(client, monkeypatch):
    calls = []
    monkeypatch.setattr(payment_client, "is_paid", lambda oid, sync=False: calls.append(sync) or False)
    oid = place(client)["id"]
    check_in(client, oid, "ZALOPAY")
    r = client.post(f"/api/orders/{oid}/cancel", headers=CUSTOMER)
    assert r.status_code == 200 and calls == [True]          # đã hỏi ZaloPay trước khi hủy


def test_cancel_blocked_when_customer_just_paid(client, monkeypatch):
    """Khách vừa trả ZaloPay xong, callback chưa tới: tra cứu thấy đã trả thì không hủy."""
    oid = place(client)["id"]
    check_in(client, oid, "ZALOPAY")

    def just_paid(order_id, sync=False):
        paid(client, order_id, "ZALOPAY", ref="9")
        return True

    monkeypatch.setattr(payment_client, "is_paid", just_paid)
    r = client.post(f"/api/orders/{oid}/cancel", headers=CUSTOMER)
    assert r.status_code == 409


def test_cancel_hold_does_not_ask_payment(client, monkeypatch):
    monkeypatch.setattr(payment_client, "is_paid", lambda oid, sync=False: pytest.fail("không được gọi"))
    oid = place(client)["id"]
    assert client.post(f"/api/orders/{oid}/cancel", headers=CUSTOMER).status_code == 200


# ---------- Bếp và trạm 2: ai làm bước nào ----------
def test_kitchen_and_station2_roles(client):
    oid = in_kitchen(client)
    # Nhân viên trạm không làm việc của bếp, bếp không giao món
    assert set_status(client, oid, "PREPARING", STAFF1).status_code == 403
    assert set_status(client, oid, "PREPARING", auth(31, "KITCHEN", 2)).status_code == 403
    assert set_status(client, oid, "COMPLETED", KITCHEN1).status_code == 403
    assert set_status(client, oid, "READY", KITCHEN1).status_code == 409   # phải bắt đầu làm trước
    assert set_status(client, oid, "PREPARING", KITCHEN1).status_code == 200
    assert set_status(client, oid, "READY", KITCHEN1).status_code == 200

    # Trạm 1 và trạm 2 là 2 tài khoản khác nhau: trạm 1 không giao món, trạm 2 không tiếp nhận đơn
    assert client.get("/api/orders/station/ready", headers=STAFF1).status_code == 403
    assert set_status(client, oid, "COMPLETED", STAFF1).status_code == 403
    assert client.get("/api/orders/station/holds", headers=DELIVERY1).status_code == 403
    assert check_in(client, place(client)["id"], headers=DELIVERY1).status_code == 403
    assert set_status(client, oid, "COMPLETED", auth(41, "DELIVERY", 2)).status_code == 403  # chi nhánh khác

    ready = client.get("/api/orders/station/ready", headers=DELIVERY1).json()
    assert [o["id"] for o in ready] == [oid]
    r = set_status(client, oid, "COMPLETED", DELIVERY1)
    assert r.status_code == 200 and r.json()["status"] == "COMPLETED"


def test_kitchen_sees_only_paid_orders_of_own_station(client):
    place(client)                                             # đơn treo: bếp không thấy
    oid = in_kitchen(client)
    assert [o["id"] for o in client.get("/api/orders/kitchen", headers=KITCHEN1).json()] == [oid]
    assert client.get("/api/orders/kitchen", headers=auth(31, "KITCHEN", 2)).json() == []
    assert client.get("/api/orders/kitchen", headers=STAFF1).status_code == 403
    assert client.get(f"/api/orders/{oid}", headers=KITCHEN1).status_code == 200      # in phiếu
    assert client.get(f"/api/orders/{oid}", headers=auth(31, "KITCHEN", 2)).status_code == 403
    assert client.get("/api/orders/station/holds", headers=KITCHEN1).status_code == 403


# ---------- Hàng đợi bếp: đơn nhanh trước, đơn chờ lâu được đẩy lên ----------
BURGER = {"menu_item_id": 1, "quantity": 1}   # 5 phút
DRINK = {"menu_item_id": 3, "quantity": 1}    # 2 phút


def test_kitchen_queue_short_orders_first(client):
    # Thời gian làm đơn = món lâu nhất, số lượng không cộng thêm
    long_ = in_kitchen(client, {**BODY, "items": [BURGER, {"menu_item_id": 3, "quantity": 3}]})  # 5'
    mid = in_kitchen(client, {**BODY, "items": [{"menu_item_id": 2, "quantity": 4}]})            # 3'
    short = in_kitchen(client, {**BODY, "items": [{"menu_item_id": 3, "quantity": 10}]})         # 2'
    queue = client.get("/api/orders/kitchen", headers=KITCHEN1).json()
    assert [o["id"] for o in queue] == [short, mid, long_]
    assert [o["prep_minutes"] for o in queue] == [4, 5, 7]   # món lâu nhất + 2 phút đóng gói

    # Bếp chưa bấm "Bắt đầu làm" thì chưa đơn nào có giờ hẹn xong
    assert all(o["estimated_ready_at"] is None for o in queue)


def test_long_waiting_order_is_pushed_to_front(client):
    from app.database import get_db
    from app.models import Order

    long_ = in_kitchen(client, {**BODY, "items": [{"menu_item_id": 1, "quantity": 6}]})
    short = in_kitchen(client, {**BODY, "items": [DRINK]})
    db = next(app.dependency_overrides[get_db]())
    db.get(Order, long_).confirmed_at = datetime.now(timezone.utc) - timedelta(minutes=11)
    db.commit()
    db.close()
    queue = client.get("/api/orders/kitchen", headers=KITCHEN1).json()
    assert [o["id"] for o in queue] == [long_, short]         # chờ quá 10 phút: lên đầu


def test_preparing_order_keeps_slot_and_resets_estimate(client):
    first = in_kitchen(client)
    second = in_kitchen(client)
    r = set_status(client, second, "PREPARING", KITCHEN1)
    # bếp bắt đầu làm đơn này: lúc này mới có giờ hẹn, xong sau 5 phút burger + 2 phút đóng gói
    assert 6.9 < minutes_from_now(r.json()["estimated_ready_at"]) <= 7
    queue = client.get("/api/orders/kitchen", headers=KITCHEN1).json()
    assert [o["id"] for o in queue] == [second, first]        # đơn đang làm đứng đầu
    assert queue[1]["estimated_ready_at"] is None             # đơn chưa làm vẫn chưa có giờ hẹn
    customer_view = client.get(f"/api/orders/{second}", headers=CUSTOMER).json()
    assert customer_view["estimated_ready_at"] == r.json()["estimated_ready_at"]


def test_order_prep_minutes_formula():
    assert order_prep_minutes([]) == 0
    # Món lâu nhất + 2 phút dán phiếu, đóng túi
    assert order_prep_minutes([(5, 1)]) == 7              # 1 burger: 5 + 2
    assert order_prep_minutes([(5, 2)]) == 7              # nhiều phần không cộng thêm
    assert order_prep_minutes([(7, 1), (3, 3)]) == 9      # 1 gà 7 phút + 3 kem 3 phút -> 7 + 2
    assert order_prep_minutes([(1, 10)]) == 3             # 10 cây kem: 1 + 2


def test_queue_counts_public(client):
    for _ in range(3):
        in_kitchen(client)
    place(client)                                         # đơn treo không tính
    r = client.get("/api/orders/queue-counts")            # không cần token
    assert r.status_code == 200
    # Chỉ có số đơn đang chờ, không ước lượng số phút
    assert r.json() == [{"station_id": 1, "queue_count": 3}]


def test_admin_stats_and_recent(client):
    oid = in_kitchen(client)
    for s, h in (("PREPARING", KITCHEN1), ("READY", KITCHEN1), ("COMPLETED", DELIVERY1)):
        assert set_status(client, oid, s, h).status_code == 200
    place(client)                                         # 1 đơn đang treo

    assert client.get("/api/orders/stats", headers=STAFF1).status_code == 403
    stats = client.get("/api/orders/stats", headers=auth(1, "ADMIN")).json()
    assert stats == [{"station_id": 1, "total_orders": 2, "active_orders": 1, "completed_orders": 1,
                      "cancelled_orders": 0, "revenue": 90000, "today_orders": stats[0]["today_orders"],
                      "today_revenue": stats[0]["today_revenue"]}]

    recent = client.get("/api/orders/recent", headers=STAFF1).json()
    assert [o["id"] for o in recent] == [oid]
    assert client.get("/api/orders/recent", headers=auth(20, "STAFF", 2)).json() == []


# ---------- Quyền tạo mã giảm giá ----------
def test_only_admin_creates_coupon(client):
    body = {"code": "TEST10", "discount_type": "PERCENT", "discount_value": 10,
            "valid_from": "2026-01-01", "valid_to": "2026-12-31"}
    assert client.post("/api/orders/coupons", json=body).status_code == 401
    assert client.post("/api/orders/coupons", json=body, headers=CUSTOMER).status_code == 403
    assert client.post("/api/orders/coupons", json=body, headers=STAFF1).status_code == 403
    assert client.post("/api/orders/coupons", json=body, headers=KITCHEN1).status_code == 403
    assert client.post("/api/orders/coupons", json=body, headers=auth(1, "ADMIN")).status_code == 201


# ---------- Mã giảm giá: khách chọn từ danh sách ----------
def test_available_coupons_for_customer(client):
    from datetime import date, timedelta

    admin = auth(1, "ADMIN")
    today = date.today()
    for code, kind, value, start, end, active in (
        ("GIAM10", "PERCENT", 10, today, today + timedelta(days=5), True),
        ("BOT20K", "FIXED", 20000, today, today, True),
        ("HETHAN", "FIXED", 5000, today - timedelta(days=9), today - timedelta(days=1), True),
        ("TATMA", "FIXED", 5000, today, today, False),
    ):
        r = client.post("/api/orders/coupons", headers=admin, json={
            "code": code, "discount_type": kind, "discount_value": value,
            "valid_from": str(start), "valid_to": str(end), "is_active": active})
        assert r.status_code == 201, r.text

    assert client.get("/api/orders/coupons/available", params={"subtotal": 90000}).status_code == 401
    r = client.get("/api/orders/coupons/available", params={"subtotal": 90000},
                   headers=auth(10, "CUSTOMER"))
    assert r.status_code == 200
    # Chỉ mã đang bật và còn hạn, giảm nhiều nhất xếp trước
    assert [(c["code"], c["discount_amount"]) for c in r.json()] == [("BOT20K", 20000), ("GIAM10", 9000)]
    # Giảm không vượt quá tiền hàng
    r = client.get("/api/orders/coupons/available", params={"subtotal": 15000},
                   headers=auth(10, "CUSTOMER"))
    assert r.json()[0] == {**r.json()[0], "code": "BOT20K", "discount_amount": 15000}


# ---------- Mod (MANAGER): quản lý một cửa hàng ----------
def test_manager_does_not_run_stations_and_sees_only_its_stats(client):
    mod1, mod2 = auth(50, "MANAGER", 1), auth(51, "MANAGER", 2)
    oid = place(client)["id"]                                    # đơn ở chi nhánh 1
    # Quản lý không làm thay trạm 1, bếp, trạm 2: chỉ theo dõi đơn của cửa hàng mình
    assert check_in(client, oid, headers=mod1).status_code == 403
    assert client.get("/api/orders/station/holds", headers=mod1).status_code == 403
    assert client.post(f"/api/orders/{oid}/cancel", headers=mod1).status_code == 403
    assert client.get("/api/orders/kitchen", headers=mod1).status_code == 403
    assert client.get(f"/api/orders/{oid}", headers=mod1).status_code == 200
    assert client.get(f"/api/orders/{oid}", headers=mod2).status_code == 403
    # Chỉ xem: bảng đơn đang xử lý và đơn đã xong của cửa hàng mình (UC27)
    queue = client.get("/api/orders/queue", headers=mod1)
    assert queue.status_code == 200 and oid in [o["id"] for o in queue.json()]
    assert oid not in [o["id"] for o in client.get("/api/orders/queue", headers=mod2).json()]
    assert client.get("/api/orders/recent", headers=mod1).status_code == 200
    oid = in_kitchen(client)
    assert set_status(client, oid, "PREPARING", mod1).status_code == 403
    assert report(client, oid, headers=mod1).status_code == 403

    other = place(client, body={**BODY, "station_id": 2})        # đơn ở chi nhánh 2
    stats_mod = client.get("/api/orders/stats", headers=mod1).json()
    assert [s["station_id"] for s in stats_mod] == [1]
    stats_admin = client.get("/api/orders/stats", headers=auth(1, "ADMIN")).json()
    assert {s["station_id"] for s in stats_admin} == {1, 2}
    assert client.get(f"/api/orders/{other['id']}", headers=mod1).status_code == 403

    # Mã giảm giá là việc của cả chuỗi: mod không tạo được
    body = {"code": "MOD10", "discount_type": "PERCENT", "discount_value": 10}
    assert client.post("/api/orders/coupons", json=body, headers=mod1).status_code == 403


# ---------- Mã giảm giá: admin tạo / xóa, mod bật tắt ở cửa hàng mình ----------
def test_manager_toggles_coupon_only_at_own_station(client):
    from datetime import date, timedelta

    admin, mod1, mod2 = auth(1, "ADMIN"), auth(50, "MANAGER", 1), auth(51, "MANAGER", 2)
    today = date.today()
    coupon = client.post("/api/orders/coupons", headers=admin, json={
        "code": "GIAM10", "discount_type": "PERCENT", "discount_value": 10,
        "valid_from": str(today), "valid_to": str(today + timedelta(days=3))}).json()
    assert coupon["disabled_station_ids"] == []
    url = f"/api/orders/coupons/{coupon['id']}/stations/1"

    # Mod xem được danh sách mã nhưng không sửa hay xóa mã
    assert [c["code"] for c in client.get("/api/orders/coupons", headers=mod1).json()] == ["GIAM10"]
    assert client.patch(f"/api/orders/coupons/{coupon['id']}", json={"is_active": False},
                        headers=mod1).status_code == 403
    assert client.delete(f"/api/orders/coupons/{coupon['id']}", headers=mod1).status_code == 403
    # Nhân viên, bếp, mod chi nhánh khác không tắt được mã ở chi nhánh 1
    for who in (STAFF1, KITCHEN1, mod2, CUSTOMER):
        assert client.put(url, json={"enabled": False}, headers=who).status_code == 403

    r = client.put(url, json={"enabled": False}, headers=mod1)
    assert r.status_code == 200 and r.json()["disabled_station_ids"] == [1]
    assert client.put(url, json={"enabled": False}, headers=mod1).json()["disabled_station_ids"] == [1]

    # Chi nhánh 1 không dùng được mã, chi nhánh 2 vẫn dùng được
    params = {"subtotal": 100000}
    assert client.get("/api/orders/coupons/available", params={**params, "station_id": 1},
                      headers=CUSTOMER).json() == []
    assert [c["code"] for c in client.get("/api/orders/coupons/available",
            params={**params, "station_id": 2}, headers=CUSTOMER).json()] == ["GIAM10"]
    assert client.get("/api/orders/coupons/check", params={**params, "code": "giam10", "station_id": 1},
                      headers=CUSTOMER).status_code == 400
    r = client.post("/api/orders", json={**BODY, "coupon_code": "GIAM10"}, headers=CUSTOMER)
    assert r.status_code == 400 and "cửa hàng" in r.json()["detail"]
    r = client.post("/api/orders", json={**BODY, "station_id": 2, "coupon_code": "GIAM10"}, headers=CUSTOMER)
    assert r.status_code == 201 and r.json()["discount_amount"] > 0

    # Bật lại; admin xóa mã thì dòng tắt theo cửa hàng cũng bị xóa
    assert client.put(url, json={"enabled": True}, headers=mod1).json()["disabled_station_ids"] == []
    client.put(f"/api/orders/coupons/{coupon['id']}/stations/2", json={"enabled": False}, headers=admin)
    assert client.delete(f"/api/orders/coupons/{coupon['id']}", headers=admin).status_code == 204
    assert client.get("/api/orders/coupons", headers=admin).json() == []


# ---------- Báo cáo đơn bếp nhận làm trễ ----------
def test_late_start_report_for_manager(client):
    from app.database import get_db
    from app.models import Order

    on_time = in_kitchen(client)                      # bếp nhận ngay
    late = in_kitchen(client, {**BODY, "items": [DRINK]})
    waiting = in_kitchen(client)                      # chưa nhận, đã chờ lâu
    other = place(client, {**BODY, "station_id": 2})["id"]   # chi nhánh 2
    assert check_in(client, other, headers=auth(21, "STAFF", 2)).status_code == 200
    paid(client, other)
    db = next(app.dependency_overrides[get_db]())
    for oid, minutes in ((late, 14), (waiting, 12), (other, 30)):
        db.get(Order, oid).confirmed_at = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    db.commit()
    db.close()
    set_status(client, on_time, "PREPARING", KITCHEN1)
    set_status(client, late, "PREPARING", KITCHEN1)
    set_status(client, late, "READY", KITCHEN1)
    set_status(client, other, "PREPARING", auth(31, "KITCHEN", 2))

    mod1 = auth(50, "MANAGER", 1)
    r = client.get("/api/orders/reports/late-starts", headers=mod1)
    assert r.status_code == 200, r.text
    rep = r.json()
    assert (rep["kitchen_orders"], rep["late_orders"], rep["waiting_late_now"]) == (3, 2, 1)
    assert [row["order_id"] for row in rep["rows"]] == [late, waiting]   # chờ lâu nhất trước
    first = rep["rows"][0]
    assert first["wait_minutes"] == 14 and first["started_by"] == 30
    assert first["ready_at"] is not None and first["still_waiting"] is False
    assert first["items"] == ["1 × Coca-Cola"] and first["pickup_code"]
    assert rep["rows"][1]["still_waiting"] is True and rep["rows"][1]["started_at"] is None
    assert rep["max_wait_minutes"] == 14

    # Ngưỡng cao hơn thì ít đơn trễ hơn; mod không xem được chi nhánh khác
    assert client.get("/api/orders/reports/late-starts", params={"threshold": 13},
                      headers=mod1).json()["late_orders"] == 1
    assert client.get("/api/orders/reports/late-starts", params={"station_id": 2},
                      headers=mod1).json()["late_orders"] == 2
    admin_all = client.get("/api/orders/reports/late-starts", headers=auth(1, "ADMIN")).json()
    assert admin_all["late_orders"] == 3
    # Admin chỉ thấy số liệu tổng: tổng theo cửa hàng, không có dòng từng đơn
    assert admin_all["rows"] == []
    per = {st["station_id"]: st for st in admin_all["stations"]}
    assert per[1]["late_orders"] == 2 and per[1]["waiting_late_now"] == 1 and per[1]["kitchen_orders"] == 3
    assert per[2]["late_orders"] == 1
    for who in (STAFF1, KITCHEN1, CUSTOMER):
        assert client.get("/api/orders/reports/late-starts", headers=who).status_code == 403
    assert client.get("/api/orders/reports/late-starts", params={"date_from": "2026-01-02",
                      "date_to": "2026-01-01"}, headers=mod1).status_code == 400


def test_overrun_report_records_orders_finished_after_eta(client):
    """Bếp đã bắt đầu làm nhưng xong muộn hơn giờ hẹn: hệ thống ghi nhận vào báo cáo."""
    from app.database import get_db
    from app.models import Order

    done_late = in_kitchen(client)                    # xong trễ 5 phút
    cooking_late = in_kitchen(client)                 # đang làm, đã quá hẹn 3 phút
    on_time = in_kitchen(client)                      # xong đúng hẹn
    other = place(client, {**BODY, "station_id": 2})["id"]
    assert check_in(client, other, headers=auth(21, "STAFF", 2)).status_code == 200
    paid(client, other)
    for oid in (done_late, cooking_late, on_time):
        set_status(client, oid, "PREPARING", KITCHEN1)
    set_status(client, other, "PREPARING", auth(31, "KITCHEN", 2))
    db = next(app.dependency_overrides[get_db]())
    now = datetime.now(timezone.utc)
    for oid, minutes in ((done_late, 5), (cooking_late, 3), (other, 8)):
        db.get(Order, oid).estimated_ready_at = now - timedelta(minutes=minutes)
    db.commit()
    db.close()
    for oid in (done_late, on_time):
        set_status(client, oid, "READY", KITCHEN1)
    set_status(client, other, "READY", auth(31, "KITCHEN", 2))

    rep = client.get("/api/orders/reports/late-starts", headers=auth(50, "MANAGER", 1)).json()
    assert (rep["started_orders"], rep["overrun_orders"], rep["cooking_overrun_now"]) == (3, 2, 1)
    assert [r["order_id"] for r in rep["overrun_rows"]] == [done_late, cooking_late]   # trễ nhiều nhất trước
    first, second = rep["overrun_rows"]
    assert first["overrun_minutes"] == 5 and first["ready_at"] is not None and first["still_cooking"] is False
    assert second["overrun_minutes"] == 3 and second["ready_at"] is None and second["still_cooking"] is True
    assert rep["max_overrun_minutes"] == 5 and rep["avg_overrun_minutes"] == 4.0
    assert rep["overrun_rate"] == round(2 / 3, 4)

    admin = client.get("/api/orders/reports/late-starts", headers=auth(1, "ADMIN")).json()
    assert admin["overrun_orders"] == 3 and admin["overrun_rows"] == []       # admin chỉ thấy số tổng
    per = {st["station_id"]: st for st in admin["stations"]}
    assert per[1]["overrun_orders"] == 2 and per[2]["overrun_orders"] == 1 and per[2]["max_overrun_minutes"] == 8


def test_admin_sees_totals_only_not_order_process(client):
    """Admin quản lý cả chuỗi: không xem / thao tác từng đơn (trạm 1, bếp, trạm 2), chỉ xem số liệu tổng."""
    oid = place(client)["id"]
    admin = auth(1, "ADMIN")
    assert client.get(f"/api/orders/{oid}", headers=admin).status_code == 403
    for path in ("/api/orders/kitchen", "/api/orders/station/ready", "/api/orders/queue",
                 "/api/orders/recent", "/api/orders/station/holds", "/api/orders/station/lookup?q=A"):
        assert client.get(path, headers=admin).status_code == 403, path
    assert client.post(f"/api/orders/{oid}/check-in", json={"payment_method": "CASH"},
                       headers=admin).status_code == 403
    assert client.post(f"/api/orders/{oid}/cancel", headers=admin).status_code == 403
    assert client.patch(f"/api/orders/{oid}/status", json={"status": "PREPARING"},
                        headers=admin).status_code == 403
    assert client.get("/api/orders/stats", headers=admin).status_code == 200


# ---------- Bếp không làm được món trong đơn đã thanh toán ----------
MANAGER1 = auth(50, "MANAGER", 1)
TWO_ITEMS = {**BODY, "items": [{"menu_item_id": 1, "quantity": 2}, {"menu_item_id": 2, "quantity": 1}]}


def report(client, oid, item_id=1, headers=KITCHEN1, note="Hết thịt bò"):
    return client.post(f"/api/orders/{oid}/issues", json={"menu_item_id": item_id, "note": note},
                       headers=headers)


def resolve(client, oid, issue_id, action, replacement=None, headers=STAFF1):
    body = {"action": action}
    if replacement:
        body["replacement_item_id"] = replacement
    return client.post(f"/api/orders/{oid}/issues/{issue_id}/resolve", json=body, headers=headers)


def test_kitchen_reports_issue_station1_sees_it(client):
    oid = in_kitchen(client, TWO_ITEMS)
    assert report(client, oid, headers=STAFF1).status_code == 403          # trạm 1 không báo thay bếp
    assert report(client, oid, headers=auth(31, "KITCHEN", 2)).status_code == 403
    assert report(client, oid, item_id=3).status_code == 400               # món không có trong đơn
    r = report(client, oid)
    assert r.status_code == 201
    o = r.json()
    assert o["open_issue_count"] == 1 and o["issues"][0]["quantity"] == 2
    assert o["history"][-1]["note"] == "Bếp không làm được 2× Burger bò (Hết thịt bò), chờ trạm 1 gọi khách"
    assert report(client, oid).status_code == 409                          # báo trùng

    listed = client.get("/api/orders/station/issues", headers=STAFF1).json()
    assert [x["id"] for x in listed] == [oid] and listed[0]["contact_phone"] == "0901234567"
    assert client.get("/api/orders/station/issues", headers=auth(21, "STAFF", 2)).json() == []
    assert client.get("/api/orders/station/issues", headers=KITCHEN1).status_code == 403

    # Đơn chưa bắt đầu làm: chờ trạm 1 gọi khách xong mới được bắt đầu (và chưa được bấm xong)
    r = set_status(client, oid, "PREPARING", KITCHEN1)
    assert r.status_code == 409 and "trạm 1" in r.json()["detail"]
    r = set_status(client, oid, "READY", KITCHEN1)
    assert r.status_code == 409 and "trạm 1" in r.json()["detail"]


def test_issue_reason_required(client):
    oid = in_kitchen(client, TWO_ITEMS)
    assert report(client, oid, note="").status_code == 422
    assert report(client, oid, note="   ").status_code == 422
    assert client.post(f"/api/orders/{oid}/issues", json={"menu_item_id": 1},
                       headers=KITCHEN1).status_code == 422
    assert report(client, oid, note="Hết bò").status_code == 201


def test_start_blocked_until_station1_resolves(client):
    oid = in_kitchen(client, TWO_ITEMS)
    issue_id = report(client, oid).json()["issues"][0]["id"]
    assert set_status(client, oid, "PREPARING", KITCHEN1).status_code == 409
    assert resolve(client, oid, issue_id, "DROP").status_code == 200
    r = set_status(client, oid, "PREPARING", KITCHEN1)                    # chưa xem thay đổi
    assert r.status_code == 409 and "Đã xem thay đổi" in r.json()["detail"]
    assert client.post(f"/api/orders/{oid}/issues/ack", headers=KITCHEN1).status_code == 200
    assert set_status(client, oid, "PREPARING", KITCHEN1).status_code == 200


def test_issue_while_preparing_keeps_cooking(client):
    oid = in_kitchen(client, TWO_ITEMS)
    assert set_status(client, oid, "PREPARING", KITCHEN1).status_code == 200
    assert report(client, oid).status_code == 201                          # đang làm vẫn báo được
    assert set_status(client, oid, "READY", KITCHEN1).status_code == 409


def test_issue_only_while_in_kitchen(client):
    oid = place(client)["id"]
    assert report(client, oid).status_code == 409                          # chưa thanh toán
    oid = in_kitchen(client)
    set_status(client, oid, "PREPARING", KITCHEN1)
    set_status(client, oid, "READY", KITCHEN1)
    assert report(client, oid).status_code == 409                          # đã xong


def test_swap_item_cheaper_refund_at_station2(client):
    oid = in_kitchen(client, TWO_ITEMS)                                    # 2×45k + 25k = 115k
    set_status(client, oid, "PREPARING", KITCHEN1)
    issue = report(client, oid).json()["issues"][0]["id"]
    assert resolve(client, oid, issue, "SWAP", 4).status_code == 400       # món thay cũng hết
    assert resolve(client, oid, issue, "SWAP", headers=STAFF1).status_code == 422
    assert resolve(client, oid, issue, "SWAP", 3, headers=KITCHEN1).status_code == 403
    r = resolve(client, oid, issue, "SWAP", 3)                             # đổi sang 2× Coca 15k
    assert r.status_code == 200, r.text
    o = r.json()
    assert sorted((i["item_name"], i["quantity"]) for i in o["items"]) == [("Coca-Cola", 2), ("Khoai tây chiên", 1)]
    assert o["total_amount"] == 55000 and o["settle_amount"] == -60000 and o["settle_pending"]
    assert o["prep_minutes"] == 3 + 2
    assert o["issues"][0]["resolution"] == "SWAP" and o["issues"][0]["price_diff"] == -60000
    assert o["history"][-1]["note"] == ("Trạm 1 gọi khách: đổi 2× Burger bò sang 2× Coca-Cola, "
                                       "trạm 2 trả lại 60.000đ")
    assert resolve(client, oid, issue, "DROP").status_code == 409          # đã xử lý
    assert client.get("/api/orders/station/issues", headers=STAFF1).json() == []

    # Bếp phải xem thay đổi trước khi bấm xong
    assert set_status(client, oid, "READY", KITCHEN1).status_code == 409
    kq = client.get("/api/orders/kitchen", headers=KITCHEN1).json()
    assert kq[0]["unseen_change_count"] == 1
    assert client.post(f"/api/orders/{oid}/issues/ack", headers=KITCHEN1).json()["unseen_change_count"] == 0
    assert set_status(client, oid, "READY", KITCHEN1).status_code == 200

    # Trạm 2 giao món, ghi nhận đã trả lại tiền
    done = set_status(client, oid, "COMPLETED", DELIVERY1).json()
    assert done["settle_pending"] is False and done["settled_at"] is not None
    assert done["history"][-1]["note"] == "Trạm 2 đã trả lại 60.000đ tiền mặt"


def test_swap_to_more_expensive_and_merge_existing_line(client):
    body = {**BODY, "items": [{"menu_item_id": 3, "quantity": 1}, {"menu_item_id": 2, "quantity": 1}]}
    oid = in_kitchen(client, body)                                         # 15k + 25k = 40k
    issue = report(client, oid, item_id=3).json()["issues"][0]["id"]
    o = resolve(client, oid, issue, "SWAP", 2).json()                      # Coca -> thêm 1 khoai
    assert [(i["item_name"], i["quantity"]) for i in o["items"]] == [("Khoai tây chiên", 2)]
    assert o["total_amount"] == 50000 and o["settle_amount"] == 10000


def test_swap_one_item_for_several(client):
    oid = in_kitchen(client)                                               # 2× Burger bò 45k = 90k
    issue = report(client, oid).json()["issues"][0]["id"]
    swap = lambda lines: client.post(f"/api/orders/{oid}/issues/{issue}/resolve", headers=STAFF1,
                                     json={"action": "SWAP", "replacements": lines})
    assert swap([]).status_code == 422
    assert swap([{"menu_item_id": 1, "quantity": 1}]).status_code == 400   # chính món đang hết
    assert swap([{"menu_item_id": 3, "quantity": 1}, {"menu_item_id": 4, "quantity": 1}]).status_code == 400
    assert swap([{"menu_item_id": 3, "quantity": 0}]).status_code == 422
    r = swap([{"menu_item_id": 2, "quantity": 1}, {"menu_item_id": 3, "quantity": 2},
              {"menu_item_id": 3, "quantity": 1}])                         # khoai 25k + 3× Coca 15k
    assert r.status_code == 200, r.text
    o = r.json()
    assert sorted((i["item_name"], i["quantity"]) for i in o["items"]) == [("Coca-Cola", 3), ("Khoai tây chiên", 1)]
    assert o["total_amount"] == 70000 and o["settle_amount"] == -20000
    assert o["issues"][0]["replacement_name"] == "1× Khoai tây chiên, 3× Coca-Cola"
    assert o["history"][-1]["note"] == ("Trạm 1 gọi khách: đổi 2× Burger bò sang 1× Khoai tây chiên, "
                                       "3× Coca-Cola, trạm 2 trả lại 20.000đ")


def test_partial_shortage_only_missing_part_changes(client):
    body = {**BODY, "items": [{"menu_item_id": 1, "quantity": 3}]}            # 3× Burger bò 45k
    oid = in_kitchen(client, body)
    send = lambda can: client.post(f"/api/orders/{oid}/issues", headers=KITCHEN1,
                                   json={"menu_item_id": 1, "note": "Chỉ còn thịt cho 2 cái", "can_make": can})
    assert send(3).status_code == 400                                       # làm đủ thì không phải báo
    assert send(-1).status_code == 422
    r = send(2)
    assert r.status_code == 201
    o = r.json()
    assert o["issues"][0]["quantity"] == 1
    assert o["history"][-1]["note"] == ("Bếp chỉ làm được 2/3 Burger bò, thiếu 1 (Chỉ còn thịt cho 2 cái), "
                                       "chờ trạm 1 gọi khách")
    issue = o["issues"][0]["id"]
    # Đơn chỉ có món này nhưng vẫn còn 2 cái: bỏ phần thiếu được
    o = resolve(client, oid, issue, "DROP").json()
    assert [(i["item_name"], i["quantity"]) for i in o["items"]] == [("Burger bò", 2)]
    assert o["total_amount"] == 90000 and o["settle_amount"] == -45000
    assert o["history"][-1]["note"] == "Trạm 1 gọi khách: bỏ 1× Burger bò, trạm 2 trả lại 45.000đ"


def test_partial_shortage_swap_missing_part(client):
    body = {**BODY, "items": [{"menu_item_id": 1, "quantity": 3}]}
    oid = in_kitchen(client, body)
    issue = report(client, oid).json()["issues"][0]["id"]                   # mặc định: không làm được cái nào
    assert client.get(f"/api/orders/{oid}", headers=STAFF1).json()["issues"][0]["quantity"] == 3
    oid = in_kitchen(client, body)
    r = client.post(f"/api/orders/{oid}/issues", headers=KITCHEN1,
                    json={"menu_item_id": 1, "note": "Hết bò", "can_make": 2})
    issue = r.json()["issues"][0]["id"]
    r = client.post(f"/api/orders/{oid}/issues/{issue}/resolve", headers=STAFF1,
                    json={"action": "SWAP", "replacements": [{"menu_item_id": 3, "quantity": 2}]})
    o = r.json()
    assert sorted((i["item_name"], i["quantity"]) for i in o["items"]) == [("Burger bò", 2), ("Coca-Cola", 2)]
    assert o["total_amount"] == 120000 and o["settle_amount"] == -15000


def test_drop_item_and_cannot_drop_last_item(client):
    oid = in_kitchen(client, TWO_ITEMS)
    issue = report(client, oid, item_id=2).json()["issues"][0]["id"]
    o = resolve(client, oid, issue, "DROP").json()
    assert [i["item_name"] for i in o["items"]] == ["Burger bò"]
    assert o["total_amount"] == 90000 and o["settle_amount"] == -25000

    oid = in_kitchen(client)
    issue = report(client, oid).json()["issues"][0]["id"]
    assert resolve(client, oid, issue, "DROP").status_code == 409


def test_cancel_paid_order_refund_at_station2_and_kitchen_sees_it(client):
    oid = in_kitchen(client, TWO_ITEMS)
    set_status(client, oid, "PREPARING", KITCHEN1)
    first = report(client, oid).json()
    report(client, oid, item_id=2)
    issue = first["issues"][0]["id"]
    o = resolve(client, oid, issue, "CANCEL_ORDER").json()
    assert o["status"] == "CANCELLED" and o["settle_amount"] == -115000
    assert all(i["status"] == "RESOLVED" for i in o["issues"])
    # Khách / trạm 1 vẫn không tự hủy được đơn đã thanh toán bằng nút hủy thường
    oid2 = in_kitchen(client)
    assert client.post(f"/api/orders/{oid2}/cancel", headers=STAFF1).status_code == 409

    kq = client.get("/api/orders/kitchen", headers=KITCHEN1).json()
    assert kq[0]["id"] == oid and kq[0]["status"] == "CANCELLED"
    client.post(f"/api/orders/{oid}/issues/ack", headers=KITCHEN1)
    assert oid not in [x["id"] for x in client.get("/api/orders/kitchen", headers=KITCHEN1).json()]

    refunds = client.get("/api/orders/station/refunds", headers=DELIVERY1).json()
    assert [x["id"] for x in refunds] == [oid]
    assert client.post(f"/api/orders/{oid}/settle", headers=STAFF1).status_code == 403
    r = client.post(f"/api/orders/{oid}/settle", headers=DELIVERY1)
    assert r.status_code == 200 and r.json()["history"][-1]["note"] == "Trạm 2 đã trả lại 115.000đ tiền mặt"
    assert client.post(f"/api/orders/{oid}/settle", headers=DELIVERY1).status_code == 409
    assert client.get("/api/orders/station/refunds", headers=DELIVERY1).json() == []


def test_customer_sees_issue_on_own_order(client):
    oid = in_kitchen(client)
    report(client, oid)
    o = client.get(f"/api/orders/{oid}", headers=CUSTOMER).json()
    assert o["open_issue_count"] == 1 and o["issues"][0]["item_name"] == "Burger bò"


# ---------- Trạm 1 đổi / bỏ món của đơn CHƯA thanh toán (UC13) ----------
from app import menu_client  # noqa: E402


def edit(client, oid, item_id, lines=(), headers=STAFF1, note=None):
    return client.post(f"/api/orders/{oid}/edit-item", headers=headers,
                       json={"menu_item_id": item_id, "replacements": list(lines), "note": note})


def sold_out(monkeypatch, item_id):
    monkeypatch.setitem(menu_client.MOCK_ITEMS, item_id, {**menu_client.MOCK_ITEMS[item_id], "available": False})


def test_unpaid_order_with_sold_out_item_must_be_edited_before_payment(client, monkeypatch):
    oid = place(client, TWO_ITEMS)["id"]                                    # 2× Burger 45k + Khoai 25k
    sold_out(monkeypatch, 1)
    r = check_in(client, oid)
    assert r.status_code == 409 and "Burger bò" in r.json()["detail"]
    assert edit(client, oid, 1, [{"menu_item_id": 3, "quantity": 1}], headers=KITCHEN1).status_code == 403
    assert edit(client, oid, 1, [{"menu_item_id": 4, "quantity": 1}]).status_code == 400   # cũng hết
    r = edit(client, oid, 1, [{"menu_item_id": 3, "quantity": 2}, {"menu_item_id": 2, "quantity": 1}],
             note="khách đồng ý")
    assert r.status_code == 200, r.text
    o = r.json()
    assert sorted((i["item_name"], i["quantity"]) for i in o["items"]) == [("Coca-Cola", 2), ("Khoai tây chiên", 2)]
    assert o["total_amount"] == 80000 and o["settle_amount"] == 0 and o["status"] == "HOLD"
    assert o["history"][-1]["note"] == ("Trạm 1 sửa đơn theo yêu cầu khách: đổi 2× Burger bò sang 2× Coca-Cola, "
                                       "1× Khoai tây chiên (khách đồng ý), tổng tiền 115.000đ → 80.000đ")
    assert check_in(client, oid).status_code == 200
    assert paid(client, oid).json()["status"] == "CONFIRMED"
    assert edit(client, oid, 2).status_code == 409                          # đã trả tiền: dùng UC16


def test_unpaid_order_drop_item(client):
    oid = place(client, TWO_ITEMS)["id"]
    o = edit(client, oid, 2).json()
    assert [(i["item_name"], i["quantity"]) for i in o["items"]] == [("Burger bò", 2)]
    assert o["total_amount"] == 90000
    r = edit(client, oid, 1)
    assert r.status_code == 409 and "hủy đơn" in r.json()["detail"]
    assert edit(client, oid, 3).status_code == 400                          # món không có trong đơn


def test_zalopay_paid_with_old_amount_after_edit(client, monkeypatch):
    calls = []
    monkeypatch.setattr(payment_client, "is_paid", lambda oid, sync=False: calls.append(sync) or False)
    oid = place(client, TWO_ITEMS)["id"]
    assert check_in(client, oid, "ZALOPAY").status_code == 200
    o = edit(client, oid, 2).json()                                         # bỏ khoai: 115k -> 90k
    assert calls == [True] and o["total_amount"] == 90000
    # Khách trả giao dịch tạo trước khi sửa (115k): đơn vào bếp, trạm 2 trả lại 25k
    r = client.post(f"/internal/orders/{oid}/payment-confirmed", headers=IK,
                    json={"transaction_ref": "z1", "method": "ZALOPAY", "amount": 115000})
    assert r.json()["status"] == "CONFIRMED"
    o = client.get(f"/api/orders/{oid}", headers=STAFF1).json()
    assert o["settle_amount"] == -25000 and o["settle_pending"]
    assert "trạm 2 trả lại 25.000đ" in o["history"][-1]["note"]
