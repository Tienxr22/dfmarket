# Trang chỉ xem trên GitHub (miễn phí, không cần bật máy ở nhà)

Mỗi giờ (khoảng phút 23), máy của GitHub tự lấy giá mới từ dfloadout.gg, tính toán y như app ở nhà rồi đăng lại trang web
`https://<tên-bạn>.github.io/<tên-kho>/`. Mở trên điện thoại ở đâu cũng được, cần mật khẩu.

- **Xem được hết**: Tổng quan, Lệnh của tôi, Mua giờ hành chính, Thứ trong tuần, Chế tạo, Ảnh Messenger (sao chép / tải ảnh),
  Cơ hội kiếm lời, Chi tiết vật phẩm.
- **Không sửa được trên web**: ghi lệnh / đã bán, công thức, yêu thích, cài đặt (khung ngày, phí, khung giờ), nhập giá, đọc ảnh.
  Làm trên máy nhà rồi chạy `deploy\github-day-du-lieu.bat` — web có số liệu mới trong vòng 1 giờ.
- Số liệu trên web và file dữ liệu cất trên GitHub đều **mã hoá bằng mật khẩu của bạn**. Kho phải để công khai (GitHub chỉ cho
  trang web miễn phí với kho công khai) nên ai cũng xem được *code* của app, nhưng không đọc được *số liệu*.

## 1. Tạo tài khoản và kho (trên web GitHub, ~5 phút)

1. Vào <https://github.com/signup> tạo tài khoản (không cần thẻ). Có rồi thì đăng nhập.
2. Vào <https://github.com/new>:
   - **Repository name**: `dfmarket` (tên gì cũng được, đây sẽ là đuôi địa chỉ web).
   - Chọn **Public**.
   - **Không** tích *Add a README*, để kho trống.
   - Bấm **Create repository**. Chép link kho, vd `https://github.com/ten-ban/dfmarket`.
3. Trong kho vừa tạo: **Settings** → **Secrets and variables** → **Actions** → **New repository secret**:
   - Name: `DFMARKET_PASSWORD`
   - Secret: tự đặt một mật khẩu đủ dài (đây là mật khẩu mở trang web). **Nhớ kỹ** — các script ở bước 2 sẽ hỏi lại.
4. **Settings** → **Pages** → mục *Build and deployment* → **Source**: chọn **GitHub Actions**.

## 2. Đưa app và dữ liệu lên (trên máy nhà)

Mở thư mục `C:\Auction_Analysis\dfmarket\deploy`, gõ `cmd` vào thanh địa chỉ rồi Enter:

```bat
github-code.bat https://github.com/ten-ban/dfmarket
```

Lần đầu Windows mở trang đăng nhập GitHub → đăng nhập → **Authorize**. Xong thì chạy:

```bat
github-day-du-lieu.bat
```

Gõ mật khẩu ở bước 1.3 (hai lần). Script mã hoá dữ liệu rồi mới gửi lên.

## 3. Chạy lần đầu

Trên GitHub: tab **Actions** → **Cap nhat gia** → **Run workflow** → **Run workflow**. Chờ khoảng 7 phút tới khi có dấu ✓ xanh.
Mở `https://ten-ban.github.io/dfmarket/` → gõ mật khẩu → tích *Nhớ trên máy này* để lần sau khỏi gõ.
iPhone (Safari): nút Chia sẻ → **Thêm vào MH chính** để mở như một app.

Từ đó trang tự cập nhật mỗi giờ. Thấy nút **Có số liệu mới — tải lại** ở góc trên thì bấm để xem bản mới.

## Dùng hằng ngày

| Việc | Làm gì |
|---|---|
| Xem giá, ảnh Messenger khi đi làm | Mở trang web |
| Ghi lệnh mua, sửa công thức, yêu thích, đổi cài đặt | Làm trong app trên máy nhà, xong chạy `deploy\github-day-du-lieu.bat` |
| Bật máy nhà, muốn có giá GitHub đã lấy lúc máy tắt | Tắt app, chạy `deploy\github-lay-du-lieu.bat` (bản cũ được sao lưu vào `backups\`) |
| App ở nhà được sửa code | Chạy lại `deploy\github-code.bat` (không cần link nữa) |

Nên làm theo thứ tự **lấy về → sửa trong app → đẩy lên** để không mất giá GitHub vừa lấy. Khi GitHub đã chạy đều thì có thể
tắt lịch lấy giá trên máy nhà bằng `huy-lich.bat` cho đỡ trùng.

## Khi có lỗi

- Tab **Actions** có dấu ✗ đỏ → bấm vào để xem dòng lỗi:
  - *Chưa đặt mật khẩu*: làm lại bước 1.3.
  - *Sai mật khẩu*: mật khẩu gõ ở `github-day-du-lieu.bat` khác với secret → chạy lại script với đúng mật khẩu.
  - *Lấy giá lỗi*: dfloadout.gg có thể chặn máy của GitHub — trang vẫn đăng số liệu cũ; báo lại để tìm cách khác.
- Trang báo *Sai mật khẩu* dù gõ đúng: có thể bạn vừa đổi secret → chạy lại `github-day-du-lieu.bat` với mật khẩu mới, rồi
  Run workflow.
- GitHub hay chạy trễ giờ (5–30 phút) vào lúc đông, và tắt lịch chạy của kho không có hoạt động sau 60 ngày — workflow tự gia
  hạn mỗi lần chạy, nếu vẫn bị tắt thì vào Actions bấm **Enable workflow**.
