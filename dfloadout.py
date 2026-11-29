"""Lấy giá Chợ đấu giá Delta Force (Garena VN) từ dfloadout.gg vào market.db.

    py dfloadout.py                  cập nhật: giá hiện tại của mọi vật phẩm + lịch sử theo giờ của các món đang theo dõi
    py dfloadout.py theo-doi <ID|link> ...   thêm món vào danh sách theo dõi (lấy luôn giá từng giờ của 24 giờ qua)
    py dfloadout.py bo-theo-doi <ID> ...     bỏ theo dõi
    py dfloadout.py theo-doi-tat-ca          theo dõi mọi vật phẩm (mỗi lần chạy khoảng 1 giờ)
    py dfloadout.py chi-theo-doi dan         chỉ theo dõi một nhóm (dan, sung, phu-kien, trang-bi, vat-pham, thuoc, chia-khoa)
    py dfloadout.py danh-sach                xem các món đang theo dõi
    py dfloadout.py tim <tên>                tìm ID vật phẩm theo tên (trong dữ liệu đã lấy)

dfloadout.gg là trang cộng đồng độc lập; giá được họ lấy từ game. Script đi chậm (nghỉ giữa các lần tải)
để không làm phiền trang - đừng giảm DELAY hoặc chạy dày đặc.
"""
import argparse
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

import app

SITE = "https://dfloadout.gg"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) dfmarket/1.0 (cong cu ca nhan theo doi gia)"
DELAY = 1.5      # giây nghỉ giữa hai lần tải trang
SOURCE = "dfloadout"
DEDUPE_WINDOW = timedelta(minutes=20)
# nhóm vật phẩm trên dfloadout.gg (tham số category=)
GROUPS = {"vat-pham": 1, "trang-bi": 2, "sung": 3, "phu-kien": 4, "dan": 5, "thuoc": 7, "chia-khoa": 8}
GROUP_LABELS = {1: "Vật phẩm", 2: "Trang bị", 3: "Súng", 4: "Phụ kiện", 5: "Đạn", 7: "Thuốc", 8: "Chìa khóa"}

