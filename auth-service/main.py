import logging
from datetime import datetime, timedelta
from typing import List, Optional
from contextlib import asynccontextmanager

from fastapi import FastAPI, Depends, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session
from prometheus_fastapi_instrumentator import Instrumentator
from prometheus_client import Counter

from database import engine, Base, SessionLocal, get_db
from models import User, RefreshToken
from schemas import (
    RegisterRequest,
    LoginRequest,
    CreateStaffRequest,
    RefreshRequest,
    UserResponse,
    TokenResponse,
)
from security import (
    hash_password,
    verify_password,
    create_access_token,
    generate_random_token,
    get_current_user,
    verify_internal_key,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("auth-service")

# Custom Prometheus Business Metrics
AUTH_LOGINS_TOTAL = Counter(
    "auth_logins_total",
    "Total login attempts by role and status",
    ["role", "status"],
)
AUTH_REGISTRATIONS_TOTAL = Counter(
    "auth_registrations_total",
    "Total new customer registrations",
)


# Tài khoản do ADMIN quản lý, luôn gắn với một chi nhánh:
# STAFF = nhân viên trạm 1 (nhận đơn, thu tiền), DELIVERY = nhân viên trạm 2 (giao món), KITCHEN = bếp
STAFF_ROLES = ("STAFF", "DELIVERY", "KITCHEN")
# MANAGER = mod, quản lý một cửa hàng: quản lý nhân viên của cửa hàng mình. Chỉ ADMIN tạo được MANAGER.
MANAGED_ROLES = STAFF_ROLES + ("MANAGER",)


def _require_admin_or_manager(payload: dict) -> tuple[str, Optional[int]]:
    """Trả về (role, station_id của mod). Người khác: 403."""
    role = payload.get("role")
    if role not in ("ADMIN", "MANAGER"):
        raise HTTPException(status_code=403, detail="Chỉ quản trị viên hoặc quản lý cửa hàng được làm việc này.")
    if role == "MANAGER" and payload.get("station_id") is None:
        raise HTTPException(status_code=403, detail="Tài khoản quản lý chưa được gán cửa hàng.")
    return role, payload.get("station_id")


def seed_default_accounts():
    """Tự động tạo sẵn các tài khoản mẫu (ADMIN, Nhân viên, Khách hàng) để demo và xem ngay trong TablePlus."""
    db = SessionLocal()
    try:
        samples = [
            {
                "email": "admin@drivethru.vn",
                "password": "Password123",
                "full_name": "Quản Trị Viên Hệ Thống",
                "phone": "0901111111",
                "role": "ADMIN",
                "station_id": None,
            },
            {
                "email": "manager1@drivethru.vn",
                "password": "Password123",
                "full_name": "Đặng Minh Quân (Quản lý CN Quận 7)",
                "phone": "0907777771",
                "role": "MANAGER",
                "station_id": 1,
            },
            {
                "email": "staff1@drivethru.vn",
                "password": "Password123",
                "full_name": "Trần Văn Quầy (Trạm 1 CN Quận 7)",
                "phone": "0902222222",
                "role": "STAFF",
                "station_id": 1,  # GoLane Quận 7, chi nhánh duy nhất của bản demo (xem menu-service/app/seed.py)
            },
            {
                "email": "delivery1@drivethru.vn",
                "password": "Password123",
                "full_name": "Võ Thị Giao (Trạm 2 CN Quận 7)",
                "phone": "0906666661",
                "role": "DELIVERY",
                "station_id": 1,
            },
            # Bếp: chỉ vào được màn hình Bếp của chi nhánh mình
            {
                "email": "kitchen1@drivethru.vn",
                "password": "Password123",
                "full_name": "Bếp GoLane Quận 7",
                "phone": "0905555551",
                "role": "KITCHEN",
                "station_id": 1,
            },
            {
                "email": "khachhang@drivethru.vn",
                "password": "Password123",
                "full_name": "Nguyễn Hữu Tân (Khách Hàng)",
                "phone": "0909999999",
                "role": "CUSTOMER",
                "station_id": None,
            },
        ]
        for acc in samples:
            exists = db.query(User).filter(User.email == acc["email"]).first()
            if exists:
                exists.full_name = acc["full_name"]
                exists.role = acc["role"]
                exists.station_id = acc["station_id"]
            else:
                user = User(
                    email=acc["email"],
                    hashed_password=hash_password(acc["password"]),
                    full_name=acc["full_name"],
                    phone=acc["phone"],
                    role=acc["role"],
                    station_id=acc["station_id"],
                )
                db.add(user)
        # Tài khoản mẫu của 2 chi nhánh đã bỏ (database cũ): khóa lại, không xóa
        retired = ["staff2@drivethru.vn", "staff3@drivethru.vn", "kitchen2@drivethru.vn", "kitchen3@drivethru.vn"]
        db.query(User).filter(User.email.in_(retired)).update({User.is_active: False}, synchronize_session=False)
        db.commit()
        logger.info(">>> Đã kiểm tra và tạo sẵn các tài khoản mẫu trong auth_db!")
    except Exception as e:
        logger.warning(f"Không thể seed dữ liệu mẫu: {e}")
    finally:
        db.close()


def drop_removed_columns():
    """Database tạo trước khi bỏ Telegram còn 2 cột liên kết Telegram: xóa đi.

    Chạy mỗi lần khởi động nhưng an toàn (IF EXISTS). Index của cột bị xóa theo.
    """
    if engine.dialect.name != "postgresql":
        return
    with engine.begin() as conn:
        conn.execute(text(
            "ALTER TABLE users DROP COLUMN IF EXISTS telegram_chat_id, "
            "DROP COLUMN IF EXISTS telegram_link_token"
        ))


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        Base.metadata.create_all(bind=engine)
        drop_removed_columns()
        seed_default_accounts()
        logger.info(">>> Kết nối auth_db và tạo bảng thành công!")
    except Exception as e:
        logger.error(f"Lỗi kết nối auth_db: {e}")
    yield


app = FastAPI(
    title="GoLane Auth Service",
    description="Dịch vụ Đăng ký, Đăng nhập, Quản lý Nhân viên và Phân quyền JWT",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

Instrumentator().instrument(app).expose(app)


# ===== 1. ĐĂNG KÝ KHÁCH HÀNG =====
@app.post(
    "/api/auth/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Authentication"],
    summary="Đăng ký tài khoản Khách hàng",
)
def register(req: RegisterRequest, db: Session = Depends(get_db)):
    if db.query(User).filter(User.email == req.email).first():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email này đã được sử dụng. Vui lòng chọn email khác.",
        )

    new_user = User(
        email=req.email,
        hashed_password=hash_password(req.password),
        full_name=req.full_name,
        phone=req.phone,
        role="CUSTOMER",
        station_id=None,
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)

    AUTH_REGISTRATIONS_TOTAL.inc()
    return new_user


