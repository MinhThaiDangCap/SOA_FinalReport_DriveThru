from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


# ---------- Request ----------
class OrderItemIn(BaseModel):
    menu_item_id: int = Field(gt=0)
    quantity: int = Field(ge=1, le=20)


class OrderCreate(BaseModel):
    """Đặt trước trên web: chưa trả tiền, khách trả ở trạm 1 (tiền mặt hoặc ZaloPay)."""
    station_id: int = Field(gt=0)
    license_plate: str = Field(min_length=4, max_length=15)
    contact_phone: str = Field(pattern=r"^0\d{9}$", description="Số điện thoại 10 số")
    # Khách sẽ tới trạm 1 trong bao nhiêu phút; đơn được giữ thêm 10 phút du di
    arrival_minutes: Literal[15, 30, 45] = 30
    coupon_code: str | None = Field(default=None, max_length=30)
    items: list[OrderItemIn] = Field(min_length=1)

    @field_validator("license_plate")
    @classmethod
    def normalize_plate(cls, v: str) -> str:
        return v.strip().upper()

    @field_validator("coupon_code")
    @classmethod
    def normalize_coupon(cls, v: str | None) -> str | None:
        v = v.strip().upper() if v else None
        return v or None


class CheckIn(BaseModel):
    """Trạm 1 tiếp nhận đơn: khách chọn trả tiền mặt hay ZaloPay ngay tại trạm.

    Gọi lại khi đơn đang chờ thanh toán để đổi cách trả (ví dụ ZaloPay lỗi, trả tiền mặt).
    """
    payment_method: Literal["ZALOPAY", "CASH"]


class PlateUpdate(BaseModel):
    license_plate: str = Field(min_length=4, max_length=15)

    @field_validator("license_plate")
    @classmethod
    def normalize_plate(cls, v: str) -> str:
        return v.strip().upper()


# ---------- Response ----------
class OrderItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    menu_item_id: int
    item_name: str
    unit_price: int
    quantity: int
    prep_minutes: int = 3


class StatusHistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    from_status: str | None
    to_status: str
    changed_by: int | None
    note: str | None
    changed_at: datetime


class OrderIssueOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    menu_item_id: int
    item_name: str
    quantity: int
    note: str | None
    status: str                       # OPEN | RESOLVED
    reported_at: datetime
    resolution: str | None            # SWAP | DROP | CANCEL_ORDER
    replacement_item_id: int | None
    replacement_name: str | None
    price_diff: int                   # + thu thêm, - trả lại
    resolved_at: datetime | None
    kitchen_seen_at: datetime | None


class OrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    customer_id: int
    station_id: int
    license_plate: str
    status: str
    payment_method: str | None = None   # chọn ở trạm 1
    pickup_code: str | None = None      # mã 4 số khách đọc ở trạm 1 và trạm 2
    contact_phone: str | None = None
    subtotal: int
    discount_amount: int
    total_amount: int
    coupon_code: str | None
    expected_arrival_at: datetime | None = None  # giờ khách hẹn tới trạm 1
    hold_expires_at: datetime | None = None      # quá giờ này nhân viên được hủy đơn treo
    is_overdue: bool = False
    checked_in_at: datetime | None = None        # trạm 1 tiếp nhận đơn
    confirmed_at: datetime | None = None         # đã trả tiền, vào bếp
    arrived_at: datetime | None = None           # cách làm cũ, đơn mới không dùng
    prep_minutes: int = 0               # số phút bếp cần để làm cả đơn
    estimated_ready_at: datetime | None = None  # giờ dự kiến món xong
    created_at: datetime
    items: list[OrderItemOut]
    history: list[StatusHistoryOut]
    # Bếp không làm được món (xem OrderIssue)
    issues: list[OrderIssueOut] = []
    open_issue_count: int = 0         # còn món chờ trạm 1 gọi khách
    unseen_change_count: int = 0      # đơn đã sửa, bếp chưa bấm "Đã xem thay đổi"
    settle_amount: int = 0            # + trạm 2 thu thêm, - trạm 2 trả lại (tiền mặt)
    settled_at: datetime | None = None
    settle_pending: bool = False


