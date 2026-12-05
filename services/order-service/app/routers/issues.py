"""Bếp không làm được món trong đơn ĐÃ THANH TOÁN (hết nguyên liệu, rơi, hỏng máy...).

1. Bếp bấm "Không làm được món" trên phiếu (đơn chờ làm hoặc đang làm, chưa xong).
   Các món khác vẫn làm; đơn chưa được bấm "Món đã xong" tới khi xử lý xong.
2. Trạm 1 thấy đơn trong hộp "Đơn cần gọi khách", gọi số điện thoại của đơn và ghi lại
   khách chọn: đổi sang món khác / bỏ món / hủy cả đơn. Trạm 1 ghi là có hiệu lực ngay
   (lỗi do cửa hàng, không bắt khách chờ quản lý duyệt); mọi lần sửa đều ghi lịch sử.
3. Bếp thấy nhãn "ĐÃ SỬA", in lại phiếu, bấm "Đã xem thay đổi".
4. Trạm 2 thu thêm / trả lại phần chênh lệch bằng tiền mặt khi giao món
   (đơn bị hủy thì trạm 2 trả lại toàn bộ tiền), kể cả đơn đã trả bằng ZaloPay.
"""

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.estimate import PACKING_MINUTES, lock_station, order_prep_minutes
from app.menu_client import get_menu_items
from app.models import (
    Coupon,
    IssueResolution,
    IssueStatus,
    Order,
    OrderIssue,
    OrderItem,
    OrderStatus,
)
from app import payment_client
from app.routers.orders import (
    UNPAID_STATUSES,
    ensure_station,
    get_order_or_404,
    log_note,
    refresh_kitchen,
    station_of,
)
from app.schemas import IssueCreate, IssueResolve, OrderOut, UnpaidItemEdit
from app.security import require_roles
from app.state_machine import change_status

router = APIRouter(prefix="/api/orders", tags=["order-issues"])

S = OrderStatus
IN_KITCHEN = (S.CONFIRMED.value, S.PREPARING.value)


def money(v: int) -> str:
    return f"{abs(v):,}đ".replace(",", ".")


def settle_text(amount: int) -> str:
    if amount > 0:
        return f"trạm 2 thu thêm {money(amount)}"
    if amount < 0:
        return f"trạm 2 trả lại {money(amount)}"
    return "không chênh lệch tiền"


def recompute_totals(db: Session, order: Order) -> None:
    """Tính lại tiền đơn sau khi đổi / bỏ món. Mã giảm giá giữ nguyên cách giảm lúc đặt."""
    order.subtotal = sum(i.unit_price * i.quantity for i in order.items)
    discount = 0
    if order.coupon_code:
        coupon = db.scalar(select(Coupon).where(Coupon.code == order.coupon_code))
        if coupon is None:
            discount = order.discount_amount
        elif coupon.discount_type == "PERCENT":
            discount = order.subtotal * coupon.discount_value // 100
        else:
            discount = coupon.discount_value
    order.discount_amount = min(discount, order.subtotal)
    order.total_amount = order.subtotal - order.discount_amount
    order.prep_minutes = order_prep_minutes([(i.prep_minutes, i.quantity) for i in order.items])


def cancelled_unseen(db: Session, station_id: int) -> list[Order]:
    """Đơn bị hủy vì hết món mà bếp chưa bấm "Đã xem thay đổi" (bếp phải bỏ món đang làm)."""
    stmt = (
        select(Order)
        .join(OrderIssue)
        .where(
            Order.station_id == station_id,
            Order.status == S.CANCELLED.value,
            OrderIssue.status == IssueStatus.RESOLVED.value,
            OrderIssue.kitchen_seen_at.is_(None),
        )
        .distinct()
        .order_by(Order.id)
    )
    return list(db.scalars(stmt))


