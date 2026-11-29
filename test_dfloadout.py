import os
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

import app
import dfloadout

LIST_HTML = """
<p>Cập nhật 35 phút trước · 1.359 vật phẩm.</p>
<ul>
<li class="au-card"><a href="/cho-dau-gia/15080050053" data-href="/cho-dau-gia/15080050053" class="au-card-link">
<span class="au-thumb"><img src="x.webp" alt="" /></span><span class="au-name">Lá Bài - 3</span>
<span class="au-price"><i aria-hidden="true" class="ds-coin"></i><b>903</b></span><span class="au-stock">1 đang rao</span></a></li>
<li class="au-card"><a href="/cho-dau-gia/37260500001" class="au-card-link">
<span class="au-thumb"></span><span class="au-name">4,6x30mm AP &amp; SX</span>
<span class="au-price"><i class="ds-coin"></i><b>5.152</b></span><span class="au-stock">10.952 đang rao</span></a></li>
<li class="au-card--empty au-card au-q-5"><a href="/cho-dau-gia/99999999999" data-href="/cho-dau-gia/99999999999" class="au-card-link">
<span class="au-thumb"></span><span class="au-name">.50 AE AP</span><span class="au-price"><span class="au-none">Chưa có người bán</span></span><span class="au-stock">Hết hàng</span></a></li>
</ul>
<nav><a href="/cho-dau-gia?page=2">2</a><a href="/cho-dau-gia?page=29">29</a></nav>
"""

ITEM_HTML = """
<title>Giá 4,6x30mm AP SX trên chợ đấu giá Delta Force | DFLoadout.gg</title>
<table><thead><tr><th scope="col">Thời điểm</th><th scope="col">Giá thấp nhất</th><th scope="col">Đang rao</th></tr></thead>
<tbody><tr><td>18:01 17/10/26</td><td>5.152</td><td>767</td></tr><tr><td>16:11 10/10/26</td><td>5.977</td><td>10.678</td></tr></tbody></table>
"""


# giao diện từ 11/2026: không còn bảng, giá từng giờ nằm trên các điểm của biểu đồ (giờ Việt Nam)
ITEM_HTML_V2 = """
<title>Giá 12 Gauge 7mm Buckshot trên chợ đấu giá Delta Force | DFLoadout.gg</title>
<span data-y="35.0" data-v="6.0" data-t="Thứ 7, 28/11 19:00–20:00" data-p="33" data-r="33" data-n="11.330" data-d="0,0%" class="ai-hit">
<span data-y="30.0" data-v="9.1" data-t="Thứ 7, 28/11 20:00–21:00" data-p="1.038" data-r="1.038" data-n="157.945" data-d="+15,2%" class="ai-hit">
<span data-y="35.0" data-v="6.0" data-t="CN, 29/11 07:00–10:00" data-p="33" data-r="33 – 38" data-n="32.312" data-d="0,0%" class="ai-hit">
"""


def vn(*args):  # giờ Việt Nam -> giờ máy (máy chạy test có thể không ở múi giờ +7)
    return datetime(*args, tzinfo=dfloadout.SITE_TZ).astimezone().replace(tzinfo=None)


