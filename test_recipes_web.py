import os
import tempfile
import unittest
from unittest import mock

import app
import dfloadout
import recipes_web

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = open(os.path.join(HERE, "samples", "yunmaku_crafting.html"), encoding="utf-8").read()


class ParseTest(unittest.TestCase):
    def test_parse_page(self):
        recs, pages, fetched = recipes_web.parse_page(PAGE)
        self.assertEqual(pages, 5)
        self.assertTrue(fetched)
        vest = next(r for r in recs if r["key"] == 905)
        self.assertEqual(vest["workshop"], "armor")
        self.assertEqual(vest["output"]["id"], "11050005001")  # "11050005001-1" -> bỏ đuôi
        self.assertEqual(vest["qty"], 1)
        self.assertEqual(vest["required_level"], 2)
        self.assertEqual(vest["durations"], {"2": 720, "3": 480})  # Lv.2: 12 giờ, Lv.3: 8 giờ
        self.assertEqual([(m["id"], m["qty"]) for m in vest["materials"]],
                         [("15020050006", 2), ("15020010008", 1), ("15020010024", 1)])
        ammo = next(r for r in recs if r["workshop"] == "ammo")
        self.assertTrue(ammo["output"]["id"])  # đạn cũng có mã game

    def test_page_without_data(self):
        with self.assertRaises(ValueError):
            recipes_web.parse_page("<html>trang đổi giao diện</html>")


class ImportTest(unittest.TestCase):
    def setUp(self):
        fd, self.db = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.store = app.Store(self.db)
        dfloadout.ensure_schema(self.store)
        sync = dfloadout.Sync(self.store, log=lambda *_: None)
        # thành phẩm + 2 nguyên liệu có trên chợ VN; Titanium Alloy (15020050006) thì không
        for ext, name, price in [("11050005001", "Giáp Tinh Anh", 400000), ("15020010008", "Ván Gỗ", 4500),
                                 ("15020010024", "Máy Xúc Công Suất Cao", 28000)]:
            iid = sync.item_for(ext, name)
            self.store.add_price(name, price)
            self.assertTrue(iid)
        recs, _, _ = recipes_web.parse_page(PAGE)
        self.data = {"source": recipes_web.SOURCE, "fetched_at": "x", "saved_at": "y", "recipes": recs}
        self.p1 = mock.patch.object(recipes_web, "load", lambda: self.data)
        self.p2 = mock.patch.object(recipes_web, "english_names", lambda: {"15020050006": "Titanium Alloy"})
        self.p1.start(), self.p2.start()

    def tearDown(self):
        self.p1.stop(), self.p2.stop()
        self.store.conn.close()
        os.remove(self.db)

    def test_names_mapped_by_game_id(self):
        vest = next(r for r in app.build_web_recipes(self.store)["recipes"] if r["key"] == 905)
        self.assertEqual(vest["output"]["vi"], "Giáp Tinh Anh")
        self.assertTrue(vest["output"]["on_market"])
        names = [(app.web_item_name(m), m["on_market"]) for m in vest["materials"]]
        self.assertEqual(names, [("Titanium Alloy", False), ("Ván Gỗ", True), ("Máy Xúc Công Suất Cao", True)])
        self.assertEqual(vest["missing"], 1)

    def test_import_needs_price_then_replaces_existing(self):
        with self.assertRaises(ValueError):  # Titanium Alloy không có trên chợ VN: phải nhập giá
            app.import_web_recipe(self.store, 905, level=3)
        rid, replaced = app.import_web_recipe(self.store, 905, level=3, prices={"15020050006": "30k"})
        self.assertFalse(replaced)
        r = next(x for x in self.store.recipes() if x["id"] == rid)
        self.assertEqual((r["workshop"], r["output"], r["output_qty"], r["craft_minutes"]), ("armor", "Giáp Tinh Anh", 1, 480))
        self.assertEqual({m["name"]: (m["qty"], m["manual_price"]) for m in r["materials"]},
                         {"Titanium Alloy": (2, 30000), "Ván Gỗ": (1, None), "Máy Xúc Công Suất Cao": (1, None)})
        # xưởng Lv.2 thì chế 12 giờ; nhập lại thì thay công thức cũ (không tạo thêm)
        rid2, replaced = app.import_web_recipe(self.store, 905, level=2, cn_fallback=True)
        self.assertEqual((rid2, replaced), (rid, True))
        self.assertEqual(len(self.store.recipes()), 1)
        self.assertEqual(self.store.recipes()[0]["craft_minutes"], 720)
        with self.assertRaises(ValueError):  # xưởng Lv.1 chưa mở công thức này
            app.import_web_recipe(self.store, 905, level=1, cn_fallback=True)

    def test_exchange_material_priced_from_market(self):
        # Titanium Alloy ×4 đổi ở Quân Nhu từ 1 Bộ Vi Xử Lý + 1 Gel Năng Lượng Cam (data/doi-quan-nhu.json)
        sync = dfloadout.Sync(self.store, log=lambda *_: None)
        for ext, name, price in [("15030050003", "Bộ Vi Xử Lý Tự Lập Trình", 80000), ("15060080008", "Gel Năng Lượng Cam", 40000)]:
            iid = sync.item_for(ext, name)
            self.store.execute("INSERT INTO prices(item_id, price, observed_at, source) VALUES (?, ?, ?, 'dfloadout')",
                               (iid, price, app.now_iso()))
        vest = next(r for r in app.build_web_recipes(self.store)["recipes"] if r["key"] == 905)
        self.assertEqual(vest["missing"], 0)
        rid, _ = app.import_web_recipe(self.store, 905, level=3)  # không cần nhập giá tay
        ti = next(m for m in self.store.recipes()[0]["materials"] if m["name"] == "Titanium Alloy")
        self.assertEqual((ti["manual_price"], ti["price_src"]), (30000, "doi:15020050006"))  # (80k + 40k) / 4
        self.assertIn("Đổi Quân Nhu", ti["price_note"])
        # giá chợ của đồ đem đổi lên thì giá nguyên liệu tự tính lại
        gel = self.store.query("SELECT item_id FROM ext_items WHERE ext_id = '15060080008'")[0]["item_id"]
        self.store.execute("UPDATE prices SET price = 120000 WHERE item_id = ?", (gel,))
        self.assertEqual(app.refresh_exchange_prices(self.store), 1)
        ti = next(m for m in self.store.recipes()[0]["materials"] if m["name"] == "Titanium Alloy")
        self.assertEqual(ti["manual_price"], 50000)

    def test_exchange_with_coins(self):
        fuel = app.exchange_cost(self.store, "15020010028")
        self.assertEqual(fuel["unit"], 22975)
        self.assertIn("22.975 tiền", fuel["note"])


if __name__ == "__main__":
    unittest.main()
