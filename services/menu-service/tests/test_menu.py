from conftest import ADMIN, CUSTOMER, INTERNAL, make_token


def availability_url(station_id: int, item_id: int) -> str:
    return f"/api/menu/stations/{station_id}/items/{item_id}/availability"


# ---------- Hệ thống ----------
def test_health_and_metrics(client):
    assert client.get("/health").json() == {"status": "ok", "service": "menu-service"}
    assert client.get("/metrics").status_code == 200


# ---------- Khách xem ----------
def test_customer_views_stations_and_menu_without_login(client, data):
    stations = client.get("/api/menu/stations").json()
    assert [s["name"] for s in stations] == ["Quận 7"]

    menu = client.get(f"/api/menu/stations/{data['station']['id']}/menu").json()
    assert menu["station"]["name"] == "Quận 7"
    assert len(menu["categories"]) == 1
    items = menu["categories"][0]["items"]
    assert [i["name"] for i in items] == ["Burger bò", "Burger gà"]
    assert all(i["available"] for i in items)


def test_menu_of_unknown_station_is_404(client):
    resp = client.get("/api/menu/stations/999/menu")
    assert resp.status_code == 404
    assert "detail" in resp.json()


def test_empty_category_is_hidden_from_menu(client, data):
    client.post("/api/menu/categories", json={"name": "Đồ uống"}, headers=ADMIN)
    menu = client.get(f"/api/menu/stations/{data['station']['id']}/menu").json()
    assert [c["name"] for c in menu["categories"]] == ["Burger"]


# ---------- Phân quyền ----------
def test_write_endpoints_require_admin(client, data):
    body = {"name": "X", "address": "Y"}
    assert client.post("/api/menu/stations", json=body).status_code == 401
    assert client.post("/api/menu/stations", json=body, headers=CUSTOMER).status_code == 403
    staff = make_token("STAFF", station_id=1)
    assert client.post("/api/menu/categories", json={"name": "Z"}, headers=staff).status_code == 403


def test_invalid_token_is_rejected(client):
    resp = client.post(
        "/api/menu/categories",
        json={"name": "Z"},
        headers={"Authorization": "Bearer khong-phai-jwt"},
    )
    assert resp.status_code == 401


# ---------- Quản lý cửa hàng bật / tắt món ----------
def test_manager_marks_item_sold_out_at_own_station(client, data):
    sid, item_id = data["station"]["id"], data["items"][0]["id"]
    staff = make_token("MANAGER", user_id=5, station_id=sid)

    resp = client.put(availability_url(sid, item_id), json={"available": False}, headers=staff)
    assert resp.status_code == 200
    assert resp.json() == {"station_id": sid, "item_id": item_id, "available": False}

    items = client.get(f"/api/menu/stations/{sid}/menu").json()["categories"][0]["items"]
    assert {i["id"]: i["available"] for i in items} == {
        item_id: False,
        data["items"][1]["id"]: True,
    }

    # Báo có lại
    client.put(availability_url(sid, item_id), json={"available": True}, headers=staff)
    items = client.get(f"/api/menu/stations/{sid}/menu").json()["categories"][0]["items"]
    assert all(i["available"] for i in items)


def test_sold_out_only_affects_that_station(client, data):
    other = client.post(
        "/api/menu/stations", json={"name": "Thủ Đức", "address": "XLHN"}, headers=ADMIN
    ).json()
    sid, item_id = data["station"]["id"], data["items"][0]["id"]
    client.put(availability_url(sid, item_id), json={"available": False}, headers=ADMIN)

    items = client.get(f"/api/menu/stations/{other['id']}/menu").json()["categories"][0]["items"]
    assert all(i["available"] for i in items)


def test_station_staff_cannot_change_availability(client, data):
    """Nhân viên trạm chỉ giao đơn, việc báo hết món thuộc về bếp."""
    sid, item_id = data["station"]["id"], data["items"][0]["id"]
    staff = make_token("STAFF", station_id=sid)
    resp = client.put(availability_url(sid, item_id), json={"available": False}, headers=staff)
    assert resp.status_code == 403


def test_kitchen_cannot_toggle_items_itself(client, data):
    """Bếp chỉ báo hết món cho quản lý, không tự tắt món trên menu."""
    sid, item_id = data["station"]["id"], data["items"][0]["id"]
    kitchen = make_token("KITCHEN", station_id=sid)
    resp = client.put(availability_url(sid, item_id), json={"available": False}, headers=kitchen)
    assert resp.status_code == 403


def reports_url(station_id: int) -> str:
    return f"/api/menu/stations/{station_id}/sold-out-reports"