# ---------- Bếp: không làm được một món ----------
@router.post("/{order_id}/issues", response_model=OrderOut, status_code=201)
def report_issue(
    order_id: int,
    payload: IssueCreate,
    db: Session = Depends(get_db),
    user: dict = Depends(require_roles("KITCHEN", "MANAGER")),
):
    order = get_order_or_404(db, order_id, lock=True)
    ensure_station(user, order)
    if order.status not in IN_KITCHEN:
        raise HTTPException(
            status_code=409, detail="Chỉ báo được với đơn đang chờ làm hoặc đang làm (chưa xong)"
        )
    line = next((i for i in order.items if i.menu_item_id == payload.menu_item_id), None)
    if line is None:
        raise HTTPException(status_code=400, detail="Món này không có trong đơn")
    if any(
        i.menu_item_id == line.menu_item_id and i.status == IssueStatus.OPEN.value
        for i in order.issues
    ):
        raise HTTPException(status_code=409, detail="Món này đã được báo, đang chờ trạm 1 gọi khách")
    if payload.can_make >= line.quantity:
        raise HTTPException(
            status_code=400,
            detail=f"Đơn có {line.quantity}× {line.item_name}: số phần còn làm được phải ít hơn {line.quantity}",
        )

    missing = line.quantity - payload.can_make      # issue.quantity = số phần thiếu
    order.issues.append(
        OrderIssue(
            menu_item_id=line.menu_item_id,
            item_name=line.item_name,
            quantity=missing,
            note=payload.note,
            reported_by=user["id"],
        )
    )
    what = (f"Bếp không làm được {line.quantity}× {line.item_name}" if payload.can_make == 0
            else f"Bếp chỉ làm được {payload.can_make}/{line.quantity} {line.item_name}, thiếu {missing}")
    log_note(order, user["id"], f"{what} ({payload.note}), chờ trạm 1 gọi khách")
    db.commit()
    db.refresh(order)
    return order


# ---------- Trạm 1: các đơn cần gọi khách ----------
@router.get("/station/issues", response_model=list[OrderOut])
def station_issues(
    station_id: int | None = Query(default=None, description="Không dùng: luôn lấy cửa hàng trong token"),
    db: Session = Depends(get_db),
    user: dict = Depends(require_roles("STAFF", "MANAGER")),
):
    station_id = station_of(user, station_id)
    stmt = (
        select(Order)
        .join(OrderIssue)
        .where(Order.status.in_(IN_KITCHEN), OrderIssue.status == IssueStatus.OPEN.value)
        .distinct()
        .order_by(Order.id)
    )
    if station_id is not None:
        stmt = stmt.where(Order.station_id == station_id)
    return db.scalars(stmt).all()


def take_out(order, line, qty: int) -> None:
    """Bớt `qty` phần của một dòng món; hết phần thì bỏ hẳn dòng đó."""
    if qty >= line.quantity:
        order.items.remove(line)
    else:
        line.quantity -= qty


def merge_lines(replacements, single_id: int | None, default_qty: int) -> dict[int, int]:
    """Gộp các dòng trùng món; kiểu cũ (1 món) lấy số lượng mặc định."""
    wanted: dict[int, int] = {}
    if replacements:
        for r in replacements:
            wanted[r.menu_item_id] = wanted.get(r.menu_item_id, 0) + r.quantity
    elif single_id is not None:
        wanted[single_id] = default_qty
    return wanted


def swap_items(order: Order, line: OrderItem, qty: int, wanted: dict[int, int]) -> tuple[str, int]:
    """Thay `qty` phần của `line` bằng các món trong `wanted` {menu_item_id: số lượng}.

    Chỉ nhận món còn hàng ở cửa hàng này. Trả về ("1× Gà rán, 2× Kem", thời gian làm lâu nhất).
    """
    if not wanted:
        raise HTTPException(status_code=400, detail="Hãy chọn món thay thế")
    if line.menu_item_id in wanted:
        raise HTTPException(status_code=400, detail="Hãy chọn món khác với món đang hết")
    if any(q > 20 for q in wanted.values()):
        raise HTTPException(status_code=400, detail="Mỗi món tối đa 20 phần")
    menu = get_menu_items(order.station_id, list(wanted))
    for mid in wanted:
        m = menu.get(mid)
        if m is None:
            raise HTTPException(status_code=400, detail="Món thay thế không có ở cửa hàng này")
        if not m.get("available", True):
            raise HTTPException(status_code=400, detail=f"Món '{m['name']}' cũng đang hết")
    take_out(order, line, qty)
    for mid, q in wanted.items():
        m = menu[mid]
        same = next((i for i in order.items if i.menu_item_id == mid), None)
        if same is not None:                    # món đã có trong đơn: cộng thêm số lượng
            same.quantity += q
        else:
            order.items.append(
                OrderItem(
                    menu_item_id=mid,
                    item_name=m["name"],
                    unit_price=m["price"],
                    quantity=q,
                    prep_minutes=m.get("prep_minutes", 3),
                )
            )
    names = ", ".join(f"{q}× {menu[mid]['name']}" for mid, q in wanted.items())
    return names, max(menu[mid].get("prep_minutes", 3) for mid in wanted)


