# Đưa Delta Force Market lên Oracle Cloud (miễn phí, chạy 24/7)

Sau khi làm xong, app chạy trên một máy chủ của Oracle: tự lấy giá mỗi giờ, máy ở nhà không cần bật, mở được trên điện thoại
ở bất cứ đâu bằng địa chỉ dạng `https://140-238-12-34.sslip.io` (có mật khẩu, có HTTPS).

Mất khoảng 20–30 phút cho lần đầu. Bước 1–3 bạn tự làm trên web Oracle (cần thẻ ngân hàng để xác minh), bước 4 chạy một lệnh.

## 1. Đăng ký Oracle Cloud Free Tier

1. Vào <https://www.oracle.com/cloud/free/> → **Start for free**.
2. Điền email, quốc gia Vietnam, xác minh email.
3. **Home Region**: chọn **Singapore** (gần Việt Nam nhất). Không đổi được sau này.
4. Nhập thẻ Visa/Master để xác minh. Oracle có thể tạm giữ khoảng 1 USD rồi hoàn lại. Tài khoản Free Tier **không tự trừ tiền**
   nếu chỉ dùng tài nguyên có nhãn *Always Free*.
5. Chờ email báo tài khoản sẵn sàng (vài phút tới vài giờ).

## 2. Tạo máy chủ

1. Đăng nhập <https://cloud.oracle.com> → menu ☰ → **Compute** → **Instances** → **Create instance**.
2. **Image and shape** → **Edit**:
   - **Image**: *Canonical Ubuntu* **24.04** (bản thường, không chọn "Minimal").
   - **Shape**: *Ampere* → **VM.Standard.A1.Flex**, 1 OCPU, 6 GB RAM (có nhãn *Always Free-eligible*).
     Nếu báo *Out of capacity*: chọn *Specialty and previous generation* → **VM.Standard.E2.1.Micro** (cũng miễn phí).
3. **Networking**: để mặc định (tạo VCN mới, subnet công khai), đảm bảo **Assign a public IPv4 address** đang bật.
4. **Add SSH keys**: chọn **Generate a key pair for me** → bấm **Save private key** → lưu file `.key` vào chỗ dễ tìm,
   vd `C:\Users\Tien\Downloads\ssh-key-2026-11-29.key`. **Giữ kỹ file này**: mất là không vào máy chủ được.
5. Bấm **Create**. Chờ trạng thái **Running**, chép **Public IP address** (vd `140.238.12.34`).

## 3. Mở cổng 80 và 443 (cho trang web)

1. Ở trang máy chủ vừa tạo, mục **Primary VNIC** → bấm tên **Subnet**.
2. Mục **Security Lists** → bấm **Default Security List for ...** → **Add Ingress Rules**.
3. Thêm 2 dòng (bấm **+ Another Ingress Rule** cho dòng thứ hai):
   - Source CIDR `0.0.0.0/0` · IP Protocol **TCP** · Destination Port Range `80`
   - Source CIDR `0.0.0.0/0` · IP Protocol **TCP** · Destination Port Range `443`
4. **Add Ingress Rules**.

(Tường lửa bên trong máy chủ thì script ở bước 4 tự mở.)

## 4. Tải app lên và cài đặt

Trên máy Windows, mở thư mục `C:\Auction_Analysis\dfmarket\deploy`, gõ vào thanh địa chỉ của thư mục `cmd` rồi Enter, chạy:

```bat
tai-len.bat 140.238.12.34 C:\Users\Tien\Downloads\ssh-key-2026-11-29.key
```

(thay IP và đường dẫn file khoá của bạn)

- Script hỏi **mật khẩu đăng nhập app** — tự đặt một mật khẩu đủ dài. Gõ không hiện chữ là bình thường.
- Script chép app **và toàn bộ dữ liệu hiện có** (lịch sử giá, lệnh, công thức, yêu thích) lên máy chủ, cài Python + Caddy (HTTPS),
  đặt giờ Việt Nam, tạo dịch vụ chạy 24/7, rồi thử kết nối tới dfloadout.gg và yunmaku.com.
- Cuối cùng hiện địa chỉ, vd `https://140-238-12-34.sslip.io`.

## 5. Dùng trên điện thoại

1. Mở địa chỉ trên. Lần đầu chờ khoảng 1 phút để máy chủ lấy chứng chỉ HTTPS.
2. Trình duyệt hỏi đăng nhập: **tên đăng nhập gõ gì cũng được**, mật khẩu là mật khẩu ở bước 4.
3. iPhone (Safari): nút Chia sẻ → **Thêm vào MH chính** để mở như một app.

## Cập nhật code sau này

Mỗi khi app được sửa, chạy lại đúng lệnh ở bước 4. **Dữ liệu trên máy chủ được giữ nguyên** (bấm Enter ở câu hỏi mật khẩu
để giữ mật khẩu cũ). Chỉ khi muốn chép đè dữ liệu từ máy Windows lên thì thêm `-GhiDeDuLieu` (bản cũ trên máy chủ vẫn được
sao lưu vào `backups/`).

## Lưu ý

- Từ giờ **dữ liệu chính nằm trên máy chủ**. Có thể huỷ lịch lấy giá trên máy Windows bằng `huy-lich.bat` cho khỏi lẫn.
- **Tải bản sao dữ liệu về máy** (nên làm thỉnh thoảng):
  `scp -i C:\Users\Tien\Downloads\ssh-key-2026-11-29.key ubuntu@140.238.12.34:/opt/dfmarket/market.db .`
  Máy chủ cũng tự sao lưu mỗi ngày vào `/opt/dfmarket/backups` (giữ 14 bản).
- Oracle có thể **thu hồi máy Always Free bị xem là "nhàn rỗi"** (CPU, mạng, RAM dưới 20% trong 7 ngày). App này nhẹ nên có
  thể bị coi là nhàn rỗi. Cách tránh: nâng tài khoản lên **Pay As You Go** (vẫn miễn phí nếu chỉ dùng tài nguyên Always Free,
  Oracle không thu hồi máy của tài khoản trả phí) — và giữ bản sao dữ liệu như trên.
- Tính năng **đọc ảnh chụp màn hình chợ** (Nhập giá → ảnh) chỉ chạy trên Windows, không chạy trên máy chủ.
- Nếu ở bước 4 dòng thử kết nối dfloadout.gg không ra `200` (máy chủ đám mây bị chặn), báo lại để tìm cách khác.
- Xem lỗi trên máy chủ: `ssh -i <file khoá> ubuntu@<IP>` rồi `sudo journalctl -u dfmarket -n 50`.
