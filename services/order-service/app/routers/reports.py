"""Báo cáo cho quản lý cửa hàng (mod) / admin: đơn trễ của bếp, gồm 2 loại.

Mod thấy từng đơn trễ của cửa hàng mình. Admin quản lý cả chuỗi chỉ thấy số liệu tổng
(toàn chuỗi và theo từng cửa hàng), không thấy chi tiết từng đơn.

"Nhận làm trễ" = từ lúc đơn vào bếp (đã trả tiền ở trạm 1) tới lúc bếp bấm "Bắt đầu làm"
mất từ threshold_minutes phút trở lên (mặc định AGING_MINUTES = 10, cùng mốc bếp thấy đơn tô đỏ).
Đơn vẫn chưa được nhận mà đã chờ quá ngưỡng cũng tính là trễ.

"Làm quá giờ hẹn" = bếp đã bấm "Bắt đầu làm" (lúc đó hệ thống hẹn giờ xong với khách) nhưng
bấm "Món đã xong" muộn hơn giờ hẹn đó (từ OVERRUN_MIN_MINUTES phút trở lên). Đơn đang làm mà
đã qua giờ hẹn cũng tính, số phút trễ tính tới bây giờ.

Không cần bảng mới: mọi mốc thời gian lấy từ orders + order_status_history,
vốn đã ghi lại mỗi lần đơn đổi trạng thái kèm người bấm.
"""

from datetime import date, datetime, time, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.estimate import AGING_MINUTES, now_utc
from app.models import Order, OrderStatus
from app.pickup import VN_TZ, vn_today
from app.schemas import LateStartReport, LateStartRow, LateStartStation, OverrunRow
from app.security import require_roles

router = APIRouter(prefix="/api/orders/reports", tags=["reports"])

S = OrderStatus
MAX_DAYS = 92
OVERRUN_MIN_MINUTES = 1   # trễ dưới 1 phút (bấm nút chậm vài giây) thì không tính


def _utc(dt: datetime | None) -> datetime | None:
    """SQLite trả datetime không có múi giờ: coi là UTC."""
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _first(order: Order, status: str):
    return next((h for h in order.history if h.to_status == status), None)


@router.get("/late-starts", response_model=LateStartReport)
def late_starts(
    date_from: date | None = Query(default=None, description="Từ ngày (giờ VN), mặc định hôm nay"),
    date_to: date | None = Query(default=None, description="Đến hết ngày (giờ VN), mặc định = date_from"),
    station_id: int | None = Query(default=None, description="Chỉ admin dùng: lọc một cửa hàng"),
    threshold: int = Query(default=AGING_MINUTES, ge=1, le=120, description="Chờ từ bấy nhiêu phút là trễ"),
    db: Session = Depends(get_db),
    user: dict = Depends(require_roles("MANAGER", "ADMIN")),
):
    """Mod xem từng đơn trễ ở cửa hàng mình; admin chỉ xem số liệu tổng mọi cửa hàng."""
    if user["role"] == "MANAGER":
        if user["station_id"] is None:
            raise HTTPException(status_code=403, detail="Tài khoản chưa được gán cửa hàng")
        station_id = user["station_id"]
    date_from = date_from or vn_today()
    date_to = date_to or date_from
    if date_to < date_from:
        raise HTTPException(status_code=400, detail="Ngày kết thúc phải sau ngày bắt đầu")
    if (date_to - date_from).days >= MAX_DAYS:
        raise HTTPException(status_code=400, detail=f"Chỉ xem tối đa {MAX_DAYS} ngày một lần")

    # Ngày theo giờ VN, đổi sang UTC để so sánh đúng cả với SQLite (lưu giờ UTC không múi giờ)
    start = datetime.combine(date_from, time.min, tzinfo=VN_TZ).astimezone(timezone.utc)
    end = datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=VN_TZ).astimezone(timezone.utc)
    stmt = (
        select(Order)
        .where(Order.confirmed_at.is_not(None), Order.confirmed_at >= start, Order.confirmed_at < end)
        .options(selectinload(Order.items), selectinload(Order.history))
    )
    if station_id is not None:
        stmt = stmt.where(Order.station_id == station_id)
    orders = db.scalars(stmt).all()

    now = now_utc()
    rows: list[LateStartRow] = []
    started_waits: list[float] = []
    waits_by_order: dict[Order, float] = {}
    overruns: list[OverrunRow] = []
    for o in orders:
        confirmed = _utc(o.confirmed_at)
        started = _first(o, S.PREPARING.value)
        started_at = _utc(started.changed_at) if started else None
        if started_at is None and o.status != S.CONFIRMED.value:
            continue  # đơn cũ không có lịch sử bắt đầu làm: bỏ qua
        wait = ((started_at or now) - confirmed).total_seconds() / 60
        if started_at is not None:
            started_waits.append(wait)
            waits_by_order[o] = wait
            row = _overrun(o, started_at, now)
            if row is not None:
                overruns.append(row)
        if wait < threshold:
            continue
        ready = _first(o, S.READY.value)
        done = _first(o, S.COMPLETED.value)
        ready_at = _utc(ready.changed_at) if ready else None
        eta = _utc(o.estimated_ready_at)
        rows.append(
            LateStartRow(
                order_id=o.id,
                station_id=o.station_id,
                pickup_code=o.pickup_code,
                license_plate=o.license_plate,
                items=[f"{i.quantity} × {i.item_name}" for i in o.items],
                payment_method=o.payment_method,
                total_amount=o.total_amount,
                status=o.status,
                prep_minutes=o.prep_minutes,
                confirmed_at=confirmed,
                started_at=started_at,
                started_by=started.changed_by if started else None,
                wait_minutes=round(wait),
                estimated_ready_at=eta,
                ready_at=ready_at,
                completed_at=_utc(done.changed_at) if done else None,
                finished_late=(ready_at > eta) if ready_at and eta else None,
                still_waiting=started_at is None,
            )
        )

    rows.sort(key=lambda r: (-r.wait_minutes, r.order_id))
    overruns.sort(key=lambda r: (-r.overrun_minutes, r.order_id))
    total = _summary(orders, rows, started_waits, overruns)
    per_station = []
    for sid in sorted({o.station_id for o in orders}):
        s_orders = [o for o in orders if o.station_id == sid]
        s_rows = [r for r in rows if r.station_id == sid]
        s_waits = [w for o, w in waits_by_order.items() if o.station_id == sid]
        s_over = [r for r in overruns if r.station_id == sid]
        per_station.append(LateStartStation(station_id=sid, **_summary(s_orders, s_rows, s_waits, s_over)))
    return LateStartReport(
        date_from=date_from,
        date_to=date_to,
        threshold_minutes=threshold,
        **total,
        stations=per_station,
        # Admin chỉ thấy số liệu tổng, không thấy từng đơn (hành trình khách, trạm 1, bếp, trạm 2)
        rows=[] if user["role"] == "ADMIN" else rows,
        overrun_rows=[] if user["role"] == "ADMIN" else overruns,
    )


