# Delta Force Market (Garena)

Công cụ ghi lại giá trên Sàn đấu giá Delta Force (server Garena) và phân tích để lướt sóng kiếm lời.
Chỉ cần Python 3.10 trở lên, không phải cài thêm thư viện nào. Mọi dữ liệu lưu trên máy bạn (`market.db`).

## Chạy

- Nháy đúp `chay.bat` để dùng dữ liệu thật của bạn, hoặc gõ `py app.py`
- Nháy đúp `chay-demo.bat` để xem thử với dữ liệu giả lập (`demo.db`, tạo mới mỗi lần chạy)

Trình duyệt sẽ tự mở http://127.0.0.1:8765. Tắt bằng Ctrl+C trong cửa sổ đen.

**Xem trên điện thoại mà không cần bật máy nhà (miễn phí):** trang chỉ xem trên GitHub theo
[deploy/HUONG-DAN-GITHUB.md](deploy/HUONG-DAN-GITHUB.md). Mỗi giờ GitHub tự lấy giá, tính toán và đăng lại trang (mã hoá bằng
mật khẩu). Xem được mọi tab; ghi lệnh / sửa công thức / yêu thích thì làm trên máy nhà rồi chạy
`deploy\github-day-du-lieu.bat`. Bên trong: `static_export.py` xuất số liệu các trang, `deploy/web-tinh.mjs` mã hoá và dựng
trang, `.github/workflows/cap-nhat.yml` chạy mỗi giờ.

**Muốn sửa được cả trên điện thoại (máy chủ thật, 24/7):** đưa app lên Oracle Cloud Always Free theo
[deploy/HUONG-DAN-ORACLE.md](deploy/HUONG-DAN-ORACLE.md) — một lệnh `deploy\tai-len.bat <IP> <file khoá>` chép app + dữ liệu lên
máy chủ, có HTTPS và mật khẩu. Chạy trên mạng thì app bắt buộc có mật khẩu (`--password` hoặc biến `DFMARKET_PASSWORD`;
trình duyệt tự hỏi khi mở).

## Lấy giá tự động từ dfloadout.gg