# ===== 2. ĐĂNG NHẬP & CẤP JWT + REFRESH TOKEN =====
@app.post(
    "/api/auth/login",
    response_model=TokenResponse,
    tags=["Authentication"],
    summary="Đăng nhập và nhận JWT Access Token + Refresh Token",
)
def login(req: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == req.email).first()
    if not user or not verify_password(req.password, user.hashed_password):
        AUTH_LOGINS_TOTAL.labels(role="unknown", status="failed").inc()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Email hoặc mật khẩu không chính xác.",
        )

    if not user.is_active:
        AUTH_LOGINS_TOTAL.labels(role=user.role, status="locked").inc()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tài khoản này đã bị khóa.",
        )

    token_payload = {
        "sub": str(user.id),
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
        "station_id": user.station_id,
    }
    access_token = create_access_token(data=token_payload)

    # Lưu Refresh Token vào bảng refresh_tokens
    raw_refresh = generate_random_token(32)
    refresh_record = RefreshToken(
        user_id=user.id,
        token=raw_refresh,
        expires_at=datetime.utcnow() + timedelta(days=7),
        revoked=False,
    )
    db.add(refresh_record)
    db.commit()

    AUTH_LOGINS_TOTAL.labels(role=user.role, status="success").inc()
    return TokenResponse(
        access_token=access_token,
        refresh_token=raw_refresh,
        token_type="bearer",
        user=user,
    )


# ===== 3. LÀM MỚI ACCESS TOKEN BẰNG REFRESH TOKEN =====
@app.post(
    "/api/auth/refresh",
    response_model=TokenResponse,
    tags=["Authentication"],
    summary="Cấp lại Access Token mới từ Refresh Token",
)
def refresh_access_token(req: RefreshRequest, db: Session = Depends(get_db)):
    record = (
        db.query(RefreshToken)
        .filter(RefreshToken.token == req.refresh_token, RefreshToken.revoked == False)
        .first()
    )
    if not record or record.expires_at < datetime.utcnow():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token không hợp lệ hoặc đã hết hạn.",
        )

    user = db.query(User).filter(User.id == record.user_id, User.is_active == True).first()
    if not user:
        raise HTTPException(status_code=404, detail="Không tìm thấy người dùng.")

    token_payload = {
        "sub": str(user.id),
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
        "station_id": user.station_id,
    }
    new_access_token = create_access_token(data=token_payload)

    return TokenResponse(
        access_token=new_access_token,
        refresh_token=record.token,
        token_type="bearer",
        user=user,
    )