def _overrun(o: Order, started_at: datetime, now: datetime) -> OverrunRow | None:
    """Đơn đã bắt đầu làm: xong (hoặc tới giờ này vẫn chưa xong) muộn hơn giờ hẹn thì trả về một dòng."""
    eta = _utc(o.estimated_ready_at)
    if eta is None:
        return None
    ready = _first(o, S.READY.value)
    ready_at = _utc(ready.changed_at) if ready else None
    if ready_at is None and o.status != S.PREPARING.value:
        return None  # đơn bị hủy giữa chừng: không tính
    late = ((ready_at or now) - eta).total_seconds() / 60
    if late < OVERRUN_MIN_MINUTES:
        return None
    return OverrunRow(
        order_id=o.id,
        station_id=o.station_id,
        pickup_code=o.pickup_code,
        license_plate=o.license_plate,
        items=[f"{i.quantity} × {i.item_name}" for i in o.items],
        prep_minutes=o.prep_minutes,
        started_at=started_at,
        estimated_ready_at=eta,
        ready_at=ready_at,
        overrun_minutes=round(late),
        still_cooking=ready_at is None,
    )


def _summary(
    orders: list[Order], rows: list[LateStartRow], started_waits: list[float], overruns: list[OverrunRow]
) -> dict:
    kitchen_orders = len(started_waits) + sum(1 for o in orders if o.status == S.CONFIRMED.value)
    all_waits = started_waits + [r.wait_minutes for r in rows if r.still_waiting]
    return {
        "kitchen_orders": kitchen_orders,
        "late_orders": len(rows),
        "waiting_late_now": sum(1 for r in rows if r.still_waiting),
        "late_rate": round(len(rows) / kitchen_orders, 4) if kitchen_orders else 0.0,
        "avg_wait_minutes": round(sum(started_waits) / len(started_waits), 1) if started_waits else 0.0,
        "max_wait_minutes": round(max(all_waits)) if all_waits else 0,
        # Làm quá giờ hẹn: tính trên các đơn bếp đã bắt đầu làm
        "started_orders": len(started_waits),
        "overrun_orders": len(overruns),
        "cooking_overrun_now": sum(1 for r in overruns if r.still_cooking),
        "overrun_rate": round(len(overruns) / len(started_waits), 4) if started_waits else 0.0,
        "avg_overrun_minutes": round(sum(r.overrun_minutes for r in overruns) / len(overruns), 1) if overruns else 0.0,
        "max_overrun_minutes": max((r.overrun_minutes for r in overruns), default=0),
    }
