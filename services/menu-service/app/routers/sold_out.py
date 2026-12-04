"""Bếp báo hết món, quản lý cửa hàng (mod) duyệt rồi mới tắt món trên menu.

Bếp không có quyền bật / tắt món: bếp chỉ biết nguyên liệu hết, còn việc đổi menu
(khách thấy "Hết món") do quản lý cửa hàng quyết. Admin xử lý thay được ở mọi chi nhánh.
"""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from prometheus_client import Counter
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import SoldOutReport
from app.routers.stations import (
    _get_station,
    apply_availability,
    get_active_item,
    unavailable_item_ids,
)
from app.schemas import SoldOutReportIn, SoldOutReportOut, SoldOutResolveIn
from app.security import require_roles

router = APIRouter(prefix="/api/menu", tags=["sold-out-reports"])

SOLD_OUT_REPORTS = Counter(
    "menu_sold_out_reports_total",
    "Số báo hết món của bếp theo kết quả",
    ["result"],  # reported | approved | rejected
)


def to_out(report: SoldOutReport) -> SoldOutReportOut:
    return SoldOutReportOut(
        id=report.id,
        station_id=report.station_id,
        item_id=report.item_id,
        item_name=report.item.name,
        note=report.note,
        status=report.status,
        reported_by=report.reported_by,
        reported_at=report.reported_at,
        resolved_by=report.resolved_by,
        resolved_at=report.resolved_at,
    )


@router.post(
    "/stations/{station_id}/sold-out-reports",
    response_model=SoldOutReportOut,
    status_code=201,
)
def report_sold_out(
    station_id: int,
    payload: SoldOutReportIn,
    db: Session = Depends(get_db),
    user: dict = Depends(require_roles("KITCHEN")),
):
    """Bếp báo món hết nguyên liệu. Báo lại món đang chờ duyệt thì trả về báo cũ."""
    if user["station_id"] != station_id:
        raise HTTPException(status_code=403, detail="Bạn chỉ báo hết món ở cửa hàng của mình")
    _get_station(db, station_id)
    get_active_item(db, payload.item_id)
    if payload.item_id in unavailable_item_ids(db, station_id):
        raise HTTPException(status_code=409, detail="Món này đã được tắt trên menu")

    existing = db.scalar(
        select(SoldOutReport).where(
            SoldOutReport.station_id == station_id,
            SoldOutReport.item_id == payload.item_id,
            SoldOutReport.status == "PENDING",
        )
    )
    if existing is not None:
        return to_out(existing)

    report = SoldOutReport(
        station_id=station_id,
        item_id=payload.item_id,
        note=payload.note,
        reported_by=user["id"],
    )
    db.add(report)
    db.commit()
    db.refresh(report)
    SOLD_OUT_REPORTS.labels(result="reported").inc()
    return to_out(report)


@router.get("/sold-out-reports", response_model=list[SoldOutReportOut])
def list_reports(
    status: str | None = Query(default=None, pattern="^(PENDING|APPROVED|REJECTED)$"),
    station_id: int | None = Query(default=None, description="Chỉ admin dùng"),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    user: dict = Depends(require_roles("KITCHEN", "STAFF", "MANAGER", "ADMIN")),
):
    """Bếp, trạm 1 và quản lý chỉ thấy báo của cửa hàng mình; admin thấy mọi cửa hàng.

    Trạm 1 (STAFF) chỉ xem: bếp vừa báo hết là trạm 1 biết ngay, không phải đợi quản lý duyệt,
    để báo khách đổi món trước khi thu tiền.
    Báo đang chờ xếp trước, cũ nhất lên đầu (cần xử lý gấp nhất)."""
    if user["role"] != "ADMIN":
        if user["station_id"] is None:
            raise HTTPException(status_code=403, detail="Tài khoản chưa được gán cửa hàng")
        station_id = user["station_id"]
    stmt = select(SoldOutReport)
    if station_id is not None:
        stmt = stmt.where(SoldOutReport.station_id == station_id)
    if status is not None:
        stmt = stmt.where(SoldOutReport.status == status)
        stmt = stmt.order_by(SoldOutReport.reported_at, SoldOutReport.id)
    else:
        stmt = stmt.order_by(SoldOutReport.reported_at.desc(), SoldOutReport.id.desc())
    return [to_out(r) for r in db.scalars(stmt.limit(limit))]


@router.post("/sold-out-reports/{report_id}/resolve", response_model=SoldOutReportOut)
def resolve_report(
    report_id: int,
    payload: SoldOutResolveIn,
    db: Session = Depends(get_db),
    user: dict = Depends(require_roles("MANAGER", "ADMIN")),
):
    """Quản lý duyệt (tắt món trên menu) hoặc từ chối (kiểm tra thấy vẫn còn)."""
    report = db.get(SoldOutReport, report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy báo hết món")
    if user["role"] == "MANAGER" and user["station_id"] != report.station_id:
        raise HTTPException(status_code=403, detail="Báo này thuộc cửa hàng khác")
    if report.status != "PENDING":
        raise HTTPException(status_code=409, detail="Báo này đã được xử lý")

    if payload.approve:
        # Tắt món và đánh dấu mọi báo đang chờ của món này (kể cả báo này) là đã duyệt
        apply_availability(db, report.station_id, report.item_id, False, user["id"])
        SOLD_OUT_REPORTS.labels(result="approved").inc()
    else:
        report.status = "REJECTED"
        report.resolved_by = user["id"]
        report.resolved_at = datetime.now(timezone.utc)
        SOLD_OUT_REPORTS.labels(result="rejected").inc()
    db.commit()
    db.refresh(report)
    return to_out(report)