class ParseTest(unittest.TestCase):
    def test_item_hourly_chart(self):
        name, rows = dfloadout.parse_item(ITEM_HTML_V2, now=datetime(2026, 11, 29, 18, 40))
        self.assertEqual(name, "12 Gauge 7mm Buckshot")
        # khối 3 giờ (khung 7d) bị bỏ: chỉ giữ giá từng giờ
        self.assertEqual(rows, [(vn(2026, 11, 28, 19), 33, 11330), (vn(2026, 11, 28, 20), 1038, 157945)])

    def test_item_hourly_chart_new_year(self):
        page = '<span data-t="Thứ 5, 31/12 23:00–00:00" data-p="40" data-n="5" class="ai-hit">'
        self.assertEqual(dfloadout.parse_item(page, now=datetime(2027, 1, 1, 9))[1], [(vn(2026, 12, 31, 23), 40, 5)])

    def test_list(self):
        cards, pages = dfloadout.parse_list(LIST_HTML)
        self.assertEqual(pages, 29)
        self.assertEqual(cards, [
            ("15080050053", "Lá Bài - 3", 903, 1),
            ("37260500001", "4,6x30mm AP & SX", 5152, 10952),
            ("99999999999", ".50 AE AP", None, 0),
        ])

    def test_list_quality(self):  # cấp màu: lớp au-q-N trên thẻ (thẻ không có lớp thì bỏ qua)
        self.assertEqual(dfloadout.parse_quality(LIST_HTML), {"99999999999": 5})
        page = '<li class="au-card au-card--q au-q-3"><a href="/cho-dau-gia/37250100001" class="au-card-link"></a></li>'
        self.assertEqual(dfloadout.parse_quality(page), {"37250100001": 3})

    def test_list_real_page_is_fast(self):
        # trang thật có ~48 thẻ, nhiều thẻ "Hết hàng": phải đọc xong gần như tức thì
        import time
        page = LIST_HTML.replace("<ul>", "<ul>" + LIST_HTML.split("<ul>")[1].split("</ul>")[0] * 30)
        t = time.monotonic()
        cards, _ = dfloadout.parse_list(page)
        self.assertEqual(len(cards), 93)
        self.assertLess(time.monotonic() - t, 1)

    def test_list_category_pagination(self):
        page = LIST_HTML.replace('href="/cho-dau-gia?page=29"', 'href="/cho-dau-gia?category=5&amp;page=3"')
        page = page.replace('href="/cho-dau-gia?page=2"', 'href="/cho-dau-gia?category=5&amp;page=2"')
        self.assertEqual(dfloadout.parse_list(page)[1], 3)

    def test_item(self):
        name, rows = dfloadout.parse_item(ITEM_HTML)
        self.assertEqual(name, "4,6x30mm AP SX")
        self.assertEqual(rows, [(datetime(2026, 10, 17, 18, 1), 5152, 767),
                                (datetime(2026, 10, 10, 16, 11), 5977, 10678)])

    def test_item_meta_and_exact_update_time(self):
        page = ('<p class="ai-kicker">Đạn › Đạn 4.6x30mm</p><p class="ai-meta"><time datetime="2026-10-17T11:01:00.336Z">'
                'Cập nhật 34 phút trước</time></p><span class="ai-stat-sub">767 đang rao · Giá hướng dẫn 1.082</span>')
        self.assertEqual(dfloadout.parse_item_meta(page), ("Đạn › Đạn 4.6x30mm", 1082))
        expected = datetime(2026, 10, 17, 11, 1, tzinfo=timezone.utc).astimezone()
        self.assertEqual(dfloadout.updated_at(page), expected.replace(tzinfo=None))

    def test_updated_at(self):
        now = datetime(2026, 10, 17, 18, 40, 15)
        self.assertEqual(dfloadout.updated_at(LIST_HTML, now), datetime(2026, 10, 17, 18, 5))
        self.assertEqual(dfloadout.updated_at("", now), datetime(2026, 10, 17, 18, 40))

    def test_ext_id_from(self):
        self.assertEqual(dfloadout.ext_id_from("https://dfloadout.gg/cho-dau-gia/37260500001?range=30d"), "37260500001")
        with self.assertRaises(ValueError):
            dfloadout.ext_id_from("abc")


