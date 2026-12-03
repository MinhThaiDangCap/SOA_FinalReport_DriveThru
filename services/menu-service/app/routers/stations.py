from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from prometheus_client import Counter
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Category, MenuItem, SoldOutReport, Station, StationItemAvailability
from app.schemas import (
    AvailabilityIn,
    AvailabilityOut,
    StationIn,
    StationMenuCategory,
    StationMenuItem,
    StationMenuOut,
    StationOut,
)
from app.security import require_roles

router = APIRouter(prefix="/api/menu/stations", tags=["stations"])

AVAILABILITY_CHANGES = Counter(
    "menu_availability_changes_total",
    "Số lần nhân viên đổi tình trạng còn/hết của món",
    ["available"],
)


def _get_station(db: Session, station_id: int) -> Station:
    station = db.get(Station, station_id)
    if station is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy cửa hàng")
    return station


def unavailable_item_ids(db: Session, station_id: int) -> set[int]:
    """Id các món đang bị báo hết tại cửa hàng."""
    rows = db.scalars(
        select(StationItemAvailability.item_id).where(
            StationItemAvailability.station_id == station_id,
            StationItemAvailability.is_available.is_(False),
        )
    )
    return set(rows)


# ---------- Khách xem (không cần đăng nhập) ----------
@router.get("", response_model=list[StationOut])
def list_stations(db: Session = Depends(get_db)):
    """Danh sách cửa hàng đang hoạt động."""
    return db.scalars(
        select(Station).where(Station.is_active.is_(True)).order_by(Station.id)
    ).all()


@router.get("/all", response_model=list[StationOut])
def list_all_stations(
    db: Session = Depends(get_db),
    _: dict = Depends(require_roles("ADMIN")),
):
    """Admin: mọi cửa hàng, kể cả đã ngừng hoạt động."""
    return db.scalars(select(Station).order_by(Station.id)).all()


@router.get("/{station_id}", response_model=StationOut)
def get_station(station_id: int, db: Session = Depends(get_db)):
    return _get_station(db, station_id)


@router.get("/{station_id}/menu", response_model=StationMenuOut)
def get_station_menu(station_id: int, db: Session = Depends(get_db)):
    """Menu của một cửa hàng, gom theo danh mục, kèm tình trạng còn/hết."""
    station = _get_station(db, station_id)
    if not station.is_active:
        raise HTTPException(status_code=404, detail="Cửa hàng đã ngừng hoạt động")

    sold_out = unavailable_item_ids(db, station_id)
    items = db.scalars(
        select(MenuItem).where(MenuItem.is_active.is_(True)).order_by(MenuItem.id)
    ).all()
    categories = db.scalars(
        select(Category).order_by(Category.sort_order, Category.id)
    ).all()

    result = []
    for cat in categories:
        cat_items = [
            StationMenuItem(
                id=it.id,
                name=it.name,
                description=it.description,
                price=it.price,
                image_url=it.image_url,
                available=it.id not in sold_out,
            )
            for it in items
            if it.category_id == cat.id
        ]
        if cat_items:  # bỏ danh mục rỗng
            result.append(
                StationMenuCategory(id=cat.id, name=cat.name, items=cat_items)
            )

    return StationMenuOut(station=StationOut.model_validate(station), categories=result)


# ---------- Quản lý cửa hàng (mod) / admin: bật tắt món ----------
def apply_availability(
    db: Session, station_id: int, item_id: int, available: bool, user_id: int
) -> None:
    """Đổi tình trạng còn / hết của món tại cửa hàng. Không commit.

    Tắt món thì các báo hết món đang chờ của món đó coi như đã duyệt."""
    row = db.scalar(
        select(StationItemAvailability).where(
            StationItemAvailability.station_id == station_id,
            StationItemAvailability.item_id == item_id,
        )
    )
    if row is None:
        row = StationItemAvailability(station_id=station_id, item_id=item_id)
        db.add(row)
    row.is_available = available
    row.updated_by = user_id
    if not available:
        pending = db.scalars(
            select(SoldOutReport).where(
                SoldOutReport.station_id == station_id,
                SoldOutReport.item_id == item_id,
                SoldOutReport.status == "PENDING",
            )
        )
        for report in pending:
            report.status = "APPROVED"
            report.resolved_by = user_id
            report.resolved_at = datetime.now(timezone.utc)
    AVAILABILITY_CHANGES.labels(available=str(available).lower()).inc()


def get_active_item(db: Session, item_id: int) -> MenuItem:
    item = db.get(MenuItem, item_id)
    if item is None or not item.is_active:
        raise HTTPException(status_code=404, detail="Không tìm thấy món")
    return item


@router.put(
    "/{station_id}/items/{item_id}/availability", response_model=AvailabilityOut
)
def set_availability(
    station_id: int,
    item_id: int,
    payload: AvailabilityIn,
    db: Session = Depends(get_db),
    user: dict = Depends(require_roles("MANAGER", "ADMIN")),
):
    """Chỉ quản lý cửa hàng (mod, chi nhánh của mình) và admin được bật / tắt món.
    Bếp không tự tắt món mà gửi báo hết món (POST .../sold-out-reports) cho quản lý."""
    if user["role"] == "MANAGER" and user["station_id"] != station_id:
        raise HTTPException(
            status_code=403, detail="Bạn chỉ được cập nhật món ở cửa hàng của mình"
        )
    _get_station(db, station_id)
    get_active_item(db, item_id)
    apply_availability(db, station_id, item_id, payload.available, user["id"])
    db.commit()
    return AvailabilityOut(
        station_id=station_id, item_id=item_id, available=payload.available
    )


# ---------- Admin: quản lý cửa hàng ----------
@router.post("", response_model=StationOut, status_code=201)
def create_station(
    payload: StationIn,
    db: Session = Depends(get_db),
    _: dict = Depends(require_roles("ADMIN")),
):
    station = Station(**payload.model_dump())
    db.add(station)
    db.commit()
    db.refresh(station)
    return station


@router.put("/{station_id}", response_model=StationOut)
def update_station(
    station_id: int,
    payload: StationIn,
    db: Session = Depends(get_db),
    user: dict = Depends(require_roles("MANAGER", "ADMIN")),
):
    """Admin sửa mọi cửa hàng. Mod (quản lý cửa hàng) chỉ sửa cửa hàng của mình và
    không tự đóng / mở cửa hàng được (việc của admin)."""
    if user["role"] == "MANAGER" and user["station_id"] != station_id:
        raise HTTPException(status_code=403, detail="Bạn chỉ được sửa cửa hàng của mình")
    station = _get_station(db, station_id)
    data = payload.model_dump()
    if user["role"] == "MANAGER":
        data.pop("is_active", None)
    for field, value in data.items():
        setattr(station, field, value)
    db.commit()
    db.refresh(station)
    return station


@router.delete("/{station_id}", status_code=204)
def deactivate_station(
    station_id: int,
    db: Session = Depends(get_db),
    _: dict = Depends(require_roles("ADMIN")),
):
    """Xóa mềm: đơn cũ bên order-service vẫn tham chiếu station_id này."""
    station = _get_station(db, station_id)
    station.is_active = False
    db.commit()