Garena không có API giá công khai, nhưng trang cộng đồng [dfloadout.gg](https://dfloadout.gg/cho-dau-gia)
có giá Chợ đấu giá của **server Garena VN** (họ ghi là lấy trực tiếp từ game, cập nhật khoảng mỗi giờ).
`dfloadout.py` đọc trang đó và ghi vào `market.db`, chung chỗ với giá bạn tự nhập.

- **Tự cập nhật khi mở app:** mỗi lần mở `chay.bat`, nếu giá đã cũ hơn 1 giờ thì app tự lấy giá mới của mọi vật phẩm
  ở chế độ nền (khoảng 1 phút, xem dòng trạng thái ở đầu trang). Bấm **Cập nhật ngay** để lấy lại bất cứ lúc nào.
  Không muốn tự cập nhật thì chạy `py app.py --no-sync`.
- **Lấy ngay cả lịch sử:** nháy đúp `lay-du-lieu.bat`. Lấy giá thấp nhất và số lượng đang rao của **tất cả ~1.350 vật phẩm**
  (29 trang, khoảng 1 phút), thêm lịch sử theo giờ của các món bạn theo dõi.
- **Theo dõi kỹ một món** (lấy lịch sử theo giờ khoảng 7 ngày, những lần sau tự cập nhật):
  mở món đó trên dfloadout.gg, chép ID ở cuối đường link (ví dụ `37260500001`) rồi chạy
  `py dfloadout.py theo-doi 37260500001`. Có thể dán cả đường link, hoặc nhiều ID cách nhau bằng dấu cách.
  Chỉ theo dõi **một nhóm** (thay cho danh sách hiện tại): `py dfloadout.py chi-theo-doi dan`
  (khoảng 110 món đạn, mỗi lần chạy khoảng 5 phút). Các nhóm: `dan`, `sung`, `phu-kien`, `trang-bi`,
  `vat-pham`, `thuoc`, `chia-khoa`. Món ngoài nhóm vẫn có giá hằng ngày từ trang danh sách, chỉ không có lịch sử theo giờ.
  Theo dõi **mọi vật phẩm**: `py dfloadout.py theo-doi-tat-ca` (khoảng 1.350 món, mỗi lần chạy khoảng 1 giờ).
  Món nào dfloadout.gg báo không có trang chi tiết thì tạm bỏ khỏi danh sách theo dõi, nhưng nếu là đạn hoặc đồ trong
  công thức chế tạo hay món yêu thích thì app thử lại ngay một lần, rồi **6 giờ sau tự thử lại** (dfloadout hay báo lỗi này chập
  chờn khi lấy nhiều trang liền); lấy được thì theo dõi lại như thường.
  dfloadout.gg mới thu thập giá từ 10/10/2026 nên hiện chỉ có khoảng 7 ngày lịch sử. App giữ lại mọi giá đã lấy,
  nên chạy đều mỗi ngày thì lịch sử trong `market.db` sẽ dài dần lên (1 tháng, 3 tháng...).
  Tìm ID theo tên: `py dfloadout.py tim "AP SX"`. Xem danh sách: `py dfloadout.py danh-sach`.
  Bỏ theo dõi: `py dfloadout.py bo-theo-doi <ID>`.
- **Tự động mỗi giờ:** nháy đúp `dat-lich.bat` (mặc định bắt đầu 06:00 rồi mỗi giờ một lần, đổi giờ bắt đầu bằng `dat-lich.bat 07:00`).
  Windows chạy ẩn (chỉ khi máy bật), máy tắt đúng giờ thì chạy bù khi bật lại, lần trước chưa xong thì bỏ qua lần sau.
  Kết quả ghi trong `lay-du-lieu.log`.
- **Luôn có giá mới:** mỗi lần cập nhật (app, nút Cập nhật ngay, hay lịch Windows), app tự cho **mọi loại đạn, mọi nguyên liệu và
  thành phẩm trong công thức chế tạo, mọi món yêu thích** vào danh sách theo dõi rồi lấy lịch sử từng giờ. App để mở cả ngày thì
  cứ giá cũ hơn 1 giờ là tự cập nhật.
  Huỷ bằng `huy-lich.bat`. Lịch trỏ tới thư mục hiện tại, nên chuyển thư mục app đi chỗ khác thì phải đặt lịch lại.

Giá "Số lượng" của các dòng lấy từ dfloadout là **số lượng đang rao** ở mức giá đó.
Chạy lại nhiều lần cũng không bị trùng dữ liệu. Món trùng tên với món bạn đã nhập tay sẽ được gộp chung.
Script nghỉ 1,5 giây giữa mỗi lần tải trang cho khỏi làm phiền trang cộng đồng, đừng chạy quá dày.
Nếu dfloadout.gg đổi giao diện, script sẽ báo lỗi thay vì ghi sai dữ liệu.

Đọc bộ nhớ game hay chặn gói tin thì sẽ bị anti-cheat khoá tài khoản, nên app này không làm vậy.

## Treo bán 24 giờ

Mua xong có thể treo bán ngay, lệnh treo 24 giờ. Chỉ cần trong 24 giờ đó giá rao thấp nhất trên chợ có lúc lên tới mức bạn treo
là lệnh của bạn thành rẻ nhất và có người mua — không cần canh đúng giờ. App thử lại trên lịch sử thật: với mọi lần **mua lúc giá
đang rẻ (≤ mức Rẻ) trong giờ hành chính**, 24 giờ sau đó giá chợ lên cao nhất bao nhiêu, rồi thử từng mức treo:

- **Nên treo**: mức cho lời kỳ vọng cao nhất (đã tính khả năng không bán được). Kèm **bán được X% số lần** và **lời nếu bán được**.
- **Rủi ro** = khả năng không bán được trong 24 giờ; khi đó tính thận trọng là **mất tiền cọc 3%**, bạn vẫn giữ hàng để treo lại.
- **Muốn chắc ăn**: chỉ hiện khi mức nên treo bán được dưới 80% — treo thấp hơn để bán được ≥80% số lần.
- **Không nên**: giá ít khi lên đủ +15,2% (mức hoà vốn sau phí + cọc) trong 24 giờ.

Có ở: cột **Treo 24h** tab Cơ hội kiếm lời (ghi "mua ≤ X → treo Y"), trang **Chi tiết** từng loại đạn, và từng lô trong
**Lệnh của tôi** (tính theo đúng giá bạn đã mua).

**Đồ chế tạo treo 24 giờ:** chế xong treo bán ngay thay vì canh đúng giờ đắt. App thử mọi lúc trong lịch sử: treo giá L thì
24 giờ sau đó giá chợ có lúc lên ≥ L không, rồi chọn giá treo cho lãi kỳ vọng cao nhất (không bán được thì mất cọc, vẫn giữ
hàng bán lại giá thường). Hiện giá treo mỗi viên/cái, khả năng bán được, lời mỗi lần chế và so với canh bán đúng giờ — ở bảng
công thức, chi tiết công thức và bảng **Đạn tôi đang bắn**.

## Món yêu thích

Bấm **☆ Thêm yêu thích** ở trang Chi tiết (món) hoặc chi tiết công thức. Mỗi giờ app lưu sổ lệnh của các món
này và nguyên liệu của công thức yêu thích.

## Sổ lệnh, ảnh vật phẩm, tên tiếng Anh

- **Sổ lệnh** (trang Chi tiết): 8 mức giá rẻ nhất đang rao + số lượng, dfloadout.gg lấy trực tiếp từ game. Gõ số lượng muốn
  mua để xem giá trung bình thật phải trả (ăn qua nhiều mức giá). Trên máy tính có nút **Xem ngay (trực tiếp)**; mỗi giờ app lưu
  sổ lệnh của món yêu thích, đạn đang bắn và đồ trong công thức yêu thích (trang chỉ xem dùng bản lưu này).
  Đây không phải API công khai: tên endpoint đổi khi dfloadout cập nhật trang, app tự dò lại từ mã trang.
- **Ảnh vật phẩm**: lấy kèm trang danh sách của dfloadout.gg (không tốn thêm lượt tải), hiện cạnh tên món ở các bảng.
- **Tên tiếng Anh**: nút **EN / VI** trên thanh trên cùng đổi tên vật phẩm ở mọi trang. Tên tiếng Anh theo
  mã game (`data/ten-tieng-anh.json`, khoảng 70% số món); món không có tên Anh thì giữ tên Việt.

## Dự đoán giá (mô hình) — Mua đạn bây giờ, Chế ngay bây giờ

`analysis.price_forecast`: giá lúc t ≈ giá thường gặp đúng giờ đó × (1 + mức 24 giờ qua × beta + lệch 3 giờ gần nhất × phi^số giờ).
phi (lệch ngắn hạn còn giữ bao nhiêu sang giờ sau) và beta (mức cả ngày giữ được sang hôm sau) học từ lịch sử 4 tuần của từng món.
Thử trên 80 món có lịch sử dài, chỉ dùng dữ liệu quá khứ để đoán 1–24 giờ sau: sai trung bình **5,2%**, chỉ dùng giá theo giờ sai
7,5%. Đã thử thêm hệ số cuối tuần và ưu tiên ngày gần đây: không đúng hơn nên không dùng.

- **Tổng quan → Mua đạn bây giờ**: mua theo giá hiện tại, bán vào giờ mô hình đoán giá cao nhất trong 24 giờ tới lúc bạn còn thức
  (đã trừ phí + cọc). Kết luận *Mua ngay* / *Mua được — hên xui* (lời nhỏ hơn sai số của mô hình) / *Đợi rồi mua* (đợi mua lúc khác
  lời hơn) / *Không nên*.
- **Chế tạo → Chế ngay bây giờ**: nguyên liệu mua giá hiện tại, thành phẩm bán lúc chế xong (xong lúc bạn ngủ thì lúc bạn dậy),
  giá bán do mô hình đoán. Mỗi xưởng 5 món đầu, nút **Xem hết**.
- **▶ Bắt đầu chế**: đếm ngược trong bảng *Đang chế* (lưu trên máy / điện thoại đó, mỗi xưởng 1 món). Trang đang mở thì báo khi xong.
  Muốn được nhắc cả khi đóng trang: **📅 Thêm vào lịch** (tệp .ics, iPhone mở → Thêm vào Lịch) hoặc **Google Lịch**. Trang tĩnh trên
  GitHub không có máy chủ nên không tự gửi thông báo đẩy được; lịch điện thoại là cách nhắc chắc chắn.
- **Đạn tôi đang bắn** đổi được ngay trên trang chỉ xem (lưu trên điện thoại đó; số liệu mọi loại đạn tính sẵn mỗi giờ).

## Tab Chế tạo (Black Site)

**Nhập sẵn mọi công thức web**: `py nhap_cong_thuc.py` (hoặc tích ô *Nhap cong thuc web* khi bấm Run workflow trên GitHub)
nhập mọi công thức của yunmaku.com tính được lời — 190 công thức, bỏ 23 súng chưa có giá chợ VN. Nguyên liệu **không bán trên chợ**
(Fuel, Premium Fuel, Intermediate Ammo Production Part, Titanium Alloy, Ceramic Armor) tính theo cách **đổi ở Quân Nhu**
(`data/doi-quan-nhu.json`, nguồn orzice.com): giá mỗi cái = giá chợ VN của đồ đem đổi / số nhận được, tự tính lại mỗi lần lấy giá.
Vd Premium Fuel ×4 = 1 Dao Găm + 1 Cà Phê Túi Lọc. Polymer Fabric chưa rõ cách đổi nên tạm theo giá server Trung Quốc.

Không có nguồn công thức Black Site công khai cho server Garena, nên bạn cũng có thể **nhập công thức đúng như trong game**:
xưởng (Đạn / Phụ kiện, súng / Vật phẩm máu / Giáp), thành phẩm, số lượng ra, thời gian chế, và từng nguyên liệu + số lượng.
Chọn tên từ danh sách gợi ý để khớp với chợ. Nguyên liệu không mua được trên chợ thì nhập **giá tự nhập**.

Khi lưu, app cho nguyên liệu và thành phẩm vào danh sách theo dõi và lấy ngay lịch sử từng giờ (những lần cập nhật sau tự lấy tiếp). Với mỗi công thức:

- **Kết luận Nên chế / Cân nhắc / Không nên chế**, kèm lý do. Nên chế = lời sau phí ≥5% mỗi lần và ≥60% số ngày
  thử lại có lời (cần ít nhất 3 ngày có giá theo giờ).
- **Mua nguyên liệu lúc nào:** nguyên liệu để dành được, nên **mỗi nguyên liệu mua vào giờ rẻ nhất của chính nó**
  trong giờ hành chính của bạn; mua xong món cuối thì bắt đầu chế. App ghi rõ rẻ hơn bao nhiêu so với mua tất cả một lúc.
- **Bán thành phẩm lúc nào:** đồ chế xong để dành được, nên app chọn giờ bán được giá nhất **lúc bạn còn thức**
  (từ giờ bắt đầu mua tới trước hạn chót ở trang Mua giờ hành chính), kèm giờ đắt nhất mọi giờ để tham khảo.
- **Lời mỗi lần chế** và **lời mỗi giờ chế** (xưởng có giới hạn chỗ, nên xếp theo lời/giờ), đã trừ phí + cọc.
- **Chế ngay bây giờ:** lời/lỗ theo giá hiện tại.
- **Thử lại từng ngày:** mua nguyên liệu lúc giờ đã chọn, chế xong, bán ở giờ bán lần đầu sau khi xong — lời/lỗ từng ngày.
- **Giá chợ hiện tại:** giá treo gợi ý tính theo giá thường gặp nhiều ngày qua. Nếu giá chợ lúc cập nhật gần nhất đang cao hơn
  (giá mấy hôm nay đang lên), app ghi rõ giá chợ và nhắc treo theo giá chợ, đừng treo thấp hơn.

### Nhập công thức có sẵn từ web

Bấm **Nhập từ web** ở bảng "Công thức của tôi". App có sẵn **213 công thức Black Site** lấy từ
[yunmaku.com](https://www.yunmaku.com/crafting) (lưu ở `data/cong-thuc-web.json`, bấm **Cập nhật từ web** để tải lại).
Đó là dữ liệu server Trung Quốc nhưng dùng chung **mã vật phẩm** với game, nên app đổi tên sang **tiếng Việt trên chợ** theo
mã (tên tiếng Anh lấy từ `data/ten-tieng-anh.json`, nguồn df-ops-companion.pages.dev).

- Lọc theo xưởng, tìm bằng tên Việt / Anh / Trung, chọn **cấp xưởng của bạn** (thời gian chế theo cấp; công thức chưa mở thì báo cần Lv.mấy).
- Nguyên liệu **⚠ không có trên chợ VN** (thường là nguyên liệu trung gian như Titanium Alloy, Premium Fuel): nhập giá tự ước tính;
  ô đã điền sẵn giá bên server Trung Quốc để tham khảo.
- Công thức đã có cùng thành phẩm thì **thay bằng bản của web**. Nút **Thay … công thức đang có bằng bản web** thay hết một lần
  (nguyên liệu không có trên chợ VN tạm lấy giá bên Trung Quốc). Thành phẩm chưa có trên chợ VN thì không nhập được (chưa tính được lời).

### So sánh theo xưởng: chế gì lời nhất, chế lúc nào

Mỗi xưởng chỉ chế 1 món một lúc, nên app so các công thức **cùng xưởng** (đạn với đạn, giáp với giáp, máu với máu, phụ kiện với
phụ kiện) và xếp **lịch chế lặp lại** cho lời mỗi ngày cao nhất:

- Chỉ bắt đầu chế được lúc bạn vào game (từ giờ bắt đầu mua tới hạn chót bán, vd 08:00–24:00, đổi ở trang Mua giờ hành chính).
  Chế xong lúc bạn ngủ thì sáng hôm sau mới lấy đồ và chế tiếp.
- Lịch có thể **xen nhiều món**: vd 08:00 chế món 8 giờ, 16:00 chế món 16 giờ chạy qua đêm → xưởng chạy kín 24 giờ.
  Món chế lâu hơn 1 ngày thì lịch lặp lại mỗi vài ngày (vd món 30 giờ: 3 lần mỗi 4 ngày).
- Mỗi xưởng: **lịch tốt nhất** (giờ bắt đầu từng lần, món gì, xong lúc nào), lời/ngày, tiền nguyên liệu/ngày, xưởng chạy bao nhiêu %
  thời gian; bảng từng món: lời 1 lần, lời/giờ chế, nếu chỉ chế món này thì mấy lần/ngày, bắt đầu lúc nào, lời/ngày.
- Tổng lời/ngày khi các xưởng chạy song song (cũng hiện ở thẻ **Lời mỗi ngày** đầu trang).
- Giả định nguyên liệu mua sẵn đúng giờ rẻ, thành phẩm bán lúc giá cao nhất khi bạn còn thức. Nhập càng nhiều công thức
  (kèm đúng thời gian chế) thì app chọn càng chuẩn.

### Đạn tôi đang bắn: chế đạn bán lấy tiền mua đạn bắn

Ở đầu trang Chế tạo, chọn **loại đạn bạn đang bắn** (app tự theo dõi giá từng giờ của loại đạn đó). Mốc so sánh là
**1 lần chế đạn đang dùng** (công thức chế ra đúng loại đó, vd 300 viên AP SX, tiền chế 474.092). Chỉ so các công thức xưởng Đạn.

- **Mua đạn bắn lúc nào** rẻ nhất trong giờ hành chính (và giờ rẻ nhất mọi giờ để so).
- **Chế chính đạn đang dùng → bán lúc đắt → mua lại số viên bằng 1 lần chế lúc rẻ**, đã gồm tiền chế:
  lãi = tiền bán − tiền chế − tiền mua. Có lãi → nên bán rồi mua lại; không → **giữ lại**. Vd AP SX: bán 300 viên lúc 21:00
  +1.441.835, mua lại 300 viên lúc 08:00 −1.512.600, tiền chế −474.092 → lỗ 544.857 → giữ lại. Kèm giá mua lại phải dưới
  bao nhiêu mới có lãi.
- **Mỗi loại đạn khác: chế 1 lần → bán hết lúc đắt → mua số viên đạn đang dùng bằng 1 lần chế đạn đó**, đã gồm tiền chế,
  rồi so với 1 lần chế đạn đang dùng (giữ lại dùng, hoặc bán-mua lại nếu cách đó có lãi). Vd DVC12: bán 240 viên lúc 18:00
  +1.378.037, mua 300 AP SX −1.512.600, tiền chế −507.400 → còn −641.963; chế AP SX giữ lại −474.092 → thiệt 167.871 →
  chế AP SX lợi hơn. Kèm giá đạn đang dùng phải dưới bao nhiêu thì loại kia mới lợi hơn.
- Luôn ghi rõ **tiền bán, tiền mua, tiền chế** từng loại; một dòng **"Nên chế …"** với kế hoạch từng bước (mua nguyên liệu lúc
  nào, bán lúc nào, mua đạn bắn lúc nào hoặc giữ lại).
- **Mức giá cần mua có khả thi không**: khi đang lỗ/thiệt, app tính giá đạn đang dùng phải xuống dưới bao nhiêu thì mới có lãi
  (hoặc mới lợi hơn), rồi xem lịch sử giá thấp nhất từng ngày trong giờ mua. Chưa ngày nào xuống tới mức đó → ghi rõ
  **lỗ luôn / thiệt luôn** (vd cần AP SX dưới 3.225 nhưng 8 ngày qua thấp nhất 4.877). Từng có → ghi "N/M ngày từng có, canh
  hôm giá rẻ".
- Cột **Tiền lời đổi được**: tiền lời 1 lần chế mua được bao nhiêu viên đạn bắn, và mỗi giờ chế.
- Chưa nhập công thức chế đạn đang dùng thì mỗi loại tạm mua lại bằng số viên chế được.

## Tab Thứ trong tuần: thứ mấy bán tốt, thứ mấy mua rẻ

Mỗi ngày đủ dữ liệu (có giá ở ít nhất 18 giờ khác nhau) lấy giá trung vị trong ngày, rồi so với các ngày quanh nó (±3 ngày) —
để giá đang lên hay xuống theo xu hướng không làm lệch kết quả theo thứ. Dương = thứ đó giá cao hơn mấy ngày quanh (hợp để bán),
âm = rẻ hơn (hợp để mua).

- **Cả chợ đạn:** biểu đồ 7 cột (Thứ 2 → Chủ nhật), trung vị của mọi loại đạn; thẻ "Bán tốt nhất" / "Mua rẻ nhất".
- **Từng món:** đạn, đồ trong công thức chế tạo, món yêu thích (lọc được): thứ bán tốt nhất, thứ mua rẻ nhất, chênh lệch, và % của
  từng thứ (ô càng đậm càng lệch: cam = đắt hơn, xanh = rẻ hơn).
- **Trang Chi tiết vật phẩm** và **chi tiết từng công thức chế** (giá thành phẩm) cũng có biểu đồ theo thứ, ngay dưới biểu đồ
  theo giờ, kèm một câu tóm tắt thứ đắt/rẻ nhất và độ tin cậy.
- **Độ tin cậy** theo số ngày dữ liệu ít nhất của mỗi thứ: 1 ngày = rất thấp, 2 = thấp, 3–4 = vừa, ≥ 5 = khá. Hiện mới có khoảng
  2 tuần dữ liệu nên chỉ để tham khảo; sau vài tuần kết quả mới chắc.

## Tab Mua giờ hành chính: cho lúc bạn đi làm

Không mua được lúc rạng sáng? Trang này chỉ xét **giờ mua trong khung bạn chọn** (mặc định 08:00–17:00) và
**giờ bán trong cùng ngày, trước hạn chót** (mặc định trước 24:00, tức bán muộn nhất 23:00). Ba mốc chỉnh ngay trên trang, được nhớ lại.

- Với mỗi loại đạn, app thử mọi cặp "mua lúc X → bán lúc Y" trong khung đó trên từng ngày, trừ phí + cọc, chọn cặp lãi
  trung vị cao nhất: **Có lãi** (lãi trung vị ≥2% và ≥60% số ngày lời) / **Hên xui** / **Lỗ**.
- Cột **Nếu bán muộn nhất**: lãi nếu mua đúng giờ nhưng chỉ kịp bán ở giờ muộn nhất (vd 23:00).
- Biểu đồ **nhịp giá chung** của chợ đạn, tô xanh giờ bạn mua được, tô cam giờ bán.
- Bấm một dòng để xem kết quả từng ngày, nút **+ Ghi lệnh mua** điền sẵn sang tab Lệnh của tôi.

## Tab Lệnh của tôi: ghi giá đã mua, kiểm tra trước khi bán

- **Ghi lệnh mua:** loại đạn, số lượng, giá mỗi viên **hoặc** tổng tiền đã trả (dòng Total Price trong game), lúc mua.
  Ở trang Chi tiết của mỗi loại đạn có nút **+ Ghi lệnh mua** điền sẵn tên và giá chợ hiện tại.
- **Đang giữ — kiểm tra trước khi bán:** mỗi lô hiện giá chợ hiện tại, **giá hoà vốn** (bán thấp hơn là lỗ),
  gợi ý giá treo bán và giờ thường đắt nhất. Gõ **giá định bán** để thấy ngay nhận về bao nhiêu và lời/lỗ;
  dưới giá hoà vốn sẽ có cảnh báo ⚠. Cách tính giống hệt game: Handling Fee làm tròn xuống theo từng viên + tiền cọc
  (đã đối chiếu: 240 viên x 6.825 → nhận 1.421.820, đúng như "Expected Profit" trong game).
- **Đã bán…:** ghi số lượng và giá bán thật (bán một phần cũng được, phần còn lại vẫn nằm ở "Đang giữ").
  Bảng **Đã bán** cộng dồn lời/lỗ đã chốt.
- **Ghi lệnh trên trang web (điện thoại):** dán một lần **token GitHub** (fine-grained, chỉ kho dfmarket, quyền
  *Contents: Read and write*) ở khung "Ghi lệnh trên web" của trang Lệnh của tôi. Mỗi thao tác (mua / đã bán / xoá) được mã hoá
  bằng mật khẩu trang và gửi lên nhánh `lenh-web` của kho; lượt cập nhật hàng giờ giải mã (`deploy/web-tinh.mjs giai-lenh`) và áp
  vào dữ liệu (`nhap_lenh_web.py`) theo mã lệnh — áp lại không bị trùng, máy nhà đẩy dữ liệu lên đè thì thao tác vẫn được áp lại.
  Trong lúc chờ, lệnh vừa ghi hiện ngay với dấu ⏳. Token lưu trên máy đó, đã mã hoá bằng mật khẩu trang; mất máy thì thu hồi
  token trên GitHub (Settings → Developer settings → Personal access tokens).

## Tab Tổng quan: nên mua hay không

Trong game chỉ **đạn** mua về rồi bán lại được, nên tab **Tổng quan** chia hai phần:

- **Lướt đạn:** mỗi loại đạn được kết luận **Nên mua / Cân nhắc / Chờ (đang đắt) / Không nên**, kèm lý do.
- **Đồ nhặt được:** gõ tên món bạn đang có để xem **Nên bán ngay** (giá cao hơn bình thường ≥3%), **Bán được**
  hay **Nên giữ, chờ giá** (thấp hơn bình thường ≥3%). Món còn ít dữ liệu có nút **Lấy lịch sử** để tải ngay
  lịch sử 7 ngày của riêng món đó. Một số món (vd Laptop, đồ sưu tầm, thuốc) dfloadout.gg không có lịch sử,
  app sẽ tự tích luỹ giá qua mỗi lần cập nhật.

Cách app đánh giá đạn:

1. Bỏ giá ảo, tính các mốc Rẻ (P25), Bình thường (trung vị), Cao (P75) — **tính cả lịch sử và 48 giờ gần nhất rồi lấy số
   thấp hơn** (cách an toàn nhất, xem bên dưới). Mức **mua ≤** còn hạ thêm nếu cần, để bán ở mức Cao vẫn lời ≥ 5% sau phí.
2. **Kiểm chứng trên lịch sử:** lấy mọi lần giá từng rơi xuống mức Rẻ, giả sử mua lúc đó, rồi xem 24 giờ sau:
   có lúc nào bán được lời sau phí không (tỉ lệ thắng), bán đúng lúc thì lãi bao nhiêu, để đúng 24h mới bán thì lãi/lỗ bao nhiêu.
3. **Nên mua** khi: giá hiện tại ≤ mức mua (lời dự kiến ≥ 5% sau phí), ≥60% số lần trong lịch sử có lúc bán lời,
   lãi khi bán đúng lúc ≥2%, giá không đang giảm quá 2%/ngày và **24 giờ qua không thấp hơn giá thường quá 5%** (đang giảm thì chờ).
   Rẻ nhưng lời dự kiến dưới 5% → "Rẻ, nhưng lời mỏng". Có thêm cảnh báo khi giá dao động mạnh hoặc ít hàng đang rao.
4. Xếp hạng theo **lãi kỳ vọng** = tỉ lệ thắng × lãi khi bán đúng lúc + tỉ lệ thua × lãi/lỗ khi để 24h.

**Vì sao chọn cách này (an toàn nhất):** đã chạy thử trên lịch sử mọi loại đạn (19/10/2026, ~9 ngày dữ liệu): trong giờ mua, lần
đầu giá ≤ mức mua thì mua, treo bán ở mức Cao 24 giờ; không bán được thì mất cọc và bán ở giá chợ lúc hết 24 giờ. Mỗi mức chỉ
tính từ dữ liệu trước lúc mua.

| Cách | Lần mua | Lỗ | Lời TB/lượt | TB lần lỗ | Tệ nhất |
|---|---|---|---|---|---|
| Cũ: P25/P75 cả lịch sử | 235 | 22% | +2,7% | −15,4% | −47,8% |
| Chỉ 48 giờ gần đây | 232 | 16% | +3,9% | −15,7% | −47,8% |
| Thấp hơn của cả hai | 213 | 16% | +4,3% | −15,3% | −47,8% |
| + chỉ mua khi lời dự kiến ≥ 5% | 134 | 17% | +10,8% | −14,2% | −37,5% |
| **+ bỏ qua loại đang giảm (đang dùng)** | **115** | **14%** | **+10,8%** | **−13,1%** | **−37,5%** |
| Như trên + giữ thêm 1 ngày nếu chưa bán | 111 | 11% | +10,9% | −23,6% | −56,0% |

Giữ thêm 1 ngày ít lần lỗ hơn nhưng lỗ nặng hơn (mất cọc 2 lần, giá có thể giảm tiếp), nên không chọn. Dữ liệu còn ít ngày,
nên chạy lại khi có thêm lịch sử.

**Mua vào giờ rẻ nhất → bán vào giờ đắt nhất: có lãi không?** (đầu tab Tổng quan, và trong trang Chi tiết)
Với mỗi loại đạn, giờ rẻ nhất / đắt nhất là giờ có giá trung vị thấp nhất / cao nhất trong ngày. App thử lại từng ngày:
mua ở giá thật lúc giờ rẻ nhất, bán ở giá thật lúc giờ đắt nhất kế tiếp, trừ phí sàn, rồi kết luận
**Có lãi** (lãi trung vị ≥2% và ≥60% số ngày lời), **Lỗ** (trung vị âm hoặc đa số ngày lỗ) hoặc **Hên xui**.
Trang Chi tiết có bảng kết quả từng ngày (giá mua, giá bán, lời/lỗ mỗi viên).

Giờ ghi theo kiểu 24 giờ kèm buổi: 02:00 đêm (2 giờ sáng), 14:00 chiều (2 giờ chiều), 00:00 nửa đêm.
Giao diện mặc định là nền tối; nút ☀ / ☾ góc trên bên phải để đổi sáng/tối.

**Giờ mua — giờ bán cho từng loại đạn:** app thử mọi cặp "mua lúc X giờ → bán lúc Y giờ" (bán trong vòng 24h)
trên từng ngày đã có, tính lãi sau phí, chọn cặp lãi trung vị cao nhất. **Tin cậy cao** = lãi ≥5% mỗi lượt,
lời ≥80% số ngày, ≥5 ngày dữ liệu và theo nhịp chung của chợ đạn (rẻ lúc 4–7h sáng, đắt 19h–2h đêm).
Kiểm tra chéo (chọn giờ bằng 4 ngày đầu, thử trên 3 ngày sau): các loại đạn được chọn vẫn lời 82% số lần,
lãi trung vị +12%; riêng nhóm theo nhịp chung lời 97%, +18%. Còn mua mọi loại đạn cùng một giờ thì gần như hoà vốn.

Đây là gợi ý từ dữ liệu giá rao thấp nhất, không phải giá đã khớp lệnh, nên không bảo đảm lời.
Mở app hoặc bấm **Cập nhật ngay** sẽ lấy giá hiện tại rồi lịch sử từng giờ của các món đang theo dõi (đạn: khoảng 5 phút).

## Cách dùng để kiếm lời

1. Mỗi lần mở Sàn đấu giá, ghi **giá thấp nhất đang treo bán** của những món bạn quan tâm (tab *Nhập giá*).
   Ghi đều đặn, vào nhiều giờ khác nhau trong ngày. Có khoảng 15–20 lần ghi cho mỗi món thì số liệu bắt đầu đáng tin.
2. **Phí khi bán:** game trừ **Handling Fee 10,2%** + **Upfront Deposit 3%** = **13,2%** giá bán (đã đối chiếu với
   màn hình "Expected Profit" trong game: 1.638.000 − 167.040 − 49.140 = 1.421.820). Hai ô **Phí %** và **Cọc %**
   ở góc trên; nếu thấy tiền cọc được hoàn lại khi bán xong thì đặt Cọc = 0.
3. Tab *Cơ hội kiếm lời*:
   - **Rẻ — nên mua**: giá hiện tại ≤ mức mua (Rẻ, thấp hơn của cả lịch sử và 48h), bán ở mức Cao lời ≥ 5% sau phí
   - **Rẻ, nhưng lời mỏng**: giá rẻ nhưng lời dự kiến dưới 5% — lỡ không bán kịp là lỗ
   - **Rẻ, nhưng phí ăn hết lời**: giá đang rẻ nhưng chênh lệch không đủ bù phí sàn
   - **Cao — nên bán**: giá hiện tại ≥ mức Cao
   - **Rẻ/Cao bất thường**: lệch hẳn so với bình thường. Có thể là món hời thật, hoặc ai đó treo nhầm hay bạn gõ sai, nên kiểm tra lại
   - **Lời/món** = mua ở mức mua, bán ở mức Cao, đã trừ phí. Trang Chi tiết ghi cả mốc cả lịch sử và 48h để thấy giá đang đi hướng nào
4. Tab *Chi tiết vật phẩm* có biểu đồ giá, vùng mua/bán và **giá theo giờ trong ngày**, để biết khung giờ nào thường rẻ thì mua, khung giờ nào thường đắt thì bán.

Giá treo vô lý (troll, gõ nhầm) được tự loại khỏi phép tính, trên biểu đồ đánh dấu ✕ màu đỏ.

## Đọc giá từ ảnh chụp màn hình (đỡ phải gõ tay)

1. Trong game, mở Sàn đấu giá, nhấn **Win+Shift+S** rồi kéo chọn vùng danh sách tên + giá
   (cắt sát phần đó thì đọc chính xác hơn).
2. Chuyển sang app, ở tab *Nhập giá* nhấn **Ctrl+V**. Hoặc kéo thả / chọn file ảnh (PNG, JPG, BMP, GIF).
3. App hiện ảnh và bảng **xem trước**. Sửa tên hoặc giá nếu đọc sai, bỏ tích những dòng không muốn lưu,
   bấm *+ Thêm dòng* nếu thiếu. Dòng có **⚠** là giá có thể bị đọc thiếu số hoặc chưa tìm được tên, cần xem kỹ.
4. Bấm **Lưu các dòng đã chọn**. Tất cả được lưu cùng một thời điểm, ghi chú "từ ảnh".

Bấm *thử với ảnh mẫu* để kiểm tra tính năng này chạy được trên máy bạn.

**Cài đặt:** không cần cài gì. App dùng **Windows OCR** có sẵn trong Windows 10/11 (chạy qua `ocr.ps1`
bằng PowerShell). Ảnh được xử lý ngay trên máy, không gửi đi đâu.
App chỉ đọc ảnh bạn tự chụp: không đọc bộ nhớ game, không chặn gói tin, không bấm chuột hay gõ phím vào game.

**Tên tiếng Việt có dấu:** Windows OCR đọc theo gói ngôn ngữ đã cài (thường chỉ có tiếng Anh),
nên tên tiếng Việt có thể bị mất dấu ("Băng gạc" thành "Bang gac"). Cách xử lý:

- Lần đầu gặp món nào thì sửa lại tên cho đúng rồi lưu. Từ lần sau, app tự khớp tên đọc được với tên đã có
  trong danh sách (ghi "✓ đã có trong danh sách"), kể cả khi mất dấu hay sai vài chữ.
- Hoặc thử cài gói OCR tiếng Việt: *Settings → Time & language → Language & region → Add a language → Tiếng Việt*.
  Kiểm tra máy có gói nào bằng PowerShell chạy quyền Administrator:
  `Get-WindowsCapability -Online -Name "Language.OCR*"`. Nếu danh sách không có `vi-VN` thì Windows
  không hỗ trợ, dùng cách trên.

**Mẹo khi ảnh đọc kém:** cắt ảnh sát danh sách, tăng độ phân giải hoặc cỡ chữ giao diện trong game.
Mở mục *Chữ đọc được từ ảnh* dưới bảng xem trước để xem OCR thực sự đọc ra gì.
Vì sao giá đọc được: Windows OCR hay bỏ sót hẳn những số có dấu phẩy như "16,426,664", nên `ocr.ps1` đọc
ảnh 2 lần, một lần trên ảnh thường (lấy tên), một lần trên ảnh đã xoá dấu phẩy/chấm (lấy giá).

## Sao lưu & giữ lịch sử

Mọi giá lấy về được giữ mãi trong `market.db` (app không bao giờ tự xoá), nên dfloadout.gg có xoá dữ liệu cũ thì bạn vẫn còn.
Mỗi ngày (lần đầu mở app hoặc chạy lịch trong ngày) app sao lưu thêm một bản vào thư mục `backups/` cạnh `market.db`,
giữ 14 bản gần nhất. Muốn khôi phục: tắt app, chép một bản trong `backups/` đè lên `market.db`.

Tab *Dữ liệu* → nút **Lấy lịch sử từng giờ: đạn + đồ chế tạo** đặt danh sách theo dõi = mọi loại đạn + mọi nguyên liệu/thành phẩm
trong công thức, rồi lấy lịch sử ngay (cũng có nút này ở tab Chế tạo). Gõ lệnh tương đương: `py dfloadout.py chi-theo-doi dan-che-tao`.

Tab *Dữ liệu* → *Tải về CSV* (mở được bằng Excel). Có thể nhập lại file CSV đó, hoặc dán nhiều dòng dạng `Tên vật phẩm: 1.234.567`.

## Kiểm thử

```
py -m unittest -v test_analysis test_ocr_parse test_dfloadout test_recipes_web test_auth test_static_export
```

`test_ocr_parse` kiểm tra phần tách tên + giá từ chữ OCR. Trên Windows nó còn chạy OCR thật trên
`samples/san-dau-gia-mau.png`.