EXTRA_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS ext_items (
    ext_id TEXT PRIMARY KEY,
    item_id INTEGER NOT NULL UNIQUE REFERENCES items(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS watchlist (ext_id TEXT PRIMARY KEY, added_at TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS idx_prices_ext_dedupe
    ON prices(item_id, observed_at, source) WHERE source = '{SOURCE}';
-- sổ lệnh gần nhất của mỗi món: levels = JSON [[giá, số đang rao], ...] 8 mức rẻ nhất
CREATE TABLE IF NOT EXISTS orderbooks (
    item_id INTEGER PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
    observed_at TEXT NOT NULL,
    levels TEXT NOT NULL
);
"""
# món cần sổ lệnh mỗi giờ (cho trang chỉ xem): món yêu thích, đạn đang bắn, đồ trong công thức yêu thích
_ORDERBOOK_SQL = """SELECT DISTINCT e.ext_id FROM ext_items e WHERE e.item_id IN (
    SELECT ref_id FROM favorites WHERE kind = 'item'
    UNION SELECT output_item_id FROM recipes WHERE id IN (SELECT ref_id FROM favorites WHERE kind = 'recipe')
    UNION SELECT item_id FROM recipe_materials WHERE recipe_id IN (SELECT ref_id FROM favorites WHERE kind = 'recipe')
    UNION SELECT id FROM items WHERE name = (SELECT value FROM settings WHERE key = 'target_item'))"""
# cột thêm sau, cho file dữ liệu tạo từ bản cũ
EXTRA_COLUMNS = {"category": "TEXT", "guide_price": "INTEGER", "no_history": "INTEGER", "no_history_at": "TEXT",
                 "icon": "TEXT",  # icon: ảnh vật phẩm (trên assets.dfloadout.gg)
                 "quality": "INTEGER"}  # cấp màu của game: 1 xám, 2 xanh lá, 3 xanh dương, 4 tím, 5 vàng, 6 đỏ
# món luôn phải có giá mới: mọi loại đạn + nguyên liệu/thành phẩm trong công thức chế tạo + món yêu thích
_RELEVANT_SQL = """(e.category LIKE 'Đạn%' OR e.item_id IN (SELECT output_item_id FROM recipes UNION SELECT item_id FROM recipe_materials
                    UNION SELECT ref_id FROM favorites WHERE kind = 'item'))"""
NO_HISTORY_RETRY_HOURS = 6  # dfloadout hay báo "không có trang" chập chờn khi lấy nhiều trang liền: sau ngần này giờ thử lại



def ensure_schema(store):
    with store.lock, store.conn:  # app có thể đang dùng chung kết nối ở luồng khác
        store.conn.executescript(EXTRA_SCHEMA)
        have = {r[1] for r in store.conn.execute("PRAGMA table_info(ext_items)")}
        for col, kind in EXTRA_COLUMNS.items():
            if col not in have:
                store.conn.execute(f"ALTER TABLE ext_items ADD COLUMN {col} {kind}")

# Đọc từng thẻ vật phẩm riêng (không dùng một regex cho cả trang: thẻ "Hết hàng" khác mẫu sẽ làm regex chạy rất lâu)
_CARD_ID_RE = re.compile(r'<a href="/cho-dau-gia/(\d+)"')
_CARD_NAME_RE = re.compile(r'<span class="au-name">([^<]*)</span>')
_CARD_PRICE_RE = re.compile(r'<span class="au-price">(?:<i[^>]*></i>)?<b>([\d.]+)</b>')
_CARD_STOCK_RE = re.compile(r'<span class="au-stock">([\d.]+) đang rao</span>')
_CARD_IMG_RE = re.compile(r'<span class="au-thumb">\s*<img[^>]*?\bsrc="([^"]+)"')
_CARD_Q_RE = re.compile(r'^[^"]*\bau-q-([1-6])\b')  # phần còn lại của class thẻ: "au-card au-card--q au-q-3"
_ROW_RE = re.compile(r"<tr><td>(\d\d:\d\d \d\d/\d\d/\d\d)</td><td>([\d.]+)</td><td>([\d.]+)</td></tr>")  # bảng cũ (trước 11/2026)
# biểu đồ trang chi tiết (từ 11/2026): mỗi khung giờ một <span class="ai-hit" data-t="CN, 29/11 18:00–19:00" data-p=giá data-n=đang rao>
_HIT_RE = re.compile(r'<span\b[^>]*\bclass="ai-hit"[^>]*>')
_ATTR_RE = re.compile(r'\b(data-[a-z]+)="([^"]*)"')
_HIT_TIME_RE = re.compile(r"(\d\d)/(\d\d) (\d\d):(\d\d)\s*[–-]\s*(\d\d):(\d\d)")
SITE_TZ = timezone(timedelta(hours=7))  # dfloadout ghi giờ Việt Nam
HISTORY_RANGE = "24h"  # khung 24h chia từng giờ; 7d / 30d chỉ còn khối 3 / 12 tiếng
HISTORY_FULL_HOURS = 24  # món đã có giá ở ngần này giờ trong 24 giờ qua thì khỏi tải lại biểu đồ
# sổ lệnh: 8 mức giá rẻ nhất đang rao + số lượng, dfloadout lấy trực tiếp từ game mỗi lần hỏi. Không phải API công khai:
# tên endpoint có đuôi băm (vd loadOrderBook_630c) đổi khi dfloadout cập nhật trang -> đọc lại từ file JS của trang chi tiết.
ORDERBOOK_ACTION = "loadOrderBook_630c"
_ORDERBOOK_ACTION_RE = re.compile(r"/_l5e/action/(loadOrderBook_[A-Za-z0-9]+)")
_BUNDLE_RE = re.compile(r'src="(/bundle-[A-Za-z0-9_-]+\.js)"')
_ORDER_RE = re.compile(r'class="[^"]*\bai-order\b[^"]*">.*?ai-order-price">(?:<i[^>]*></i>)?\s*([\d.]+)\s*</span>'
                       r'.*?ai-order-qty">\s*([\d.]+)\s*</span>', re.S)
_UPDATED_RE = re.compile(r"Cập nhật (\d+) (giây|phút|giờ|ngày) trước")
_UPDATED_ISO_RE = re.compile(r'<time datetime="(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z)">Cập nhật')
_TITLE_RE = re.compile(r"<title>Giá (.*?) trên chợ đấu giá", re.S)
_KICKER_RE = re.compile(r'<p class="ai-kicker">(.*?)</p>', re.S)
_GUIDE_RE = re.compile(r"Giá hướng dẫn ([\d.]+)")
_UNITS = {"giây": "seconds", "phút": "minutes", "giờ": "hours", "ngày": "days"}


def _int(text):
    return int(text.replace(".", ""))


def _clean(text):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", "", text)).split())


def updated_at(page, now=None):
    """Thời điểm dfloadout cập nhật giá (giờ máy), để giá có mốc thời gian đúng hơn lúc tải."""
    iso = _UPDATED_ISO_RE.search(page)
    if iso:  # giờ chính xác (UTC) -> giờ máy
        utc = datetime.fromisoformat(iso.group(1).replace("Z", "+00:00"))
        return utc.astimezone().replace(tzinfo=None, second=0, microsecond=0)
    now = now or datetime.now()
    m = _UPDATED_RE.search(page)
    if not m:
        return now.replace(second=0, microsecond=0)
    return (now - timedelta(**{_UNITS[m.group(2)]: int(m.group(1))})).replace(second=0, microsecond=0)


def parse_list(page):
    """Trang danh sách -> [(ID, tên, giá thấp nhất hoặc None, số đang rao)], số trang."""
    cards = []
    for chunk in re.split(r'<li class="[^"]*au-card', page)[1:]:
        ext_id, name = _CARD_ID_RE.search(chunk), _CARD_NAME_RE.search(chunk)
        if not (ext_id and name):
            continue
        price, stock = _CARD_PRICE_RE.search(chunk), _CARD_STOCK_RE.search(chunk)
        cards.append((ext_id.group(1), _clean(name.group(1)),
                      _int(price.group(1)) if price else None, _int(stock.group(1)) if stock else 0))
    pages = [int(p) for p in re.findall(r'href="/cho-dau-gia\?(?:[^"]*?&amp;)?page=(\d+)"', page)]
    return cards, max(pages, default=1)


def _hit_rows(page, now):
    """Điểm biểu đồ từng giờ -> [(đầu khung giờ theo giờ máy, giá, số đang rao)]. Bỏ khối dài hơn 1 giờ (khung 7d/30d)."""
    rows = []
    for tag in _HIT_RE.findall(page):
        a = dict(_ATTR_RE.findall(tag))
        m = _HIT_TIME_RE.search(html.unescape(a.get("data-t", "")))
        price = a.get("data-p", "").replace(".", "")
        if not m or not price.isdigit() or int(price) <= 0:
            continue
        day, month, h0, m0, h1, m1 = (int(x) for x in m.groups())
        if ((h1 * 60 + m1) - (h0 * 60 + m0)) % (24 * 60) != 60:
            continue
        year = now.year
        if (month, day) > (now.month, now.day) and month - now.month > 6:  # tháng 12 xem vào đầu tháng 1
            year -= 1
        start = datetime(year, month, day, h0, m0, tzinfo=SITE_TZ).astimezone().replace(tzinfo=None)
        stock = a.get("data-n", "").replace(".", "")
        rows.append((start, int(price), int(stock) if stock.isdigit() else None))
    return rows


def parse_quality(page):
    """Trang danh sách -> {ID: cấp màu 1–6} (lớp au-q-N trên thẻ vật phẩm, theo dữ liệu game)."""
    out = {}
    for chunk in re.split(r'<li class="[^"]*au-card', page)[1:]:
        ext_id, q = _CARD_ID_RE.search(chunk), _CARD_Q_RE.search(chunk)
        if ext_id and q:
            out[ext_id.group(1)] = int(q.group(1))
    return out


def parse_icons(page):
    """Trang danh sách -> {ID: link ảnh vật phẩm}."""
    out = {}
    for chunk in re.split(r'<li class="[^"]*au-card', page)[1:]:
        ext_id, img = _CARD_ID_RE.search(chunk), _CARD_IMG_RE.search(chunk)
        if ext_id and img:
            out[ext_id.group(1)] = html.unescape(img.group(1))
    return out


def parse_item(page, now=None):
    """Trang chi tiết -> (tên, [(thời điểm, giá thấp nhất, số đang rao)]) từ biểu đồ từng giờ (hoặc bảng của giao diện cũ)."""
    m = _TITLE_RE.search(page)
    name = _clean(m.group(1)) if m else None
    rows = [(datetime.strptime(t, "%H:%M %d/%m/%y"), _int(p), _int(s)) for t, p, s in _ROW_RE.findall(page)]
    return name, rows + _hit_rows(page, now or datetime.now())


def parse_orderbook(page):
    """Sổ lệnh -> [(giá, số đang rao)] từ rẻ tới đắt."""
    return [(_int(p), _int(q)) for p, q in _ORDER_RE.findall(page)]


def parse_item_meta(page):
    """Nhóm (vd "Đạn › Đạn 4.6x30mm") và giá hướng dẫn của game trên trang chi tiết."""
    kicker, guide = _KICKER_RE.search(page), _GUIDE_RE.search(page)
    return (_clean(kicker.group(1)) if kicker else None), (_int(guide.group(1)) if guide else None)


class NotFound(ValueError):
    pass


def fetch(url, tries=3):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "vi"})
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise NotFound(f"Không tìm thấy trang: {url}") from None
            if attempt == tries - 1 or e.code not in (429, 500, 502, 503, 504):
                raise
        except OSError:  # mất mạng, hết thời gian chờ, bị ngắt kết nối giữa chừng
            if attempt == tries - 1:
                raise
        time.sleep(DELAY * 4 * (attempt + 1))  # trang bận: chờ lâu hơn rồi thử lại


class Sync:
    def __init__(self, store, log=print):
        self.store = store
        self.log = log
        self.progress = None  # hàm (đã xong, tổng) để báo tiến độ lấy lịch sử, vd lên giao diện
        ensure_schema(store)
        self._last_fetch = 0.0

    retry_wait = 5  # giây, trước khi thử lại một trang bị báo "không có"
    last_parsed = 0  # số điểm giá đọc được ở lần history() gần nhất

    def get(self, path):
        wait = self._last_fetch + DELAY - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        try:
            return fetch(SITE + path)
        finally:
            self._last_fetch = time.monotonic()

    def item_for(self, ext_id, name):
        """ID vật phẩm trong app cho một ID dfloadout. Trùng tên với món đã nhập tay thì gộp chung."""
        st = self.store
        row = st.query("SELECT item_id FROM ext_items WHERE ext_id = ?", (ext_id,))
        if row:
            return row[0]["item_id"]
        same = st.query(
            "SELECT i.id, e.ext_id FROM items i LEFT JOIN ext_items e ON e.item_id = i.id WHERE i.name = ?",
            (name,),
        )
        if same and same[0]["ext_id"] is None:
            item_id = same[0]["id"]
        else:  # hai vật phẩm khác nhau trùng tên trên dfloadout: thêm ID vào tên cho khỏi lẫn
            item_id = st.item_id(f"{name} ({ext_id})" if same else name)
        st.execute("INSERT INTO ext_items(ext_id, item_id) VALUES (?, ?)", (ext_id, item_id))
        return item_id

    def save(self, rows):
        """Lưu [(item_id, thời điểm, giá, số đang rao)] trong một giao dịch. Trả về số dòng mới.

        Bỏ qua dòng cách một giá dfloadout đã lưu của cùng món dưới DEDUPE_WINDOW: trang chỉ cập nhật
        khoảng mỗi giờ, còn mốc "Cập nhật X phút trước" lệch nhau vài phút giữa các lần tải.
        """
        st = self.store
        existing = {}
        ids = sorted({r[0] for r in rows})
        for k in range(0, len(ids), 500):
            part = ids[k:k + 500]
            for r in st.query(
                f"SELECT item_id, observed_at FROM prices WHERE source = ? AND item_id IN ({','.join('?' * len(part))})",
                (SOURCE, *part),
            ):
                existing.setdefault(r["item_id"], []).append(datetime.fromisoformat(r["observed_at"]))
        rows = [r for r in rows if not any(abs(r[1] - t) < DEDUPE_WINDOW for t in existing.get(r[0], ()))]
        with st.lock, st.conn:
            before = st.conn.total_changes
            st.conn.executemany(
                "INSERT OR IGNORE INTO prices(item_id, price, qty, observed_at, source) VALUES (?, ?, ?, ?, ?)",
                [(i, p, s, t.isoformat(timespec="seconds"), SOURCE) for i, t, p, s in rows],
            )
            return st.conn.total_changes - before

    def snapshot(self, category=None):
        """Giá thấp nhất hiện tại của mọi vật phẩm (hoặc chỉ một nhóm), đi qua tất cả các trang danh sách.

        Trả về (số vật phẩm, số giá mới). ID dfloadout của các món đã gặp nằm ở self.seen_ext_ids.
        """
        page_no, pages, added, seen = 1, 1, 0, 0
        self.seen_ext_ids = []
        while page_no <= pages:
            params = [f"category={category}"] if category else []
            if page_no > 1:
                params.append(f"page={page_no}")
            page = self.get("/cho-dau-gia" + ("?" + "&".join(params) if params else ""))
            cards, found = parse_list(page)
            if not cards:
                raise ValueError(f"Trang {page_no} không có vật phẩm nào - có thể dfloadout.gg đã đổi giao diện")
            pages = max(pages, found)
            when = updated_at(page)
            seen += len(cards)
            self.seen_ext_ids += [c[0] for c in cards]
            ids = [self.item_for(e, n) for e, n, _, _ in cards]  # ghi nhận cả món hết hàng để theo dõi được
            label = GROUP_LABELS.get(int(category)) if category else None
            if label:  # ghi nhóm (vd "Đạn") nếu chưa có nhóm chi tiết từ trang vật phẩm
                with self.store.lock, self.store.conn:
                    self.store.conn.executemany("UPDATE ext_items SET category = COALESCE(category, ?) WHERE ext_id = ?",
                                                [(label, c[0]) for c in cards])
            icons = parse_icons(page)
            if icons:  # ảnh vật phẩm: lấy luôn từ trang danh sách, không tốn thêm lượt tải
                with self.store.lock, self.store.conn:
                    self.store.conn.executemany("UPDATE ext_items SET icon = ? WHERE ext_id = ? AND COALESCE(icon, '') != ?",
                                                [(u, e, u) for e, u in icons.items()])
            quality = parse_quality(page)
            if quality:  # cấp màu của món (xám / xanh lá / xanh dương / tím / vàng / đỏ)
                with self.store.lock, self.store.conn:
                    self.store.conn.executemany("UPDATE ext_items SET quality = ? WHERE ext_id = ? AND COALESCE(quality, 0) != ?",
                                                [(q, e, q) for e, q in quality.items()])
            # không ai rao bán thì không có giá
            added += self.save([(i, when, p, s) for i, (_, _, p, s) in zip(ids, cards) if p])
            self.log(f"  trang {page_no}/{pages}: {len(cards)} vật phẩm")
            page_no += 1
        return seen, added

    def history(self, ext_id):
        """Giá từng giờ trong 24 giờ gần nhất của một vật phẩm (bù những giờ không lấy được giá).
        Trả về (tên, số dòng mới); số điểm đọc được trên trang nằm ở self.last_parsed."""
        path = f"/cho-dau-gia/{ext_id}?range={HISTORY_RANGE}"
        try:
            try:
                page = self.get(path)
            except NotFound:  # hay chỉ là lỗi chập chờn: chờ chút rồi thử lại một lần
                time.sleep(self.retry_wait)
                page = self.get(path)
        except NotFound:  # dfloadout không có trang chi tiết cho món này (có khi chỉ tạm thời): ghi lại lúc nào để thử lại sau
            self.store.execute("UPDATE ext_items SET no_history = 1, no_history_at = ? WHERE ext_id = ?", (app.now_iso(), ext_id))
            raise
        name, rows = parse_item(page)
        if not name:
            raise ValueError(f"Không đọc được trang vật phẩm {ext_id}")
        self.last_parsed = len(rows)
        item_id = self.item_for(ext_id, name)
        category, guide = parse_item_meta(page)
        self.store.execute("UPDATE ext_items SET category = COALESCE(?, category), guide_price = COALESCE(?, guide_price), "
                           "no_history = 0, no_history_at = NULL WHERE ext_id = ?", (category, guide, ext_id))
        return name, self.save([(item_id, t, p, s) for t, p, s in rows])

    def watchlist(self):
        return self.store.query(
            """SELECT w.ext_id, i.name FROM watchlist w
               LEFT JOIN ext_items e ON e.ext_id = w.ext_id LEFT JOIN items i ON i.id = e.item_id
               ORDER BY i.name"""
        )

    def update_histories(self, ext_ids):
        """Lấy lịch sử cho nhiều món. Một món lỗi thì ghi lại rồi làm tiếp món sau. Trả về (số dòng mới, số món lỗi)."""
        added, failed, total, parsed = 0, 0, len(ext_ids), 0
        started = time.monotonic()
        for k, ext_id in enumerate(ext_ids, start=1):
            try:
                added += self.history(ext_id)[1]
                parsed += self.last_parsed > 0
            except NotFound:
                failed += 1
                self.unwatch(ext_id)  # vật phẩm đã bị gỡ khỏi dfloadout: lần sau khỏi tải lại
                self.log(f"  bỏ theo dõi {ext_id}: không còn trên dfloadout.gg")
            except (ValueError, OSError) as e:
                failed += 1
                self.log(f"  bỏ qua {ext_id}: {e}")
            if self.progress:
                self.progress(k, total)
            if k % 50 == 0 or k == total:
                left = (time.monotonic() - started) / k * (total - k)
                self.log(f"  lịch sử {k}/{total} món, {added} giá mới" + (f", còn khoảng {left / 60:.0f} phút" if k < total else ""))
        if total - failed >= 10 and not parsed:  # trang tải được mà không món nào có điểm giá: giao diện đã đổi
            self.log("CẢNH BÁO: không đọc được giá từng giờ của món nào — có thể dfloadout.gg đã đổi giao diện trang chi tiết")
        return added, failed

    orderbook_action = ORDERBOOK_ACTION

    def discover_orderbook_action(self, ext_id):
        """Đọc tên endpoint sổ lệnh hiện tại từ file JS mà trang chi tiết vật phẩm nạp."""
        page = self.get(f"/cho-dau-gia/{ext_id}")
        for src in _BUNDLE_RE.findall(page):
            m = _ORDERBOOK_ACTION_RE.search(self.get(src))
            if m:
                return m.group(1)
        raise ValueError("Không tìm thấy sổ lệnh trên dfloadout.gg - có thể trang đã đổi giao diện")

    def orderbook(self, ext_id, save=True):
        """8 mức giá rẻ nhất đang rao + số lượng của một món, lấy trực tiếp từ game qua dfloadout.gg.
        Trả về {"at", "levels": [[giá, số lượng], ...]}; save=True thì lưu làm sổ lệnh gần nhất của món."""
        for attempt in (0, 1):
            try:
                page = self.get(f"/_l5e/action/{self.orderbook_action}?id={ext_id}&condition=0")
                break
            except (NotFound, urllib.error.HTTPError) as e:  # tên endpoint đổi sau khi dfloadout cập nhật trang (400/404): dò lại
                if isinstance(e, urllib.error.HTTPError) and e.code not in (400, 404):
                    raise
                found = self.discover_orderbook_action(ext_id)
                if attempt or found == self.orderbook_action:
                    raise
                Sync.orderbook_action = found
        levels = [list(x) for x in parse_orderbook(page)]
        at = app.now_iso()
        if save:
            row = self.store.query("SELECT item_id FROM ext_items WHERE ext_id = ?", (ext_id,))
            if row:
                self.store.execute("INSERT OR REPLACE INTO orderbooks(item_id, observed_at, levels) VALUES (?, ?, ?)",
                                   (row[0]["item_id"], at, json.dumps(levels)))
        return {"at": at, "levels": levels}

    def orderbook_ids(self):
        return [r["ext_id"] for r in self.store.query(_ORDERBOOK_SQL)]

    def update_orderbooks(self, ext_ids):
        """Sổ lệnh cho nhiều món; món lỗi thì bỏ qua. Trả về (số món có sổ lệnh, số món lỗi)."""
        ok = failed = 0
        for ext_id in ext_ids:
            try:
                ok += bool(self.orderbook(ext_id)["levels"])
            except (ValueError, OSError) as e:
                failed += 1
                self.log(f"  sổ lệnh {ext_id}: {e}")
        return ok, failed

    def needs_history(self, ext_ids, now=None):
        """Món còn thiếu giá ở giờ nào đó trong 24 giờ qua — chỉ những món này mới cần tải biểu đồ 24h để bù.
        Món đã đủ giá từng giờ (lấy giá đều đặn mỗi giờ) thì bỏ qua cho đỡ tải dfloadout.gg."""
        # 24 giờ trọn vẹn trước giờ hiện tại (giờ đang chạy không xét: có khi chưa có giá)
        until = (now or datetime.now()).replace(minute=0, second=0, microsecond=0)
        since = until - timedelta(hours=HISTORY_FULL_HOURS)
        have = {}
        ids = list(ext_ids)
        for k in range(0, len(ids), 500):
            part = ids[k:k + 500]
            for r in self.store.query(
                f"""SELECT e.ext_id, COUNT(DISTINCT substr(p.observed_at, 1, 13)) AS n FROM ext_items e
                    JOIN prices p ON p.item_id = e.item_id AND p.source = ? AND p.observed_at >= ? AND p.observed_at < ?
                    WHERE e.ext_id IN ({','.join('?' * len(part))}) GROUP BY e.ext_id""",
                (SOURCE, since.isoformat(timespec="seconds"), until.isoformat(timespec="seconds"), *part),
            ):
                have[r["ext_id"]] = r["n"]
        return [e for e in ids if have.get(e, 0) < HISTORY_FULL_HOURS]

    def watch_ammo_and_recipes(self):
        """Đặt danh sách theo dõi = mọi loại đạn + mọi nguyên liệu/thành phẩm trong công thức chế tạo. Trả về số món."""
        st = self.store
        rows = st.query(f"SELECT e.ext_id FROM ext_items e WHERE {_RELEVANT_SQL} AND {self._try_history_sql()}",
                        (self._retry_cutoff(),))
        with st.lock, st.conn:
            st.conn.execute("DELETE FROM watchlist")
            st.conn.executemany("INSERT OR IGNORE INTO watchlist(ext_id, added_at) VALUES (?, ?)",
                                [(r["ext_id"], app.now_iso()) for r in rows])
        return len(rows)

    @staticmethod
    def _retry_cutoff():
        return (datetime.now() - timedelta(hours=NO_HISTORY_RETRY_HOURS)).isoformat(timespec="seconds")

    @staticmethod
    def _try_history_sql():
        """chưa từng bị báo "không có trang", hoặc báo đã lâu (hay từ bản cũ chưa ghi lúc nào) thì thử lại"""
        return "(COALESCE(e.no_history, 0) = 0 OR e.no_history_at IS NULL OR e.no_history_at < ?)"

    def ensure_watch(self):
        """Mỗi lần cập nhật: đảm bảo mọi món luôn cần giá mới (đạn, đồ trong công thức chế tạo, món yêu thích) nằm trong
        danh sách theo dõi — kể cả món từng bị báo "không có trang" đã lâu, để thử lại. Không bỏ món nào đang theo dõi.
        Trả về số món vừa thêm."""
        rows = self.store.query(f"SELECT e.ext_id FROM ext_items e WHERE {_RELEVANT_SQL} AND {self._try_history_sql()}"
                                " AND e.ext_id NOT IN (SELECT ext_id FROM watchlist)", (self._retry_cutoff(),))
        for r in rows:
            self.watch(r["ext_id"])
        return len(rows)

    def watch(self, ext_id):
        self.store.execute("INSERT OR IGNORE INTO watchlist(ext_id, added_at) VALUES (?, ?)", (ext_id, app.now_iso()))

    def unwatch(self, ext_id):
        self.store.execute("DELETE FROM watchlist WHERE ext_id = ?", (ext_id,))


def ext_id_from(text):
    m = re.search(r"(\d{6,})", text)
    if not m:
        raise ValueError(f"Không thấy ID vật phẩm trong {text!r} (ví dụ: 37260500001 hoặc link dfloadout)")
    return m.group(1)


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Lấy giá Chợ đấu giá Delta Force (Garena) từ dfloadout.gg")
    ap.add_argument("--db", default=os.path.join(app.BASE, "market.db"))
    ap.add_argument("--log", help="ghi thêm nhật ký vào file này (dùng khi chạy theo lịch)")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("cap-nhat", help="(mặc định) lấy giá mọi vật phẩm + lịch sử các món theo dõi")
    p = sub.add_parser("theo-doi", help="thêm món theo dõi")
    p.add_argument("ids", nargs="+")
    sub.add_parser("theo-doi-tat-ca", help="theo dõi mọi vật phẩm đã biết và lấy lịch sử của chúng (lâu)")
    p = sub.add_parser("chi-theo-doi", help="chỉ theo dõi một nhóm, thay cho danh sách hiện tại")
    p.add_argument("group", help=f"tên nhóm ({', '.join(GROUPS)}, dan-che-tao = đạn + đồ trong công thức chế tạo) "
                                 "hoặc số category trên dfloadout.gg")
    p = sub.add_parser("bo-theo-doi", help="bỏ theo dõi")
    p.add_argument("ids", nargs="+")
    sub.add_parser("danh-sach", help="xem các món đang theo dõi")
    p = sub.add_parser("tim", help="tìm ID theo tên")
    p.add_argument("name", nargs="+")
    args = ap.parse_args()

    logf = open(args.log, "a", encoding="utf-8") if args.log else None

    def log(msg):
        print(msg)
        if logf:
            logf.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")
            logf.flush()

    sync = Sync(app.Store(args.db), log)
    cmd = args.cmd or "cap-nhat"
    try:
        if cmd == "cap-nhat":
            log("Lấy giá hiện tại của mọi vật phẩm từ dfloadout.gg...")
            seen, added = sync.snapshot()
            added += sync.snapshot(GROUPS["dan"])[1]  # đánh dấu món nào là đạn (chỉ đạn mua về bán lại được)
            log(f"Xong: {seen} vật phẩm, {added} giá mới.")
            n = app.refresh_exchange_prices(sync.store)  # nguyên liệu đổi Quân Nhu: giá theo giá chợ mới của đồ đem đổi
            if n:
                log(f"Cập nhật giá {n} nguyên liệu đổi Quân Nhu.")
            sync.ensure_watch()  # đạn + đồ chế tạo + món yêu thích luôn có giá mới
            watch = sync.watchlist()
            if watch:
                need = sync.needs_history([w["ext_id"] for w in watch])
                log(f"Lấy lịch sử theo giờ của {len(need)}/{len(watch)} món đang theo dõi còn thiếu giờ...")
                added, failed = sync.update_histories(need)
                log(f"Xong lịch sử: {added} giá mới" + (f", {failed} món lỗi" if failed else "") + ".")
            books = sync.orderbook_ids()  # món yêu thích, đạn đang bắn, đồ trong công thức yêu thích
            if books:
                ok, failed = sync.update_orderbooks(books)
                log(f"Sổ lệnh (8 mức giá rẻ nhất đang rao): {ok}/{len(books)} món" + (f", {failed} lỗi" if failed else "") + ".")
            else:
                log("Chưa theo dõi món nào. Thêm bằng: py dfloadout.py theo-doi <ID hoặc link dfloadout>")
            pruned = sync.store.prune_prices()  # giá cũ hơn số ngày giữ (cài đặt keep_days, mặc định 90)
            if pruned:
                log(f"Đã xoá {pruned} giá cũ hơn {sync.store.settings()['keep_days']} ngày.")
        elif cmd == "theo-doi":
            for raw in args.ids:
                ext_id = ext_id_from(raw)
                name, n = sync.history(ext_id)
                sync.watch(ext_id)
                log(f"Đang theo dõi {name} ({ext_id}): thêm {n} giá theo giờ")
        elif cmd == "theo-doi-tat-ca":
            log("Lấy danh sách mọi vật phẩm (kể cả món đang hết hàng)...")
            sync.snapshot()
            ids = [r["ext_id"] for r in sync.store.query("SELECT ext_id FROM ext_items ORDER BY ext_id")]
            if not ids:
                raise ValueError("Chưa có danh sách vật phẩm. Chạy 'py dfloadout.py' trước.")
            for ext_id in ids:
                sync.watch(ext_id)
            log(f"Đã thêm {len(ids)} món vào danh sách theo dõi. Lấy lịch sử theo giờ (nghỉ {DELAY}s mỗi món)...")
            added, failed = sync.update_histories(ids)
            log(f"Xong: {added} giá mới" + (f", {failed} món lỗi (lần chạy sau sẽ thử lại)" if failed else "") + ".")
        elif cmd == "chi-theo-doi" and args.group == "dan-che-tao":
            log("Lấy danh sách đạn...")
            sync.snapshot(GROUPS["dan"])
            n = sync.watch_ammo_and_recipes()
            ids = [w["ext_id"] for w in sync.watchlist()]
            log(f"Giờ theo dõi {n} món (đạn + đồ chế tạo). Lấy lịch sử theo giờ...")
            added, failed = sync.update_histories(ids)
            log(f"Xong: {added} giá mới" + (f", {failed} món lỗi" if failed else "") + ".")
        elif cmd == "chi-theo-doi":
            category = GROUPS.get(args.group, args.group)
            if not str(category).isdigit():
                raise ValueError(f"Không biết nhóm {args.group!r}. Chọn một trong: {', '.join(GROUPS)}")
            log(f"Lấy danh sách nhóm {args.group}...")
            sync.snapshot(category)
            ids = sync.seen_ext_ids
            with sync.store.lock, sync.store.conn:
                sync.store.conn.execute("DELETE FROM watchlist")
            for ext_id in ids:
                sync.watch(ext_id)
            log(f"Giờ chỉ theo dõi {len(ids)} món nhóm {args.group}. Lấy lịch sử theo giờ...")
            added, failed = sync.update_histories(ids)
            log(f"Xong: {added} giá mới" + (f", {failed} món lỗi" if failed else "") + ".")
        elif cmd == "bo-theo-doi":
            for raw in args.ids:
                sync.unwatch(ext_id_from(raw))
            log("Đã bỏ theo dõi.")
        elif cmd == "danh-sach":
            watch = sync.watchlist()
            for w in watch:
                print(f"{w['ext_id']}  {w['name'] or '(chưa lấy tên)'}")
            print(f"{len(watch)} món đang theo dõi.")
        elif cmd == "tim":
            q = " ".join(args.name)
            rows = sync.store.query(
                """SELECT e.ext_id, i.name FROM ext_items e JOIN items i ON i.id = e.item_id
                   WHERE i.name LIKE ? ORDER BY i.name LIMIT 30""",
                (f"%{q}%",),
            )
            for r in rows:
                print(f"{r['ext_id']}  {r['name']}")
            if not rows:
                print("Không thấy. Chạy 'py dfloadout.py' trước để lấy danh sách vật phẩm.")
        if cmd == "cap-nhat":  # chạy theo lịch mỗi ngày: sao lưu luôn file dữ liệu
            app.backup_db(sync.store, args.db)
    except (ValueError, OSError) as e:
        log(f"LỖI: {e}")
        sys.exit(1)
    finally:
        if logf:
            logf.close()


if __name__ == "__main__":
    main()