class IssueCreate(BaseModel):
    """Bếp báo không làm được một món trong đơn đã thanh toán."""
    menu_item_id: int = Field(gt=0)
    note: str = Field(max_length=200)     # lý do, bắt buộc (trạm 1 đọc cho khách nghe)
    can_make: int = Field(default=0, ge=0)  # còn làm được mấy phần (0 = không làm được phần nào)

    @field_validator("note")
    @classmethod
    def note_required(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 2:
            raise ValueError("Nhập lý do không làm được món")
        return v


class ReplacementLine(BaseModel):
    menu_item_id: int = Field(gt=0)
    quantity: int = Field(ge=1, le=20)


class IssueResolve(BaseModel):
    """Trạm 1 gọi khách xong, ghi lại khách chọn gì.

    SWAP: món hết được thay bằng một hoặc nhiều món, mỗi món số lượng riêng (`replacements`).
    `replacement_item_id` (kiểu cũ) = đổi sang đúng 1 món, giữ nguyên số lượng.
    """
    action: Literal["SWAP", "DROP", "CANCEL_ORDER"]
    replacements: list[ReplacementLine] | None = Field(default=None, max_length=10)
    replacement_item_id: int | None = Field(default=None, gt=0)
    note: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def check_swap(self):
        if self.action == "SWAP" and not self.replacements and self.replacement_item_id is None:
            raise ValueError("Đổi món cần chọn món thay thế")
        return self
    
class UnpaidItemEdit(BaseModel):
    """Trạm 1 sửa món của đơn chưa thanh toán: đổi sang các món khác, hoặc bỏ (replacements rỗng)."""
    menu_item_id: int = Field(gt=0)
    replacements: list[ReplacementLine] = Field(default_factory=list, max_length=10)
    note: str | None = Field(default=None, max_length=200)


class StatusUpdate(BaseModel):
    # Bếp: PREPARING, READY. Trạm 2: COMPLETED.
    # AWAITING_PAYMENT do trạm 1 (check-in), CONFIRMED do payment-service báo đã trả tiền.
    status: Literal["PREPARING", "READY", "COMPLETED"]
    note: str | None = Field(default=None, max_length=200)


class StationOrderStats(BaseModel):
    station_id: int
    total_orders: int
    active_orders: int        # đang trong hàng đợi
    completed_orders: int
    cancelled_orders: int
    revenue: int              # tổng tiền các đơn đã hoàn thành (VND)
    today_orders: int
    today_revenue: int


class StationQueue(BaseModel):
    station_id: int
    queue_count: int          # số đơn đã trả tiền, bếp chưa làm xong


class InternalOrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    customer_id: int
    station_id: int
    status: str
    payment_method: str | None = None
    total_amount: int


class PaymentConfirmIn(BaseModel):
    transaction_ref: str | None = Field(default=None, max_length=100)
    # Cách khách đã trả thật sự (payment-service biết rõ); None ở phiên bản cũ
    method: Literal["ZALOPAY", "CASH"] | None = None
    # Số tiền khách thật sự trả (giao dịch tạo trước khi trạm 1 sửa đơn có thể là số cũ)
    amount: int | None = Field(default=None, ge=0)


    # ---------- Mã giảm giá ----------
class CouponCreate(BaseModel):
    code: str = Field(min_length=3, max_length=30, pattern=r"^[A-Za-z0-9_-]+$")
    discount_type: Literal["PERCENT", "FIXED"]
    discount_value: int = Field(gt=0)
    valid_from: date
    valid_to: date
    is_active: bool = True

    @field_validator("code")
    @classmethod
    def upper_code(cls, v: str) -> str:
        return v.upper()

    @model_validator(mode="after")
    def check_rules(self):
        if self.valid_to < self.valid_from:
            raise ValueError("valid_to phải sau hoặc bằng valid_from")
        if self.discount_type == "PERCENT" and self.discount_value > 100:
            raise ValueError("Giảm theo % không được vượt quá 100")
        return self


class CouponUpdate(BaseModel):
    # Không cho đổi code (đơn cũ đã lưu code này)
    discount_type: Literal["PERCENT", "FIXED"] | None = None
    discount_value: int | None = Field(default=None, gt=0)
    valid_from: date | None = None
    valid_to: date | None = None
    is_active: bool | None = None


class CouponOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    discount_type: str
    discount_value: int
    valid_from: date
    valid_to: date
    is_active: bool                      # admin bật / tắt cho cả chuỗi
    disabled_station_ids: list[int] = []  # cửa hàng đã tắt mã này


class CouponStationToggle(BaseModel):
    enabled: bool


class CouponAvailableOut(BaseModel):
    code: str
    discount_type: str
    discount_value: int
    valid_to: date
    discount_amount: int  # số tiền giảm cho giỏ hàng hiện tại


class CouponCheckOut(BaseModel):
    code: str
    discount_amount: int
    total_amount: int

# ---------- Báo cáo đơn bếp nhận làm trễ (mod / admin) ----------
class LateStartRow(BaseModel):
    order_id: int
    station_id: int
    pickup_code: str | None
    license_plate: str
    items: list[str]                     # "2 × Gà rán"
    payment_method: str | None
    total_amount: int
    status: str
    prep_minutes: int                    # số phút bếp cần làm cả đơn
    confirmed_at: datetime               # đã trả tiền, đơn vào bếp
    started_at: datetime | None          # bếp bấm "Bắt đầu làm" (None: vẫn đang chờ)
    started_by: int | None               # tài khoản bấm (auth_db.users.id)
    wait_minutes: int                    # chờ bếp nhận bao lâu (đơn chưa nhận: tính tới bây giờ)
    estimated_ready_at: datetime | None  # giờ hẹn xong đã báo khách
    ready_at: datetime | None            # bếp bấm "Món đã xong"
    completed_at: datetime | None        # trạm 2 giao xong
    finished_late: bool | None           # xong sau giờ hẹn (None: chưa xong)
    still_waiting: bool                  # bếp vẫn chưa nhận làm


class OverrunRow(BaseModel):
    """Đơn bếp đã bắt đầu làm nhưng xong muộn hơn giờ hẹn với khách."""
    order_id: int
    station_id: int
    pickup_code: str | None
    license_plate: str
    items: list[str]
    prep_minutes: int                    # số phút dự kiến làm cả đơn
    started_at: datetime                 # bếp bấm "Bắt đầu làm"
    estimated_ready_at: datetime         # giờ hẹn xong = started_at + prep_minutes
    ready_at: datetime | None            # bếp bấm "Món đã xong" (None: vẫn đang làm)
    overrun_minutes: int                 # trễ so với giờ hẹn (đang làm: tính tới bây giờ)
    still_cooking: bool


class LateStartStation(BaseModel):
    """Số liệu tổng của một cửa hàng (admin chỉ thấy phần này, không thấy từng đơn)."""
    station_id: int
    kitchen_orders: int
    late_orders: int
    waiting_late_now: int
    late_rate: float
    avg_wait_minutes: float
    max_wait_minutes: int
    started_orders: int = 0              # số đơn bếp đã bắt đầu làm
    overrun_orders: int = 0              # số đơn làm quá giờ hẹn (kể cả đang làm)
    cooking_overrun_now: int = 0         # đơn đang làm và đã qua giờ hẹn ngay lúc này
    overrun_rate: float = 0.0            # overrun_orders / started_orders (0..1)
    avg_overrun_minutes: float = 0.0
    max_overrun_minutes: int = 0


class LateStartReport(BaseModel):
    date_from: date
    date_to: date
    threshold_minutes: int               # chờ từ bấy nhiêu phút trở lên là trễ
    kitchen_orders: int                  # số đơn vào bếp trong khoảng ngày
    late_orders: int                     # số đơn bị nhận làm trễ (kể cả đang chờ)
    waiting_late_now: int                # đơn đang chờ quá ngưỡng ngay lúc này
    late_rate: float                     # late_orders / kitchen_orders (0..1)
    avg_wait_minutes: float              # thời gian chờ bếp nhận trung bình (đơn đã nhận)
    max_wait_minutes: int
    started_orders: int = 0              # số đơn bếp đã bắt đầu làm
    overrun_orders: int = 0              # số đơn làm quá giờ hẹn (kể cả đang làm)
    cooking_overrun_now: int = 0         # đơn đang làm và đã qua giờ hẹn ngay lúc này
    overrun_rate: float = 0.0            # overrun_orders / started_orders (0..1)
    avg_overrun_minutes: float = 0.0
    max_overrun_minutes: int = 0
    stations: list[LateStartStation] = []  # tổng theo từng cửa hàng
    rows: list[LateStartRow]             # chỉ các đơn trễ, chờ lâu nhất trước (admin: luôn rỗng)
    overrun_rows: list[OverrunRow] = []  # đơn làm quá giờ hẹn, trễ nhiều nhất trước (admin: luôn rỗng)