# ===== 4. LẤY THÔNG TIN TÀI KHOẢN HIỆN TẠI =====
@app.get(
    "/api/auth/me",
    response_model=UserResponse,
    tags=["Authentication"],
    summary="Xem thông tin người dùng đang đăng nhập",
)
def get_me(
    current_payload: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user_id = int(current_payload.get("sub"))
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Không tìm thấy người dùng.")
    return user


# ===== 5. QUẢN LÝ NHÂN VIÊN (DÀNH CHO ADMIN) =====
@app.post(
    "/api/auth/staff",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["STAFF Management (ADMIN)"],
    summary="[ADMIN / MANAGER] Tạo tài khoản nhân viên gán theo cửa hàng (station)",
)
def create_staff(
    req: CreateStaffRequest,
    current_payload: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """ADMIN tạo mọi loại (kể cả quản lý cửa hàng) cho mọi chi nhánh.
    MANAGER (mod) chỉ tạo nhân viên trạm 1, trạm 2, bếp cho cửa hàng của mình."""
    role, own_station = _require_admin_or_manager(current_payload)
    if role == "MANAGER":
        if req.role == "MANAGER":
            raise HTTPException(status_code=403, detail="Chỉ quản trị viên mới tạo được tài khoản quản lý cửa hàng.")
        if req.station_id != own_station:
            raise HTTPException(status_code=403, detail="Bạn chỉ được tạo nhân viên cho cửa hàng của mình.")

    if db.query(User).filter(User.email == req.email).first():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email nhân viên này đã tồn tại.",
        )

    new_staff = User(
        email=req.email,
        hashed_password=hash_password(req.password),
        full_name=req.full_name,
        phone=req.phone,
        role=req.role,
        station_id=req.station_id,
    )
    db.add(new_staff)
    db.commit()
    db.refresh(new_staff)
    return new_staff


@app.get(
    "/api/auth/staff",
    response_model=List[UserResponse],
    tags=["STAFF Management (ADMIN)"],
    summary="[ADMIN / MANAGER] Danh sách nhân viên (mod chỉ thấy cửa hàng mình)",
)
def list_staff(
    current_payload: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    role, own_station = _require_admin_or_manager(current_payload)
    q = db.query(User).filter(User.role.in_(MANAGED_ROLES))
    if role == "MANAGER":
        q = q.filter(User.station_id == own_station)
    return q.order_by(User.id.asc()).all()


@app.patch(
    "/api/auth/staff/{staff_id}/toggle-active",
    response_model=UserResponse,
    tags=["STAFF Management (ADMIN)"],
    summary="[ADMIN / MANAGER] Khóa hoặc mở khóa tài khoản nhân viên",
)
def toggle_staff_status(
    staff_id: int,
    current_payload: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    role, own_station = _require_admin_or_manager(current_payload)
    staff = db.query(User).filter(User.id == staff_id, User.role.in_(MANAGED_ROLES)).first()
    if not staff:
        raise HTTPException(status_code=404, detail="Không tìm thấy nhân viên.")
    # Mod chỉ khóa nhân viên (không phải quản lý khác) của cửa hàng mình
    if role == "MANAGER" and (staff.role == "MANAGER" or staff.station_id != own_station):
        raise HTTPException(status_code=403, detail="Bạn chỉ được khóa nhân viên của cửa hàng mình.")
    staff.is_active = not staff.is_active
    db.commit()
    db.refresh(staff)
    return staff


# ===== 6. INTERNAL APIs (CHỈ CÁC MICROSERVICE GỌI NỘI BỘ) =====
@app.get(
    "/internal/auth/users/{user_id}",
    response_model=UserResponse,
    tags=["Internal Service-to-Service"],
    summary="[Internal] Lấy thông tin user cho order-service / feedback-service",
)
def get_user_internal(
    user_id: int,
    db: Session = Depends(get_db),
    _ok: bool = Depends(verify_internal_key),
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User không tồn tại.")
    return user


@app.get("/health", tags=["Health"])
def health():
    return {"status": "healthy", "service": "auth-service"}
