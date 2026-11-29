import json
import os
import shutil
import subprocess
import tempfile
import unittest

import app
import static_export

HERE = os.path.dirname(os.path.abspath(__file__))


class StaticExportTest(unittest.TestCase):
    """Trang chỉ xem: xuất đủ các trang app cần, và mã hoá / giải mã được bằng mật khẩu."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.db = os.path.join(self.dir, "market.db")
        store = app.Store(self.db)
        app.seed_demo(store)
        store.conn.close()

    def tearDown(self):
        if app.Handler.store:
            app.Handler.store.conn.close()
            app.Handler.store = None
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_export_pages_and_items(self):
        out = os.path.join(self.dir, "data")
        main = static_export.export(self.db, out, log=lambda *_: None)
        for page in static_export.PAGES:
            self.assertIn(f"/api/{page}", main["pages"])
        self.assertTrue(main["item_ids"])
        for item_id in main["item_ids"]:
            with open(os.path.join(out, f"item-{item_id}.json"), encoding="utf-8") as f:
                self.assertEqual(json.load(f)["id"], item_id)
        self.assertEqual(main["pages"]["/api/state"]["sync"], None)

    @unittest.skipUnless(shutil.which("node"), "cần Node.js")
    def test_db_lock_roundtrip(self):
        tool = os.path.join(HERE, "deploy", "web-tinh.mjs")
        enc, back = os.path.join(self.dir, "m.db.enc"), os.path.join(self.dir, "m2.db")
        env = {**os.environ, "DFMARKET_PASSWORD": "mật-khẩu thử"}
        subprocess.run(["node", tool, "khoa", self.db, enc], env=env, check=True, capture_output=True)
        subprocess.run(["node", tool, "giai", enc, back], env=env, check=True, capture_output=True)
        with open(self.db, "rb") as a, open(back, "rb") as b:
            self.assertEqual(a.read(), b.read())
        wrong = subprocess.run(["node", tool, "giai", enc, back], env={**env, "DFMARKET_PASSWORD": "sai"},
                               capture_output=True)
        self.assertNotEqual(wrong.returncode, 0)

    @unittest.skipUnless(shutil.which("node"), "cần Node.js")
    def test_build_site(self):
        data, site = os.path.join(self.dir, "data"), os.path.join(self.dir, "site")
        main = static_export.export(self.db, data, log=lambda *_: None)
        env = {**os.environ, "DFMARKET_PASSWORD": "mật-khẩu thử"}
        subprocess.run(["node", os.path.join(HERE, "deploy", "web-tinh.mjs"), "trang", data, site],
                       env=env, check=True, capture_output=True)
        with open(os.path.join(site, "index.html"), encoding="utf-8") as f:
            html = f.read()
        self.assertIn("window.DF_STATIC", html)
        self.assertTrue(os.path.exists(os.path.join(site, "d", "main.bin")))
        self.assertEqual(len(os.listdir(os.path.join(site, "d"))), len(main["item_ids"]) + 1)
        # số liệu không nằm dạng chữ thường trong file đã mã hoá
        with open(os.path.join(site, "d", "main.bin"), "rb") as f:
            self.assertNotIn(b"/api/dashboard", f.read())


if __name__ == "__main__":
    unittest.main()