# ---------- Trạm 1: ghi lựa chọn của khách ----------
@router.post("/{order_id}/issues/{issue_id}/resolve", response_model=OrderOut)
def resolve_issue(
    order_id: int,
    issue_id: int,
    payload: IssueResolve,
    db: Session = Depends(get_db),
    user: dict = Depends(require_roles("STAFF", "MANAGER")),
):
    order = get_order_or_404(db, order_id)
    ensure_station(user, order)
    lock_station(db, order.station_id)          # đổi món làm thay đổi hàng đợi bếp
    order = get_order_or_404(db, order_id, lock=True)

    issue = next((i for i in order.issues if i.id == issue_id), None)
    if issue is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy báo này trong đơn")
    if issue.status != IssueStatus.OPEN.value:
        raise HTTPException(status_code=409, detail="Báo này đã được xử lý")
    if order.status not in IN_KITCHEN:
        raise HTTPException(status_code=409, detail="Đơn đã xong hoặc đã hủy, không sửa được nữa")

    line = next((i for i in order.items if i.menu_item_id == issue.menu_item_id), None)
    if line is None:
        raise HTTPException(status_code=409, detail="Món này không còn trong đơn")

    missing = min(issue.quantity, line.quantity)    # phần bếp không làm được (có thể chỉ một phần)
    now = datetime.now(timezone.utc)
    paid = order.total_amount - order.settle_amount   # số tiền khách đã trả ở trạm 1
    old_total = order.total_amount
    extra = f" ({payload.note})" if payload.note else ""

    if payload.action == IssueResolution.CANCEL_ORDER.value:
        issue.price_diff = -old_total
        order.settle_amount = -paid
        for other in order.issues:              # các món khác đang chờ cũng coi như xong
            if other.status == IssueStatus.OPEN.value:
                other.status = IssueStatus.RESOLVED.value
                other.resolution = IssueResolution.CANCEL_ORDER.value
                other.resolved_by = user["id"]
                other.resolved_at = now
        change_status(
            order, S.CANCELLED, user["id"],
            f"Khách hủy đơn vì hết {issue.item_name}{extra}, {settle_text(order.settle_amount)}",
        )
    else:
        if payload.action == IssueResolution.SWAP.value:
            wanted = merge_lines(payload.replacements, payload.replacement_item_id, missing)
            names, new_prep = swap_items(order, line, missing, wanted)
            issue.replacement_item_id = next(iter(wanted))
            issue.replacement_name = names[:400]
            what = f"đổi {missing}× {issue.item_name} sang {names}"
        else:  # DROP
            if len(order.items) == 1 and missing >= line.quantity:
                raise HTTPException(
                    status_code=409, detail="Đơn chỉ còn món này: chọn đổi món hoặc hủy đơn"
                )
            take_out(order, line, missing)
            what = f"bỏ {missing}× {issue.item_name}"
            new_prep = 0

        recompute_totals(db, order)
        issue.price_diff = order.total_amount - old_total
        order.settle_amount = order.total_amount - paid
        # Bếp đang làm dở: món mới bắt đầu làm từ bây giờ, giờ hẹn xong lùi lại nếu cần
        if order.status == S.PREPARING.value and new_prep and order.estimated_ready_at:
            start_new = now + timedelta(minutes=new_prep + PACKING_MINUTES)
            current = order.estimated_ready_at
            if current.tzinfo is None:
                current = current.replace(tzinfo=timezone.utc)
            order.estimated_ready_at = max(current, start_new)
        log_note(
            order, user["id"],
            f"Trạm 1 gọi khách: {what}{extra}, {settle_text(issue.price_diff)}",
        )

    issue.status = IssueStatus.RESOLVED.value
    issue.resolution = payload.action
    issue.resolved_by = user["id"]
    issue.resolved_at = now
    refresh_kitchen(db, order.station_id)
    db.commit()
    db.refresh(order)
    return order


# ---------- Bếp: đã xem đơn bị sửa ----------
@router.post("/{order_id}/issues/ack", response_model=OrderOut)
def acknowledge_changes(
    order_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(require_roles("KITCHEN", "MANAGER")),
):
    order = get_order_or_404(db, order_id, lock=True)
    ensure_station(user, order)
    now = datetime.now(timezone.utc)
    for issue in order.issues:
        if issue.status == IssueStatus.RESOLVED.value and issue.kitchen_seen_at is None:
            issue.kitchen_seen_at = now
    db.commit()
    db.refresh(order)
    return order