class SyncTest(unittest.TestCase):
    def setUp(self):
        fd, self.db = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.store = app.Store(self.db)
        self.sync = dfloadout.Sync(self.store, log=lambda *_: None)
        self.sync.get = lambda path: ITEM_HTML  # không gọi mạng
        self.sync.retry_wait = 0

    def tearDown(self):
        self.store.conn.close()
        os.remove(self.db)

    def test_history_dedupes_and_merges_manual_item(self):
        self.store.add_price("4,6x30mm ap sx", 5000)  # món đã nhập tay, khác hoa/thường
        self.assertEqual(self.sync.history("37260500001"), ("4,6x30mm AP SX", 2))
        self.assertEqual(self.sync.history("37260500001")[1], 0)  # chạy lại không bị trùng
        items = self.store.items()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["samples"], 3)

    def test_snapshot_twice_minutes_apart_is_not_duplicated(self):
        pages = iter([LIST_HTML, LIST_HTML.replace("35 phút", "38 phút")])
        self.sync.get = lambda path: next(pages)
        orig = dfloadout.parse_list
        # LIST_HTML có link tới trang 29; giả như chỉ có 1 trang
        with mock.patch.object(dfloadout, "parse_list", lambda page: (orig(page)[0], 1)):
            self.assertEqual(self.sync.snapshot(), (3, 2))
            self.assertEqual(self.sync.snapshot(), (3, 0))  # cùng dữ liệu, mốc lệch vài phút

    def test_update_histories_skips_failed_item(self):
        def get(path):
            if "111111111" in path:
                raise OSError("mất kết nối")
            return ITEM_HTML
        self.sync.get = get
        self.assertEqual(self.sync.update_histories(["111111111", "37260500001"]), (2, 1))

    def test_history_uses_hourly_range(self):
        paths = []
        self.sync.get = lambda path: paths.append(path) or ITEM_HTML_V2
        self.assertEqual(self.sync.history("37250100001")[1], 2)
        self.assertIn("range=24h", paths[0])

    def test_needs_history_skips_items_with_every_hour(self):
        now = datetime(2026, 11, 29, 18, 30)
        full = self.sync.item_for("111", "Đủ giờ")
        gap = self.sync.item_for("222", "Thiếu giờ")
        self.sync.item_for("333", "Chưa có giá")
        rows = [(full, now - dfloadout.timedelta(hours=h), 10, 1) for h in range(25)]
        rows += [(gap, now - dfloadout.timedelta(hours=h), 10, 1) for h in range(25) if h != 7]
        self.sync.save([(i, t.replace(minute=0), p, s) for i, t, p, s in rows])
        self.assertEqual(self.sync.needs_history(["111", "222", "333"], now=now), ["222", "333"])

    def test_orderbook_parse_save_and_rediscover(self):
        book = ('<ol class="ai-panel ai-orders"><li class="ai-order--low ai-order"><span class="ai-order-price">'
                '<i aria-hidden="true" class="ds-coin"></i>4.657</span><span class="ai-order-qty">220</span></li>'
                '<li class="ai-order"><span class="ai-order-price"><i class="ds-coin"></i>4.712</span>'
                '<span aria-hidden="true" class="ai-order-track"><span style="width:3%" class="ai-order-bar"></span></span>'
                '<span class="ai-order-qty">3.998</span></li></ol>')
        self.assertEqual(dfloadout.parse_orderbook(book), [(4657, 220), (4712, 3998)])
        self.sync.item_for("37260500001", "4,6x30mm AP SX")
        calls = []

        def get(path):
            calls.append(path)
            if "loadOrderBook_old" in path:  # tên cũ: dfloadout báo lỗi
                raise dfloadout.NotFound("404")
            if path.startswith("/cho-dau-gia/"):
                return '<script type="module" src="/bundle-AbC123.js"></script>'
            if path == "/bundle-AbC123.js":
                return 'fetch(`/_l5e/action/loadOrderBook_new9?` + new URLSearchParams(e))'
            return book
        self.sync.get = get
        old = dfloadout.Sync.orderbook_action
        dfloadout.Sync.orderbook_action = "loadOrderBook_old"
        try:
            got = self.sync.orderbook("37260500001")
        finally:
            dfloadout.Sync.orderbook_action = old
        self.assertEqual(got["levels"], [[4657, 220], [4712, 3998]])
        self.assertIn("/_l5e/action/loadOrderBook_new9?id=37260500001&condition=0", calls)
        iid = self.store.query("SELECT item_id FROM ext_items WHERE ext_id = '37260500001'")[0]["item_id"]
        self.assertEqual(app.orderbook_for(self.store, iid)["levels"], [[4657, 220], [4712, 3998]])

    def test_orderbook_ids_favorites_target_recipes(self):
        a = self.sync.item_for("1", "Món yêu thích")
        self.sync.item_for("2", "Đạn đang bắn")
        self.sync.item_for("3", "Không liên quan")
        self.store.set_favorite("item", a)
        self.store.save_settings({"target_item": "Đạn đang bắn"})
        self.assertEqual(sorted(self.sync.orderbook_ids()), ["1", "2"])

    def test_warns_when_layout_changed(self):
        logs = []
        self.sync.log = logs.append
        self.sync.get = lambda path: "<title>Giá X trên chợ đấu giá Delta Force</title>"  # trang không có điểm giá nào
        self.sync.update_histories([str(10_000_000 + k) for k in range(12)])
        self.assertTrue(any("đổi giao diện" in m for m in logs))

    def test_removed_item_is_unwatched(self):
        def get(path):
            raise dfloadout.NotFound("404")
        self.sync.get = get
        self.sync.watch("222222222")
        self.assertEqual(self.sync.update_histories(["222222222"]), (0, 1))
        self.assertEqual(self.sync.watchlist(), [])

    def test_not_found_once_is_retried_immediately(self):
        calls = []

        def flaky(path):  # lần đầu báo "không có trang", lần sau bình thường
            calls.append(path)
            if len(calls) == 1:
                raise dfloadout.NotFound("404")
            return ITEM_HTML
        self.sync.get = flaky
        self.assertEqual(self.sync.history("37260500001")[1], 2)
        self.assertEqual(len(calls), 2)

    def test_not_found_is_retried_later(self):
        iid = self.sync.item_for("37260500001", "4,6x30mm AP SX")
        self.store.execute("UPDATE ext_items SET category = 'Đạn' WHERE ext_id = '37260500001'")

        def missing(path):
            raise dfloadout.NotFound("404")
        self.sync.get = missing
        self.assertEqual(self.sync.update_histories(["37260500001"]), (0, 1))
        row = self.store.query("SELECT no_history, no_history_at FROM ext_items WHERE item_id = ?", (iid,))[0]
        self.assertEqual(row["no_history"], 1)
        self.assertIsNotNone(row["no_history_at"])
        self.assertEqual(self.sync.ensure_watch(), 0)       # vừa báo lỗi: chưa thử lại
        # cờ cũ (từ bản trước, chưa ghi lúc nào) hoặc đã quá 3 ngày: thử lại, lấy được thì xoá cờ
        self.store.execute("UPDATE ext_items SET no_history_at = NULL WHERE item_id = ?", (iid,))
        self.assertEqual(self.sync.ensure_watch(), 1)
        self.assertEqual([w["ext_id"] for w in self.sync.watchlist()], ["37260500001"])
        self.sync.get = lambda path: ITEM_HTML
        self.assertEqual(self.sync.update_histories(["37260500001"])[1], 0)
        self.assertEqual(self.store.query("SELECT no_history FROM ext_items WHERE item_id = ?", (iid,))[0]["no_history"], 0)

    def test_ensure_watch_ammo_recipe_favorite(self):
        ammo = self.sync.item_for("1000001", "Đạn A")
        self.store.execute("UPDATE ext_items SET category = 'Đạn súng trường' WHERE ext_id = '1000001'")
        fav = self.sync.item_for("1000002", "Giáp B")
        self.sync.item_for("1000003", "Món khác")
        self.store.execute("INSERT INTO favorites(kind, ref_id, added_at) VALUES ('item', ?, '2026-10-19')", (fav,))
        self.assertEqual(self.sync.ensure_watch(), 2)
        self.assertEqual(sorted(w["ext_id"] for w in self.sync.watchlist()), ["1000001", "1000002"])
        self.assertEqual(self.sync.ensure_watch(), 0)  # đã có rồi thì thôi

    def test_same_name_different_ids(self):
        a = self.sync.item_for("1000001", "Giáp")
        b = self.sync.item_for("1000002", "Giáp")
        self.assertNotEqual(a, b)
        self.assertEqual(self.sync.item_for("1000001", "Giáp"), a)
        names = sorted(i["name"] for i in self.store.items())
        self.assertEqual(names, ["Giáp", "Giáp (1000002)"])


if __name__ == "__main__":
    unittest.main()
