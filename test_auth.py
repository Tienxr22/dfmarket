import base64
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

import app


class AuthTest(unittest.TestCase):
    """Chạy trên máy chủ có mật khẩu: không đăng nhập hoặc sai mật khẩu thì bị chặn."""

    def setUp(self):
        fd, self.db = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        app.Handler.store = app.Store(self.db)
        app.Handler.sync = None
        app.Handler.password = "mật-khẩu-1"
        self.server = app.Server(("127.0.0.1", 0), app.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/api/state"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        app.Handler.password = None
        app.Handler.store.conn.close()
        os.remove(self.db)

    def get(self, password=None):
        req = urllib.request.Request(self.url)
        if password is not None:
            token = base64.b64encode(f"ai-cung-duoc:{password}".encode("utf-8")).decode()
            req.add_header("Authorization", f"Basic {token}")
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.headers
        except urllib.error.HTTPError as e:
            return e.code, e.headers

    def test_login_required(self):
        status, headers = self.get()
        self.assertEqual(status, 401)
        self.assertIn("Basic", headers.get("WWW-Authenticate", ""))
        self.assertEqual(self.get("sai")[0], 401)
        self.assertEqual(self.get("mật-khẩu-1")[0], 200)

    def test_no_password_means_open(self):
        app.Handler.password = None
        self.assertEqual(self.get()[0], 200)


if __name__ == "__main__":
    unittest.main()
