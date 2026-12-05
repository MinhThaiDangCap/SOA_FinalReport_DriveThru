"""Hàng đợi bếp và ước lượng giờ món xong.

Cách tính (cố ý giữ đơn giản, không tự học từ dữ liệu cũ):
- Mỗi món có số phút làm cố định (prep_minutes, admin đặt bên menu-service).
- Thời gian làm 1 đơn = thời gian của món lâu nhất trong đơn + PACKING_MINUTES (2 phút)
  để dán phiếu, đóng túi (các món làm song song, ví dụ 1 gà 7 phút + 3 kem 3 phút = 7 + 2 = 9 phút).

Thứ tự bếp làm (chỉ các đơn ĐÃ TRẢ TIỀN ở trạm 1, tức khách đang chờ ở bãi):
1. Đơn đang làm (PREPARING) giữ nguyên chỗ.
2. Đơn đã chờ quá AGING_MINUTES kể từ lúc vào bếp: lên trước, ai vào trước làm trước,
   để đơn lâu không bị đơn nhanh chen mãi.
3. Còn lại: đơn làm NHANH trước (ít phút hơn), bằng nhau thì ai vào trước làm trước.
   Đơn nhanh xong sớm thì xe rời bãi sớm, thời gian chờ trung bình của khách giảm.

Giờ hẹn xong của một đơn CHỈ có khi bếp bấm "Bắt đầu làm": giờ bắt đầu + số phút của đơn.
Đơn đã trả tiền nhưng bếp chưa làm thì chưa có giờ hẹn (khách thấy "đang chờ tới lượt"),
vì bếp tự chọn đơn để làm nên đoán trước giờ xong sẽ dễ sai và làm khách hiểu lầm.

Thời gian chờ ở trang chủ (đơn mới vào lúc này chờ bao lâu) chỉ là ước lượng: giả sử bếp
làm ASSUMED_PARALLEL_ORDERS đơn cùng lúc (cố định trong code, không phải giới hạn thật của bếp),
xếp lần lượt các đơn vào các "chỗ" đó, đơn nào cũng lấy chỗ trống sớm nhất.
"""

import heapq
import math
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models import Order, OrderStatus

DEFAULT_PREP_MINUTES = 3      # món không rõ số phút
ASSUMED_PARALLEL_ORDERS = 2   # chỉ để ước lượng thời gian chờ ở trang chủ
PACKING_MINUTES = 2           # mỗi đơn: dán phiếu mã đơn, đóng túi, đặt ra cửa sổ trạm 2
TYPICAL_ORDER_MINUTES = 5 + PACKING_MINUTES  # đơn "điển hình" (burger 5 phút), dùng cho thời gian chờ ở trang chủ
AGING_MINUTES = 10            # chờ quá lâu thì được đẩy lên đầu hàng bếp

# Các đơn bếp còn phải làm (READY trở đi thì bếp đã xong)
KITCHEN_STATUSES = [OrderStatus.CONFIRMED.value, OrderStatus.PREPARING.value]


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime) -> datetime:
    """SQLite trả datetime không có múi giờ: coi là UTC."""
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def order_prep_minutes(items: list[tuple[int, int]]) -> int:
    """items: [(prep_minutes của món, số lượng)]. Số phút làm cả đơn = món lâu nhất + 2 phút đóng gói.

    Các món được làm song song nên số lượng không cộng thêm thời gian.
    """
    if not items:
        return 0
    return max(prep for prep, _ in items) + PACKING_MINUTES


def _prep(order: Order) -> int:
    # Đơn tạo trước khi có tính năng này chưa có prep_minutes: coi như đơn điển hình
    return order.prep_minutes or TYPICAL_ORDER_MINUTES


def _entered_kitchen(order: Order) -> datetime:
    return _aware(order.confirmed_at or order.created_at or now_utc())


def waited_minutes(order: Order, now: datetime) -> float:
    return (now - _entered_kitchen(order)).total_seconds() / 60


