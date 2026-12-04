# 📐 TÀI LIỆU PHÂN TÍCH & THIẾT KẾ HỆ THỐNG GOLANE DRIVE-THRU

Tài liệu này được tổng hợp **nhất quán 100% với mã nguồn thực tế** của 5 microservices (`auth-service`, `menu-service`, `order-service`, `payment-service`, `feedback-service`), phục vụ trực tiếp cho phần **1. Phân tích & thiết kế hệ thống (1.5đ)** trong báo cáo cuối kỳ.

---

## 1. SƠ ĐỒ USE CASE (6 TÁC NHÂN + 1 HỆ THỐNG NGOÀI)

Mô hình vận hành **2 trạm**: khách **đặt món trước** trên web (chưa trả tiền) và nhận **mã nhận món** 4 số → tới **trạm 1** đọc mã, nhân viên đối chiếu biển số, khách **thanh toán** → đơn **vào bếp**, xe chờ ở bãi → **món đã xong**, khách ra **trạm 2** đọc mã **nhận món**.

> **Bản vẽ draw.io:** [`docs/diagrams/GoLane_ThietKe.drawio`](diagrams/GoLane_ThietKe.drawio), 13 trang: 1–5 sơ đồ use case (mục 1.3 → 1.7: Tổng quát, Khách hàng, Vận hành cửa hàng, Quản lý cửa hàng, Quản trị viên); 6 ERD tổng thể 16 bảng; 7 tham chiếu giữa các database; 8–12 chi tiết từng database (mục 3); 13 kiến trúc microservice (mục 4). Mở bằng [app.diagrams.net](https://app.diagrams.net) (File → Open from → Device) hoặc draw.io Desktop, xuất ảnh bằng File → Export as → PNG.

### 1.1. Thuật ngữ dùng thống nhất

Toàn bộ tài liệu, giao diện và sơ đồ dùng đúng các từ dưới đây.

| Thuật ngữ | Nghĩa | Không dùng |
|---|---|---|
| **Cửa hàng** | Một điểm bán drive-thru (`stations` trong database) | chi nhánh, trạm (khi nói về cả cửa hàng) |
| **Trạm 1** | Cửa sổ thứ nhất: nhận đơn và thanh toán | quầy, check-in point |
| **Trạm 2** | Cửa sổ thứ hai: giao món | quầy giao |
| **Mã nhận món** | Mã 4 số của đơn, không trùng trong ngày tại một cửa hàng | mã đơn, pickup code |
| **Đặt món trước** | Khách tạo đơn trên web, đơn ở trạng thái `HOLD`, chưa trả tiền | đặt hàng, giữ chỗ |
| **Nhận đơn** | Trạm 1 xác nhận khách đã tới, biển số khớp (`HOLD → AWAITING_PAYMENT`) | xác nhận đơn, check-in |
| **Thanh toán** | Trả tiền mặt ở trạm 1 hoặc ZaloPay; xong thì đơn **vào bếp** (`CONFIRMED`) | |
| **Làm món** | Bếp bấm **Bắt đầu làm** (`PREPARING`) rồi **Món đã xong** (`READY`) | chế biến món |
| **Giao món** | Trạm 2 đưa món cho khách (`COMPLETED`) | trả đơn |
| **Báo hết món** | Bếp gửi báo một món đã hết nguyên liệu; bếp không tự tắt món | |
| **Không làm được món** | Bếp báo một món trong **một đơn đã thanh toán** không làm được (hết nguyên liệu giữa chừng, rơi, hỏng máy) | hủy món |
| **Gọi khách đổi món** | Trạm 1 gọi số điện thoại của đơn và ghi lựa chọn của khách: **đổi món**, **bỏ món** hoặc **hủy đơn**; có hiệu lực ngay | |
| **Tiền chênh lệch** | Tiền đơn thay đổi sau khi đổi / bỏ món / hủy đơn; trạm 2 **thu thêm** hoặc **trả lại** bằng tiền mặt | hoàn tiền online |
| **Duyệt báo hết món** | Quản lý chọn **Tắt món** hoặc **Vẫn còn** | |
| **Tắt món / Bật món** | Món hiện "Hết món" / bán lại tại một cửa hàng | ẩn món |
| **Giờ hẹn xong** | Giờ bếp bấm Bắt đầu làm + số phút làm đơn | giờ dự kiến (trước khi bếp bắt đầu thì chưa có) |
| **Quản lý cửa hàng** | Tài khoản `MANAGER` (còn gọi là mod), quản lý **một** cửa hàng | mod (chỉ dùng trong ngoặc) |
| **Quản trị viên** | Tài khoản `ADMIN`, quản lý cả chuỗi, **chỉ xem số liệu tổng** | admin (chỉ dùng trong ngoặc) |

### 1.2. Các tác nhân

| Tác nhân | Vai trò (`role`) | Gắn với cửa hàng | Chức năng chính |
|---|---|---|---|
| **Khách hàng** | `CUSTOMER` | Không | Đặt món trước, áp dụng mã giảm giá, theo dõi đơn, thanh toán ZaloPay, hủy đơn chưa thanh toán, đánh giá |
| **Nhân viên trạm 1** | `STAFF` | Có | Tìm đơn, nhận đơn, thu tiền mặt, sửa biển số, hủy đơn chưa thanh toán, xem món đang hết, xem đánh giá |
| **Bếp** | `KITCHEN` | Có | Xem hàng đợi bếp, làm món, in phiếu, báo hết món |
| **Nhân viên trạm 2** | `DELIVERY` | Có | Giao món |
| **Quản lý cửa hàng** | `MANAGER` | Có | Mọi việc vận hành của cửa hàng mình (làm thay được trạm 1, bếp, trạm 2), duyệt báo hết món, bật / tắt món, theo dõi hành trình đơn, báo cáo đơn nhận trễ, thống kê, đánh giá, sửa thông tin cửa hàng, quản lý tài khoản nhân viên, bật / tắt mã giảm giá tại cửa hàng |
| **Quản trị viên** | `ADMIN` | Không | Quản lý cửa hàng, thực đơn, mã giảm giá, tài khoản (kể cả quản lý cửa hàng) cho cả chuỗi; duyệt báo hết món, bật / tắt món ở mọi cửa hàng; xem thống kê, báo cáo, đánh giá **dạng số liệu tổng**. **Không** xem hay thao tác từng đơn (API đơn hàng trả `403`) |
| **ZaloPay Sandbox** | Hệ thống ngoài | — | Nhận thanh toán online, gửi callback, cho tra cứu trạng thái giao dịch |

Nhân viên trạm 1, bếp, nhân viên trạm 2 và quản lý cửa hàng **gắn với một cửa hàng** (`station_id` trong JWT) và chỉ thấy, chỉ thao tác dữ liệu của cửa hàng đó.

### 1.3. Sơ đồ use case tổng quát (theo nhóm chức năng)

Mọi tác nhân đều dùng **UC01 Đăng nhập** (khách hàng còn có **UC02 Đăng ký tài khoản**), nên sơ đồ tổng quát không vẽ lại.

```mermaid
%%{init: {"themeCSS": ".flowchart-link.edge-pattern-solid:not(.edge-pattern-dotted) { marker-end: none !important; }"}}%%
flowchart LR
    C(("👤 Khách hàng"))
    S1(("👤 Nhân viên trạm 1"))
    K(("👤 Bếp"))
    S2(("👤 Nhân viên trạm 2"))
    M(("👤 Quản lý cửa hàng"))
    A(("👤 Quản trị viên"))
    Z(("⚙ ZaloPay Sandbox"))

    subgraph SYS["GoLane Drive-Thru"]
        P1(["Đặt món và theo dõi đơn<br/>UC03–UC10"])
        P2(["Vận hành trạm 1<br/>UC11–UC15, UC33"])
        P3(["Vận hành bếp<br/>UC16–UC19, UC32"])
        P4(["Vận hành trạm 2<br/>UC20, UC34"])
        P5(["Giám sát và quản lý cửa hàng<br/>UC21–UC29"])
        P6(["Quản trị thực đơn và mã giảm giá<br/>UC30–UC31"])
    end

    C --- P1
    S1 --- P2
    K --- P3
    S2 --- P4
    P1 --- Z
    P2 --- M
    P3 --- M
    P4 --- M
    P5 --- M
    P5 --- A
    P6 --- A
```

- Quản lý cửa hàng làm thay được trạm 1, bếp, trạm 2 (chỉ ở cửa hàng mình) và giám sát cửa hàng.
- Quản trị viên **không** vận hành đơn; chỉ giám sát (số liệu tổng) và quản trị cả chuỗi.

### 1.4. Sơ đồ use case chi tiết: Khách hàng

```mermaid
%%{init: {"themeCSS": ".flowchart-link.edge-pattern-solid:not(.edge-pattern-dotted) { marker-end: none !important; }"}}%%
flowchart LR
    C(("👤 Khách hàng"))
    S1(("👤 Nhân viên trạm 1"))
    M(("👤 Quản lý cửa hàng"))
    Z(("⚙ ZaloPay Sandbox"))

    subgraph SYS["GoLane Drive-Thru"]
        UC01(["UC01 Đăng nhập"])
        UC02(["UC02 Đăng ký tài khoản"])
        UC03(["UC03 Xem cửa hàng và thời gian chờ"])
        UC04(["UC04 Xem thực đơn"])
        UC05(["UC05 Đặt món trước"])
        UC06(["UC06 Áp dụng mã giảm giá"])
        UC07(["UC07 Theo dõi đơn hàng"])
        UC08(["UC08 Hủy đơn chưa thanh toán"])
        UC09(["UC09 Thanh toán ZaloPay"])
        UC10(["UC10 Đánh giá đơn hàng"])
    end

    C --- UC01
    C --- UC02
    C --- UC03
    C --- UC04
    C --- UC05
    C --- UC07
    C --- UC08
    C --- UC09
    C --- UC10
    UC06 -. "«extend»<br/>khách nhập mã" .-> UC05
    UC05 -. "«include»" .-> UC04
    UC09 --- Z
    UC08 --- S1
    UC08 --- M
```

### 1.5. Sơ đồ use case chi tiết: Vận hành cửa hàng (trạm 1, bếp, trạm 2)

```mermaid
%%{init: {"themeCSS": ".flowchart-link.edge-pattern-solid:not(.edge-pattern-dotted) { marker-end: none !important; }"}}%%
flowchart LR
    S1(("👤 Nhân viên trạm 1"))
    K(("👤 Bếp"))
    S2(("👤 Nhân viên trạm 2"))
    M(("👤 Quản lý cửa hàng"))

    subgraph SYS["GoLane Drive-Thru"]
        subgraph T1["Trạm 1"]
            UC11(["UC11 Tìm đơn theo mã nhận món hoặc biển số"])
            UC12(["UC12 Nhận đơn"])
            UC13(["UC13 Thu tiền mặt"])
            UC14(["UC14 Sửa biển số xe"])
            UC15(["UC15 Xem món đang hết"])
            UC33(["UC33 Gọi khách đổi món"])
        end
        subgraph BEP["Bếp"]
            UC16(["UC16 Xem hàng đợi bếp"])
            UC17(["UC17 Làm món"])
            UC18(["UC18 In phiếu đơn"])
            UC19(["UC19 Báo hết món"])
            UC32(["UC32 Báo không làm được món"])
        end
        subgraph T2["Trạm 2"]
            UC20(["UC20 Giao món"])
            UC34(["UC34 Thu / trả tiền chênh lệch"])
        end
    end

    S1 --- UC11
    S1 --- UC12
    S1 --- UC13
    S1 --- UC14
    S1 --- UC15
    S1 --- UC33
    UC12 -. "«include»" .-> UC11
    UC13 -. "«extend»<br/>khách trả tiền mặt" .-> UC12

    K --- UC16
    K --- UC17
    K --- UC19
    UC17 -. "«include»" .-> UC18
    UC19 -. "hiện ngay ở" .-> UC15
    K --- UC32
    UC32 -. "«include»<br/>món đã hết hẳn" .-> UC19
    UC32 -. "hiện ngay ở" .-> UC33

    S2 --- UC20
    S2 --- UC34
    UC34 -. "«extend»<br/>đơn đã bị sửa" .-> UC20

    UC11 --- M
    UC12 --- M
    UC13 --- M
    UC14 --- M
    UC16 --- M
    UC17 --- M
    UC20 --- M
    UC32 --- M
    UC33 --- M
    UC34 --- M
```

Quản lý cửa hàng **làm thay** được trạm 1, bếp và trạm 2 khi thiếu người (chỉ ở cửa hàng mình). Quản trị viên **không** có các use case này.

### 1.6. Sơ đồ use case chi tiết: Quản lý cửa hàng (giám sát một cửa hàng)

```mermaid
%%{init: {"themeCSS": ".flowchart-link.edge-pattern-solid:not(.edge-pattern-dotted) { marker-end: none !important; }"}}%%
flowchart LR
    K(("👤 Bếp"))
    S1(("👤 Nhân viên trạm 1"))
    M(("👤 Quản lý cửa hàng"))

    subgraph SYS["GoLane Drive-Thru"]
        UC19(["UC19 Báo hết món"])
        UC21(["UC21 Duyệt báo hết món"])
        UC22(["UC22 Bật / tắt món tại cửa hàng"])
        UC23(["UC23 Theo dõi hành trình đơn"])
        UC24(["UC24 Xem báo cáo đơn nhận trễ"])
        UC25(["UC25 Xem thống kê"])
        UC26(["UC26 Xem đánh giá"])
        UC27(["UC27 Quản lý cửa hàng"])
        UC28(["UC28 Quản lý tài khoản nhân viên"])
        UC29(["UC29 Bật / tắt mã giảm giá tại cửa hàng"])
    end

    K --- UC19
    S1 --- UC26
    UC19 -. "gửi tới" .-> UC21
    UC21 -. "«include»<br/>chọn Tắt món" .-> UC22

    UC21 --- M
    UC22 --- M
    UC23 --- M
    UC24 --- M
    UC25 --- M
    UC26 --- M
    UC27 --- M
    UC28 --- M
    UC29 --- M
```

### 1.7. Sơ đồ use case chi tiết: Quản trị viên (cả chuỗi, chỉ số liệu tổng)

```mermaid
%%{init: {"themeCSS": ".flowchart-link.edge-pattern-solid:not(.edge-pattern-dotted) { marker-end: none !important; }"}}%%
flowchart LR
    A(("👤 Quản trị viên"))

    subgraph SYS["GoLane Drive-Thru"]
        subgraph GS["Giám sát (số liệu tổng)"]
            UC24(["UC24 Xem báo cáo đơn nhận trễ"])
            UC25(["UC25 Xem thống kê"])
            UC26(["UC26 Xem đánh giá"])
        end
        subgraph QL["Quản lý vận hành"]
            UC21(["UC21 Duyệt báo hết món"])
            UC22(["UC22 Bật / tắt món tại cửa hàng"])
            UC29(["UC29 Bật / tắt mã giảm giá tại cửa hàng"])
        end
        subgraph QT["Quản trị chuỗi"]
            UC27(["UC27 Quản lý cửa hàng"])
            UC28(["UC28 Quản lý tài khoản nhân viên"])
            UC30(["UC30 Quản lý thực đơn"])
            UC31(["UC31 Quản lý mã giảm giá"])
        end
    end

    A --- UC24
    A --- UC25
    A --- UC26
    A --- UC21
    A --- UC22
    A --- UC29
    A --- UC27
    A --- UC28
    A --- UC30
    A --- UC31
    UC21 -. "«include»<br/>chọn Tắt món" .-> UC22
```

Cùng một use case nhưng **phạm vi khác nhau**: quản lý cửa hàng chỉ làm trên cửa hàng mình; quản trị viên làm trên cả chuỗi nhưng với UC24, UC25 chỉ nhận **số liệu tổng** (không có danh sách từng đơn). Quản trị viên **không** có UC11–UC20, UC32–UC34 (vận hành đơn) và UC23 (hành trình từng đơn).

Ghi chú cách vẽ: đường liền (không mũi tên) là tác nhân tham gia use case; đường đứt có mũi tên là quan hệ giữa các use case. Tên use case là **mục tiêu của người dùng**, bắt đầu bằng động từ, dùng đúng thuật ngữ ở mục 1.1. `«include»` là bước luôn có (nhận đơn luôn phải tìm đơn; làm món luôn kèm in phiếu; đặt món luôn chọn món từ thực đơn; duyệt "Tắt món" luôn tắt món). `«extend»` chỉ xảy ra khi có điều kiện (khách nhập mã giảm giá; khách trả tiền mặt).
### 1.8. Bảng phân quyền: tác nhân × use case

✔ = được làm; **CH** = chỉ trong cửa hàng của mình; **Tổng** = chỉ số liệu tổng, không xem từng đơn.

| Use case | Khách hàng | Trạm 1 | Bếp | Trạm 2 | Quản lý cửa hàng | Quản trị viên |
|---|:-:|:-:|:-:|:-:|:-:|:-:|
| UC01 Đăng nhập | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| UC02 Đăng ký tài khoản | ✔ | | | | | |
| UC03 Xem cửa hàng và thời gian chờ | ✔ | | | | | |
| UC04 Xem thực đơn | ✔ | | | | | |
| UC05 Đặt món trước | ✔ | | | | | |
| UC06 Áp dụng mã giảm giá | ✔ | | | | | |
| UC07 Theo dõi đơn hàng | ✔ (đơn của mình) | | | | | |
| UC08 Hủy đơn chưa thanh toán | ✔ (đơn của mình) | CH | | | CH | |
| UC09 Thanh toán ZaloPay | ✔ | | | | | |
| UC10 Đánh giá đơn hàng | ✔ | | | | | |
| UC11 Tìm đơn theo mã nhận món hoặc biển số | | CH | | | CH | |
| UC12 Nhận đơn | | CH | | | CH | |
| UC13 Thu tiền mặt | | CH | | | CH | |
| UC14 Sửa biển số xe | | CH | | | CH | |
| UC15 Xem món đang hết | | CH | | | | |
| UC16 Xem hàng đợi bếp | | | CH | | CH | |
| UC17 Làm món | | | CH | | CH | |
| UC18 In phiếu đơn | | | CH | | CH | |
| UC19 Báo hết món | | | CH | | | |
| UC20 Giao món | | | | CH | CH | |
| UC21 Duyệt báo hết món | | | | | CH | ✔ |
| UC22 Bật / tắt món tại cửa hàng | | | | | CH | ✔ |
| UC23 Theo dõi hành trình đơn | | | | | CH | |
| UC24 Xem báo cáo đơn nhận trễ | | | | | CH | Tổng |
| UC25 Xem thống kê | | | | | CH | Tổng |
| UC26 Xem đánh giá | | CH | | | CH | ✔ |
| UC27 Quản lý cửa hàng | | | | | CH (chỉ sửa) | ✔ (thêm, sửa, đóng) |
| UC28 Quản lý tài khoản nhân viên | | | | | CH (trạm 1, trạm 2, bếp) | ✔ (kể cả quản lý cửa hàng) |
| UC29 Bật / tắt mã giảm giá tại cửa hàng | | | | | CH | ✔ |
| UC30 Quản lý thực đơn | | | | | | ✔ |
| UC31 Quản lý mã giảm giá | | | | | | ✔ |
| UC32 Báo không làm được món | | | CH | | CH | |
| UC33 Gọi khách đổi món | | CH | | | CH | |
| UC34 Thu / trả tiền chênh lệch | | | | CH | CH | |

### 1.9. Bảng đặc tả use case

| Mã | Tên use case | Tác nhân | Service xử lý | Nghiệp vụ chính |
|---|---|---|---|---|
| **UC01** | Đăng nhập | Tất cả | `auth-service` | Mật khẩu băm `bcrypt`; cấp JWT (`sub`, `role`, `station_id`) và refresh token. Tài khoản bị khóa không đăng nhập được. |
| **UC02** | Đăng ký tài khoản | Khách hàng | `auth-service` | Đăng ký công khai luôn là `CUSTOMER`. Tài khoản nhân viên do quản lý / quản trị viên tạo (UC28). |
| **UC03** | Xem cửa hàng và thời gian chờ | Khách hàng | `menu-service`, `order-service`, `feedback-service` | Danh sách cửa hàng đang mở, giờ mở cửa, điểm đánh giá, số đơn đang chờ và **số phút chờ ước tính** (xếp các đơn đã thanh toán vào `kitchen_capacity` chỗ của bếp + một đơn điển hình). |
| **UC04** | Xem thực đơn | Khách hàng | `menu-service` | Món theo danh mục, món đã tắt tại cửa hàng hiện "Hết món" và không chọn được. |
| **UC05** | Đặt món trước | Khách hàng | `order-service`, `menu-service` | Nhập biển số, số điện thoại, chọn tới trong 15 / 30 / 45 phút. Giá, số phút làm và tình trạng món lấy từ `menu-service`. Đơn ở `HOLD`, nhận **mã nhận món**. Giữ đơn tới giờ hẹn + 10 phút. **Chưa thu tiền.** |
| **UC06** | Áp dụng mã giảm giá | Khách hàng | `order-service` | Mã `PERCENT` / `FIXED` còn hạn, chưa bị tắt cho cả chuỗi hoặc tại cửa hàng đó; giảm không vượt tiền hàng. |
| **UC07** | Theo dõi đơn hàng | Khách hàng | `order-service` | Trang đơn hiện mã nhận món, hạn giữ đơn, trạng thái; **giờ hẹn xong** khi bếp bắt đầu làm; báo "Mời ra trạm 2" khi món đã xong. Cửa hàng hết món giữa chừng thì báo "trạm 1 sẽ gọi bạn", sửa xong thì hiện món đã đổi và tiền trạm 2 sẽ thu thêm / trả lại. Danh sách các đơn của tôi. |
| **UC08** | Hủy đơn chưa thanh toán | Khách hàng, Nhân viên trạm 1, Quản lý cửa hàng | `order-service`, `payment-service` | Chỉ đơn `HOLD`, `AWAITING_PAYMENT`. Đơn quá hạn giữ được tô đỏ kèm số điện thoại, trạm 1 tự quyết định hủy; **hệ thống không tự hủy**. Đang trả ZaloPay thì hỏi lại ZaloPay trước khi hủy. Đơn chưa trả tiền nên không phải hoàn tiền. Đơn **đã** thanh toán không hủy bằng UC08, chỉ bị hủy khi cửa hàng hết món và khách chọn hủy (UC33). |
| **UC09** | Thanh toán ZaloPay | Khách hàng, ZaloPay Sandbox | `payment-service`, `order-service` | Chỉ khi trạm 1 đã nhận đơn (`AWAITING_PAYMENT`). Ký `key1`, callback kiểm `key2` + số tiền, tự tra cứu khi callback chưa tới; thành công thì đơn **vào bếp** (`CONFIRMED`). |
| **UC10** | Đánh giá đơn hàng | Khách hàng | `feedback-service`, `order-service` | Chỉ đơn `COMPLETED` của mình, mỗi đơn 1 lần; 1–2 sao bắt buộc ghi lý do. |
| **UC11** | Tìm đơn theo mã nhận món hoặc biển số | Nhân viên trạm 1, Quản lý cửa hàng | `order-service` | Khách đọc mã nhận món; tìm được cả theo biển số. Chỉ đơn của cửa hàng mình. |
| **UC12** | Nhận đơn | Nhân viên trạm 1, Quản lý cửa hàng | `order-service` | Đối chiếu biển số qua camera, chọn cách thanh toán (tiền mặt / ZaloPay, đổi được khi chưa trả). `HOLD → AWAITING_PAYMENT`. |
| **UC13** | Thu tiền mặt | Nhân viên trạm 1, Quản lý cửa hàng | `payment-service`, `order-service` | Có ô tính tiền thối. Ghi giao dịch `CASH` rồi báo `order-service` `AWAITING_PAYMENT → CONFIRMED` (vào bếp). Bấm lại vẫn an toàn. |
| **UC14** | Sửa biển số xe | Nhân viên trạm 1, Quản lý cửa hàng | `order-service` | Biển số không khớp: xác minh tên / số điện thoại rồi sửa; ghi lịch sử người sửa. Chỉ khi đơn chưa thanh toán. (API cho khách tự sửa khi đơn còn `HOLD`, giao diện khách chưa có nút.) |
| **UC15** | Xem món đang hết | Nhân viên trạm 1 | `menu-service` | Khung **Món đang hết**: món bếp vừa báo (chờ quản lý xác nhận) và món đã tắt; có tiếng báo; đơn đang chờ có món đó được tô vàng để mời khách đổi món trước khi thu tiền. Chỉ xem, không duyệt. |
| **UC16** | Xem hàng đợi bếp | Bếp, Quản lý cửa hàng | `order-service` | Chỉ đơn đã thanh toán. Thứ tự gợi ý: đơn đang làm → đơn chờ quá 10 phút → đơn làm nhanh trước; khung gợi ý "Chờ quá lâu" và "Làm nhanh nhất". Bếp vẫn tự chọn đơn. |
| **UC17** | Làm món | Bếp, Quản lý cửa hàng | `order-service` | **Bắt đầu làm** (`CONFIRMED → PREPARING`, đặt **giờ hẹn xong** = giờ bắt đầu + số phút làm đơn; số phút làm đơn = món lâu nhất + 2 phút đóng gói) rồi **Món đã xong** (`PREPARING → READY`, mời khách ra trạm 2). |
| **UC18** | In phiếu đơn | Bếp, Quản lý cửa hàng | `order-service` | Phiếu 80mm (mã nhận món, biển số, món) dán lên túi; tự in khi có đơn mới nếu bật. |
| **UC19** | Báo hết món | Bếp | `menu-service` | Gửi báo (`sold_out_reports`, `PENDING`) cho cửa hàng mình kèm ghi chú; bếp **không** tự tắt món. Báo trùng món đang chờ thì không tạo báo mới. Báo hiện ngay ở trạm 1 (UC15) và ở quản lý (UC21). |
| **UC20** | Giao món | Nhân viên trạm 2, Quản lý cửa hàng | `order-service` | Danh sách đơn đã xong; khách đọc mã nhận món, đối chiếu biển số, `READY → COMPLETED`. Đơn đã bị sửa thì thu / trả tiền chênh lệch trước (UC34). |
| **UC21** | Duyệt báo hết món | Quản lý cửa hàng, Quản trị viên | `menu-service` | Số báo trên tab, banner và tiếng báo; báo chờ quá 5 phút tô đỏ. **Tắt món** (`APPROVED`, tắt món luôn) hoặc **Vẫn còn** (`REJECTED`). |
| **UC22** | Bật / tắt món tại cửa hàng | Quản lý cửa hàng, Quản trị viên | `menu-service` | Đổi `station_item_availability.is_available`. Tắt món thì các báo hết món đang chờ của món đó tự được duyệt. Bếp không có quyền này. |
| **UC23** | Theo dõi hành trình đơn | Quản lý cửa hàng | `order-service` | Từ `order_status_history`: đặt món trước → nhận đơn → thanh toán, vào bếp → bắt đầu làm → món đã xong → giao món (hoặc hủy); mỗi mốc có giờ, người làm và thời gian giữa 2 mốc. |
| **UC24** | Xem báo cáo đơn nhận trễ | Quản lý cửa hàng, Quản trị viên | `order-service` | Đơn từ lúc vào bếp tới lúc bếp bấm Bắt đầu làm mất từ ngưỡng (mặc định 10 phút) trở lên, kể cả đơn đang chờ. Quản lý: số liệu tổng + từng đơn (giờ vào bếp, giờ nhận và người nhận, giờ hẹn xong, giờ món xong, giờ giao). Quản trị viên: chỉ số liệu tổng toàn chuỗi và theo từng cửa hàng. |
| **UC25** | Xem thống kê | Quản lý cửa hàng, Quản trị viên | `order-service`, `feedback-service` | Doanh thu hôm nay và tổng doanh thu, số đơn hôm nay, đơn đang xử lý, đơn hoàn thành, đơn đã hủy, điểm đánh giá theo cửa hàng. |
| **UC26** | Xem đánh giá | Nhân viên trạm 1, Quản lý cửa hàng, Quản trị viên | `feedback-service` | Điểm trung bình, số sao, góp ý tiêu cực (1–2 sao) theo cửa hàng. |
| **UC27** | Quản lý cửa hàng | Quản lý cửa hàng, Quản trị viên | `menu-service` | Quản lý: sửa giờ mở cửa, `kitchen_capacity` của cửa hàng mình. Quản trị viên: thêm, sửa, cho ngừng hoạt động cửa hàng. |
| **UC28** | Quản lý tài khoản nhân viên | Quản lý cửa hàng, Quản trị viên | `auth-service` | Tạo, khóa / mở khóa tài khoản. Quản lý: nhân viên trạm 1, trạm 2, bếp của cửa hàng mình. Quản trị viên: thêm cả quản lý cửa hàng, ở mọi cửa hàng. |
| **UC29** | Bật / tắt mã giảm giá tại cửa hàng | Quản lý cửa hàng, Quản trị viên | `order-service` | Ghi / xóa dòng `coupon_station_off`; mã tắt tại cửa hàng thì khách đặt ở đó không dùng được. |
| **UC30** | Quản lý thực đơn | Quản trị viên | `menu-service` | Danh mục; món (tên, mô tả, giá, ảnh, số phút làm `prep_minutes`, ngừng bán). Áp dụng cho cả chuỗi. |
| **UC31** | Quản lý mã giảm giá | Quản trị viên | `order-service` | Tạo, sửa, xóa mã; bật / tắt mã cho cả chuỗi; xem cửa hàng nào đã tắt mã. |
| **UC32** | Báo không làm được món | Bếp, Quản lý cửa hàng | `order-service`, `menu-service` | Trên phiếu đơn **đã thanh toán, chưa xong** (`CONFIRMED` hoặc `PREPARING`, kể cả sau khi bấm Bắt đầu làm): chọn món trong đơn, ghi lý do → tạo `order_issues` (`OPEN`). Các món khác vẫn làm; chưa xử lý xong thì **không bấm được Món đã xong**. Tích "món đã hết hẳn" thì gửi luôn **Báo hết món** (UC19). Bếp **không** tự đổi món hay hủy đơn. |
| **UC33** | Gọi khách đổi món | Nhân viên trạm 1, Quản lý cửa hàng | `order-service`, `menu-service` | Hộp "Đơn cần gọi khách" (có tiếng báo) hiện mã nhận món, biển số, **số điện thoại**, món không làm được. Gọi khách rồi ghi: **đổi món** (chỉ món còn hàng, cùng số lượng), **bỏ món** (đơn còn món khác) hoặc **hủy đơn**. Có hiệu lực ngay, không cần quản lý duyệt; tính lại tiền (giữ cách giảm của mã giảm giá) và `settle_amount`; ghi lịch sử người sửa. Bếp thấy nhãn **ĐÃ SỬA**, in lại phiếu, bấm **Đã xem thay đổi** mới bấm được Món đã xong; đơn bị hủy hiện trong bếp tới khi bếp bấm Đã xem. |
| **UC34** | Thu / trả tiền chênh lệch | Nhân viên trạm 2, Quản lý cửa hàng | `order-service` | Đơn đã sửa: thẻ đơn và hộp giao món hiện "Thu thêm X" / "Trả lại X"; bấm Đã giao là ghi nhận đã thu / trả (`settled_at`). Đơn bị hủy: hộp "cần trả lại tiền", trả lại toàn bộ rồi bấm Đã trả. Luôn bằng **tiền mặt**, kể cả đơn trả ZaloPay. |

---

## 2. SƠ ĐỒ ERD (ENTITY RELATIONSHIP DIAGRAM - DATABASE PER SERVICE)

Hệ thống áp dụng mẫu **Database-per-Service**: 5 database độc lập trên PostgreSQL 16.
- **Đường nét liền**: Khóa ngoại vật lý (`FOREIGN KEY`) trong cùng 1 database.
- **Đường nét đứt**: Tham chiếu logic bằng ID giữa các database khác nhau (không dùng FK vật lý để đảm bảo tính độc lập của Microservices).
- **Phân quyền ở mức PostgreSQL**: mỗi service đăng nhập bằng tài khoản riêng và chỉ vào được database của mình (xem mục 2.1).

### 2.1. Tài khoản PostgreSQL theo từng service

| Service | Tài khoản | Database sở hữu | Vào database khác |
|---|---|---|---|
| `auth-service` | `auth_user` | `auth_db` | Bị chặn (`permission denied`) |
| `menu-service` | `menu_user` | `menu_db` | Bị chặn |
| `order-service` | `order_user` | `order_db` | Bị chặn |
| `payment-service` | `payment_user` | `payment_db` | Bị chặn |
| `feedback-service` | `feedback_user` | `feedback_db` | Bị chặn |

- `init-dbs.sh` tạo các tài khoản khi PostgreSQL khởi tạo lần đầu: mỗi tài khoản là **chủ** (`OWNER`) database của mình và quyền `CONNECT` mặc định của `PUBLIC` bị thu hồi.
- Tài khoản `admin` chỉ dùng để quản trị và xem dữ liệu, các service không dùng.
- Service cần dữ liệu của service khác thì **bắt buộc** gọi REST API nội bộ (mục 4), không thể truy vấn chéo database.
- Kiểm tra: `bash scripts/check-db-isolation.sh` thử 5 tài khoản × 5 database và in bảng kết quả.

```mermaid
erDiagram
    %% ===== 1. AUTH_DB =====
    users {
        int id PK
        varchar email UK
        varchar hashed_password
        varchar full_name
        varchar phone
        varchar role "CUSTOMER | STAFF | DELIVERY | KITCHEN | MANAGER | ADMIN"
        int station_id "Logical -> menu_db.stations.id (nhân viên, bếp, quản lý)"
        boolean is_active
        datetime created_at
    }
    refresh_tokens {
        int id PK
        int user_id "users.id"
        varchar token UK
        datetime expires_at
        boolean revoked
        datetime created_at
    }
    users ||--o{ refresh_tokens : "sở hữu"

    %% ===== 2. MENU_DB =====
    stations {
        int id PK
        varchar name
        varchar address
        varchar opening_hours
        boolean is_active
        int kitchen_capacity "Số đơn bếp làm cùng lúc"
        datetime created_at
    }
    categories {
        int id PK
        varchar name UK
        int sort_order
    }
    menu_items {
        int id PK
        int category_id FK
        varchar name
        varchar description
        int price "VND"
        varchar image_url
        int prep_minutes "Phút làm món"
        boolean is_active
        datetime created_at
    }
    station_item_availability {
        int id PK
        int station_id FK
        int item_id FK
        boolean is_available
        int updated_by "Logical -> auth_db.users.id"
        datetime updated_at
    }
    categories ||--o{ menu_items : "chứa"
    stations ||--o{ station_item_availability : "quản lý tồn"
    menu_items ||--o{ station_item_availability : "còn/hết tại trạm"
    sold_out_reports {
        int id PK
        int station_id FK
        int item_id FK
        varchar note
        varchar status "PENDING | APPROVED | REJECTED"
        int reported_by "Logical -> auth_db.users.id (bếp)"
        datetime reported_at
        int resolved_by "Logical -> auth_db.users.id (quản lý)"
        datetime resolved_at
    }
    stations ||--o{ sold_out_reports : "nhận báo"
    menu_items ||--o{ sold_out_reports : "bị báo hết"

    %% ===== 3. ORDER_DB =====
    orders {
        int id PK
        int customer_id "Logical -> auth_db.users.id"
        int station_id "Logical -> menu_db.stations.id"
        varchar license_plate
        varchar status "HOLD|AWAITING_PAYMENT|CONFIRMED|PREPARING|READY|COMPLETED|CANCELLED"
        varchar payment_method "ZALOPAY | CASH (chọn ở trạm 1)"
        varchar pickup_code "Mã nhận món 4 số"
        date pickup_date "UNIQUE(station_id, pickup_date, pickup_code)"
        varchar contact_phone
        datetime expected_arrival_at "Giờ hẹn tới trạm 1"
        datetime hold_expires_at "Hạn giữ đơn"
        datetime checked_in_at "Trạm 1 nhận đơn"
        datetime confirmed_at "Đã trả tiền, vào bếp"
        int subtotal
        int discount_amount
        int total_amount
        varchar coupon_code
        int prep_minutes "Phút làm cả đơn"
        datetime estimated_ready_at "Giờ hẹn xong (khi bếp bắt đầu làm)"
        int settle_amount "Tiền chênh lệch: + thu thêm, - trả lại"
        datetime settled_at "Trạm 2 đã thu / trả"
        datetime arrived_at "Cũ, đơn mới không dùng"
        datetime created_at
        datetime updated_at
    }
    order_issues {
        int id PK
        int order_id FK
        int menu_item_id "Logical -> menu_db.menu_items.id"
        varchar item_name
        int quantity
        varchar note
        varchar status "OPEN | RESOLVED"
        int reported_by "Logical -> auth_db.users.id (bếp)"
        datetime reported_at
        varchar resolution "SWAP | DROP | CANCEL_ORDER"
        int replacement_item_id "Logical -> menu_db.menu_items.id"
        varchar replacement_name
        int price_diff
        int resolved_by "Logical -> auth_db.users.id (trạm 1)"
        datetime resolved_at
        datetime kitchen_seen_at "Bếp bấm Đã xem thay đổi"
    }
    order_items {
        int id PK
        int order_id FK
        int menu_item_id "Logical -> menu_db.menu_items.id"
        varchar item_name "Snapshot tên"
        int unit_price "Snapshot giá"
        int quantity
        int prep_minutes "Snapshot phút làm"
    }
    order_status_history {
        int id PK
        int order_id FK
        varchar from_status
        varchar to_status
        int changed_by "Logical -> auth_db.users.id"
        varchar note
        datetime changed_at
    }
    coupons {
        int id PK
        varchar code UK
        varchar discount_type "PERCENT | FIXED"
        int discount_value
        date valid_from
        date valid_to
        boolean is_active
    }
    coupon_station_off {
        int id PK
        int coupon_id FK
        int station_id "Logical -> menu_db.stations.id"
        int changed_by "Logical -> auth_db.users.id"
        datetime changed_at
    }
    coupons ||--o{ coupon_station_off : "tắt tại cửa hàng"
    orders ||--|{ order_items : "gồm"
    orders ||--|{ order_status_history : "ghi lịch sử"
    orders ||--o{ order_issues : "món không làm được"

    %% ===== 4. PAYMENT_DB =====
    payments {
        int id PK
        int order_id "Logical -> order_db.orders.id"
        int customer_id "Logical -> auth_db.users.id"
        varchar method "ZALOPAY | CASH"
        int amount
        varchar status "PENDING|SUCCESS|FAILED"
        varchar txn_ref UK
        varchar vnp_transaction_no "Mã GD ZaloPay zp_trans_id (tên cột cũ)"
        varchar bank_code
        varchar note
        int collected_by "Logical -> auth_db.users.id"
        datetime created_at
        datetime paid_at
    }
    payment_callbacks {
        int id PK
        int payment_id FK
        varchar txn_ref
        text raw_params
        boolean signature_valid
        varchar response_code
        datetime received_at
    }
    payments ||--o{ payment_callbacks : "lưu log callback"

    %% ===== 5. FEEDBACK_DB =====
    reviews {
        int id PK
        int order_id UK "Logical -> order_db.orders.id"
        int customer_id "Logical -> auth_db.users.id"
        int station_id "Logical -> menu_db.stations.id"
        int rating "1 đến 5 sao"
        text comment "Bắt buộc nếu rating 1-2"
        datetime created_at
    }

    %% Tham chiếu logic giữa các Database
    stations ||..o{ users : "station_id (nhân viên)"
    users ||..o{ orders : "customer_id"
    stations ||..o{ orders : "station_id"
    menu_items ||..o{ order_items : "menu_item_id (snapshot)"
    stations ||..o{ coupon_station_off : "station_id"
    orders ||..o{ payments : "order_id"
    users ||..o{ payments : "customer_id"
    orders ||..o| reviews : "order_id"
    stations ||..o{ reviews : "station_id"
```

---

## 3. BẢNG QUAN HỆ CHI TIẾT CƠ SỞ DỮ LIỆU (16 BẢNG / 5 DATABASE)

### 3.1. Database `auth_db` (`auth-service`)

**Bảng `users`**
| Tên cột | Kiểu dữ liệu | Ràng buộc | Mô tả |
|---|---|---|---|
| `id` | `INTEGER` | `PK, AUTO_INCREMENT` | Khóa chính người dùng |
| `email` | `VARCHAR(255)` | `UNIQUE, NOT NULL, INDEX` | Email đăng nhập |
| `hashed_password` | `VARCHAR(255)` | `NOT NULL` | Mật khẩu đã băm bằng `bcrypt` |
| `full_name` | `VARCHAR(100)` | `NOT NULL` | Họ và tên |
| `phone` | `VARCHAR(20)` | `NULL` | Số điện thoại (10 số) |
| `role` | `VARCHAR(20)` | `NOT NULL, DEFAULT 'CUSTOMER'` | Vai trò: `CUSTOMER`, `STAFF` (trạm 1), `DELIVERY` (trạm 2), `KITCHEN` (bếp), `MANAGER` (quản lý 1 cửa hàng), `ADMIN` |
| `station_id` | `INTEGER` | `NULL` | Tham chiếu logic `menu_db.stations.id`; bắt buộc với `STAFF`, `DELIVERY`, `KITCHEN`, `MANAGER`; `NULL` với `CUSTOMER`, `ADMIN` |
| `is_active` | `BOOLEAN` | `NOT NULL, DEFAULT TRUE` | Trạng thái hoạt động (Khóa/Mở tài khoản) |
| `created_at` | `TIMESTAMP` | `NOT NULL` | Thời điểm tạo |

**Bảng `refresh_tokens`**
| Tên cột | Kiểu dữ liệu | Ràng buộc | Mô tả |
|---|---|---|---|
| `id` | `INTEGER` | `PK, AUTO_INCREMENT` | Khóa chính |
| `user_id` | `INTEGER` | `NOT NULL, INDEX` | ID người dùng (`users.id`) |
| `token` | `VARCHAR(255)` | `UNIQUE, NOT NULL, INDEX` | Chuỗi refresh token |
| `expires_at` | `TIMESTAMP` | `NOT NULL` | Thời gian hết hạn |
| `revoked` | `BOOLEAN` | `NOT NULL, DEFAULT FALSE` | Đã thu hồi hay chưa |
| `created_at` | `TIMESTAMP` | `NOT NULL` | Thời điểm tạo |

---

### 3.2. Database `menu_db` (`menu-service`)

**Bảng `stations`**
| Tên cột | Kiểu dữ liệu | Ràng buộc | Mô tả |
|---|---|---|---|
| `id` | `INTEGER` | `PK, AUTO_INCREMENT` | Mã cửa hàng |
| `name` | `VARCHAR(100)` | `NOT NULL` | Tên cửa hàng (vd: GoLane Quận 7) |
| `address` | `VARCHAR(255)` | `NOT NULL` | Địa chỉ |
| `opening_hours` | `VARCHAR(50)` | `NULL` | Giờ mở cửa (vd: `06:00 - 23:00` hoặc `24/7`) |
| `is_active` | `BOOLEAN` | `DEFAULT TRUE` | Đang hoạt động / Ngừng hoạt động |
| `kitchen_capacity` | `INTEGER` | `DEFAULT 2, NOT NULL` | Số đơn bếp làm được cùng lúc (1–20), dùng để ước lượng thời gian chờ |
| `created_at` | `TIMESTAMPTZ` | `DEFAULT NOW()` | Thời điểm tạo |

**Bảng `categories`**
| Tên cột | Kiểu dữ liệu | Ràng buộc | Mô tả |
|---|---|---|---|
| `id` | `INTEGER` | `PK, AUTO_INCREMENT` | Mã danh mục |
| `name` | `VARCHAR(100)` | `UNIQUE, NOT NULL` | Tên danh mục (Burger, Gà rán, Đồ uống...) |
| `sort_order` | `INTEGER` | `DEFAULT 0` | Thứ tự hiển thị |

**Bảng `menu_items`**
| Tên cột | Kiểu dữ liệu | Ràng buộc | Mô tả |
|---|---|---|---|
| `id` | `INTEGER` | `PK, AUTO_INCREMENT` | Mã món ăn |
| `category_id` | `INTEGER` | `FK -> categories(id), INDEX` | Thuộc danh mục |
| `name` | `VARCHAR(100)` | `NOT NULL` | Tên món |
| `description` | `VARCHAR(500)` | `NULL` | Mô tả món |
| `price` | `INTEGER` | `NOT NULL` | Giá bán chung (VND) |
| `image_url` | `VARCHAR(500)` | `NULL` | Đường dẫn ảnh món |
| `prep_minutes` | `INTEGER` | `DEFAULT 3, NOT NULL` | Số phút bếp làm món này (1–60); số lượng không cộng thêm vì các phần làm song song |
| `is_active` | `BOOLEAN` | `DEFAULT TRUE` | Còn kinh doanh hay ngừng bán |
| `created_at` | `TIMESTAMPTZ` | `DEFAULT NOW()` | Thời điểm tạo |

**Bảng `station_item_availability`**
| Tên cột | Kiểu dữ liệu | Ràng buộc | Mô tả |
|---|---|---|---|
| `id` | `INTEGER` | `PK, AUTO_INCREMENT` | Khóa chính |
| `station_id` | `INTEGER` | `FK -> stations(id), INDEX` | Cửa hàng |
| `item_id` | `INTEGER` | `FK -> menu_items(id), INDEX` | Món ăn (Cặp `station_id, item_id` là `UNIQUE`) |
| `is_available` | `BOOLEAN` | `DEFAULT TRUE` | Còn món (`TRUE`) / đã tắt món, khách thấy "Hết món" (`FALSE`) |
| `updated_by` | `INTEGER` | `NULL` | Quản lý cửa hàng / quản trị viên đổi gần nhất (`auth_db.users.id`) |
| `updated_at` | `TIMESTAMPTZ` | `DEFAULT NOW()` | Thời điểm cập nhật |

**Bảng `sold_out_reports`** (bếp báo hết món, quản lý cửa hàng / quản trị viên duyệt)
| Tên cột | Kiểu dữ liệu | Ràng buộc | Mô tả |
|---|---|---|---|
| `id` | `INTEGER` | `PK, AUTO_INCREMENT` | Khóa chính |
| `station_id` | `INTEGER` | `FK -> stations(id), INDEX` | Cửa hàng |
| `item_id` | `INTEGER` | `FK -> menu_items(id), INDEX` | Món bị báo hết |
| `note` | `VARCHAR(200)` | `NULL` | Ghi chú của bếp (vd. "hết bò") |
| `status` | `VARCHAR(10)` | `DEFAULT 'PENDING', INDEX` | `PENDING` chờ duyệt, `APPROVED` đã tắt món, `REJECTED` vẫn còn |
| `reported_by` | `INTEGER` | `NULL` | Tài khoản bếp gửi báo (`auth_db.users.id`) |
| `reported_at` | `TIMESTAMPTZ` | `DEFAULT NOW()` | Thời điểm báo |
| `resolved_by` | `INTEGER` | `NULL` | Quản lý cửa hàng / quản trị viên đã duyệt (tham chiếu logic `auth_db.users.id`) |
| `resolved_at` | `TIMESTAMPTZ` | `NULL` | Thời điểm xử lý |

---

### 3.3. Database `order_db` (`order-service`)

**Bảng `orders`**
| Tên cột | Kiểu dữ liệu | Ràng buộc | Mô tả |
|---|---|---|---|
| `id` | `INTEGER` | `PK, AUTO_INCREMENT` | Mã đơn hàng |
| `customer_id` | `INTEGER` | `NOT NULL, INDEX` | Tham chiếu logic `auth_db.users.id` |
| `station_id` | `INTEGER` | `NOT NULL, INDEX` | Tham chiếu logic `menu_db.stations.id` |
| `license_plate` | `VARCHAR(20)` | `NOT NULL` | Biển số xe nhận món |
| `status` | `VARCHAR(20)` | `NOT NULL, INDEX` | `HOLD`, `AWAITING_PAYMENT`, `CONFIRMED`, `PREPARING`, `READY`, `COMPLETED`, `CANCELLED` (đơn cũ có thể còn `PENDING_PAYMENT`, `ARRIVED`) |
| `payment_method` | `VARCHAR(10)` | `NULL` | `ZALOPAY` hoặc `CASH`, khách chọn ở trạm 1 |
| `pickup_code` | `VARCHAR(4)` | `INDEX` | Mã nhận món 4 số; `UNIQUE (station_id, pickup_date, pickup_code)` |
| `pickup_date` | `DATE` | `NULL` | Ngày đặt theo giờ Việt Nam (để mã không trùng trong ngày) |
| `contact_phone` | `VARCHAR(15)` | `NULL` | Số điện thoại khách, trạm 1 dùng khi cần gọi |
| `expected_arrival_at` | `TIMESTAMPTZ` | `NULL` | Giờ khách hẹn tới trạm 1 (15/30/45 phút sau khi đặt) |
| `hold_expires_at` | `TIMESTAMPTZ` | `NULL` | Hạn giữ đơn = giờ hẹn + 10 phút; quá hạn thì trạm 1 được hủy |
| `checked_in_at` | `TIMESTAMPTZ` | `NULL` | Lúc trạm 1 nhận đơn (`HOLD → AWAITING_PAYMENT`) |
| `confirmed_at` | `TIMESTAMPTZ` | `NULL` | Lúc khách trả tiền xong, đơn vào bếp (dùng để xếp hàng đợi) |
| `subtotal` | `INTEGER` | `DEFAULT 0` | Tạm tính (VND) |
| `discount_amount` | `INTEGER` | `DEFAULT 0` | Số tiền giảm giá (VND) |
| `total_amount` | `INTEGER` | `DEFAULT 0` | Tổng thanh toán (VND) |
| `coupon_code` | `VARCHAR(30)` | `NULL` | Mã giảm giá đã áp dụng |
| `prep_minutes` | `INTEGER` | `DEFAULT 0, NOT NULL` | Số phút làm cả đơn = món lâu nhất trong đơn + 2 phút dán phiếu, đóng túi |
| `estimated_ready_at` | `TIMESTAMPTZ` | `NULL` | Giờ hẹn xong; chỉ được đặt khi bếp bấm "Bắt đầu làm" (= giờ bắt đầu + `prep_minutes`), trước đó là `NULL` |
| `settle_amount` | `INTEGER` | `DEFAULT 0, NOT NULL` | Tiền chênh lệch sau khi trạm 1 đổi / bỏ món / hủy đơn vì cửa hàng hết món: `> 0` trạm 2 thu thêm, `< 0` trạm 2 trả lại (tiền mặt) |
| `settled_at` | `TIMESTAMPTZ` | `NULL` | Lúc trạm 2 đã thu / trả xong tiền chênh lệch |
| `arrived_at` | `TIMESTAMPTZ` | `NULL` | Cách làm cũ, đơn mới không dùng |
| `created_at` | `TIMESTAMPTZ` | `DEFAULT NOW()` | Thời điểm đặt đơn |
| `updated_at` | `TIMESTAMPTZ` | `DEFAULT NOW()` | Thời điểm cập nhật cuối |

**Bảng `order_items`**
| Tên cột | Kiểu dữ liệu | Ràng buộc | Mô tả |
|---|---|---|---|
| `id` | `INTEGER` | `PK, AUTO_INCREMENT` | Khóa chính |
| `order_id` | `INTEGER` | `FK -> orders(id), INDEX` | Thuộc đơn hàng |
| `menu_item_id` | `INTEGER` | `NOT NULL` | Tham chiếu logic `menu_db.menu_items.id` |
| `item_name` | `VARCHAR(100)` | `NOT NULL` | **Snapshot** tên món lúc đặt |
| `unit_price` | `INTEGER` | `NOT NULL` | **Snapshot** đơn giá lúc đặt |
| `quantity` | `INTEGER` | `NOT NULL` | Số lượng |
| `prep_minutes` | `INTEGER` | `DEFAULT 3, NOT NULL` | **Snapshot** số phút làm món lúc đặt |

**Bảng `order_issues`** (bếp không làm được một món trong đơn đã thanh toán)
| Tên cột | Kiểu dữ liệu | Ràng buộc | Mô tả |
|---|---|---|---|
| `id` | `INTEGER` | `PK, AUTO_INCREMENT` | Khóa chính |
| `order_id` | `INTEGER` | `FK -> orders(id), INDEX` | Đơn hàng |
| `menu_item_id` | `INTEGER` | `NOT NULL` | Món không làm được (tham chiếu logic `menu_db.menu_items.id`) |
| `item_name` | `VARCHAR(100)` | `NOT NULL` | Tên món lúc báo |
| `quantity` | `INTEGER` | `NOT NULL` | Số phần của món trong đơn |
| `note` | `VARCHAR(200)` | `NULL` | Lý do bếp ghi |
| `status` | `VARCHAR(10)` | `NOT NULL, INDEX` | `OPEN` (chờ trạm 1 gọi khách), `RESOLVED` (đã ghi lựa chọn) |
| `reported_by` | `INTEGER` | `NULL` | Tài khoản bếp báo (tham chiếu logic `auth_db.users.id`) |
| `reported_at` | `TIMESTAMPTZ` | `DEFAULT NOW()` | Lúc báo |
| `resolution` | `VARCHAR(15)` | `NULL` | `SWAP` (đổi món), `DROP` (bỏ món), `CANCEL_ORDER` (hủy đơn) |
| `replacement_item_id` | `INTEGER` | `NULL` | Món thay thế khi `SWAP` (tham chiếu logic `menu_db.menu_items.id`) |
| `replacement_name` | `VARCHAR(100)` | `NULL` | Tên món thay thế |
| `price_diff` | `INTEGER` | `DEFAULT 0` | Tiền đơn thay đổi do lần xử lý này (+ thu thêm, - trả lại) |
| `resolved_by` | `INTEGER` | `NULL` | Nhân viên trạm 1 / quản lý ghi lựa chọn (tham chiếu logic `auth_db.users.id`) |
| `resolved_at` | `TIMESTAMPTZ` | `NULL` | Lúc ghi lựa chọn |
| `kitchen_seen_at` | `TIMESTAMPTZ` | `NULL` | Lúc bếp bấm "Đã xem thay đổi"; còn `NULL` thì bếp chưa bấm được "Món đã xong" |

**Bảng `order_status_history`**
| Tên cột | Kiểu dữ liệu | Ràng buộc | Mô tả |
|---|---|---|---|
| `id` | `INTEGER` | `PK, AUTO_INCREMENT` | Khóa chính |
| `order_id` | `INTEGER` | `FK -> orders(id), INDEX` | Đơn hàng |
| `from_status` | `VARCHAR(20)` | `NULL` | Trạng thái cũ |
| `to_status` | `VARCHAR(20)` | `NOT NULL` | Trạng thái mới |
| `changed_by` | `INTEGER` | `NULL` | Tham chiếu logic `auth_db.users.id` (`NULL` nếu hệ thống tự đổi) |
| `note` | `VARCHAR(200)` | `NULL` | Ghi chú (vd: "Trạm 1 nhận đơn, khách trả tiền mặt", "Sửa biển số ...") |
| `changed_at` | `TIMESTAMPTZ` | `DEFAULT NOW()` | Thời điểm chuyển trạng thái |

**Bảng `coupons`**
| Tên cột | Kiểu dữ liệu | Ràng buộc | Mô tả |
|---|---|---|---|
| `id` | `INTEGER` | `PK, AUTO_INCREMENT` | Khóa chính |
| `code` | `VARCHAR(30)` | `UNIQUE, NOT NULL, INDEX` | Mã giảm giá |
| `discount_type` | `VARCHAR(10)` | `NOT NULL` | `PERCENT` hoặc `FIXED` |
| `discount_value` | `INTEGER` | `NOT NULL` | Giá trị giảm (% hoặc VND) |
| `valid_from` | `DATE` | `NOT NULL` | Ngày bắt đầu hiệu lực |
| `valid_to` | `DATE` | `NOT NULL` | Ngày hết hạn |
| `is_active` | `BOOLEAN` | `DEFAULT TRUE` | Quản trị viên bật / tắt mã cho cả chuỗi |

**Bảng `coupon_station_off`** (mã bị quản lý tắt ở một cửa hàng; không có dòng = mã dùng được)
| Tên cột | Kiểu dữ liệu | Ràng buộc | Mô tả |
|---|---|---|---|
| `id` | `INTEGER` | `PK, AUTO_INCREMENT` | Khóa chính |
| `coupon_id` | `INTEGER` | `FK -> coupons(id) ON DELETE CASCADE, INDEX` | Mã giảm giá (cặp `coupon_id, station_id` là `UNIQUE`) |
| `station_id` | `INTEGER` | `INDEX` | Tham chiếu logic `menu_db.stations.id` |
| `changed_by` | `INTEGER` | `NULL` | Quản lý cửa hàng / quản trị viên đã tắt (tham chiếu logic `auth_db.users.id`) |
| `changed_at` | `TIMESTAMPTZ` | `DEFAULT NOW()` | Thời điểm tắt |

---

### 3.4. Database `payment_db` (`payment-service`)

**Bảng `payments`**
| Tên cột | Kiểu dữ liệu | Ràng buộc | Mô tả |
|---|---|---|---|
| `id` | `INTEGER` | `PK, AUTO_INCREMENT` | Mã giao dịch nội bộ |
| `order_id` | `INTEGER` | `NOT NULL, INDEX` | Tham chiếu logic `order_db.orders.id` |
| `customer_id` | `INTEGER` | `NOT NULL, INDEX` | Tham chiếu logic `auth_db.users.id` |
| `method` | `VARCHAR(10)` | `NOT NULL` | `ZALOPAY` hoặc `CASH` |
| `amount` | `INTEGER` | `NOT NULL` | Số tiền (VND) |
| `status` | `VARCHAR(10)` | `DEFAULT 'PENDING', INDEX` | `PENDING`, `SUCCESS`, `FAILED` |
| `txn_ref` | `VARCHAR(40)` | `UNIQUE, NOT NULL, INDEX` | Mã tham chiếu giao dịch gửi ZaloPay (`app_trans_id`, dạng `yymmdd_...`) |
| `vnp_transaction_no` | `VARCHAR(40)` | `NULL` | Mã giao dịch ZaloPay trả về (`zp_trans_id`; giữ tên cột từ bản VNPay cũ; trong code là `transaction_no`) |
| `bank_code` | `VARCHAR(20)` | `NULL` | Mã ngân hàng / phương thức |
| `note` | `VARCHAR(200)` | `NULL` | Ghi chú |
| `collected_by` | `INTEGER` | `NULL` | Nhân viên trạm 1 hoặc quản lý cửa hàng đã thu tiền mặt (`auth_db.users.id`) |
| `created_at` | `TIMESTAMPTZ` | `DEFAULT NOW()` | Thời điểm tạo |
| `paid_at` | `TIMESTAMPTZ` | `NULL` | Thời điểm thanh toán thành công |

**Bảng `payment_callbacks`**
| Tên cột | Kiểu dữ liệu | Ràng buộc | Mô tả |
|---|---|---|---|
| `id` | `INTEGER` | `PK, AUTO_INCREMENT` | Khóa chính |
| `payment_id` | `INTEGER` | `FK -> payments(id), NULL, INDEX` | Giao dịch tương ứng |
| `txn_ref` | `VARCHAR(60)` | `NOT NULL, INDEX` | Mã tham chiếu |
| `raw_params` | `TEXT` | `NOT NULL` | Dữ liệu gốc ZaloPay gửi về hoặc kết quả tra cứu (để đối soát) |
| `signature_valid` | `BOOLEAN` | `NOT NULL` | Chữ ký HMAC-SHA256 hợp lệ hay không |
| `response_code` | `VARCHAR(5)` | `NULL` | Mã phản hồi từ ZaloPay (`1` = thành công) |
| `received_at` | `TIMESTAMPTZ` | `DEFAULT NOW()` | Thời điểm nhận callback |

---

### 3.5. Database `feedback_db` (`feedback-service`)

**Bảng `reviews`**
| Tên cột | Kiểu dữ liệu | Ràng buộc | Mô tả |
|---|---|---|---|
| `id` | `INTEGER` | `PK, AUTO_INCREMENT` | Khóa chính |
| `order_id` | `INTEGER` | `UNIQUE, NOT NULL, INDEX` | Tham chiếu logic `order_db.orders.id` (Mỗi đơn chỉ 1 đánh giá) |
| `customer_id` | `INTEGER` | `NOT NULL, INDEX` | Tham chiếu logic `auth_db.users.id` |
| `station_id` | `INTEGER` | `NOT NULL, INDEX` | Tham chiếu logic `menu_db.stations.id` |
| `rating` | `INTEGER` | `NOT NULL` | Số sao từ `1` đến `5` |
| `comment` | `TEXT` | `NULL` | Nội dung góp ý (Bắt buộc nếu `rating` là `1` hoặc `2`) |
| `created_at` | `TIMESTAMP` | `NOT NULL` | Thời điểm đánh giá |


---

## 4. SƠ ĐỒ KIẾN TRÚC MICROSERVICES TỔNG THỂ

Sơ đồ dưới đây thể hiện đầy đủ kiến trúc **GoLane Drive-Thru** đang chạy trong Docker Compose, bao gồm tầng Gateway, 5 Microservices, 5 Database độc lập, 4 luồng gọi nội bộ (`X-Internal-Key`), cổng thanh toán ZaloPay Sandbox và hệ thống giám sát Prometheus + Grafana.

```mermaid
flowchart TB
    Client["Trình duyệt Web (React 18)<br/>Khách hàng · Trạm 1 · Bếp · Trạm 2<br/>Quản lý cửa hàng · Quản trị viên"]
    ZaloPay["ZaloPay Sandbox API<br/>(Dịch vụ bên ngoài)"]
    Ngrok["ngrok HTTPS Tunnel<br/>(Public Internet URL)"]

    subgraph Docker["Docker Compose Network (drivethru-network)"]
        GW["API Gateway - Nginx (:8080)<br/>Phục vụ React build + Định tuyến /api/*<br/>Chặn /internal/* và /metrics (404)"]

        subgraph Services["5 Microservices FastAPI (Python 3.12)"]
            AUTH["auth-service (:8001)<br/>Đăng ký, Login, JWT (role, station_id)<br/>Tài khoản trạm 1 / trạm 2 / bếp / quản lý"]
            MENU["menu-service (:8002)<br/>Cửa hàng, Menu, Còn/Hết món<br/>Bếp báo hết món, quản lý duyệt"]
            ORDER["order-service (:8003)<br/>Đặt đơn, Trạm 1 / Bếp / Trạm 2, Hàng đợi<br/>Ước lượng giờ xong, Coupon theo cửa hàng<br/>Hành trình đơn, Báo cáo nhận trễ"]
            PAY["payment-service (:8004)<br/>ZaloPay, Tiền mặt"]
            FB["feedback-service (:8005)<br/>Đánh giá 1-5 sao, Thống kê"]
        end

        subgraph DB["PostgreSQL 16 (:5432) — Database-per-Service, mỗi service 1 tài khoản"]
            DB1[("auth_db")]
            DB2[("menu_db")]
            DB3[("order_db")]
            DB4[("payment_db")]
            DB5[("feedback_db")]
        end

        subgraph Mon["Hệ thống Giám sát"]
            PROM["Prometheus (:9090)<br/>Scrape /metrics mỗi 15s"]
            GRAF["Grafana (:3000)<br/>Dashboard 10 biểu đồ"]
        end
    end

    Client -->|HTTPS| Ngrok
    Ngrok --> GW
    Client -.->|Local :8080| GW
    ZaloPay -.->|Callback| Ngrok

    GW -->|/api/auth| AUTH
    GW -->|/api/menu| MENU
    GW -->|/api/orders| ORDER
    GW -->|/api/payments| PAY
    GW -->|/api/reviews| FB

    AUTH --> DB1
    MENU --> DB2
    ORDER --> DB3
    PAY --> DB4
    FB --> DB5

    %% Gọi nội bộ giữa các service (REST + X-Internal-Key)
    ORDER -->|"(1) Lấy giá, số phút làm, kiểm tra món<br/>(1b) Công suất bếp"| MENU
    PAY -->|"(2) Lấy tổng tiền & xác nhận đã trả"| ORDER
    ORDER -->|"(3) Kiểm tra đơn đã thanh toán"| PAY
    FB -->|"(4) Kiểm tra đơn COMPLETED"| ORDER
    PAY <-->|Tạo đơn / Tra cứu| ZaloPay

    PROM -.->|Scrape /metrics| Services
    GRAF -.->|PromQL| PROM
```

### Bảng tổng hợp giao tiếp nội bộ giữa các Microservices:

| STT | Service gọi | Service nhận | Endpoint nội bộ (`X-Internal-Key`) | Mục đích nghiệp vụ |
| :---: | :--- | :--- | :--- | :--- |
| **1** | `order-service` | `menu-service` | `GET /internal/items?station_id=&ids=` | Lấy tên, giá gốc, số phút làm và kiểm tra món còn bán tại cửa hàng. |
| **1b** | `order-service` | `menu-service` | `GET /internal/stations` | Lấy số đơn bếp làm cùng lúc của từng cửa hàng để ước lượng thời gian chờ (lỗi thì dùng mặc định 2, không chặn đặt đơn). |
| **2** | `payment-service` | `order-service` | `GET /internal/orders/{id}` & `POST .../payment-confirmed` | Lấy số tiền cần thu; khi đã thu tiền mặt ở trạm 1 hoặc ZaloPay báo thành công thì chuyển đơn `AWAITING_PAYMENT → CONFIRMED` (vào bếp, kèm cách trả thật sự). |
| **3** | `order-service` | `payment-service` | `GET /internal/payments/order/{id}/paid?sync=true` | Trước khi hủy đơn đang chờ trả ZaloPay, payment-service hỏi lại ZaloPay các giao dịch đang chờ để không hủy nhầm đơn khách vừa trả xong. |
| **4** | `feedback-service` | `order-service` | `GET /internal/orders/{id}` | Xác minh đơn hàng đã `COMPLETED` và đúng chủ sở hữu trước khi cho phép đánh giá. |

---

## 5. SƠ ĐỒ MÁY TRẠNG THÁI ĐƠN HÀNG (ORDER STATE MACHINE)

```mermaid
stateDiagram-v2
    [*] --> HOLD: Khách đặt món trước trên web (có mã nhận món, chưa trả tiền)

    HOLD --> AWAITING_PAYMENT: Trạm 1 nhận đơn (khách đọc mã nhận món, biển số khớp)
    HOLD --> CANCELLED: Hủy đơn chưa thanh toán (khách / trạm 1 / quản lý cửa hàng)

    AWAITING_PAYMENT --> CONFIRMED: Thanh toán xong (thu tiền mặt / ZaloPay), đơn vào bếp
    AWAITING_PAYMENT --> CANCELLED: Hủy đơn chưa thanh toán (khách / trạm 1 / quản lý cửa hàng)

    CONFIRMED --> PREPARING: Bếp bấm "Bắt đầu làm" (có giờ hẹn xong)
    CONFIRMED --> CANCELLED: Hết món, trạm 1 gọi khách, khách chọn hủy (trạm 2 trả lại tiền)
    PREPARING --> READY: Bếp dán phiếu, bấm "Món đã xong" (mời ra trạm 2)
    PREPARING --> CANCELLED: Hết món, trạm 1 gọi khách, khách chọn hủy (trạm 2 trả lại tiền)
    READY --> COMPLETED: Trạm 2 đối chiếu mã nhận món + biển số, giao món

    COMPLETED --> [*]: Khách được đánh giá 1-5 sao
    CANCELLED --> [*]
```

> **Ghi chú nghiệp vụ**: khách và trạm 1 chỉ hủy được đơn **chưa trả tiền** (UC08). Đơn đã trả tiền chỉ bị sửa / hủy khi **bếp không làm được món** (UC32): trạm 1 gọi khách và ghi lựa chọn (UC33), trạm 2 thu thêm / trả lại tiền chênh lệch bằng tiền mặt (UC34). Có món còn `OPEN` hoặc bếp chưa bấm "Đã xem thay đổi" thì đơn chưa sang `READY` được. Đơn quá hạn giữ **không tự hủy**: trạm 1 thấy đơn tô đỏ kèm số điện thoại và quyết định. Xe sau trạm 1 chờ ở bãi, chỉ ra trạm 2 khi món đã xong, nên không có xe nào chặn làn.