# ---------- Trạm 2: đơn bị hủy cần trả lại tiền ----------
@router.get("/station/refunds", response_model=list[OrderOut])
def pending_refunds(
    station_id: int | None = Query(default=None, description="Không dùng: luôn lấy cửa hàng trong token"),
    db: Session = Depends(get_db),
    user: dict = Depends(require_roles("DELIVERY", "MANAGER")),
):
    station_id = station_of(user, station_id)
    stmt = select(Order).where(
        Order.status == S.CANCELLED.value,
        Order.settle_amount != 0,
        Order.settled_at.is_(None),
    )
    if station_id is not None:
        stmt = stmt.where(Order.station_id == station_id)
    return db.scalars(stmt.order_by(Order.updated_at.asc(), Order.id.asc())).all()


@router.post("/{order_id}/settle", response_model=OrderOut)
def settle_cancelled(
    order_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(require_roles("DELIVERY", "MANAGER")),
):
    """Trạm 2 đã trả lại tiền cho đơn bị hủy vì hết món.

    Đơn được giao bình thường thì phần chênh lệch được ghi nhận lúc bấm "Đã giao".
    """
    order = get_order_or_404(db, order_id, lock=True)
    ensure_station(user, order)
    if order.status != S.CANCELLED.value or not order.settle_pending:
        raise HTTPException(status_code=409, detail="Đơn này không có tiền cần trả lại")
    order.settled_at = datetime.now(timezone.utc)
    log_note(order, user["id"], f"Trạm 2 đã trả lại {money(order.settle_amount)} tiền mặt")
    db.commit()
    db.refresh(order)
    return order


# ---------- Trạm 1: đổi / bỏ món của đơn CHƯA thanh toán (UC13) ----------
@router.post("/{order_id}/edit-item", response_model=OrderOut)
def edit_unpaid_item(
    order_id: int,
    payload: UnpaidItemEdit,
    db: Session = Depends(get_db),
    user: dict = Depends(require_roles("STAFF", "MANAGER")),
):
    """Khách ở trạm 1, món trong đơn đang hết (hoặc khách muốn đổi): trạm 1 đổi / bỏ món
    trước khi thu tiền. Đơn chưa trả tiền nên chỉ tính lại tổng tiền, không có chênh lệch.

    replacements rỗng = bỏ món đó (đơn phải còn món khác).
    """
    order = get_order_or_404(db, order_id)
    ensure_station(user, order)
    # Đang trả ZaloPay: hỏi ZaloPay trước, khách có thể vừa trả xong theo số tiền cũ
    if order.payment_method == "ZALOPAY" and order.status in (
        S.AWAITING_PAYMENT.value,
        S.PENDING_PAYMENT.value,
    ):
        payment_client.is_paid(order.id, sync=True)
        db.expire_all()
    order = get_order_or_404(db, order_id, lock=True)
    if order.status not in UNPAID_STATUSES:
        raise HTTPException(
            status_code=409,
            detail="Đơn đã thanh toán (hoặc đã hủy) nên không sửa ở đây được nữa",
        )

    line = next((i for i in order.items if i.menu_item_id == payload.menu_item_id), None)
    if line is None:
        raise HTTPException(status_code=400, detail="Món này không có trong đơn")
    old_total = order.total_amount
    qty = line.quantity
    if payload.replacements:
        wanted = merge_lines(payload.replacements, None, qty)
        names, _ = swap_items(order, line, qty, wanted)
        what = f"đổi {qty}× {line.item_name} sang {names}"
    else:
        if len(order.items) == 1:
            raise HTTPException(
                status_code=409, detail="Đơn chỉ có món này: đổi sang món khác hoặc hủy đơn"
            )
        take_out(order, line, qty)
        what = f"bỏ {qty}× {line.item_name}"

    recompute_totals(db, order)
    extra = f" ({payload.note})" if payload.note else ""
    who = "Quản lý cửa hàng" if user["role"] == "MANAGER" else "Trạm 1"
    log_note(
        order, user["id"],
        f"{who} sửa đơn theo yêu cầu khách: {what}{extra}, "
        f"tổng tiền {money(old_total)} → {money(order.total_amount)}",
    )
    db.commit()
    db.refresh(order)
    return order