def test_kitchen_reports_sold_out_and_manager_approves(client, data):
    sid, item_id = data["station"]["id"], data["items"][0]["id"]
    kitchen = make_token("KITCHEN", user_id=5, station_id=sid)
    mod = make_token("MANAGER", user_id=6, station_id=sid)

    resp = client.post(reports_url(sid), json={"item_id": item_id, "note": " hết bò "}, headers=kitchen)
    assert resp.status_code == 201
    report = resp.json()
    assert report["status"] == "PENDING"
    assert report["item_name"] == data["items"][0]["name"]
    assert report["note"] == "hết bò"
    assert report["reported_by"] == 5

    # Báo lại cùng món khi chưa duyệt: không tạo báo trùng
    again = client.post(reports_url(sid), json={"item_id": item_id}, headers=kitchen).json()
    assert again["id"] == report["id"]

    # Chưa duyệt thì khách vẫn đặt được
    items = client.get(f"/api/menu/stations/{sid}/menu").json()["categories"][0]["items"]
    assert all(i["available"] for i in items)

    pending = client.get("/api/menu/sold-out-reports?status=PENDING", headers=mod).json()
    assert [r["id"] for r in pending] == [report["id"]]
    # Bếp cũng xem được báo của mình
    assert len(client.get("/api/menu/sold-out-reports", headers=kitchen).json()) == 1

    resp = client.post(
        f"/api/menu/sold-out-reports/{report['id']}/resolve", json={"approve": True}, headers=mod
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "APPROVED"
    assert resp.json()["resolved_by"] == 6
    items = client.get(f"/api/menu/stations/{sid}/menu").json()["categories"][0]["items"]
    assert {i["id"]: i["available"] for i in items}[item_id] is False

    # Đã xử lý thì không xử lý lại; món đã tắt thì bếp không cần báo nữa
    assert client.post(
        f"/api/menu/sold-out-reports/{report['id']}/resolve", json={"approve": False}, headers=mod
    ).status_code == 409
    assert client.post(reports_url(sid), json={"item_id": item_id}, headers=kitchen).status_code == 409


def test_manager_rejects_report_and_manual_toggle_closes_pending(client, data):
    sid = data["station"]["id"]
    a, b = data["items"][0]["id"], data["items"][1]["id"]
    kitchen = make_token("KITCHEN", station_id=sid)
    mod = make_token("MANAGER", user_id=6, station_id=sid)

    ra = client.post(reports_url(sid), json={"item_id": a}, headers=kitchen).json()
    rb = client.post(reports_url(sid), json={"item_id": b}, headers=kitchen).json()

    rejected = client.post(
        f"/api/menu/sold-out-reports/{ra['id']}/resolve", json={"approve": False}, headers=mod
    ).json()
    assert rejected["status"] == "REJECTED"
    items = client.get(f"/api/menu/stations/{sid}/menu").json()["categories"][0]["items"]
    assert all(i["available"] for i in items)

    # Quản lý tự tắt món b ở danh sách món: báo đang chờ của b coi như đã duyệt
    client.put(availability_url(sid, b), json={"available": False}, headers=mod)
    statuses = {r["id"]: r["status"] for r in client.get("/api/menu/sold-out-reports", headers=mod).json()}
    assert statuses == {ra["id"]: "REJECTED", rb["id"]: "APPROVED"}


def test_sold_out_reports_are_scoped_to_station(client, data):
    sid, item_id = data["station"]["id"], data["items"][0]["id"]
    other = client.post(
        "/api/menu/stations", json={"name": "Thủ Đức", "address": "XLHN"}, headers=ADMIN
    ).json()
    kitchen = make_token("KITCHEN", station_id=sid)
    report = client.post(reports_url(sid), json={"item_id": item_id}, headers=kitchen).json()

    # Bếp không báo hộ chi nhánh khác; nhân viên trạm, khách, quản lý không gửi báo
    assert client.post(reports_url(other["id"]), json={"item_id": item_id}, headers=kitchen).status_code == 403
    for who in (make_token("STAFF", station_id=sid), CUSTOMER, make_token("MANAGER", station_id=sid)):
        assert client.post(reports_url(sid), json={"item_id": item_id}, headers=who).status_code == 403
    assert client.post(reports_url(sid), json={"item_id": 999}, headers=kitchen).status_code == 404

    # Trạm 1 cùng chi nhánh thấy ngay báo đang chờ duyệt (để báo khách trước khi thu tiền),
    # nhưng không duyệt được; trạm 1 chi nhánh khác không thấy
    staff = make_token("STAFF", station_id=sid)
    seen = client.get("/api/menu/sold-out-reports?status=PENDING", headers=staff).json()
    assert [r["id"] for r in seen] == [report["id"]] and seen[0]["item_name"]
    assert client.post(
        f"/api/menu/sold-out-reports/{report['id']}/resolve", json={"approve": True}, headers=staff
    ).status_code == 403
    assert client.get("/api/menu/sold-out-reports", headers=make_token("STAFF", station_id=other["id"])).json() == []
    assert client.get("/api/menu/sold-out-reports", headers=make_token("DELIVERY", station_id=sid)).status_code == 403

    # Quản lý chi nhánh khác không thấy, không duyệt được; admin thấy và duyệt được
    mod_other = make_token("MANAGER", station_id=other["id"])
    assert client.get("/api/menu/sold-out-reports", headers=mod_other).json() == []
    assert client.post(
        f"/api/menu/sold-out-reports/{report['id']}/resolve", json={"approve": True}, headers=mod_other
    ).status_code == 403
    assert client.get("/api/menu/sold-out-reports?status=PENDING", headers=ADMIN).json()[0]["id"] == report["id"]
    assert client.post(
        f"/api/menu/sold-out-reports/{report['id']}/resolve", json={"approve": True}, headers=ADMIN
    ).json()["status"] == "APPROVED"


def test_customer_cannot_change_availability(client, data):
    sid, item_id = data["station"]["id"], data["items"][0]["id"]
    resp = client.put(availability_url(sid, item_id), json={"available": False}, headers=CUSTOMER)
    assert resp.status_code == 403


# ---------- Admin quản lý ----------
def test_admin_updates_and_deactivates_item(client, data):
    item = data["items"][0]
    resp = client.put(
        f"/api/menu/items/{item['id']}",
        json={"category_id": item["category_id"], "name": "Burger bò lớn", "price": 55000},
        headers=ADMIN,
    )
    assert resp.status_code == 200
    assert resp.json()["price"] == 55000

    assert client.delete(f"/api/menu/items/{item['id']}", headers=ADMIN).status_code == 204
    menu = client.get(f"/api/menu/stations/{data['station']['id']}/menu").json()
    assert [i["name"] for i in menu["categories"][0]["items"]] == ["Burger gà"]
    # Xóa mềm: vẫn tra được theo id
    assert client.get(f"/api/menu/items/{item['id']}").json()["is_active"] is False


def test_item_validation(client, data):
    cat = data["category"]["id"]
    bad_price = {"category_id": cat, "name": "Lỗi", "price": -1}
    assert client.post("/api/menu/items", json=bad_price, headers=ADMIN).status_code == 422
    bad_category = {"category_id": 999, "name": "Lỗi", "price": 1000}
    resp = client.post("/api/menu/items", json=bad_category, headers=ADMIN)
    assert resp.status_code == 400


def test_category_rules(client, data):
    cat = data["category"]["id"]
    dup = client.post("/api/menu/categories", json={"name": "burger"}, headers=ADMIN)
    assert dup.status_code == 409
    # Còn món thì không xóa được
    assert client.delete(f"/api/menu/categories/{cat}", headers=ADMIN).status_code == 409

    empty = client.post("/api/menu/categories", json={"name": "Trống"}, headers=ADMIN).json()
    assert client.delete(f"/api/menu/categories/{empty['id']}", headers=ADMIN).status_code == 204


def test_deactivated_station_disappears_for_customers(client, data):
    sid = data["station"]["id"]
    assert client.delete(f"/api/menu/stations/{sid}", headers=ADMIN).status_code == 204
    assert client.get("/api/menu/stations").json() == []
    assert client.get(f"/api/menu/stations/{sid}/menu").status_code == 404
    # Admin vẫn thấy
    assert len(client.get("/api/menu/stations/all", headers=ADMIN).json()) == 1


# ---------- Nội bộ (order-service gọi) ----------
def test_internal_items_requires_key(client, data):
    url = f"/internal/items?station_id={data['station']['id']}&ids=1"
    assert client.get(url).status_code == 403
    assert client.get(url, headers={"X-Internal-Key": "sai"}).status_code == 403


def test_internal_items_contract_for_order_service(client, data):
    sid = data["station"]["id"]
    a, b = data["items"]
    client.put(availability_url(sid, b["id"]), json={"available": False}, headers=ADMIN)

    resp = client.get(
        f"/internal/items?station_id={sid}&ids={a['id']},{b['id']},999", headers=INTERNAL
    )
    assert resp.status_code == 200
    by_id = {i["id"]: i for i in resp.json()}
    # Món 999 không tồn tại nên không có trong kết quả
    assert by_id == {
        a["id"]: {"id": a["id"], "name": "Burger bò", "price": 45000, "available": True,
                  "prep_minutes": 3},
        b["id"]: {"id": b["id"], "name": "Burger gà", "price": 42000, "available": False,
                  "prep_minutes": 3},
    }


def test_internal_items_edge_cases(client, data):
    sid = data["station"]["id"]
    assert client.get("/internal/items?station_id=999&ids=1", headers=INTERNAL).json() == []
    bad = client.get(f"/internal/items?station_id={sid}&ids=a,b", headers=INTERNAL)
    assert bad.status_code == 400


def test_seed_matches_order_service_mock_ids(client):
    from app.database import SessionLocal
    from app.seed import seed_if_empty

    with SessionLocal() as db:
        assert seed_if_empty(db) is True
        assert seed_if_empty(db) is False  # không seed lần hai

    resp = client.get("/internal/items?station_id=1&ids=1,2,3,4", headers=INTERNAL)
    by_id = {i["id"]: (i["name"], i["price"], i["available"]) for i in resp.json()}
    assert by_id == {
        1: ("Burger bò", 45000, True),
        2: ("Khoai tây chiên", 25000, True),
        3: ("Coca-Cola", 15000, True),
        4: ("Gà rán", 60000, False),
    }


# ---------- Ước lượng thời gian: số phút làm món, số đơn bếp làm cùng lúc ----------
def test_prep_minutes_saved_and_validated(client, data):
    cat_id = data["items"][0]["category_id"]
    body = {"category_id": cat_id, "name": "Gà rán", "price": 60000, "prep_minutes": 7}
    item = client.post("/api/menu/items", json=body, headers=ADMIN).json()
    assert item["prep_minutes"] == 7

    bad = client.post("/api/menu/items", json={**body, "prep_minutes": 0}, headers=ADMIN)
    assert bad.status_code == 422

    sid = data["station"]["id"]
    got = client.get(f"/internal/items?station_id={sid}&ids={item['id']}", headers=INTERNAL)
    assert got.json()[0]["prep_minutes"] == 7


def test_kitchen_capacity_and_internal_station_list(client, data):
    sid = data["station"]["id"]
    assert data["station"]["kitchen_capacity"] == 2  # mặc định

    body = {"name": "Quận 7", "address": "19 Nguyễn Hữu Thọ", "kitchen_capacity": 4}
    r = client.put(f"/api/menu/stations/{sid}", json=body, headers=ADMIN)
    assert r.status_code == 200 and r.json()["kitchen_capacity"] == 4
    assert client.put(f"/api/menu/stations/{sid}", json={**body, "kitchen_capacity": 0},
                      headers=ADMIN).status_code == 422

    listed = client.get("/internal/stations", headers=INTERNAL)
    assert listed.status_code == 200
    assert [(s["id"], s["kitchen_capacity"]) for s in listed.json()] == [(sid, 4)]
    assert client.get("/internal/stations").status_code in (401, 403)  # thiếu key nội bộ


# ---------- Mod (MANAGER): quản lý một cửa hàng ----------
def test_manager_edits_only_own_station_and_cannot_close_it(client, data):
    sid = data["station"]["id"]
    mod = make_token("MANAGER", user_id=7, station_id=sid)
    body = {"name": "Quận 7 mới", "address": "Địa chỉ mới", "opening_hours": "07:00 - 22:00",
            "kitchen_capacity": 4, "is_active": False}
    r = client.put(f"/api/menu/stations/{sid}", json=body, headers=mod)
    assert r.status_code == 200
    assert r.json()["kitchen_capacity"] == 4 and r.json()["is_active"] is True  # không tự đóng cửa hàng

    other = client.post("/api/menu/stations", json={"name": "Thủ Đức", "address": "XLHN"}, headers=ADMIN).json()
    assert client.put(f"/api/menu/stations/{other['id']}", json=body, headers=mod).status_code == 403
    # Không tạo cửa hàng, không sửa thực đơn chung
    assert client.post("/api/menu/stations", json={"name": "X", "address": "Y"}, headers=mod).status_code == 403
    assert client.post("/api/menu/categories", json={"name": "Mới"}, headers=mod).status_code == 403
    # Báo hết món ở cửa hàng mình được, cửa hàng khác thì không
    item_id = data["items"][0]["id"]
    assert client.put(availability_url(sid, item_id), json={"available": False}, headers=mod).status_code == 200
    assert client.put(availability_url(other["id"], item_id), json={"available": False}, headers=mod).status_code == 403
