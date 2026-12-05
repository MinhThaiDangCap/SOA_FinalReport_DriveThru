import enum
from datetime import date, datetime, timezone

from sqlalchemy import Date, DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class OrderStatus(str, enum.Enum):
    # Luồng 2 trạm:
    # HOLD (đặt trên web, có mã, chưa trả tiền, bếp chưa thấy)
    # -> AWAITING_PAYMENT (trạm 1 đã tiếp nhận đơn, khách đang trả tiền mặt / ZaloPay)
    # -> CONFIRMED (đã trả tiền, vào hàng đợi bếp) -> PREPARING -> READY (mời ra trạm 2)
    # -> COMPLETED (trạm 2 đã giao). Đơn chưa trả tiền có thể CANCELLED.
    HOLD = "HOLD"
    AWAITING_PAYMENT = "AWAITING_PAYMENT"
    CONFIRMED = "CONFIRMED"
    PREPARING = "PREPARING"
    READY = "READY"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"
    # Hai trạng thái của cách làm cũ (trả ZaloPay ngay khi đặt, khách báo "đã đến"),
    # giữ lại để đọc được đơn cũ trong database
    PENDING_PAYMENT = "PENDING_PAYMENT"
    ARRIVED = "ARRIVED"


class Order(Base):
    __tablename__ = "orders"
    # Mã nhận món không trùng trong ngày tại cùng chi nhánh
    __table_args__ = (
        UniqueConstraint("station_id", "pickup_date", "pickup_code", name="uq_orders_pickup"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(index=True)  # users.id bên auth_db
    station_id: Mapped[int] = mapped_column(index=True)   # stations.id bên menu_db
    license_plate: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(
        String(20), default=OrderStatus.HOLD.value, index=True
    )
    # ZALOPAY | CASH, khách chọn khi đã tới trạm 1 (đơn đang treo thì chưa có)
    payment_method: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # Mã 4 số khách đọc ở trạm 1 và trạm 2
    pickup_code: Mapped[str | None] = mapped_column(String(4), nullable=True, index=True)
    pickup_date: Mapped[date | None] = mapped_column(Date, nullable=True)  # ngày theo giờ VN
    contact_phone: Mapped[str | None] = mapped_column(String(15), nullable=True)
    # Khách hẹn tới trạm 1 lúc nào; quá hold_expires_at thì nhân viên được hủy đơn
    expected_arrival_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    hold_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    checked_in_at: Mapped[datetime | None] = mapped_column(  # trạm 1 tiếp nhận đơn
        DateTime(timezone=True), nullable=True
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(   # đã trả tiền, vào bếp
        DateTime(timezone=True), nullable=True
    )
    subtotal: Mapped[int] = mapped_column(default=0)          # VND, số nguyên
    discount_amount: Mapped[int] = mapped_column(default=0)
    total_amount: Mapped[int] = mapped_column(default=0)
    coupon_code: Mapped[str | None] = mapped_column(String(30), nullable=True)
    # Số phút bếp cần để làm cả đơn (xem app/estimate.py)
    prep_minutes: Mapped[int] = mapped_column(default=0, server_default="0")
    # Giờ dự kiến món xong, tính lại khi đơn vào hàng đợi và khi bếp bắt đầu làm
    estimated_ready_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Sửa đơn đã thanh toán do bếp không làm được món (xem OrderIssue):
    # > 0: trạm 2 thu thêm tiền mặt, < 0: trạm 2 trả lại tiền mặt. settled_at: đã thu / trả xong
    settle_amount: Mapped[int] = mapped_column(default=0, server_default="0")
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Cách làm cũ: lúc khách bấm "Tôi đã đến" (đơn mới không dùng)
    arrived_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    items: Mapped[list["OrderItem"]] = relationship(
        back_populates="order", cascade="all, delete-orphan"
    )
    history: Mapped[list["OrderStatusHistory"]] = relationship(
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="OrderStatusHistory.id",
    )
    issues: Mapped[list["OrderIssue"]] = relationship(
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="OrderIssue.id",
    )

    @property
    def open_issue_count(self) -> int:
        return sum(1 for i in self.issues if i.status == IssueStatus.OPEN.value)

    @property
    def unseen_change_count(self) -> int:
        """Số lần sửa đơn bếp chưa bấm "Đã xem thay đổi"."""
        return sum(
            1 for i in self.issues
            if i.status == IssueStatus.RESOLVED.value and i.kitchen_seen_at is None
        )

    @property
    def settle_pending(self) -> bool:
        return self.settle_amount != 0 and self.settled_at is None

    @property
    def is_overdue(self) -> bool:
        """Đơn đang treo đã quá hạn giữ: trạm 1 tô đỏ, nhân viên được hủy (không tự hủy)."""
        if self.status != OrderStatus.HOLD.value or self.hold_expires_at is None:
            return False
        exp = self.hold_expires_at
        if exp.tzinfo is None:  # SQLite trả datetime không có múi giờ
            exp = exp.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) > exp


class OrderItem(Base):
    __tablename__ = "order_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    menu_item_id: Mapped[int]            # menu_items.id bên menu_db
    item_name: Mapped[str] = mapped_column(String(100))  # snapshot tên
    unit_price: Mapped[int]                               # snapshot giá
    quantity: Mapped[int]
    prep_minutes: Mapped[int] = mapped_column(default=3, server_default="3")  # snapshot

    order: Mapped["Order"] = relationship(back_populates="items")


class IssueStatus(str, enum.Enum):
    OPEN = "OPEN"          # bếp vừa báo, chờ trạm 1 gọi khách
    RESOLVED = "RESOLVED"  # trạm 1 đã ghi lựa chọn của khách


class IssueResolution(str, enum.Enum):
    SWAP = "SWAP"                  # đổi sang món khác
    DROP = "DROP"                  # bỏ món, trả lại tiền món đó
    CANCEL_ORDER = "CANCEL_ORDER"  # hủy cả đơn, trả lại toàn bộ tiền


class OrderIssue(Base):
    """Bếp không làm được một món trong đơn ĐÃ THANH TOÁN (hết nguyên liệu, hỏng...).

    Bếp báo -> trạm 1 gọi khách -> trạm 1 ghi lựa chọn (đổi món / bỏ món / hủy đơn)
    -> bếp xem thay đổi -> trạm 2 thu thêm / trả lại phần chênh lệch bằng tiền mặt.
    """

    __tablename__ = "order_issues"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    menu_item_id: Mapped[int]                       # món bếp không làm được
    item_name: Mapped[str] = mapped_column(String(100))
    quantity: Mapped[int]
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    status: Mapped[str] = mapped_column(String(10), default=IssueStatus.OPEN.value, index=True)
    reported_by: Mapped[int | None] = mapped_column(nullable=True)   # tài khoản bếp
    reported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    resolution: Mapped[str | None] = mapped_column(String(15), nullable=True)
    replacement_item_id: Mapped[int | None] = mapped_column(nullable=True)
    replacement_name: Mapped[str | None] = mapped_column(String(400), nullable=True)  # "1× Gà rán, 2× Kem"
    price_diff: Mapped[int] = mapped_column(default=0)  # tiền đơn thay đổi (+ thu thêm, - trả lại)
    resolved_by: Mapped[int | None] = mapped_column(nullable=True)   # nhân viên trạm 1
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    kitchen_seen_at: Mapped[datetime | None] = mapped_column(  # bếp bấm "Đã xem thay đổi"
        DateTime(timezone=True), nullable=True
    )

    order: Mapped["Order"] = relationship(back_populates="issues")


class OrderStatusHistory(Base):
    __tablename__ = "order_status_history"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    from_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    to_status: Mapped[str] = mapped_column(String(20))
    changed_by: Mapped[int | None] = mapped_column(nullable=True)  # users.id hoặc NULL nếu hệ thống
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    order: Mapped["Order"] = relationship(back_populates="history")


class Coupon(Base):
    __tablename__ = "coupons"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(30), unique=True, index=True)
    discount_type: Mapped[str] = mapped_column(String(10))  # PERCENT | FIXED
    discount_value: Mapped[int]
    valid_from: Mapped[date]
    valid_to: Mapped[date]
    is_active: Mapped[bool] = mapped_column(default=True)  # admin tắt cho cả chuỗi

    # Cửa hàng mà quản lý (mod) đã tắt mã này; không có dòng = mã dùng được ở cửa hàng đó
    station_offs: Mapped[list["CouponStationOff"]] = relationship(
        back_populates="coupon", cascade="all, delete-orphan", lazy="selectin"
    )

    @property
    def disabled_station_ids(self) -> list[int]:
        return sorted(off.station_id for off in self.station_offs)


class CouponStationOff(Base):
    """Mã giảm giá bị tắt ở một cửa hàng (quản lý cửa hàng bật / tắt, admin tạo / xóa mã)."""

    __tablename__ = "coupon_station_off"
    __table_args__ = (UniqueConstraint("coupon_id", "station_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    coupon_id: Mapped[int] = mapped_column(
        ForeignKey("coupons.id", ondelete="CASCADE"), index=True
    )
    station_id: Mapped[int] = mapped_column(index=True)  # stations.id bên menu_db
    changed_by: Mapped[int | None] = mapped_column(nullable=True)
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    coupon: Mapped[Coupon] = relationship(back_populates="station_offs")