def remaining_minutes(order: Order, now: datetime) -> float:
    """Số phút bếp còn phải làm cho đơn đang làm dở."""
    if order.estimated_ready_at is None:
        return _prep(order)
    return max((_aware(order.estimated_ready_at) - now).total_seconds() / 60, 0)


def kitchen_order(orders: list[Order], now: datetime) -> list[Order]:
    """Sắp các đơn trong bếp theo thứ tự ưu tiên (xem đầu file)."""
    preparing = sorted(
        (o for o in orders if o.status == OrderStatus.PREPARING.value),
        key=lambda o: (remaining_minutes(o, now), o.id),
    )

    def key(o: Order):
        if waited_minutes(o, now) >= AGING_MINUTES:
            return (0, _entered_kitchen(o), o.id)          # chờ lâu: ai vào trước làm trước
        return (1, _prep(o), _entered_kitchen(o), o.id)    # còn lại: đơn nhanh trước

    waiting = sorted((o for o in orders if o.status == OrderStatus.CONFIRMED.value), key=key)
    return preparing + waiting


def schedule(orders: list[Order], capacity: int, now: datetime) -> tuple[dict[int, float], list[float]]:
    """Xếp các đơn CONFIRMED vào bếp theo thứ tự ưu tiên.

    Trả về ({order_id: số phút nữa thì xong}, [phút nữa thì từng chỗ của bếp rảnh]).
    """
    ordered = kitchen_order(orders, now)
    slots = [remaining_minutes(o, now) for o in ordered if o.status == OrderStatus.PREPARING.value]
    slots += [0.0] * max(capacity - len(slots), 0)
    heapq.heapify(slots)

    finish: dict[int, float] = {}
    for o in ordered:
        if o.status != OrderStatus.CONFIRMED.value:
            continue
        start = heapq.heappop(slots)       # chỗ trống sớm nhất của bếp
        finish[o.id] = start + _prep(o)
        heapq.heappush(slots, finish[o.id])
    return finish, sorted(slots)


def lock_station(db: Session, station_id: int) -> None:
    """Khóa hàng đợi bếp của một chi nhánh đến hết transaction (PostgreSQL).

    Nhiều đơn vào bếp cùng lúc (giờ trưa) sẽ lần lượt được xếp, không đơn nào bị tính
    giờ dự kiến mà "không thấy" đơn kia. SQLite (test) chạy tuần tự nên không cần.
    """
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": 70000 + station_id})


def kitchen_orders(db: Session, station_id: int) -> list[Order]:
    return list(
        db.scalars(
            select(Order).where(
                Order.station_id == station_id, Order.status.in_(KITCHEN_STATUSES)
            )
        )
    )


def recompute_station(db: Session, station_id: int) -> list[Order]:
    """Trả về hàng đợi bếp của chi nhánh theo thứ tự ưu tiên. Không commit.

    Đơn bếp chưa bắt đầu làm không có giờ hẹn xong (xóa giờ cũ nếu database còn giữ);
    đơn đang làm giữ giờ đã đặt lúc bếp bấm "Bắt đầu làm".
    """
    now = now_utc()
    orders = kitchen_orders(db, station_id)
    for o in orders:
        if o.status == OrderStatus.CONFIRMED.value and o.estimated_ready_at is not None:
            o.estimated_ready_at = None
    return kitchen_order(orders, now)


def start_preparing(order: Order) -> None:
    """Bếp bấm "Bắt đầu làm": lúc này mới có giờ hẹn xong = bây giờ + số phút của đơn."""
    order.estimated_ready_at = now_utc() + timedelta(minutes=_prep(order))


def wait_minutes_for_new_order(db: Session, station_id: int) -> int:
    """Một đơn mới vào bếp lúc này phải chờ bao lâu mới bắt đầu được làm (trang chủ)."""
    _, slots = schedule(kitchen_orders(db, station_id), ASSUMED_PARALLEL_ORDERS, now_utc())
    return math.ceil(slots[0]) if slots else 0
