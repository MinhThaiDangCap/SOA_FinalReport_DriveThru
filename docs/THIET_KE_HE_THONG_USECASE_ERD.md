# 📐 TÀI LIỆU PHÂN TÍCH & THIẾT KẾ HỆ THỐNG GOLANE DRIVE-THRU

Tài liệu này được tổng hợp **nhất quán 100% với mã nguồn thực tế** của 5 microservices (`auth-service`, `menu-service`, `order-service`, `payment-service`, `feedback-service`), phục vụ trực tiếp cho phần **1. Phân tích & thiết kế hệ thống (1.5đ)** trong báo cáo cuối kỳ.

---

## 1. SƠ ĐỒ USE CASE (6 TÁC NHÂN + 1 HỆ THỐNG NGOÀI)

Mô hình vận hành **2 trạm**: khách **đặt món trước** trên web (chưa trả tiền) và nhận **mã nhận món** 4 số → tới **trạm 1** đọc mã, nhân viên đối chiếu biển số, khách **thanh toán** → đơn **vào bếp**, xe chờ ở bãi → **món đã xong**, khách ra **trạm 2** đọc mã **nhận món**.

> **Bản vẽ draw.io:** [`docs/diagrams/GoLane_ThietKe.drawio`](diagrams/GoLane_ThietKe.drawio), 15 trang: 1–5 sơ đồ use case (mục 1.3 → 1.7); 6 ERD tổng thể 16 bảng; 7 tham chiếu giữa các database (mục 2); 8–12 chi tiết từng database (mục 3); 13 kiến trúc microservice (mục 4); 14 máy trạng thái đơn hàng (mục 5); 15 so sánh quản lý cửa hàng và quản trị viên (mục 1.7). Ảnh PNG của từng trang nằm trong [`docs/diagrams/png/`](diagrams/png/). Mở file draw.io bằng [app.diagrams.net](https://app.diagrams.net) (File → Open from → Device) hoặc draw.io Desktop để chỉnh sửa.

### 1.1. Thuật ngữ dùng thống nhất

Toàn bộ tài liệu, giao diện và sơ đồ dùng đúng các từ dưới đây.

| Thuật ngữ | Nghĩa | Không dùng |
|---|---|---|
| **Cửa hàng** | Một điểm bán drive-thru (`stations` trong database) | chi nhánh, trạm (khi nói về cả cửa hàng) |
| **Trạm 1** | Cửa sổ thứ nhất: tiếp nhận đơn và thanh toán | quầy, check-in point |
| **Trạm 2** | Cửa sổ thứ hai: giao món | quầy giao |
| **Mã nhận món** | Mã 4 số của đơn, không trùng trong ngày tại một cửa hàng | mã đơn, pickup code |
| **Đặt món trước** | Khách tạo đơn trên web, đơn ở trạng thái `HOLD`, chưa trả tiền | đặt hàng, giữ chỗ |
| **Tiếp nhận đơn** | Trạm 1 xác nhận khách đã tới, biển số khớp (`HOLD → AWAITING_PAYMENT`) | nhận đơn, check-in |
| **Thanh toán** | Trả tiền mặt ở trạm 1 hoặc ZaloPay; xong thì đơn **vào bếp** (`CONFIRMED`) | |
| **Làm món** | Bếp bấm **Bắt đầu làm** (`PREPARING`) rồi **Món đã xong** (`READY`) | chế biến món |
| **Giao món** | Trạm 2 đưa món cho khách (`COMPLETED`) | trả đơn |
| **Báo hết món** | Bếp gửi báo một món đã hết nguyên liệu; bếp không tự tắt món | |
| **Không làm được món** | Bếp báo một món trong **một đơn đã thanh toán** không làm được (hết nguyên liệu giữa chừng, rơi, hỏng máy) | hủy món |
| **Xử lý món không làm được** | Trạm 1 gọi số điện thoại của đơn và ghi lựa chọn của khách: **đổi món**, **bỏ món** hoặc **hủy đơn**; có hiệu lực ngay | gọi khách đổi món |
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
| **Nhân viên trạm 1** | `STAFF` | Có | Tìm đơn, tiếp nhận đơn, thu tiền mặt, sửa biển số, hủy đơn chưa thanh toán, xem món đang hết, xem đánh giá |
| **Bếp** | `KITCHEN` | Có | Xem hàng đợi bếp, làm món, in phiếu, báo hết món |
| **Nhân viên trạm 2** | `DELIVERY` | Có | Giao món |
| **Quản lý cửa hàng** | `MANAGER` | Có | Giám sát cửa hàng mình (**không** làm thay trạm 1, bếp, trạm 2): duyệt báo hết món, bật / tắt món, theo dõi hành trình đơn, báo cáo đơn trễ (nhận trễ, làm quá giờ hẹn), thống kê, đánh giá, sửa thông tin cửa hàng, quản lý tài khoản nhân viên, bật / tắt mã giảm giá tại cửa hàng |
| **Quản trị viên** | `ADMIN` | Không | Quản lý cửa hàng, thực đơn, mã giảm giá, tài khoản (kể cả quản lý cửa hàng) cho cả chuỗi; duyệt báo hết món, bật / tắt món ở mọi cửa hàng; xem thống kê, báo cáo, đánh giá **dạng số liệu tổng**. **Không** xem hay thao tác từng đơn (API đơn hàng trả `403`) |
| **ZaloPay Sandbox** | Hệ thống ngoài | — | Nhận thanh toán online, gửi callback, cho tra cứu trạng thái giao dịch |

Nhân viên trạm 1, bếp, nhân viên trạm 2 và quản lý cửa hàng **gắn với một cửa hàng** (`station_id` trong JWT) và chỉ thấy, chỉ thao tác dữ liệu của cửa hàng đó.

### 1.3. Sơ đồ use case tổng quát (theo nhóm chức năng)

Mọi tác nhân đều dùng **UC01 Đăng nhập** (khách hàng còn có **UC02 Đăng ký tài khoản**), nên sơ đồ tổng quát không vẽ lại.

![Sơ đồ use case tổng quát](diagrams/png/01_usecase_tong_quat.png)

- Quản lý cửa hàng **không** kế thừa nhân viên trạm 1, bếp, nhân viên trạm 2: màn hình và API vận hành đơn chỉ dành cho đúng vai trò đó. Quản lý chỉ giám sát (xem được từng đơn) và quản lý cửa hàng của mình (UC25 – UC33).
- Quản trị viên **không** vận hành đơn; chỉ giám sát (số liệu tổng) và quản trị cả chuỗi bằng bộ use case riêng (UC34 – UC41).

### 1.4. Sơ đồ use case chi tiết: Khách hàng

![Use case khách hàng](diagrams/png/02_usecase_khach_hang.png)

### 1.5. Sơ đồ use case chi tiết: Vận hành cửa hàng (trạm 1, bếp, trạm 2)

![Use case vận hành cửa hàng](diagrams/png/03_usecase_van_hanh_cua_hang.png)

Mỗi use case vận hành chỉ do đúng vai trò của trạm đó làm. Quản lý cửa hàng và quản trị viên **không** có các use case này (API trả `403`); quản lý chỉ **xem** đơn của cả 3 trạm (UC27) và đơn trễ (UC28), không bấm thay.

Hủy đơn có hai use case khác nhau: **UC08** khách tự hủy trên app trước khi thanh toán; **UC17** nhân viên trạm 1 hủy đơn quá giờ hẹn sau khi gọi điện và khách xác nhận không tới.

### 1.6. Sơ đồ use case chi tiết: Quản lý cửa hàng (giám sát một cửa hàng)

![Use case quản lý cửa hàng](diagrams/png/04_usecase_quan_ly_cua_hang.png)

Mọi use case của quản lý cửa hàng (UC25 – UC33) chỉ áp dụng cho **cửa hàng của mình** và xem được **từng đơn**. Quản lý **không** làm thay việc vận hành đơn của trạm 1, bếp, trạm 2 (mục 1.5).

### 1.7. Sơ đồ use case chi tiết: Quản trị viên (cả chuỗi, chỉ số liệu tổng)

![Use case quản trị viên](diagrams/png/05_usecase_quan_tri_vien.png)

Quản trị viên có **bộ use case riêng** (UC34 – UC41), không dùng chung với quản lý cửa hàng: làm trên **toàn chuỗi** nhưng chỉ thấy **số liệu tổng**, không vận hành và không xem từng đơn (API đơn hàng trả `403`). Chỉ quản trị viên được sửa thực đơn chung, tạo / xóa mã giảm giá, thêm / đóng cửa hàng và tạo tài khoản quản lý cửa hàng.

**So sánh quản lý cửa hàng và quản trị viên:**

![So sánh quản lý cửa hàng và quản trị viên](diagrams/png/15_so_sanh_quan_ly_va_quan_tri.png)

Ghi chú cách vẽ: đường liền (không mũi tên) là tác nhân tham gia use case; đường đứt có mũi tên là quan hệ giữa các use case. Tên use case là **mục tiêu của người dùng**, bắt đầu bằng động từ, dùng đúng thuật ngữ ở mục 1.1. `«include»` là bước luôn có (tiếp nhận đơn luôn phải tìm đơn và kiểm tra món hết trước khi thu tiền; làm món luôn kèm in phiếu; đặt món luôn chọn món từ thực đơn; duyệt "Tắt món" luôn tắt món). `«extend»` chỉ xảy ra khi có điều kiện (khách nhập mã giảm giá; khách trả tiền mặt).
### 1.8. Bảng phân quyền: tác nhân × use case

✔ = được làm; **CH** = chỉ trong cửa hàng của mình; **Tổng** = chỉ số liệu tổng, không xem từng đơn.

| Use case | Khách hàng | Trạm 1 | Bếp | Trạm 2 | Quản lý cửa hàng | Quản trị viên |
|---|:-:|:-:|:-:|:-:|:-:|:-:|
| UC01 Đăng nhập | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| UC02 Đăng ký tài khoản | ✔ | | | | | |
| UC03 Xem danh sách cửa hàng | ✔ | | | | | |
| UC04 Xem thực đơn | ✔ | | | | | |
| UC05 Đặt món trước | ✔ | | | | | |
| UC06 Áp dụng mã giảm giá | ✔ | | | | | |
| UC07 Theo dõi đơn hàng | ✔ (đơn của mình) | | | | | |
| UC08 Hủy đơn trước khi thanh toán | ✔ (đơn của mình) | | | | | |
| UC09 Thanh toán ZaloPay | ✔ | | | | | |
| UC10 Đánh giá đơn hàng | ✔ | | | | | |
| UC11 Tìm đơn theo mã nhận món hoặc biển số | | CH | | | | |
| UC12 Tiếp nhận đơn | | CH | | | | |
| UC13 Kiểm tra và đổi món hết trước khi thu tiền | | CH | | | | |
| UC14 Thu tiền mặt | | CH | | | | |
| UC15 Sửa biển số xe | | CH | | | | |
| UC16 Xử lý món không làm được trong đơn đã thanh toán (gọi khách: đổi món, bỏ món, hủy đơn) | | CH | | | | |
| UC17 Hủy đơn khách không tới (quá giờ hẹn, đã gọi khách xác nhận) | | CH | | | | |
| UC18 Xem hàng đợi bếp | | | CH | | | |
| UC19 Làm món | | | CH | | | |
| UC20 In phiếu đơn | | | CH | | | |
| UC21 Báo hết món trên thực đơn (chờ quản lý duyệt tắt món) | | | CH | | | |
| UC22 Báo không làm được món trong một đơn đã thanh toán | | | CH | | | |
| UC23 Giao món | | | | CH | | |
| UC24 Thu / trả tiền chênh lệch | | | | CH | | |
| UC25 Duyệt báo hết món của bếp | | | | | CH | |
| UC26 Bật / tắt món tại cửa hàng mình | | | | | CH | |
| UC27 Theo dõi đơn ở 3 trạm (chỉ xem, kèm hành trình từng đơn) | | | | | CH | |
| UC28 Xem đơn trễ: nhận trễ, làm quá giờ hẹn (kèm từng đơn) | | | | | CH | |
| UC29 Xem doanh thu, số đơn của cửa hàng mình | | | | | CH | |
| UC30 Xem đánh giá của cửa hàng mình | | CH | | | CH | |
| UC31 Sửa tên, địa chỉ, giờ mở cửa của cửa hàng mình | | | | | CH | |
| UC32 Tạo / khóa tài khoản trạm 1, bếp, trạm 2 của cửa hàng mình | | | | | CH | |
| UC33 Bật / tắt mã giảm giá tại cửa hàng mình | | | | | CH | |
| UC34 Thêm / sửa / đóng cửa hàng | | | | | | ✔ |
| UC35 Quản lý tài khoản mọi cửa hàng (kể cả tạo quản lý cửa hàng) | | | | | | ✔ |
| UC36 Quản lý thực đơn chung | | | | | | ✔ |
| UC37 Tạo / sửa / xóa mã giảm giá, bật / tắt theo chuỗi hoặc từng cửa hàng | | | | | | ✔ |
| UC38 Duyệt báo hết món, bật / tắt món ở mọi cửa hàng | | | | | | ✔ |
| UC39 Xem thống kê toàn chuỗi | | | | | | Tổng |
| UC40 Xem tỉ lệ đơn trễ theo từng cửa hàng | | | | | | Tổng |
| UC41 Xem đánh giá của mọi cửa hàng | | | | | | ✔ |

### 1.9. Bảng đặc tả use case

| Mã | Tên use case | Tác nhân | Service xử lý | Nghiệp vụ chính |
|---|---|---|---|---|
| **UC01** | Đăng nhập | Tất cả | `auth-service` | Mật khẩu băm `bcrypt`; cấp JWT (`sub`, `role`, `station_id`) và refresh token. Tài khoản bị khóa không đăng nhập được. |
| **UC02** | Đăng ký tài khoản | Khách hàng | `auth-service` | Đăng ký công khai luôn là `CUSTOMER`. Tài khoản nhân viên do quản lý cửa hàng (UC32) hoặc quản trị viên (UC35) tạo. |
| **UC03** | Xem danh sách cửa hàng | Khách hàng | `menu-service`, `order-service`, `feedback-service` | Danh sách cửa hàng, giờ mở cửa, điểm đánh giá và số đơn đang chờ bếp (chỉ là con số đếm, hệ thống **không** đoán trước số phút chờ cho đơn chưa đặt). |
| **UC04** | Xem thực đơn | Khách hàng | `menu-service` | Món theo danh mục, món đã tắt tại cửa hàng hiện "Hết món" và không chọn được. |
| **UC05** | Đặt món trước | Khách hàng | `order-service`, `menu-service` | Nhập biển số, số điện thoại, chọn tới trong 15 / 30 / 45 phút. Giá, số phút làm và tình trạng món lấy từ `menu-service`. Đơn ở `HOLD`, nhận **mã nhận món**. Giữ đơn tới giờ hẹn + 10 phút. **Chưa thu tiền.** |
| **UC06** | Áp dụng mã giảm giá | Khách hàng | `order-service` | Mã `PERCENT` / `FIXED` còn hạn, chưa bị tắt cho cả chuỗi hoặc tại cửa hàng đó; giảm không vượt tiền hàng. |
| **UC07** | Theo dõi đơn hàng | Khách hàng | `order-service` | Trang đơn hiện mã nhận món, hạn giữ đơn, trạng thái; **giờ hẹn xong** khi bếp bắt đầu làm; báo "Mời ra trạm 2" khi món đã xong. Cửa hàng hết món giữa chừng thì báo "trạm 1 sẽ gọi bạn", sửa xong thì hiện món đã đổi và tiền trạm 2 sẽ thu thêm / trả lại. Danh sách các đơn của tôi. |
| **UC08** | Hủy đơn trước khi thanh toán | Khách hàng | `order-service`, `payment-service` | Khách tự hủy đơn của mình trên app khi đơn còn `HOLD` hoặc `AWAITING_PAYMENT` (đã tới trạm 1 nhưng chưa trả tiền). Khác UC17: UC08 do khách tự làm, UC17 do trạm 1 làm khi khách không tới. Đang trả ZaloPay thì hỏi lại ZaloPay trước khi hủy. Đơn chưa trả tiền nên không phải hoàn tiền. Đơn **đã** thanh toán không hủy bằng UC08, chỉ bị hủy khi cửa hàng hết món và khách chọn hủy (UC16). |
| **UC09** | Thanh toán ZaloPay | Khách hàng, ZaloPay Sandbox | `payment-service`, `order-service` | Chỉ khi trạm 1 đã tiếp nhận đơn (`AWAITING_PAYMENT`). Ký `key1`, callback kiểm `key2` + số tiền, tự tra cứu khi callback chưa tới; thành công thì đơn **vào bếp** (`CONFIRMED`). |
| **UC10** | Đánh giá đơn hàng | Khách hàng | `feedback-service`, `order-service` | Chỉ đơn `COMPLETED` của mình, mỗi đơn 1 lần; 1–2 sao bắt buộc ghi lý do. |
| **UC11** | Tìm đơn theo mã nhận món hoặc biển số | Nhân viên trạm 1 | `order-service` | Khách đọc mã nhận món; tìm được cả theo biển số. Chỉ đơn của cửa hàng mình. |
| **UC12** | Tiếp nhận đơn | Nhân viên trạm 1 | `order-service` | Khách đã tới trạm 1 (check-in): tìm đơn (UC11), kiểm tra món hết (UC13), đối chiếu biển số qua camera, rồi chọn cách thanh toán (tiền mặt / ZaloPay, đổi được khi chưa trả). `HOLD → AWAITING_PAYMENT`. Đơn **chưa** vào bếp: chỉ khi trả tiền xong (UC14 hoặc UC09) đơn mới sang `CONFIRMED` và tự vào bếp. Tab lọc đơn đặt trước: **Tất cả**, **Chờ khách tới**, **Quá giờ hẹn tới** (UC17), **Có món hết** (UC13); đơn của xe đang ở quầy (đã tiếp nhận, chờ thanh toán, mỗi lúc chỉ một xe) luôn đứng đầu ở mọi tab; tab có việc gấp được tô màu, trình duyệt nhớ tab đang chọn; đang tìm theo mã / biển số thì hiện hết kết quả. |
| **UC13** | Kiểm tra và đổi món hết trước khi thu tiền | Nhân viên trạm 1 | `order-service`, `menu-service` | Luôn làm khi tiếp nhận đơn (UC12 «include»), **trước khi thu tiền**. Khung **Món đang hết** trên màn hình trạm 1: món bếp vừa báo (chờ quản lý xác nhận) và món đã tắt; có tiếng báo; đơn có món đó được tô vàng và **khóa nút Tiếp nhận đơn / Thu tiền**. Trạm 1 gọi số điện thoại của đơn (khách chưa tới) hoặc hỏi khách tại trạm, bấm **Đổi / bỏ món đang hết** (hoặc **Sửa món** khi khách muốn đổi) và ghi lựa chọn: hủy cả đơn, hoặc đổi món đó sang một hoặc nhiều món còn hàng (mỗi món chọn số lượng) hoặc bỏ món (đơn còn món khác); đơn chỉ có món đó thì đổi hoặc hủy cả đơn. Đơn chưa trả tiền nên chỉ tính lại tổng (giữ cách giảm của mã giảm giá), thu đúng số mới; ghi lịch sử người sửa. Server cũng chặn tiếp nhận đơn có món đã tắt. Đang trả ZaloPay thì hỏi lại ZaloPay trước khi sửa (đã trả thì không sửa, xử lý theo UC16); khách lỡ trả giao dịch tạo trước khi sửa thì đơn vẫn vào bếp, phần lệch ghi vào `settle_amount` để trạm 2 thu / trả. Không duyệt báo hết món (việc của quản lý). |
| **UC14** | Thu tiền mặt | Nhân viên trạm 1 | `payment-service`, `order-service` | Có ô tính tiền thối. Ghi giao dịch `CASH` rồi báo `order-service` `AWAITING_PAYMENT → CONFIRMED` (vào bếp). Bấm lại vẫn an toàn. |
| **UC15** | Sửa biển số xe | Nhân viên trạm 1 | `order-service` | Biển số không khớp: xác minh tên / số điện thoại rồi sửa; ghi lịch sử người sửa. Chỉ khi đơn chưa thanh toán. (API cho khách tự sửa khi đơn còn `HOLD`, giao diện khách chưa có nút.) |
| **UC16** | Xử lý món không làm được trong đơn đã thanh toán (gọi khách: đổi món, bỏ món, hủy đơn) | Nhân viên trạm 1 | `order-service`, `menu-service` | Hộp "Đơn cần gọi khách" (có tiếng báo) hiện mã nhận món, biển số, **số điện thoại**, món không làm được. Bếp chỉ thiếu một phần (ví dụ làm được 2/3) thì mọi lựa chọn chỉ áp dụng cho **phần thiếu**. Gọi khách rồi ghi: **đổi món** (sang một hoặc nhiều món còn hàng, mỗi món chọn số lượng riêng, ví dụ hết 2× Burger đổi sang 1× Gà rán + 2× Kem), **bỏ món** (đơn còn món khác) hoặc **hủy đơn**. Có hiệu lực ngay, không cần quản lý duyệt; tính lại tiền (giữ cách giảm của mã giảm giá) và `settle_amount`; ghi lịch sử người sửa. Bếp thấy nhãn **ĐÃ SỬA**, in lại phiếu, bấm **Đã xem thay đổi** mới bấm được Bắt đầu làm / Món đã xong; **bỏ món** chỉ chọn được khi đơn vẫn còn món sau khi bỏ (còn món khác, hoặc còn phần làm được của chính món đó); đơn một món bị thiếu hết thì đổi món hoặc hủy đơn; đơn bị hủy hiện trong bếp tới khi bếp bấm Đã xem. |
| **UC17** | Hủy đơn khách không tới (quá giờ hẹn, đã gọi khách xác nhận) | Nhân viên trạm 1 | `order-service`, `payment-service` | Đơn `HOLD` quá giờ hẹn tới 10 phút được tô vàng cam kèm **số điện thoại**; **hệ thống không tự hủy**. Nút **Hủy đơn (khách không tới)** chỉ hiện trên đơn quá giờ hẹn. Trạm 1 gọi khách: khách vẫn tới thì giữ đơn; khách xác nhận không tới thì bấm **Đã gọi, hủy đơn**. Đang trả ZaloPay thì hỏi lại ZaloPay trước khi hủy. Đơn chưa trả tiền nên không phải hoàn tiền; lịch sử đơn ghi "hủy đơn quá giờ hẹn: đã gọi, khách xác nhận không tới". Khác UC08 (khách tự hủy trên app). |
| **UC18** | Xem hàng đợi bếp | Bếp | `order-service` | Chỉ đơn đã thanh toán. Thứ tự gợi ý: đơn đang làm → đơn nhận trễ → đơn làm nhanh trước; khung gợi ý "Nhận trễ" và "Đơn nhanh" (món làm thật từ 2 phút trở xuống, tức chỉ có đồ uống / kem, không cộng 2 phút đóng gói; làm chen được khi đang làm đơn lâu). Bếp vẫn tự chọn đơn. Hai loại trễ có nhãn và màu riêng, giống bảng của quản lý (UC27): **Nhận trễ** (vào bếp từ 10 phút mà chưa bấm Bắt đầu làm) và **Làm quá giờ hẹn** (đang làm nhưng đã qua giờ hẹn xong); đầu màn hình đếm số đơn mỗi loại. Màu đỏ chỉ dùng cho 2 loại trễ này; cảnh báo khác (món hết, đơn bị sửa / hủy, chờ trạm 1 gọi khách) màu vàng cam, thông tin thường màu xám. Tab lọc phiếu: **Tất cả**, **Chờ làm** (kèm số đơn nhận trễ), **Đang làm** (kèm số đơn quá giờ hẹn), **Cần xử lý** (đơn chờ trạm 1 gọi khách, đơn vừa bị sửa hoặc bị hủy chưa bấm Đã xem); số thứ tự gợi ý trên phiếu giữ nguyên ở mọi tab, trình duyệt nhớ tab đang chọn. |
| **UC19** | Làm món | Bếp | `order-service` | **Bắt đầu làm** (`CONFIRMED → PREPARING`, đặt **giờ hẹn xong** = giờ bắt đầu + số phút làm đơn; số phút làm đơn = món lâu nhất + 2 phút đóng gói) rồi **Món đã xong** (`PREPARING → READY`, mời khách ra trạm 2). |
| **UC20** | In phiếu đơn | Bếp | `order-service` | Phiếu 80mm (mã nhận món, biển số, món) dán lên túi; tự in khi có đơn mới nếu bật. |
| **UC21** | Báo hết món trên thực đơn (chờ quản lý duyệt tắt món) | Bếp | `menu-service` | Gửi báo (`sold_out_reports`, `PENDING`) cho cửa hàng mình kèm ghi chú; bếp **không** tự tắt món. Báo trùng món đang chờ thì không tạo báo mới. Báo hiện ngay ở trạm 1 (UC13) và ở quản lý (UC25). |
| **UC22** | Báo không làm được món trong một đơn đã thanh toán | Bếp | `order-service`, `menu-service` | Trên phiếu đơn **đã thanh toán, chưa xong** (`CONFIRMED` hoặc `PREPARING`, kể cả sau khi bấm Bắt đầu làm): chọn món trong đơn, **bắt buộc ghi lý do** (trạm 1 đọc cho khách), có thể ghi **còn làm được mấy phần** (mặc định 0; ví dụ đặt 3 Burger mà chỉ đủ nguyên liệu cho 2 thì nhập 2, thiếu 1) → tạo `order_issues` (`OPEN`). Đơn **chưa bắt đầu làm** thì chờ trạm 1 xử lý xong mới **bấm được Bắt đầu làm**; đơn đang làm thì các món khác vẫn làm. Chưa xử lý xong thì **không bấm được Món đã xong**. Tích "món đã hết hẳn" thì gửi luôn **Báo hết món** (UC21). Bếp **không** tự đổi món hay hủy đơn. |
| **UC23** | Giao món | Nhân viên trạm 2 | `order-service` | Danh sách đơn đã xong; khách đọc mã nhận món, đối chiếu biển số, `READY → COMPLETED`. Đơn đã bị sửa thì thu / trả tiền chênh lệch trước (UC24). |
| **UC24** | Thu / trả tiền chênh lệch | Nhân viên trạm 2 | `order-service` | Đơn đã sửa: thẻ đơn và hộp giao món hiện "Thu thêm X" / "Trả lại X"; bấm Đã giao là ghi nhận đã thu / trả (`settled_at`). Đơn bị hủy: hộp "cần trả lại tiền", trả lại toàn bộ rồi bấm Đã trả. Luôn bằng **tiền mặt**, kể cả đơn trả ZaloPay. |
| **UC25** | Duyệt báo hết món của bếp | Quản lý cửa hàng | `menu-service` | Chỉ báo của cửa hàng mình. Số báo trên tab, banner và tiếng báo; báo chờ quá 5 phút tô đỏ. **Tắt món** (`APPROVED`, tắt món luôn) hoặc **Vẫn còn** (`REJECTED`). |
| **UC26** | Bật / tắt món tại cửa hàng mình | Quản lý cửa hàng | `menu-service` | Đổi `station_item_availability.is_available` của cửa hàng mình. Tắt món thì các báo hết món đang chờ của món đó tự được duyệt. Bếp không có quyền này. |
| **UC27** | Theo dõi đơn ở 3 trạm (chỉ xem, kèm hành trình từng đơn) | Quản lý cửa hàng | `order-service` | Bảng đơn của cửa hàng mình chia 3 cột: trạm 1 (chờ tiếp nhận / thanh toán), bếp (đã trả tiền / đang làm), trạm 2 (chờ giao), kèm đơn vừa xong / bị hủy; tự tải lại, có chuông báo đơn mới và xe tới. Hai loại trễ (như UC28) có nhãn và màu riêng: **Nhận trễ** (đỏ: vào bếp từ 10 phút mà bếp chưa bấm Bắt đầu làm) và **Làm quá giờ hẹn** (đỏ: bếp đang làm nhưng đã qua giờ hẹn xong); đầu bảng đếm số đơn mỗi loại, cùng số xe ở quầy trạm 1 (mỗi lúc một xe), số xe đã trả tiền đang chờ món và số đơn **Quá giờ hẹn tới** (vàng cam, khách đặt trước chưa tới, như UC17 ở trạm 1). **Chỉ xem**: không có nút Bắt đầu làm / Món đã xong / Đã giao (API chuyển trạng thái trả `403`). Bấm "Xem hành trình đơn" để xem từ `order_status_history`: đặt món trước → tiếp nhận đơn → thanh toán, vào bếp → bắt đầu làm → món đã xong → giao món (hoặc hủy); mỗi mốc có giờ, người làm và thời gian giữa 2 mốc. |
| **UC28** | Xem đơn trễ: nhận trễ, làm quá giờ hẹn (kèm từng đơn) | Quản lý cửa hàng | `order-service` | Hai loại trễ, số liệu tổng **và từng đơn** của cửa hàng mình. **Nhận trễ**: từ lúc vào bếp tới lúc bếp bấm Bắt đầu làm mất từ ngưỡng (mặc định 10 phút) trở lên, kể cả đơn đang chờ; ghi giờ vào bếp, giờ nhận và người nhận, giờ hẹn xong, giờ món xong, giờ giao. **Làm quá giờ hẹn**: bếp đã bắt đầu làm nhưng bấm Món đã xong muộn hơn giờ hẹn với khách (giờ bắt đầu + số phút làm đơn) từ 1 phút trở lên, kể cả đơn đang làm đã qua giờ hẹn; ghi số phút trễ. Không cần bảng mới: tính từ `estimated_ready_at` và `order_status_history`. |
| **UC29** | Xem doanh thu, số đơn của cửa hàng mình | Quản lý cửa hàng | `order-service`, `feedback-service` | Doanh thu hôm nay và tổng doanh thu, số đơn hôm nay, đơn đang xử lý, đơn hoàn thành, đơn đã hủy, điểm đánh giá của cửa hàng mình. |
| **UC30** | Xem đánh giá của cửa hàng mình | Nhân viên trạm 1, Quản lý cửa hàng | `feedback-service` | Điểm trung bình, số sao, góp ý tiêu cực (1–2 sao) của cửa hàng mình. |
| **UC31** | Sửa tên, địa chỉ, giờ mở cửa của cửa hàng mình | Quản lý cửa hàng | `menu-service` | Chỉ cửa hàng mình (cửa hàng khác trả 403). **Không** mở / đóng cửa hàng: trường `is_active` gửi lên bị bỏ qua. |
| **UC32** | Tạo / khóa tài khoản trạm 1, bếp, trạm 2 của cửa hàng mình | Quản lý cửa hàng | `auth-service` | Chỉ vai trò `STAFF`, `DELIVERY`, `KITCHEN` của cửa hàng mình; **không** tạo được quản lý cửa hàng khác. |
| **UC33** | Bật / tắt mã giảm giá tại cửa hàng mình | Quản lý cửa hàng | `order-service` | Ghi / xóa dòng `coupon_station_off` của cửa hàng mình; mã tắt tại cửa hàng thì khách đặt ở đó không dùng được. Không tạo / sửa / xóa mã. |
| **UC34** | Thêm / sửa / đóng cửa hàng | Quản trị viên | `menu-service` | Thêm cửa hàng, sửa mọi thông tin, cho ngừng hoạt động (xóa mềm: đơn cũ vẫn giữ `station_id`). Cửa hàng ngừng hoạt động không hiện với khách. |
| **UC35** | Quản lý tài khoản mọi cửa hàng (kể cả tạo quản lý cửa hàng) | Quản trị viên | `auth-service` | Tạo, khóa / mở khóa tài khoản `STAFF`, `DELIVERY`, `KITCHEN`, `MANAGER` ở mọi cửa hàng. |
| **UC36** | Quản lý thực đơn chung | Quản trị viên | `menu-service` | Danh mục; món (tên, mô tả, giá, ảnh, số phút làm `prep_minutes`, ngừng bán). Áp dụng cho cả chuỗi. |
| **UC37** | Tạo / sửa / xóa mã giảm giá, bật / tắt theo chuỗi hoặc từng cửa hàng | Quản trị viên | `order-service` | Tạo, sửa, xóa mã; bật / tắt mã cho cả chuỗi hoặc tại một cửa hàng bất kỳ; xem cửa hàng nào đã tắt mã. |
| **UC38** | Duyệt báo hết món, bật / tắt món ở mọi cửa hàng | Quản trị viên | `menu-service` | Như UC25, UC26 nhưng ở mọi cửa hàng, dùng khi cửa hàng chưa có quản lý hoặc cần hỗ trợ. |
| **UC39** | Xem thống kê toàn chuỗi | Quản trị viên | `order-service`, `feedback-service` | Doanh thu, số đơn, điểm đánh giá của cả chuỗi và từng cửa hàng; **chỉ số liệu tổng**, không có danh sách đơn. |
| **UC40** | Xem tỉ lệ đơn trễ theo từng cửa hàng | Quản trị viên | `order-service` | Cả hai loại trễ (nhận trễ, làm quá giờ hẹn): số đơn, tỉ lệ, số phút trung bình / lâu nhất của cả chuỗi và từng cửa hàng; **không** có danh sách từng đơn. |
| **UC41** | Xem đánh giá của mọi cửa hàng | Quản trị viên | `feedback-service` | Điểm trung bình, số sao, góp ý tiêu cực của từng cửa hàng trong chuỗi. |

---

## 2. SƠ ĐỒ ERD (ENTITY RELATIONSHIP DIAGRAM - DATABASE PER SERVICE)

Hệ thống áp dụng mẫu **Database-per-Service**: 5 database độc lập trên PostgreSQL 16.
- **ERD tổng thể** (hình 2.a): mỗi database một khung màu. Đường nối là khóa ngoại vật lý (`FOREIGN KEY`) trong cùng 1 database; cột đánh dấu **PK** (khóa chính), **FK** (khóa ngoại), **UK** (duy nhất), **LR** (tham chiếu logic: chỉ lưu ID của bảng ở database khác, ghi kèm bảng đích).
- **Tham chiếu giữa các database** (hình 2.b): mũi tên nét đứt từ database lưu ID tới database sở hữu bảng đó. Không dùng FK vật lý giữa các database để giữ các microservice độc lập.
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

**Hình 2.a. ERD tổng thể**

![ERD tổng thể 16 bảng](diagrams/png/06_erd_tong_the.png)

**Hình 2.b. Tham chiếu giữa các database** (chỉ lưu ID, không có khóa ngoại vật lý)

![Tham chiếu giữa các database](diagrams/png/07_tham_chieu_giua_cac_db.png)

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
| `checked_in_at` | `TIMESTAMPTZ` | `NULL` | Lúc trạm 1 tiếp nhận đơn (`HOLD → AWAITING_PAYMENT`) |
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
| `quantity` | `INTEGER` | `NOT NULL` | Số phần bếp **không làm được** (bằng cả dòng, hoặc ít hơn khi bếp còn làm được một phần) |
| `note` | `VARCHAR(200)` | `NULL` | Lý do bếp ghi |
| `status` | `VARCHAR(10)` | `NOT NULL, INDEX` | `OPEN` (chờ trạm 1 gọi khách), `RESOLVED` (đã ghi lựa chọn) |
| `reported_by` | `INTEGER` | `NULL` | Tài khoản bếp báo (tham chiếu logic `auth_db.users.id`) |
| `reported_at` | `TIMESTAMPTZ` | `DEFAULT NOW()` | Lúc báo |
| `resolution` | `VARCHAR(15)` | `NULL` | `SWAP` (đổi món), `DROP` (bỏ món), `CANCEL_ORDER` (hủy đơn) |
| `replacement_item_id` | `INTEGER` | `NULL` | Món thay thế đầu tiên khi `SWAP` (tham chiếu logic `menu_db.menu_items.id`) |
| `replacement_name` | `VARCHAR(400)` | `NULL` | Các món thay thế kèm số lượng, ví dụ "1× Gà rán, 2× Kem" |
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
| `note` | `VARCHAR(200)` | `NULL` | Ghi chú (vd: "Trạm 1 tiếp nhận đơn, khách trả tiền mặt", "Sửa biển số ...") |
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

![Kiến trúc microservice](diagrams/png/13_kien_truc_microservice.png)

### Bảng tổng hợp giao tiếp nội bộ giữa các Microservices:

| STT | Service gọi | Service nhận | Endpoint nội bộ (`X-Internal-Key`) | Mục đích nghiệp vụ |
| :---: | :--- | :--- | :--- | :--- |
| **1** | `order-service` | `menu-service` | `GET /internal/items?station_id=&ids=` | Lấy tên, giá gốc, số phút làm và kiểm tra món còn bán tại cửa hàng. |
| **2** | `payment-service` | `order-service` | `GET /internal/orders/{id}` & `POST .../payment-confirmed` | Lấy số tiền cần thu; khi đã thu tiền mặt ở trạm 1 hoặc ZaloPay báo thành công thì chuyển đơn `AWAITING_PAYMENT → CONFIRMED` (vào bếp, kèm cách trả thật sự). |
| **3** | `order-service` | `payment-service` | `GET /internal/payments/order/{id}/paid?sync=true` | Trước khi hủy đơn đang chờ trả ZaloPay, payment-service hỏi lại ZaloPay các giao dịch đang chờ để không hủy nhầm đơn khách vừa trả xong. |
| **4** | `feedback-service` | `order-service` | `GET /internal/orders/{id}` | Xác minh đơn hàng đã `COMPLETED` và đúng chủ sở hữu trước khi cho phép đánh giá. |

---

## 5. SƠ ĐỒ MÁY TRẠNG THÁI ĐƠN HÀNG (ORDER STATE MACHINE)

![Máy trạng thái đơn hàng](diagrams/png/14_may_trang_thai_don.png)

> **Phân biệt các use case "hết món"** (bốn trường hợp khác nhau):
>
> | Use case | Ai làm | Áp dụng cho | Kết quả |
> |---|---|---|---|
> | **UC21** Báo hết món trên thực đơn | Bếp | **Cả thực đơn** của cửa hàng, mọi đơn đặt sau | Tạo `sold_out_reports` chờ quản lý duyệt (UC25) tắt món; trạm 1 thấy ngay trong khung Món đang hết |
> | **UC13** Kiểm tra và đổi món hết trước khi thu tiền | Trạm 1 | **Một đơn chưa trả tiền** có món đang hết | Đổi / bỏ món hoặc hủy đơn; chỉ tính lại tổng tiền, không có chênh lệch |
> | **UC22** Báo không làm được món trong một đơn đã thanh toán | Bếp | **Một đơn đã trả tiền** (đang chờ hoặc đang làm) | Tạo `order_issues` (`OPEN`), ghi lý do và số phần còn làm được; có thể kèm UC21 nếu hết hẳn |
> | **UC16** Xử lý món không làm được trong đơn đã thanh toán | Trạm 1 | Đơn có báo UC22 | Gọi khách: đổi món, bỏ món hoặc hủy đơn; trạm 2 thu / trả chênh lệch (UC24) |

> **Ghi chú nghiệp vụ**: chỉ hủy được đơn **chưa trả tiền**: khách tự hủy (UC08), trạm 1 hủy đơn khách không tới (UC17) hoặc khách chọn hủy cả đơn khi món hết (UC13). Đơn đã trả tiền chỉ bị sửa / hủy khi **bếp không làm được món** (UC22): trạm 1 gọi khách và ghi lựa chọn (UC16), trạm 2 thu thêm / trả lại tiền chênh lệch bằng tiền mặt (UC24). Có món còn `OPEN` hoặc bếp chưa bấm "Đã xem thay đổi" thì đơn chưa sang `PREPARING` (nếu chưa bắt đầu làm) hay `READY` được. Đơn quá hạn giữ **không tự hủy**: trạm 1 thấy đơn tô vàng cam kèm số điện thoại, gọi khách và chỉ hủy khi khách xác nhận không tới (UC17). Xe sau trạm 1 chờ ở bãi, chỉ ra trạm 2 khi món đã xong, nên không có xe nào chặn làn.
