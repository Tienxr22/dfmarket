"""Delta Force (Garena) - theo dõi & phân tích giá Sàn đấu giá.

Chạy:  py app.py            (dữ liệu thật, lưu ở market.db)
       py app.py --demo     (dữ liệu mẫu để xem thử, lưu ở demo.db)
Rồi mở http://127.0.0.1:8765 (app tự mở trình duyệt).
"""
import argparse
import base64
import csv
import hashlib
import hmac
import io
import json
import os
import random
import re
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import webbrowser
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import analysis
import ocr_parse

BASE = os.path.dirname(os.path.abspath(__file__))
# Khi bán, game trừ Handling Fee 10,2% + Upfront Deposit 3% (đã khớp với màn hình "Expected Profit" trong game)
DEFAULT_SETTINGS = {"fee_pct": "10.2", "deposit_pct": "3", "days": "7", "min_samples": "5",
                    # trang "Mua giờ hành chính": mua trong [buy_from, buy_to] giờ, bán trước sell_until giờ (24 = nửa đêm)
                    "buy_from": "8", "buy_to": "17", "sell_until": "24",
                    # trang Chế tạo: loại đạn đang dùng để bắn và số viên cần mua (chế đạn bán lấy tiền mua đạn này)
                    "target_item": "", "target_qty": "0",
                    # tự xoá giá cũ hơn bấy nhiêu ngày sau mỗi lần cập nhật (0 = không xoá); luôn giữ ít nhất bằng khung thời gian
                    "keep_days": "90"}
TEXT_SETTINGS = {"target_item"}  # cài đặt là chữ, không phải số

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS prices (
    id INTEGER PRIMARY KEY,
    item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    price INTEGER NOT NULL,
    qty INTEGER,
    observed_at TEXT NOT NULL,
    note TEXT,
    source TEXT NOT NULL DEFAULT 'manual'
);
CREATE INDEX IF NOT EXISTS idx_prices_item_time ON prices(item_id, observed_at);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
-- lệnh của người dùng: mỗi dòng là một lô đã mua; bán (một phần) thì tách thành dòng đã bán riêng
-- thao tác lệnh ghi từ trang web (qua GitHub) đã áp: không áp lại; error = lý do không áp được
CREATE TABLE IF NOT EXISTS web_ops (id TEXT PRIMARY KEY, applied_at TEXT NOT NULL, error TEXT);
CREATE TABLE IF NOT EXISTS trades (
    id INTEGER PRIMARY KEY,
    item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    qty INTEGER NOT NULL,
    buy_price REAL NOT NULL,
    bought_at TEXT NOT NULL,
    sell_price REAL,
    sold_at TEXT,
    note TEXT
);
-- công thức chế tạo ở Black Site do người dùng nhập (không có nguồn công khai cho server Garena)
CREATE TABLE IF NOT EXISTS recipes (
    id INTEGER PRIMARY KEY,
    workshop TEXT NOT NULL,
    output_item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    output_qty INTEGER NOT NULL,
    craft_minutes INTEGER NOT NULL,
    note TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS recipe_materials (
    recipe_id INTEGER NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
    item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    qty INTEGER NOT NULL,
    manual_price INTEGER
);
-- món / công thức yêu thích (lấy sổ lệnh mỗi giờ, đánh dấu ★ trên trang)
CREATE TABLE IF NOT EXISTS favorites (
    kind TEXT NOT NULL,          -- 'item' | 'recipe'
    ref_id INTEGER NOT NULL,
    added_at TEXT NOT NULL,
    PRIMARY KEY (kind, ref_id)
);
"""
WORKSHOPS = {"ammo": "Đạn", "gear": "Phụ kiện / súng", "med": "Vật phẩm máu", "armor": "Giáp"}

# Một dòng dán nhanh: "<tên vật phẩm> <dấu phân cách> <giá>", ví dụ "Heart of Africa: 16.4m"
_LINE_RE = re.compile(r"^(.*?)[\s;,\t|:=]+([\d.,]+\s*(?:k|m|tr|triệu|trieu|b|tỷ|ty)?)\s*$", re.IGNORECASE)


def now_iso():
    return datetime.now().isoformat(timespec="seconds")


def parse_time(value):
    if not value:
        return now_iso()
    value = str(value).strip().replace(" ", "T", 1)
    return datetime.fromisoformat(value).isoformat(timespec="seconds")


class Store:
    def __init__(self, path):
        self.lock = threading.Lock()
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)
        # cột thêm sau: nguồn giá tự nhập ("doi:<mã game>" = giá đổi Quân Nhu, tự tính lại theo giá chợ) + ghi chú hiện cho người dùng
        have = {r[1] for r in self.conn.execute("PRAGMA table_info(recipe_materials)")}
        for col in ("price_src", "price_note"):
            if col not in have:
                self.conn.execute(f"ALTER TABLE recipe_materials ADD COLUMN {col} TEXT")
        # mã lệnh ổn định giữa các bản dữ liệu (máy nhà / GitHub): trang web sửa lệnh theo mã này, không theo số id
        trade_cols = {r[1] for r in self.conn.execute("PRAGMA table_info(trades)")}
        if "uid" not in trade_cols:
            self.conn.execute("ALTER TABLE trades ADD COLUMN uid TEXT")
        if "failed_listings" not in trade_cols:  # giá mỗi lần treo không bán được (JSON), mỗi lần mất cọc
            self.conn.execute("ALTER TABLE trades ADD COLUMN failed_listings TEXT")
        for r in self.conn.execute("SELECT id, item_id, buy_price, bought_at FROM trades WHERE uid IS NULL").fetchall():
            # lệnh cũ: mã tính từ nội dung, để hai bản dữ liệu tách từ cùng một bản cho cùng mã
            seed = f"{r['id']}|{r['item_id']}|{r['buy_price']}|{r['bought_at']}".encode()
            self.conn.execute("UPDATE trades SET uid = ? WHERE id = ?", ("t" + hashlib.sha1(seed).hexdigest()[:12], r["id"]))
        self.conn.commit()

    def query(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def execute(self, sql, args=()):
        with self.lock, self.conn:
            return self.conn.execute(sql, args)

    # --- cài đặt ---
    def settings(self):
        saved = {r["key"]: r["value"] for r in self.query("SELECT key, value FROM settings")}
        return {**DEFAULT_SETTINGS, **saved}

    def save_settings(self, values):
        for key in DEFAULT_SETTINGS:
            if key in values:
                if key in TEXT_SETTINGS:
                    value = " ".join(str(values[key] or "").split())
                else:
                    float(values[key])  # kiểm tra là số
                    value = str(values[key])
                self.execute("INSERT OR REPLACE INTO settings(key, value) VALUES (?, ?)", (key, value))

    def prune_prices(self, now=None):
        """Xoá giá cũ hơn keep_days ngày (không ít hơn khung thời gian đang xem), thu nhỏ file khi xoá nhiều.
        Chỉ xoá bảng giá: lệnh của tôi, công thức, yêu thích, cài đặt giữ nguyên. Trả về số giá đã xoá."""
        s = self.settings()
        keep = float(s.get("keep_days") or 0)
        if keep <= 0:
            return 0
        keep = max(keep, float(s.get("days") or 0))
        cutoff = ((now or datetime.now()) - timedelta(days=keep)).isoformat(timespec="seconds")
        with self.lock, self.conn:
            n = self.conn.execute("DELETE FROM prices WHERE observed_at < ?", (cutoff,)).rowcount
        if n >= 5000:  # trả lại chỗ trống cho ổ đĩa / file mã hoá trên GitHub nhẹ hơn
            with self.lock:
                self.conn.execute("VACUUM")
        return n

    # --- dữ liệu giá ---
    def item_id(self, name):
        name = " ".join(str(name).split())
        if not name:
            raise ValueError("Thiếu tên vật phẩm")
        with self.lock, self.conn:
            row = self.conn.execute("SELECT id FROM items WHERE name = ?", (name,)).fetchone()
            if row:
                return row["id"]
            return self.conn.execute(
                "INSERT INTO items(name, created_at) VALUES (?, ?)", (name, now_iso())
            ).lastrowid

    def add_price(self, item, price, qty=None, observed_at=None, note=None, source="manual"):
        item_id = self.item_id(item)
        price = analysis.parse_price(price)
        qty = int(qty) if qty not in (None, "") else None
        cur = self.execute(
            "INSERT INTO prices(item_id, price, qty, observed_at, note, source) VALUES (?, ?, ?, ?, ?, ?)",
            (item_id, price, qty, parse_time(observed_at), (note or "").strip() or None, source),
        )
        return cur.lastrowid

    def items(self):
        return self.query(
            """SELECT i.id, i.name, COUNT(p.id) AS samples, MAX(p.observed_at) AS last_seen,
                      (SELECT price FROM prices WHERE item_id = i.id ORDER BY observed_at DESC, id DESC LIMIT 1) AS last_price
               FROM items i LEFT JOIN prices p ON p.item_id = i.id
               GROUP BY i.id ORDER BY i.name"""
        )

    def recent(self, limit=30):
        return self.query(
            """SELECT p.id, i.name AS item, p.price, p.qty, p.observed_at, p.note
               FROM prices p JOIN items i ON i.id = p.item_id
               ORDER BY p.id DESC LIMIT ?""",
            (limit,),
        )

    def history(self, item_id, since):
        return self.query(
            """SELECT id, price, qty, observed_at, note FROM prices
               WHERE item_id = ? AND observed_at >= ? ORDER BY observed_at, id""",
            (item_id, since),
        )

    def all_prices(self, since):
        return self.query(
            """SELECT i.id AS item_id, i.name, p.price, p.observed_at FROM prices p
               JOIN items i ON i.id = p.item_id WHERE p.observed_at >= ?
               ORDER BY p.observed_at, p.id""",
            (since,),
        )

    # --- lệnh mua/bán của người dùng ---
    def add_trade(self, item, qty, price=None, total=None, bought_at=None, note=None, uid=None):
        """Ghi một lô đã mua. Nhận giá mỗi viên (price) hoặc tổng tiền (total) như game hiển thị."""
        qty = int(qty or 0)
        if qty <= 0:
            raise ValueError("Số lượng phải lớn hơn 0")
        if total not in (None, ""):
            buy = analysis.parse_price(total) / qty
        elif price not in (None, ""):
            buy = analysis.parse_price(price)
        else:
            raise ValueError("Cần giá mỗi viên hoặc tổng tiền đã trả")
        cur = self.execute(
            "INSERT INTO trades(item_id, qty, buy_price, bought_at, note, uid) VALUES (?, ?, ?, ?, ?, ?)",
            (self.item_id(item), qty, buy, parse_time(bought_at), (note or "").strip() or None, uid or uuid.uuid4().hex[:16]),
        )
        return cur.lastrowid

    def set_failed_listings(self, trade_id, failed):
        """Ghi giá các lần treo không bán được của một lệnh (mỗi lần mất tiền cọc theo giá treo)."""
        prices = parse_price_list(failed)
        cur = self.execute("UPDATE trades SET failed_listings = ? WHERE id = ?", (json.dumps(prices) if prices else None, trade_id))
        if not cur.rowcount:
            raise ValueError("Không tìm thấy lệnh")

    def sell_trade(self, trade_id, qty, price, sold_at=None, split_uid=None, failed=None):
        """Ghi đã bán qty viên của một lô ở giá price mỗi viên. Bán một phần thì tách phần đã bán thành dòng riêng."""
        rows = self.query("SELECT * FROM trades WHERE id = ?", (trade_id,))
        if not rows:
            raise ValueError("Không tìm thấy lệnh")
        t = rows[0]
        if t["sold_at"]:
            raise ValueError("Lô này đã bán rồi")
        qty = int(qty or t["qty"])
        if not 0 < qty <= t["qty"]:
            raise ValueError(f"Số lượng bán phải từ 1 đến {t['qty']}")
        price, when = analysis.parse_price(price), parse_time(sold_at)
        fl = parse_price_list(failed)
        fl = json.dumps(fl) if fl else None
        with self.lock, self.conn:
            if qty < t["qty"]:
                self.conn.execute("UPDATE trades SET qty = qty - ? WHERE id = ?", (qty, trade_id))
                self.conn.execute(
                    """INSERT INTO trades(item_id, qty, buy_price, bought_at, sell_price, sold_at, note, uid, failed_listings)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (t["item_id"], qty, t["buy_price"], t["bought_at"], price, when, t["note"],
                     split_uid or uuid.uuid4().hex[:16], fl),
                )
            else:
                self.conn.execute("UPDATE trades SET sell_price = ?, sold_at = ?, failed_listings = ? WHERE id = ?",
                                  (price, when, fl, trade_id))

    def apply_web_ops(self, ops):
        """Áp các thao tác lệnh ghi từ trang web (mua / đã bán / xoá, chỉ theo mã lệnh uid), theo thứ tự thời gian.
        Thao tác nào đã áp (bảng web_ops) thì bỏ qua — chạy lại bao nhiêu lần cũng vậy, kể cả sau khi máy nhà đẩy dữ liệu
        lên đè (thao tác vẫn nằm trên GitHub, áp lại vào bản mới). Trả về (số áp được, số lỗi)."""
        done = {r["id"] for r in self.query("SELECT id FROM web_ops")}
        ok = bad = 0
        for op in sorted(ops, key=lambda o: (o.get("ts") or "", o.get("id") or "")):
            oid = str(op.get("id") or "")
            if not oid or oid in done:
                continue
            err = None
            try:
                kind, uid = op.get("kind"), str(op.get("uid") or "")
                if not uid:
                    raise ValueError("thiếu mã lệnh")
                found = self.query("SELECT id FROM trades WHERE uid = ?", (uid,))
                if kind == "add":
                    if not found:  # thêm hai lần (vd gửi lại) thì vẫn chỉ một lệnh
                        self.add_trade(op.get("item"), op.get("qty"), op.get("price"), op.get("total"),
                                       op.get("bought_at"), op.get("note"), uid=uid)
                elif kind == "sell":
                    if not found:
                        raise ValueError("không thấy lệnh để ghi đã bán")
                    self.sell_trade(found[0]["id"], op.get("qty"), op.get("price"), op.get("sold_at"),
                                    split_uid=f"{uid}:{oid}"[:40], failed=op.get("failed"))
                elif kind == "listings":
                    if not found:
                        raise ValueError("không thấy lệnh để ghi các lần treo")
                    self.set_failed_listings(found[0]["id"], op.get("failed"))
                elif kind == "delete":
                    if found:
                        self.execute("DELETE FROM trades WHERE uid = ?", (uid,))
                else:
                    raise ValueError(f"không hiểu thao tác {kind!r}")
                ok += 1
            except Exception as e:  # dữ liệu sai: ghi lỗi để trang báo, không chặn các thao tác khác
                err, bad = str(e)[:200], bad + 1
            self.execute("INSERT OR REPLACE INTO web_ops(id, applied_at, error) VALUES (?, ?, ?)",
                         (oid, datetime.now().isoformat(timespec="seconds"), err))
            done.add(oid)
        return ok, bad

    # --- công thức chế tạo ---
    def save_recipe(self, data):
        """Lưu (thêm mới hoặc sửa nếu có id) một công thức. Trả về id."""
        workshop = data.get("workshop")
        if workshop not in WORKSHOPS:
            raise ValueError("Chọn xưởng chế tạo")
        out_qty = int(data.get("output_qty") or 0)
        minutes = int(float(data.get("craft_hours") or 0) * 60 + float(data.get("craft_minutes") or 0))
        if out_qty <= 0 or minutes <= 0:
            raise ValueError("Số lượng ra và thời gian chế phải lớn hơn 0")
        mats = []
        for m in data.get("materials") or []:
            if not str(m.get("item") or "").strip():
                continue
            qty = int(m.get("qty") or 0)
            if qty <= 0:
                raise ValueError(f"Số lượng nguyên liệu {m.get('item')} phải lớn hơn 0")
            price = analysis.parse_price(m["price"]) if str(m.get("price") or "").strip() else None
            src = m.get("price_src") if price is not None else None
            mats.append((self.item_id(m["item"]), qty, price, src, m.get("price_note") if src else None))
        if not mats:
            raise ValueError("Cần ít nhất một nguyên liệu")
        out_id = self.item_id(data.get("output"))
        with self.lock, self.conn:
            rid = data.get("id")
            if rid:
                self.conn.execute("UPDATE recipes SET workshop=?, output_item_id=?, output_qty=?, craft_minutes=?, note=? WHERE id=?",
                                  (workshop, out_id, out_qty, minutes, (data.get("note") or "").strip() or None, rid))
                self.conn.execute("DELETE FROM recipe_materials WHERE recipe_id = ?", (rid,))
            else:
                rid = self.conn.execute(
                    "INSERT INTO recipes(workshop, output_item_id, output_qty, craft_minutes, note, created_at) VALUES (?,?,?,?,?,?)",
                    (workshop, out_id, out_qty, minutes, (data.get("note") or "").strip() or None, now_iso())).lastrowid
            self.conn.executemany("INSERT INTO recipe_materials(recipe_id, item_id, qty, manual_price, price_src, price_note) "
                                  "VALUES (?,?,?,?,?,?)", [(rid, *m) for m in mats])
        return int(rid)

    def recipes(self):
        out = self.query("""SELECT r.*, i.name AS output FROM recipes r JOIN items i ON i.id = r.output_item_id
                            ORDER BY r.workshop, i.name""")
        mats = self.query("""SELECT m.recipe_id, m.item_id, m.qty, m.manual_price, m.price_src, m.price_note, i.name
                             FROM recipe_materials m
                             JOIN items i ON i.id = m.item_id ORDER BY m.rowid""")
        for r in out:
            r["materials"] = [m for m in mats if m["recipe_id"] == r["id"]]
        return out

    # --- yêu thích ---
    def set_favorite(self, kind, ref_id, on=True):
        if kind not in ("item", "recipe"):
            raise ValueError("Loại yêu thích không hợp lệ")
        if on:
            self.execute("INSERT OR IGNORE INTO favorites(kind, ref_id, added_at) VALUES (?, ?, ?)",
                         (kind, int(ref_id), now_iso()))
        else:
            self.execute("DELETE FROM favorites WHERE kind = ? AND ref_id = ?", (kind, int(ref_id)))

    def favorites(self):
        # bỏ những yêu thích trỏ tới món / công thức đã bị xoá
        return self.query(
            """SELECT f.kind, f.ref_id, f.added_at FROM favorites f
               WHERE (f.kind = 'item' AND f.ref_id IN (SELECT id FROM items))
                  OR (f.kind = 'recipe' AND f.ref_id IN (SELECT id FROM recipes))
               ORDER BY f.added_at""")

    def trades(self):
        return self.query(
            """SELECT t.*, i.name AS item FROM trades t JOIN items i ON i.id = t.item_id
               ORDER BY t.sold_at IS NOT NULL, COALESCE(t.sold_at, t.bought_at) DESC, t.id DESC"""
        )

    def export_rows(self):
        return self.query(
            """SELECT i.name AS item, p.price, p.observed_at, p.qty, p.note FROM prices p
               JOIN items i ON i.id = p.item_id ORDER BY p.observed_at, p.id"""
        )


def import_text(store, text):
    """Nhập hàng loạt. Nhận CSV xuất từ app (có dòng tiêu đề item,price,...) hoặc mỗi dòng "tên: giá"."""
    added, errors = 0, []
    lines = text.strip().splitlines()
    if lines and lines[0].lower().replace(" ", "").startswith("item,price"):
        for n, row in enumerate(csv.DictReader(io.StringIO(text.strip())), start=2):
            try:
                store.add_price(row["item"], row["price"], row.get("qty"), row.get("observed_at"),
                                row.get("note"), source="import")
                added += 1
            except (ValueError, KeyError) as e:
                errors.append(f"Dòng {n}: {e}")
        return added, errors
    for n, line in enumerate(lines, start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = _LINE_RE.match(line)
        try:
            if not m:
                raise ValueError("không tìm thấy giá ở cuối dòng")
            store.add_price(m.group(1).strip(" -"), m.group(2), source="paste")
            added += 1
        except ValueError as e:
            errors.append(f"Dòng {n} ({line[:40]}): {e}")
    return added, errors


MAX_IMAGE_BYTES = 25 * 1024 * 1024
_IMAGE_TYPES = {b"\x89PNG": ".png", b"\xff\xd8\xff": ".jpg", b"BM": ".bmp", b"GIF8": ".gif"}


def run_ocr(image_path, workdir):
    """Đọc chữ trong ảnh bằng Windows OCR (ocr.ps1). Chỉ đọc file ảnh, không đụng tới game."""
    if os.name != "nt":
        raise ValueError("Đọc ảnh cần Windows 10/11 (dùng Windows OCR có sẵn)")
    out = os.path.join(workdir, "ocr.json")
    cmd = ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
           "-File", os.path.join(BASE, "ocr.ps1"), "-Path", image_path, "-Out", out]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=90,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        raise ValueError("Đọc ảnh quá lâu, thử cắt ảnh nhỏ lại chỉ còn phần danh sách giá") from None
    if proc.returncode != 0 or not os.path.exists(out):
        err = proc.stderr.decode("utf-8", "replace").strip() or proc.stdout.decode("utf-8", "replace").strip()
        raise ValueError(f"Windows OCR lỗi: {err[:400]}")
    with open(out, encoding="utf-8-sig") as f:
        return json.load(f)


def ocr_image(store, data):
    if not data:
        raise ValueError("Không nhận được ảnh")
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("Ảnh quá lớn (tối đa 25MB)")
    ext = next((e for magic, e in _IMAGE_TYPES.items() if data.startswith(magic)), None)
    if not ext:
        raise ValueError("Chỉ đọc được ảnh PNG, JPG, BMP hoặc GIF")
    with tempfile.TemporaryDirectory(prefix="dfmarket-") as tmp:
        path = os.path.join(tmp, "anh" + ext)
        with open(path, "wb") as f:
            f.write(data)
        ocr = run_ocr(path, tmp)
    known = [i["name"] for i in store.items()]
    return {
        "rows": ocr_parse.extract(ocr, known),
        "lang": ocr.get("lang"),
        "available": ocr.get("available", []),
        "text": "\n".join(line.get("text", "") for line in ocr.get("lines", [])),
    }


def add_batch(store, rows):
    """Lưu các dòng đã duyệt từ ảnh, cùng một thời điểm. Trả về số dòng đã lưu và lỗi theo chỉ số dòng."""
    when = now_iso()
    added, errors = 0, {}
    for k, row in enumerate(rows):
        try:
            store.add_price(row.get("item"), row.get("price"), observed_at=when,
                            note=row.get("note"), source="ocr")
            added += 1
        except ValueError as e:
            errors[k] = str(e)
    return added, errors


SYNC_MAX_AGE = timedelta(hours=1)  # dfloadout.gg cập nhật khoảng mỗi giờ


class SyncRunner:
    """Cập nhật từ dfloadout.gg ở luồng nền: giá hiện tại của mọi món (khoảng 1 phút),
    rồi lịch sử từng giờ của các món đang theo dõi (khoảng 3 giây mỗi món)."""

    def __init__(self, store):
        self.store = store
        self.lock = threading.Lock()
        self.running = False
        self.phase = None      # "snapshot" | "history"
        self.done = self.total = 0
        self.error = None
        self.message = None

    def last(self):
        return self.store.query("SELECT MAX(observed_at) AS t FROM prices WHERE source = 'dfloadout'")[0]["t"]

    def status(self):
        return {"running": self.running, "phase": self.phase, "done": self.done, "total": self.total,
                "last": self.last(), "error": self.error, "message": self.message,
                "watched": self.store.query("SELECT COUNT(*) AS n FROM watchlist")[0]["n"]}

    def start(self, rewatch=None):
        """rewatch="ammo_craft": trước khi lấy lịch sử, đặt lại danh sách theo dõi = đạn + đồ trong công thức chế tạo."""
        with self.lock:
            if self.running:
                return
            self.running, self.error, self.message = True, None, None
            self.rewatch = rewatch
            self.phase, self.done, self.total = "snapshot", 0, 0
        threading.Thread(target=self._run, daemon=True).start()

    def start_if_stale(self):
        last = self.last()
        if last is None or datetime.now() - datetime.fromisoformat(last) > SYNC_MAX_AGE:
            self.start()

    def _run(self):
        import dfloadout  # import lúc chạy vì dfloadout cũng import app

        try:
            sync = dfloadout.Sync(self.store, log=lambda *_: None)
            seen, added = sync.snapshot()
            added += sync.snapshot(dfloadout.GROUPS["dan"])[1]  # 3 trang: biết món nào là đạn (mua về bán lại được)
            refresh_exchange_prices(self.store)  # nguyên liệu đổi Quân Nhu theo giá chợ mới
            if getattr(self, "rewatch", None) == "ammo_craft":
                sync.watch_ammo_and_recipes()
            sync.ensure_watch()  # đạn + đồ chế tạo + món yêu thích luôn có giá mới (món từng lỗi đã lâu: thử lại)
            watch = sync.needs_history([w["ext_id"] for w in sync.watchlist()])  # chỉ món còn thiếu giờ trong 24 giờ qua
            self.phase, self.total = "history", len(watch)
            sync.progress = lambda k, total: setattr(self, "done", k)
            hist_added, failed = sync.update_histories(watch)
            books = sync.orderbook_ids()  # sổ lệnh của món yêu thích / đạn đang bắn / đồ trong công thức yêu thích
            self.phase, self.done, self.total = "orderbook", 0, len(books)
            sync.update_orderbooks(books)
            pruned = self.store.prune_prices()  # giá cũ hơn số ngày giữ (tab Dữ liệu)
            self.message = (f"Đã cập nhật {seen} vật phẩm, {added + hist_added} giá mới"
                            + (f" ({failed} món theo dõi bị lỗi)" if failed else "")
                            + (f", xoá {pruned} giá cũ" if pruned else ""))
        except Exception as e:  # mất mạng, trang đổi giao diện...: báo lên giao diện
            self.error = f"Không lấy được giá từ dfloadout.gg: {e}"
        finally:
            self.running, self.phase = False, None


def backup_db(store, db_path, keep=14):
    """Sao lưu file dữ liệu mỗi ngày một bản vào thư mục backups/ cạnh nó, giữ keep bản mới nhất.
    Giá đã lấy về không bao giờ bị xoá khỏi market.db; bản sao lưu để phòng file hỏng hoặc lỡ tay xoá."""
    folder = os.path.join(os.path.dirname(os.path.abspath(db_path)), "backups")
    stem = os.path.splitext(os.path.basename(db_path))[0]
    os.makedirs(folder, exist_ok=True)
    target = os.path.join(folder, f"{stem}-{datetime.now():%Y-%m-%d}.db")
    if not os.path.exists(target):
        dst = sqlite3.connect(target)
        try:
            with store.lock:
                store.conn.backup(dst)
        finally:
            dst.close()
    olds = sorted(f for f in os.listdir(folder) if f.startswith(stem + "-") and f.endswith(".db"))
    for f in olds[:-keep]:
        os.remove(os.path.join(folder, f))
    return target


def backup_info(db_path):
    folder = os.path.join(os.path.dirname(os.path.abspath(db_path)), "backups")
    stem = os.path.splitext(os.path.basename(db_path))[0]
    files = sorted(f for f in os.listdir(folder) if f.startswith(stem + "-") and f.endswith(".db")) if os.path.isdir(folder) else []
    return {"folder": folder, "count": len(files), "latest": files[-1] if files else None}


def list24_params(store):
    """Giờ mua (khung giờ hành chính) và tỉ lệ cọc, cho phân tích treo bán 24 giờ."""
    s = store.settings()
    return set(range(int(float(s["buy_from"])), int(float(s["buy_to"])) + 1)), float(s["deposit_pct"]) / 100


def build_analysis(store, days, fee_rate, min_samples):
    since = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
    grouped = {}
    for r in store.all_prices(since):
        g = grouped.setdefault(r["item_id"], {"id": r["item_id"], "name": r["name"], "points": []})
        g["points"].append((datetime.fromisoformat(r["observed_at"]), r["price"]))
    ammo = ammo_item_ids(store)
    hours, dep = list24_params(store)
    out = []
    for g in grouped.values():
        # chỉ đạn mới mua về bán lại được, nên chỉ đạn mới có "cơ hội kiếm lời"
        # (chưa biết món nào là đạn - demo, chỉ có giá tự nhập - thì hiện tất cả)
        if not ammo or g["id"] in ammo:
            a = analysis.analyze(g["points"], fee_rate, min_samples)
            l24 = analysis.list_24h(clean_points(g["points"]), fee_rate, dep, hours, max_buy=a.get("low")) if a.get("low") else None
            out.append({"id": g["id"], "name": g["name"], **a, "list24": l24})
    return out


def is_ammo(category):
    """Trong game chỉ đạn mua về rồi bán lại được; đồ khác chỉ bán được đồ tự nhặt."""
    return (category or "").startswith("Đạn")


_PRIOR_CACHE = {}


def ammo_week_prior(store):
    """Nhịp tuần chung của chợ đạn (4 tuần gần nhất) cho mô hình dự đoán; tính lại khi có giá mới."""
    last = store.query("SELECT MAX(observed_at) AS t FROM prices")[0]["t"]
    if not last:
        return {}
    if last not in _PRIOR_CACHE:
        since = (datetime.fromisoformat(last) - timedelta(days=28)).isoformat(timespec="seconds")
        ammo, grouped = ammo_item_ids(store), {}
        for r in store.all_prices(since):
            if r["item_id"] in ammo:
                grouped.setdefault(r["item_id"], []).append((datetime.fromisoformat(r["observed_at"]), r["price"]))
        _PRIOR_CACHE.clear()
        _PRIOR_CACHE[last] = analysis.week_prior([clean_points(v) for v in grouped.values()])
    return _PRIOR_CACHE[last]


def ammo_item_ids(store):
    """ID các món là đạn. Dữ liệu cũ chưa biết nhóm thì tạm coi các món đang theo dõi là đạn."""
    ids = {r["item_id"] for r in store.query("SELECT item_id FROM ext_items WHERE category LIKE 'Đạn%'")}
    return ids or {r["item_id"] for r in store.query(
        "SELECT e.item_id FROM watchlist w JOIN ext_items e ON e.ext_id = w.ext_id")}


def parse_price_list(value):
    """Danh sách giá: list số / chuỗi "2.300 2.250" (cách nhau dấu cách, dấu chấm phẩy hoặc dấu phẩy + cách). Bỏ ô trống."""
    if value in (None, ""):
        return []
    items = value if isinstance(value, (list, tuple)) else re.split(r"[;\s]+|,\s+", str(value).strip())
    out = []
    for x in items:
        if str(x).strip() == "":
            continue
        p = analysis.parse_price(x) if not isinstance(x, (int, float)) else x
        if not p or p <= 0:
            raise ValueError(f"Giá treo không hợp lệ: {x}")
        out.append(round(p))
    return out


def clean_points(points):
    """Bỏ giá ảo, giữ thứ tự thời gian (dùng cho kiểm chứng lịch sử)."""
    points = sorted(points)
    return [pt for pt, bad in zip(points, analysis.outlier_flags([p for _, p in points])) if not bad]


def build_dashboard(store, days, fee_rate, min_samples):
    """Đánh giá nên mua hay không cho mọi vật phẩm có giá trong khung thời gian."""
    since = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
    grouped = {}
    for r in store.query(
        """SELECT i.id AS item_id, i.name, p.price, p.qty, p.observed_at FROM prices p
           JOIN items i ON i.id = p.item_id WHERE p.observed_at >= ? ORDER BY p.observed_at, p.id""",
        (since,),
    ):
        g = grouped.setdefault(r["item_id"], {"name": r["name"], "points": [], "stocks": []})
        g["points"].append((datetime.fromisoformat(r["observed_at"]), r["price"]))
        if r["qty"] is not None:
            g["stocks"].append(r["qty"])
    meta = {r["item_id"]: r for r in store.query(
        """SELECT e.item_id, e.ext_id, e.category, e.guide_price, e.no_history, w.ext_id IS NOT NULL AS watched
           FROM ext_items e LEFT JOIN watchlist w ON w.ext_id = e.ext_id""")}
    prior = ammo_week_prior(store)  # nhịp tuần chung của chợ đạn cho mô hình dự đoán
    out = []
    for item_id, g in grouped.items():
        a = analysis.analyze(g["points"], fee_rate, min_samples)
        m = meta.get(item_id, {})
        clean = clean_points(g["points"])
        out.append({"id": item_id, "name": g["name"], **a,
                    **analysis.assess(a, clean, fee_rate, g["stocks"]),
                    **({"hours": analysis.best_hours(clean, fee_rate),
                        "peak": analysis.cheapest_to_priciest(clean, fee_rate)}
                       if is_ammo(m.get("category")) or m.get("watched") else {"hours": None, "peak": None}),
                    "ext_id": m.get("ext_id"), "category": m.get("category"), "is_ammo": is_ammo(m.get("category")),
                    "guide_price": m.get("guide_price"), "watched": bool(m.get("watched")),
                    "no_history": bool(m.get("no_history")),
                    # mô hình dự đoán giá 24 giờ tới (chỉ đạn: mua về bán lại được)
                    "forecast": analysis.price_forecast(clean, prior=prior) if clean and is_ammo(m.get("category")) else None,
                    # mua tích trữ theo tuần: mua buổi nào, bán buổi nào lời nhất (chỉ đạn)
                    "weekly": analysis.weekly_flip(clean, fee_rate) if clean and is_ammo(m.get("category")) else None,
                    # giá từng giờ 60 ngày (gọn): trang tự tính "mua giờ rẻ nhất → bán giờ đắt nhất" theo khoảng giờ bạn chọn
                    "grid": analysis.hour_grid(clean) if clean and is_ammo(m.get("category")) else None})
    return out


def build_window(store, days, fee_rate, buy_from, buy_to, sell_until):
    """Trang "Mua giờ hành chính": giờ mua/bán tốt nhất trong khung giờ của người dùng, cho từng loại đạn,
    kèm nhịp giá chung của chợ đạn theo giờ (trung vị các loại, % so với mức bình thường của từng loại)."""
    since = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
    ammo = ammo_item_ids(store)
    grouped = {}
    for r in store.all_prices(since):
        if not ammo or r["item_id"] in ammo:
            grouped.setdefault(r["item_id"], {"name": r["name"], "points": []})["points"].append(
                (datetime.fromisoformat(r["observed_at"]), r["price"]))
    items, by_hour = [], {}
    for item_id, g in grouped.items():
        clean = clean_points(g["points"])
        if not clean:
            continue
        med = analysis.median(p for _, p in clean)
        for h, v in analysis.hour_profile(clean).items():
            by_hour.setdefault(h, []).append(v / med - 1)
        items.append({"id": item_id, "name": g["name"], "last_price": clean[-1][1],
                      "window": analysis.best_in_window(clean, fee_rate, buy_from, buy_to, sell_until),
                      # mua buổi tối sau giờ làm (tới giờ ngủ), bán sáng hôm sau (trước trưa)
                      "overnight": analysis.best_overnight(clean, fee_rate, buy_to + 1, min(23, sell_until - 1),
                                                           buy_from, min(buy_to, 11))})
    profile = {str(h): round(analysis.median(v) * 100, 2) for h, v in sorted(by_hour.items()) if len(v) >= 3}
    return {"items": items, "market_profile": profile}


def build_recipes(store, days, fee_rate, buy_from, buy_to, sell_until=24):
    since = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
    cache = {}

    def points(item_id):
        if item_id not in cache:
            cache[item_id] = clean_points([(datetime.fromisoformat(h["observed_at"]), h["price"])
                                           for h in store.history(item_id, since)])
        return cache[item_id]

    dep = list24_params(store)[1]
    prior = ammo_week_prior(store)
    out = []
    for r in store.recipes():
        mats = [{"name": m["name"], "item_id": m["item_id"], "qty": m["qty"], "points": points(m["item_id"]),
                 "manual_price": m["manual_price"], "price_src": m.get("price_src"), "price_note": m.get("price_note")}
                for m in r["materials"]]
        out.append({**r, "workshop_name": WORKSHOPS.get(r["workshop"], r["workshop"]),
                    "analysis": analysis.craft_analysis(mats, points(r["output_item_id"]), r["output_qty"],
                                                        r["craft_minutes"], fee_rate, buy_from, buy_to, sell_until,
                                                        prior=prior),
                    # chế xong treo bán ngay, để 24 giờ: nên treo giá bao nhiêu mỗi cái
                    "list24": analysis.sell_24h(points(r["output_item_id"]), fee_rate, dep),
                    # giá thành phẩm theo thứ trong tuần (so với mấy ngày quanh)
                    "weekday": {str(k): v for k, v in analysis.weekday_profile(points(r["output_item_id"])).items()}})
    return out


def build_craft_plans(recipes, online_from, online_to):
    """Mỗi xưởng chỉ chế 1 món một lúc: lịch chế lặp lại tốt nhất (có thể xen nhiều món) và lịch nếu chỉ chế từng món."""
    plans = {}
    for ws in WORKSHOPS:
        jobs = [{"id": r["id"], "minutes": r["craft_minutes"], "profit": r["analysis"]["office"]["profit"],
                 "cost": r["analysis"]["office"]["cost"]}
                for r in recipes if r["workshop"] == ws and r["analysis"].get("ok")]
        if jobs:
            plans[ws] = {"best": analysis.craft_plan(jobs, online_from, online_to),
                         "single": {str(j["id"]): analysis.craft_plan([j], online_from, online_to) for j in jobs}}
    return plans


def build_weekday(store, days):
    """Thứ mấy bán tốt / mua rẻ: cả chợ đạn (trung vị các loại đạn) và từng món (đạn, đồ chế tạo, món yêu thích)."""
    since = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
    ammo = ammo_item_ids(store)
    craft = {r["item_id"] for r in store.query("SELECT output_item_id AS item_id FROM recipes UNION SELECT item_id FROM recipe_materials")}
    fav = {f["ref_id"] for f in store.favorites() if f["kind"] == "item"}
    grouped = {}
    for r in store.all_prices(since):
        if r["item_id"] in ammo or r["item_id"] in craft or r["item_id"] in fav:
            g = grouped.setdefault(r["item_id"], {"name": r["name"], "points": []})
            g["points"].append((datetime.fromisoformat(r["observed_at"]), r["price"]))
    items, market = [], {}
    for iid, g in grouped.items():
        prof = analysis.weekday_profile(clean_points(g["points"]))
        if len(prof) < 2:
            continue
        if iid in ammo:
            for wd, v in prof.items():
                market.setdefault(wd, []).append(v)
        best, worst = max(prof, key=lambda w: prof[w]["pct"]), min(prof, key=lambda w: prof[w]["pct"])
        items.append({"id": iid, "name": g["name"], "ammo": iid in ammo, "craft": iid in craft, "fav": iid in fav,
                      "by_wd": {str(w): v for w, v in prof.items()}, "best": best, "worst": worst,
                      "spread": round(prof[best]["pct"] - prof[worst]["pct"], 2),
                      "min_days": min(v["days"] for v in prof.values()), "weekdays": len(prof)})
    items.sort(key=lambda x: -x["spread"])
    mk = {str(wd): {"pct": round(analysis.median(v["pct"] for v in vs), 2), "items": len(vs),
                    "days": max(v["days"] for v in vs)} for wd, vs in sorted(market.items())}
    dates = store.query("SELECT MIN(observed_at) AS a, MAX(observed_at) AS b FROM prices WHERE observed_at >= ?", (since,))[0]
    return {"weekdays": analysis.WEEKDAYS, "market": mk, "items": items, "from": dates["a"], "to": dates["b"]}


ICON_BASE = "https://assets.dfloadout.gg/"


def icon_map(store):
    """{tên vật phẩm: ảnh} — ảnh dfloadout.gg lấy kèm trang danh sách; bỏ phần đầu ICON_BASE cho nhẹ."""
    try:
        rows = store.query("SELECT i.name, e.icon FROM ext_items e JOIN items i ON i.id = e.item_id WHERE e.icon IS NOT NULL")
    except sqlite3.OperationalError:  # dữ liệu chưa có bảng / cột của dfloadout
        return {}
    return {r["name"]: r["icon"][len(ICON_BASE):] if r["icon"].startswith(ICON_BASE) else r["icon"] for r in rows}


def quality_map(store):
    """{tên vật phẩm: cấp màu 1–6} (xám, xanh lá, xanh dương, tím, vàng, đỏ) — lấy kèm trang danh sách dfloadout.gg."""
    try:
        rows = store.query("SELECT i.name, e.quality FROM ext_items e JOIN items i ON i.id = e.item_id WHERE e.quality IS NOT NULL")
    except sqlite3.OperationalError:  # dữ liệu chưa có cột này (chưa lấy giá lần nào sau khi cập nhật app)
        return {}
    return {r["name"]: r["quality"] for r in rows}


def names_en(store):
    """{tên tiếng Việt: tên tiếng Anh} theo mã game (data/ten-tieng-anh.json). Đạn chưa có tên Anh: tên Việt vốn đã
    là tiếng Anh, chỉ đổi dấu phẩy thập phân (7,62x51mm -> 7.62x51mm). Món không có tên Anh thì không có trong bảng."""
    import recipes_web

    try:
        rows = store.query("SELECT e.ext_id, e.category, i.name FROM ext_items e JOIN items i ON i.id = e.item_id")
    except sqlite3.OperationalError:
        return {}
    en = recipes_web.english_names()
    out = {}
    for r in rows:
        name = en.get(r["ext_id"])
        if not name and (r["category"] or "").startswith("Đạn"):
            name = re.sub(r"(\d),(\d)", r"\1.\2", r["name"])
        if name and name != r["name"]:
            out[r["name"]] = name
    return out


def orderbook_for(store, item_id):
    """Sổ lệnh gần nhất đã lưu của một món: {"at", "levels": [[giá, số lượng], ...]} hoặc None."""
    try:
        rows = store.query("SELECT observed_at, levels FROM orderbooks WHERE item_id = ?", (item_id,))
    except sqlite3.OperationalError:  # dữ liệu cũ chưa có bảng sổ lệnh
        return None
    return {"at": rows[0]["observed_at"], "levels": json.loads(rows[0]["levels"])} if rows else None


def ext_id_of(store, item_id):
    rows = store.query("SELECT ext_id FROM ext_items WHERE item_id = ?", (item_id,))
    return rows[0]["ext_id"] if rows else None


EXCHANGE_FILE = os.path.join(BASE, "data", "doi-quan-nhu.json")


def exchanges():
    """Nguyên liệu không bán trên chợ mà đổi ở Quân Nhu: {mã game: {"get", "coins" | "cost": [{id, qty}], ...}}."""
    try:
        with open(EXCHANGE_FILE, encoding="utf-8") as f:
            return json.load(f).get("exchanges", {})
    except (OSError, ValueError):
        return {}


def _vnd(n):
    return f"{int(round(n)):,}".replace(",", ".")


def market_price(store, gid):
    """Giá chợ gần đây của một món theo mã game: trung vị giá dfloadout 24 giờ trước lần giá mới nhất. (giá, tên) hoặc (None, None)."""
    rows = store.query("""SELECT p.price, p.observed_at, i.name FROM prices p JOIN ext_items e ON e.item_id = p.item_id
                          JOIN items i ON i.id = p.item_id
                          WHERE e.ext_id = ? AND p.source = 'dfloadout' ORDER BY p.observed_at DESC LIMIT 60""", (gid,))
    if not rows:
        return None, None
    cutoff = (datetime.fromisoformat(rows[0]["observed_at"]) - timedelta(hours=24)).isoformat(timespec="seconds")
    return int(round(analysis.median([r["price"] for r in rows if r["observed_at"] >= cutoff]))), rows[0]["name"]


def exchange_cost(store, gid, ex=None):
    """Giá mỗi cái của một nguyên liệu đổi ở Quân Nhu, theo giá chợ VN của đồ đem đổi.
    Trả về {"unit", "note"} hoặc None (không có công thức đổi / đồ đem đổi chưa có giá)."""
    ex = ex or exchanges().get(str(gid))
    if not ex:
        return None
    get = int(ex.get("get") or 1)
    if ex.get("coins"):
        note = f"Đổi Quân Nhu bằng {_vnd(ex['coins'])} tiền mỗi lần đổi" + (f" → nhận {get} cái" if get > 1 else "")
        if ex.get("guess"):
            note += " (tạm tính theo server Trung Quốc, chưa rõ cách đổi)"
        return {"unit": int(round(ex["coins"] / get)), "note": note}
    total, parts = 0, []
    for c in ex.get("cost") or []:
        price, name = market_price(store, c["id"])
        if price is None:
            return None
        total += price * int(c["qty"])
        parts.append(f"{c['qty']} {name} ({_vnd(price)})")
    if not parts:
        return None
    unit = int(round(total / get))
    note = f"Đổi Quân Nhu: {' + '.join(parts)} = {_vnd(total)} mỗi lần đổi"
    return {"unit": unit, "note": note + (f" → nhận {get} cái → {_vnd(unit)}/cái" if get > 1 else "")}


def refresh_exchange_prices(store):
    """Giá nguyên liệu đổi Quân Nhu đi theo giá chợ của đồ đem đổi: tính lại sau mỗi lần lấy giá. Trả về số nguyên liệu đã cập nhật."""
    n = 0
    for r in store.query("SELECT DISTINCT price_src FROM recipe_materials WHERE price_src LIKE 'doi:%'"):
        c = exchange_cost(store, r["price_src"][4:])
        if c:
            store.execute("UPDATE recipe_materials SET manual_price = ?, price_note = ? WHERE price_src = ?",
                          (c["unit"], c["note"], r["price_src"]))
            n += 1
    return n


def web_item_name(x):
    """Tên dùng trong app cho một món của công thức web: tên tiếng Việt trên chợ, không có thì tên tiếng Anh / tiếng Trung."""
    return x.get("vi") or x.get("en") or x.get("cn")


def build_web_recipes(store):
    """Công thức có sẵn trên web (recipes_web), đã ghép tên tiếng Việt theo mã game và đánh dấu món nào có giá trên chợ VN."""
    import recipes_web

    data = recipes_web.load() or {}
    en = recipes_web.english_names()
    by_ext = {r["ext_id"]: r for r in store.query("SELECT e.ext_id, e.item_id, i.name FROM ext_items e JOIN items i ON i.id = e.item_id")}
    priced = {r["item_id"] for r in store.query("SELECT DISTINCT item_id FROM prices")}
    existing = {r["output_item_id"]: r["id"] for r in store.query("SELECT id, output_item_id FROM recipes")}

    def item(gid, cn):
        r = by_ext.get(gid)
        return {"id": gid, "vi": r["name"] if r else None, "en": en.get(gid), "cn": cn,
                "item_id": r["item_id"] if r else None, "on_market": bool(r) and r["item_id"] in priced}

    ex, ex_cost = exchanges(), {}

    def exchange(gid):  # nguyên liệu không bán trên chợ nhưng đổi được ở Quân Nhu và tính ra giá
        if gid not in ex_cost:
            ex_cost[gid] = exchange_cost(store, gid, ex.get(gid)) if gid in ex and not by_ext.get(gid) else None
        return ex_cost[gid]

    out = []
    for w in data.get("recipes", []):
        o = item(w["output"]["id"], w["output"]["cn"])
        mats = [{**item(m["id"], m["cn"]), "qty": m["qty"], "cn_price": m.get("cn_price"),
                 "exchange": bool(exchange(m["id"])), "exchange_note": (exchange(m["id"]) or {}).get("note")}
                for m in w["materials"]]
        out.append({**w, "workshop_name": WORKSHOPS.get(w["workshop"], w["workshop"]), "output": o, "materials": mats,
                    "missing": sum(not m["on_market"] and not m["exchange"] for m in mats),
                    "existing_id": existing.get(o["item_id"]) if o["item_id"] else None})
    return {"source": data.get("source", recipes_web.SOURCE), "fetched_at": data.get("fetched_at"),
            "saved_at": data.get("saved_at"), "recipes": out}


def import_web_recipe(store, key, level=3, prices=None, cn_fallback=False, recipes=None):
    """Nhập một công thức web vào app; đã có công thức cùng thành phẩm thì thay bằng bản của web.
    level: cấp xưởng của người dùng (lấy thời gian chế đúng cấp). prices: {mã game: giá} cho nguyên liệu không có trên chợ VN;
    cn_fallback: thiếu giá thì dùng giá bên server Trung Quốc. Trả về (id công thức, có thay công thức cũ không)."""
    recipes = recipes if recipes is not None else build_web_recipes(store)["recipes"]
    w = next((r for r in recipes if str(r["key"]) == str(key)), None)
    if not w:
        raise ValueError("Không tìm thấy công thức này trong dữ liệu web")
    if not w["output"]["on_market"]:
        raise ValueError(f"{web_item_name(w['output'])} chưa có giá trên chợ VN — nhập vào cũng chưa tính được lời")
    durations = {int(k): v for k, v in w["durations"].items()}
    usable = [lv for lv in durations if lv <= int(level or 3)]
    if not usable:
        raise ValueError(f"Công thức này cần xưởng Lv.{min(durations)} trở lên")
    prices = prices or {}
    mats = []
    for m in w["materials"]:
        price = src = note = None
        if not m["on_market"]:
            price = prices.get(m["id"])
            if price in (None, ""):  # đổi ở Quân Nhu: giá theo giá chợ của đồ đem đổi, tự cập nhật mỗi lần lấy giá
                c = exchange_cost(store, m["id"]) if m.get("exchange", m["id"] in exchanges()) else None
                if c:
                    price, src, note = c["unit"], f"doi:{m['id']}", c["note"]
            if price in (None, "") and cn_fallback and m.get("cn_price"):
                price, src, note = m["cn_price"], "cn", "Giá tạm theo server Trung Quốc (không bán trên chợ VN)"
            if price in (None, ""):
                raise ValueError(f"Nhập giá cho {web_item_name(m)} (không có trên chợ VN)")
            price = str(price)
        mats.append({"item": web_item_name(m), "qty": m["qty"], "price": price, "price_src": src, "price_note": note})
    rid = store.save_recipe({"id": w["existing_id"], "workshop": w["workshop"], "output": web_item_name(w["output"]),
                             "output_qty": w["qty"], "craft_minutes": durations[max(usable)],
                             "note": f"Công thức từ yunmaku.com · xưởng Lv.{max(usable)}", "materials": mats})
    return rid, bool(w["existing_id"])


def import_all_web_recipes(store, level=3, log=print):
    """Nhập mọi công thức web tính được lời (thành phẩm có trên chợ VN, xưởng đủ cấp). Nguyên liệu không bán trên chợ:
    giá đổi Quân Nhu, không có thì giá tạm server Trung Quốc. Công thức đã có cùng thành phẩm được thay (giữ nguyên ID).
    Trả về {"added", "replaced", "skipped": [(tên, lý do)]}."""
    web = build_web_recipes(store)["recipes"]
    res = {"added": 0, "replaced": 0, "skipped": []}
    for w in web:
        try:
            _, replaced = import_web_recipe(store, w["key"], level, cn_fallback=True, recipes=web)
            res["replaced" if replaced else "added"] += 1
        except ValueError as e:
            res["skipped"].append((web_item_name(w["output"]), str(e)))
    log(f"Nhập công thức web: thêm {res['added']}, thay {res['replaced']}, bỏ qua {len(res['skipped'])}")
    return res


def target_info(store, days, name=None):
    """Loại đạn người dùng đang bắn (hoặc loại `name`): mua giờ nào (trong giờ hành chính) thì rẻ nhất, giá lúc đó bao nhiêu."""
    s = store.settings()
    name = ((s.get("target_item") if name is None else name) or "").strip()
    if not name:
        return None
    qty = int(float(s.get("target_qty") or 0))
    rows = store.query("SELECT id, name FROM items WHERE name = ?", (name,))
    if not rows:
        return {"name": name, "qty": qty, "missing": True}
    since = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
    pts = clean_points([(datetime.fromisoformat(h["observed_at"]), h["price"]) for h in store.history(rows[0]["id"], since)])
    if not pts:
        return {"id": rows[0]["id"], "name": rows[0]["name"], "qty": qty, "missing": True}
    prof, med = analysis.hour_profile(pts), analysis.median(p for _, p in pts)
    office = range(int(float(s["buy_from"])), int(float(s["buy_to"])) + 1)
    buy_hour = min(office, key=lambda h: prof.get(h, med))
    daily = {}  # ngày -> giá thấp nhất trong giờ mua
    for t, p in pts:
        if t.hour in office:
            d = t.date().isoformat()
            daily[d] = min(daily.get(d, p), p)
    return {"id": rows[0]["id"], "name": rows[0]["name"], "qty": qty, "buy_hour": buy_hour,
            "price": round(prof.get(buy_hour, med)), "normal": round(med), "last_price": pts[-1][1],
            "hourly": bool(prof), "cheapest_hour": min(prof, key=prof.get) if prof else None,
            "cheapest_price": round(min(prof.values())) if prof else None,
            "office_daily_min": [[d, round(v)] for d, v in sorted(daily.items())]}


def target_options(store, days):
    """Mọi loại đạn có giá, mỗi loại như target_info — để trang chỉ xem đổi "đạn đang bắn" ngay trên điện thoại."""
    out = {}
    for r in store.query("SELECT i.name, e.category FROM items i JOIN ext_items e ON e.item_id = i.id"):
        if is_ammo(r["category"]):
            t = target_info(store, days, r["name"])
            if t and not t.get("missing"):
                out[r["name"]] = t
    return out


def follow_items(store, item_ids):
    """Cho các món vào danh sách theo dõi và lấy ngay lịch sử từng giờ (nếu dfloadout có)."""
    import dfloadout

    sync = dfloadout.Sync(store, log=lambda *_: None)
    fetched = 0
    for iid in item_ids:
        ext = store.query("SELECT ext_id, no_history FROM ext_items WHERE item_id = ?", (iid,))
        if not ext:
            continue
        sync.watch(ext[0]["ext_id"])
        try:
            sync.history(ext[0]["ext_id"])
            fetched += 1
        except (dfloadout.NotFound, OSError):
            pass
    return fetched


def follow_recipe_items(store, recipe_id):
    """Cho nguyên liệu + thành phẩm của công thức vào danh sách theo dõi và lấy ngay lịch sử từng giờ (nếu dfloadout có)."""
    import dfloadout

    ids = store.query("""SELECT output_item_id AS item_id FROM recipes WHERE id = ?
                         UNION SELECT item_id FROM recipe_materials WHERE recipe_id = ?""", (recipe_id, recipe_id))
    sync = dfloadout.Sync(store, log=lambda *_: None)
    fetched, no_history = 0, []
    for r in ids:
        ext = store.query("SELECT ext_id, no_history FROM ext_items WHERE item_id = ?", (r["item_id"],))
        if not ext:
            continue
        sync.watch(ext[0]["ext_id"])
        try:
            sync.history(ext[0]["ext_id"])
            fetched += 1
        except dfloadout.NotFound:
            no_history.append(ext[0]["ext_id"])
        except OSError:
            pass  # mất mạng: lần cập nhật sau sẽ lấy
    unknown = [r["name"] for r in store.query(
        """SELECT i.name FROM items i WHERE i.id IN (SELECT output_item_id FROM recipes WHERE id = ?
           UNION SELECT item_id FROM recipe_materials WHERE recipe_id = ? AND manual_price IS NULL)
           AND NOT EXISTS (SELECT 1 FROM prices p WHERE p.item_id = i.id)""", (recipe_id, recipe_id))]
    return {"fetched": fetched, "no_history": len(no_history), "no_price": unknown}


def trade_market(store, item_ids, days, fee_rate, min_samples):
    """Giá hiện tại và các mốc giá của những món có trong lệnh, để kiểm tra trước khi bán."""
    since = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
    out = {}
    for iid in item_ids:
        last = store.query("SELECT price, observed_at FROM prices WHERE item_id = ? ORDER BY observed_at DESC, id DESC LIMIT 1",
                           (iid,))
        points = [(datetime.fromisoformat(h["observed_at"]), h["price"]) for h in store.history(iid, since)]
        a = analysis.analyze(points, fee_rate, min_samples) if points else {}
        out[str(iid)] = {"last_price": last[0]["price"] if last else None, "last_seen": last[0]["observed_at"] if last else None,
                         **{k: a.get(k) for k in ("low", "normal", "high", "priciest_hour", "cheapest_hour", "signal")}}
    return out


def read_params(store, q):
    s = store.settings()
    days = float(q.get("days", [s["days"]])[0])
    # fee = tổng phần bị trừ khi bán (phí giao dịch + tiền cọc), tính theo % giá bán
    fee = float(q.get("fee", [float(s["fee_pct"]) + float(s["deposit_pct"])])[0]) / 100
    min_samples = int(float(q.get("min", [s["min_samples"]])[0]))
    if not (0 <= fee < 1) or days <= 0 or min_samples < 1:
        raise ValueError("Cài đặt không hợp lệ")
    return days, fee, min_samples


class Handler(BaseHTTPRequestHandler):
    store = None
    sync = None
    password = None  # chạy trên máy chủ (có mật khẩu): mọi yêu cầu phải đăng nhập

    def authorized(self):
        """Kiểm tra mật khẩu kiểu HTTP Basic (trình duyệt tự hỏi và nhớ). Tên đăng nhập gõ gì cũng được."""
        if not self.password:
            return True
        header = self.headers.get("Authorization") or ""
        if not header.startswith("Basic "):
            return False
        try:
            given = base64.b64decode(header[6:]).decode("utf-8").partition(":")[2]
        except (ValueError, UnicodeDecodeError):
            given = ""
        if hmac.compare_digest(given.encode("utf-8"), self.password.encode("utf-8")):
            return True
        time.sleep(1)  # sai mật khẩu: chậm lại cho khó dò
        return False

    def log_message(self, *args):
        pass

    def send(self, status, body, ctype="application/json; charset=utf-8", extra=None):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def json(self, obj, status=200):
        self.send(status, json.dumps(obj, ensure_ascii=False))

    def body(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length).decode("utf-8-sig") if length else ""
        return json.loads(raw) if raw else {}

    def handle_safely(self, fn):
        if not self.authorized():
            return self.send(401, "Cần đăng nhập (mật khẩu đặt lúc cài máy chủ)", "text/plain; charset=utf-8",
                             {"WWW-Authenticate": 'Basic realm="Delta Force Market", charset="UTF-8"'})
        try:
            fn()
        except (ValueError, KeyError, json.JSONDecodeError) as e:
            self.json({"error": str(e)}, 400)
        except Exception as e:  # lỗi ngoài dự kiến: báo lên giao diện thay vì làm sập server
            self.json({"error": f"Lỗi máy chủ: {e}"}, 500)

    def do_GET(self):
        self.handle_safely(self._get)

    def do_POST(self):
        self.handle_safely(self._post)

    def do_DELETE(self):
        self.handle_safely(self._delete)

    def _get(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        st = self.store
        if u.path in ("/", "/index.html"):
            with open(os.path.join(BASE, "index.html"), "rb") as f:
                self.send(200, f.read(), "text/html; charset=utf-8")
        elif u.path == "/samples/san-dau-gia-mau.png":  # ảnh mẫu để thử tính năng đọc ảnh
            with open(os.path.join(BASE, "samples", "san-dau-gia-mau.png"), "rb") as f:
                self.send(200, f.read(), "image/png")
        elif u.path == "/api/state":
            self.json({"settings": st.settings(), "items": st.items(), "recent": st.recent(40),
                       "demo": DEMO_MODE, "sync": self.sync.status() if self.sync else None, "icons": icon_map(st),
                       "quality": quality_map(st), "names_en": names_en(st),
                       # giá dfloadout gần nhất (trang cảnh báo khi đã cũ, vd dfloadout ngừng cập nhật)
                       "prices_at": st.query("SELECT MAX(observed_at) AS t FROM prices WHERE source = 'dfloadout'")[0]["t"],
                       "storage": {**(backup_info(DB_PATH) if DB_PATH else {}),
                                   **st.query("""SELECT COUNT(*) AS prices, MIN(observed_at) AS first FROM prices""")[0]}})
        elif u.path == "/api/analysis":
            days, fee, min_samples = read_params(st, q)
            self.json({"days": days, "fee_rate": fee, "items": build_analysis(st, days, fee, min_samples)})
        elif u.path == "/api/window":
            days, fee, _ = read_params(st, q)
            s = st.settings()
            b0, b1, su = (int(float(q.get(k, [s[k]])[0])) for k in ("buy_from", "buy_to", "sell_until"))
            if not (0 <= b0 <= b1 <= 23 and b1 < su <= 24):
                raise ValueError("Khung giờ không hợp lệ: cần giờ mua từ ≤ đến, và giờ bán muộn nhất sau giờ mua")
            self.json({"buy_from": b0, "buy_to": b1, "sell_until": su, "fee_rate": fee,
                       **build_window(st, days, fee, b0, b1, su)})
        elif u.path == "/api/favorites":
            self.json({"favorites": st.favorites()})
        elif u.path == "/api/web-recipes":
            self.json(build_web_recipes(st))
        elif u.path == "/api/weekday":
            days, _, _ = read_params(st, q)
            self.json(build_weekday(st, days))
        elif u.path == "/api/recipes":
            days, fee, _ = read_params(st, q)
            s = st.settings()
            b0, b1, su = (int(float(s[k])) for k in ("buy_from", "buy_to", "sell_until"))
            recipes = build_recipes(st, days, fee, b0, b1, su)
            self.json({"workshops": WORKSHOPS, "target": target_info(st, days),
                       "buy_from": b0, "buy_to": b1, "sell_until": su, "recipes": recipes, "fee_rate": fee,
                       # giờ vào game được để bắt đầu chế: từ đầu giờ mua tới hạn chót bán
                       "plans": build_craft_plans(recipes, b0, su)})
        elif u.path == "/api/trades":
            days, fee, min_samples = read_params(st, q)
            trades = st.trades()
            ids = sorted({t["item_id"] for t in trades})
            since = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
            dep = list24_params(st)[1]
            pts = {}
            for t in trades:
                if t["sold_at"]:
                    continue
                if t["item_id"] not in pts:
                    pts[t["item_id"]] = clean_points([(datetime.fromisoformat(h["observed_at"]), h["price"])
                                                      for h in st.history(t["item_id"], since)])
                # những lần trong lịch sử giá ≤ giá bạn đã mua: 24 giờ sau đó giá lên được bao nhiêu
                t["list24"] = analysis.list_24h(pts[t["item_id"]], fee, dep, None, max_buy=t["buy_price"]) if pts[t["item_id"]] else None
            self.json({"trades": trades, "market": trade_market(st, ids, days, fee, min_samples)})
        elif u.path == "/api/dashboard":
            days, fee, min_samples = read_params(st, q)
            self.json({"days": days, "fee_rate": fee, "items": build_dashboard(st, days, fee, min_samples)})
        elif m := re.fullmatch(r"/api/item/(\d+)", u.path):
            item_id = int(m.group(1))
            days, fee, min_samples = read_params(st, q)
            rows = st.query("""SELECT i.id, i.name, e.category FROM items i LEFT JOIN ext_items e ON e.item_id = i.id
                               WHERE i.id = ?""", (item_id,))
            if not rows:
                return self.json({"error": "Không tìm thấy vật phẩm"}, 404)
            since = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
            hist = st.history(item_id, since)
            points = [(datetime.fromisoformat(h["observed_at"]), h["price"]) for h in hist]
            for h, bad in zip(hist, analysis.outlier_flags([h["price"] for h in hist])):
                h["outlier"] = bad
            a = analysis.analyze(points, fee, min_samples)
            stocks = [h["qty"] for h in hist if h["qty"] is not None]
            clean = clean_points(points)
            ammo = is_ammo(rows[0]["category"])
            self.json({**rows[0], "is_ammo": ammo, "analysis": a, "history": hist,
                       "assessment": analysis.assess(a, clean, fee, stocks),
                       "hours": analysis.best_hours(clean, fee) if ammo else None,
                       "list24": analysis.list_24h(clean, fee, list24_params(st)[1], list24_params(st)[0], max_buy=a.get("low"))
                       if ammo and a.get("low") else None,
                       "peak": analysis.cheapest_to_priciest(clean, fee) if ammo else None,
                       "weekday": {str(k): v for k, v in analysis.weekday_profile(clean).items()},
                       "orderbook": orderbook_for(st, item_id), "ext_id": ext_id_of(st, item_id)})
        elif m := re.fullmatch(r"/api/orderbook/(\d+)", u.path):
            # sổ lệnh xem ngay (chỉ app trên máy tính; trang chỉ xem dùng sổ lệnh lưu mỗi giờ)
            item_id = int(m.group(1))
            ext_id = ext_id_of(st, item_id)
            if not ext_id:
                raise ValueError("Món này không có trên dfloadout.gg nên không có sổ lệnh")
            import dfloadout

            book = dfloadout.Sync(st, log=lambda *_: None).orderbook(ext_id)
            self.json({**book, "live": True})
        elif u.path == "/api/export.csv":
            buf = io.StringIO()
            w = csv.DictWriter(buf, fieldnames=["item", "price", "observed_at", "qty", "note"])
            w.writeheader()
            w.writerows(st.export_rows())
            name = f"deltaforce-gia-{datetime.now():%Y%m%d-%H%M}.csv"
            self.send(200, "﻿" + buf.getvalue(), "text/csv; charset=utf-8",
                      {"Content-Disposition": f'attachment; filename="{name}"'})
        else:
            self.json({"error": "Không tìm thấy"}, 404)

    def _post(self):
        path = urlparse(self.path).path
        if path == "/api/ocr":  # thân request là ảnh, không phải JSON
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_IMAGE_BYTES:
                raise ValueError("Ảnh quá lớn (tối đa 25MB)")
            return self.json(ocr_image(self.store, self.rfile.read(length)))
        data = self.body()
        if path == "/api/prices/batch":
            added, errors = add_batch(self.store, data.get("rows", []))
            self.json({"added": added, "errors": errors})
        elif path == "/api/prices":
            pid = self.store.add_price(data.get("item"), data.get("price"), data.get("qty"),
                                       data.get("observed_at"), data.get("note"))
            self.json({"id": pid})
        elif path == "/api/import":
            added, errors = import_text(self.store, data.get("text", ""))
            self.json({"added": added, "errors": errors[:50]})
        elif path == "/api/settings":
            self.store.save_settings(data)
            self.json({"settings": self.store.settings()})
        elif path == "/api/favorites":
            ref = data.get("id")
            if data.get("kind") == "item" and not ref and data.get("name"):  # thêm theo tên (ô tìm ở trang Ảnh)
                rows = self.store.query("SELECT id FROM items WHERE name = ?", (" ".join(str(data["name"]).split()),))
                if not rows:
                    raise ValueError("Không tìm thấy món này — chọn tên từ danh sách gợi ý")
                ref = rows[0]["id"]
            self.store.set_favorite(data.get("kind"), ref, data.get("on", True))
            self.json({"favorites": self.store.favorites()})
        elif path == "/api/target":
            name = " ".join(str(data.get("name") or "").split())
            qty = int(float(data.get("qty") or 0))
            if name and not self.store.query("SELECT 1 FROM items WHERE name = ?", (name,)):
                raise ValueError("Không tìm thấy loại đạn này — chọn tên từ danh sách gợi ý")
            if qty < 0:
                raise ValueError("Số viên không hợp lệ")
            self.store.save_settings({"target_item": name, "target_qty": qty})
            fetched = follow_items(self.store, [r["id"] for r in self.store.query("SELECT id FROM items WHERE name = ?", (name,))]) if name else 0
            self.json({"settings": self.store.settings(), "fetched": fetched})
        elif path == "/api/web-recipes/refresh":
            import recipes_web
            try:
                recs, fetched = recipes_web.fetch_all()
            except OSError as e:
                raise ValueError(f"Không tải được yunmaku.com: {e}") from None
            recipes_web.save(recs, fetched)
            self.json({"count": len(recs), "fetched_at": fetched})
        elif path == "/api/web-recipes/import":
            rid, replaced = import_web_recipe(self.store, data.get("key"), data.get("level") or 3, data.get("prices") or {})
            self.json({"id": rid, "replaced": replaced, **follow_recipe_items(self.store, rid)})
        elif path == "/api/web-recipes/update-existing":
            # thay mọi công thức đang có bằng bản của web (nguyên liệu không có trên chợ VN tạm lấy giá bên Trung Quốc)
            web = build_web_recipes(self.store)["recipes"]
            done, skipped = [], []
            for w in (r for r in web if r["existing_id"]):
                try:
                    import_web_recipe(self.store, w["key"], data.get("level") or 3, cn_fallback=True, recipes=web)
                    done.append(web_item_name(w["output"]))
                except ValueError as e:
                    skipped.append(f"{web_item_name(w['output'])}: {e}")
            self.json({"updated": done, "skipped": skipped})
        elif path == "/api/recipes":
            rid = self.store.save_recipe(data)
            self.json({"id": rid, **follow_recipe_items(self.store, rid)})
        elif path == "/api/trades":
            tid = self.store.add_trade(data.get("item"), data.get("qty"), data.get("price"), data.get("total"),
                                       data.get("bought_at"), data.get("note"))
            self.json({"id": tid})
        elif m := re.fullmatch(r"/api/trades/(\d+)/sell", path):
            self.store.sell_trade(int(m.group(1)), data.get("qty"), data.get("price"), data.get("sold_at"),
                                  failed=data.get("failed"))
            self.json({"ok": True})
        elif m := re.fullmatch(r"/api/trades/(\d+)/listings", path):
            self.store.set_failed_listings(int(m.group(1)), data.get("failed"))
            self.json({"ok": True})
        elif path == "/api/sync" and self.sync:
            self.sync.start(rewatch="ammo_craft" if data.get("mode") == "ammo_craft" else None)
            self.json(self.sync.status())
        elif m := re.fullmatch(r"/api/history/(\d+)", path):
            # lấy ngay lịch sử từng giờ của một món (vd đồ nhặt được mà mới có vài giá)
            import dfloadout

            row = self.store.query("SELECT ext_id FROM ext_items WHERE item_id = ?", (int(m.group(1)),))
            if not row:
                raise ValueError("Món này không có trên dfloadout.gg")
            try:
                name, added = dfloadout.Sync(self.store, log=lambda *_: None).history(row[0]["ext_id"])
            except dfloadout.NotFound:
                raise ValueError("dfloadout.gg không có lịch sử cho món này. App sẽ tự tích luỹ giá "
                                 "mỗi lần cập nhật (mở app, lịch 08:00).") from None
            except OSError as e:
                raise ValueError(f"Không tải được từ dfloadout.gg: {e}") from None
            self.json({"name": name, "added": added})
        else:
            self.json({"error": "Không tìm thấy"}, 404)

    def _delete(self):
        path = urlparse(self.path).path
        if m := re.fullmatch(r"/api/prices/(\d+)", path):
            self.store.execute("DELETE FROM prices WHERE id = ?", (int(m.group(1)),))
        elif m := re.fullmatch(r"/api/items/(\d+)", path):
            self.store.execute("DELETE FROM items WHERE id = ?", (int(m.group(1)),))
        elif m := re.fullmatch(r"/api/trades/(\d+)", path):
            self.store.execute("DELETE FROM trades WHERE id = ?", (int(m.group(1)),))
        elif m := re.fullmatch(r"/api/recipes/(\d+)", path):
            self.store.execute("DELETE FROM recipes WHERE id = ?", (int(m.group(1)),))
        else:
            return self.json({"error": "Không tìm thấy"}, 404)
        self.json({"ok": True})


# --- dữ liệu mẫu ---
DEMO_ITEMS = {
    # tên: (giá gốc, biến động hằng ngày, xu hướng %/ngày)
    "Heart of Africa": (16_000_000, 0.05, 0.4),
    "Micro Reactor": (9_800_000, 0.08, 1.2),
    "Medical Ventilator": (9_200_000, 0.06, -0.3),
    "Armored Vehicle Battery": (7_300_000, 0.07, 0.8),
    "Laptop": (5_100_000, 0.05, 0.0),
    "High-Power Vacuum Cleaner": (4_200_000, 0.09, 0.6),
    "Radar Station UAV Platform": (3_300_000, 0.04, 0.1),
    "Portable Military Radar": (2_950_000, 0.06, -0.8),
    "Automated External Defibrillator": (2_800_000, 0.07, -1.0),
    "Eastern Suspension Bridge": (2_600_000, 0.03, 0.2),
}


def seed_demo(store, days=14):
    rng = random.Random(42)
    now = datetime.now().replace(second=0, microsecond=0)
    for name, (base, vol, trend) in DEMO_ITEMS.items():
        t = now - timedelta(days=days)
        while t < now - timedelta(hours=1):
            elapsed = (t - (now - timedelta(days=days))).total_seconds() / 86400
            # buổi sáng rẻ hơn, tối (19h-23h) đắt hơn do nhiều người chơi
            daily = 0.04 * (1 if 19 <= t.hour <= 23 else -1 if 5 <= t.hour <= 10 else 0)
            price = base * (1 + trend / 100 * elapsed) * (1 + daily + rng.gauss(0, vol))
            if rng.random() < 0.03:
                price *= rng.choice([0.35, 2.8])  # người treo giá troll / nhập nhầm
            store.add_price(name, round(price, -3), observed_at=t.isoformat(), source="demo")
            t += timedelta(minutes=rng.randint(90, 300))
    # vài mức giá mới nhất để thấy các tín hiệu khác nhau
    latest = {"Laptop": 0.9, "Portable Military Radar": 0.86, "Micro Reactor": 1.12, "Heart of Africa": 1.0}
    for name, factor in latest.items():
        base, _, trend = DEMO_ITEMS[name]
        store.add_price(name, round(base * (1 + trend / 100 * days) * factor, -3),
                        observed_at=now.isoformat(), source="demo")


DEMO_MODE = False
DB_PATH = None


class Server(ThreadingHTTPServer):
    # trên Windows SO_REUSEADDR cho phép 2 tiến trình cùng chiếm 1 cổng, nên tắt đi để phát hiện app đã chạy
    allow_reuse_address = os.name != "nt"


def main():
    global DEMO_MODE
    # console Windows mặc định không phải UTF-8, in tiếng Việt sẽ lỗi
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap =argparse.ArgumentParser(description="Theo dõi giá Sàn đấu giá Delta Force (Garena)")
    ap.add_argument("--demo", action="store_true", help="chạy với dữ liệu mẫu (demo.db, tạo mới mỗi lần)")
    ap.add_argument("--db", help="đường dẫn file dữ liệu (mặc định market.db)")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true", help="không tự mở trình duyệt")
    ap.add_argument("--no-sync", action="store_true", help="không tự lấy giá mới từ dfloadout.gg khi mở app")
    ap.add_argument("--host", default="127.0.0.1", help="địa chỉ lắng nghe (mặc định chỉ máy này)")
    ap.add_argument("--password", help="mật khẩu đăng nhập (hoặc biến môi trường DFMARKET_PASSWORD) — bắt buộc khi chạy trên mạng")
    args = ap.parse_args()
    Handler.password = args.password or os.environ.get("DFMARKET_PASSWORD") or None
    if args.host not in ("127.0.0.1", "localhost", "::1") and not Handler.password:
        print("Cho máy khác truy cập (--host) thì phải đặt mật khẩu: --password ... hoặc DFMARKET_PASSWORD=...")
        sys.exit(1)

    url = f"http://{'127.0.0.1' if args.host in ('0.0.0.0', '::') else args.host}:{args.port}"
    # mở cổng trước khi đụng tới dữ liệu: nếu app đã chạy ở cửa sổ khác thì chỉ mở lại trình duyệt
    try:
        server = Server((args.host, args.port), Handler)
    except OSError:
        print(f"Cổng {args.port} đang bận - có thể app đã chạy ở một cửa sổ khác.")
        print(f"Hãy tắt cửa sổ đó (Ctrl+C) rồi chạy lại, hoặc mở {url} để dùng tiếp.")
        print(f"Muốn chạy song song thì dùng cổng khác: py app.py --port {args.port + 1}")
        if not args.no_browser:
            webbrowser.open(url)
        sys.exit(1)

    DEMO_MODE = args.demo
    db = args.db or os.path.join(BASE, "demo.db" if args.demo else "market.db")
    if args.demo and os.path.exists(db):
        try:
            os.remove(db)
        except PermissionError:
            pass  # file đang bị chương trình khác giữ: xoá dữ liệu cũ bên trong thay vì xoá file
    Handler.store = Store(db)
    global DB_PATH
    DB_PATH = db
    import dfloadout  # sau khi đã có module "app" (xem cuối file)

    dfloadout.ensure_schema(Handler.store)  # bảng vật phẩm dfloadout / danh sách theo dõi, dashboard cần
    if args.demo:
        Handler.store.execute("DELETE FROM prices")
        Handler.store.execute("DELETE FROM items")
        seed_demo(Handler.store)
    else:
        try:
            backup_db(Handler.store, db)
        except OSError as e:  # đĩa đầy / không ghi được: vẫn chạy app, chỉ báo
            print(f"Không sao lưu được dữ liệu: {e}")
        Handler.sync = SyncRunner(Handler.store)
        if not args.no_sync:
            Handler.sync.start_if_stale()

            def keep_fresh():  # app mở cả ngày (vd lúc đi làm): giá cũ hơn 1 giờ thì tự cập nhật
                while True:
                    time.sleep(600)
                    Handler.sync.start_if_stale()
            threading.Thread(target=keep_fresh, daemon=True).start()

    print(f"Delta Force Market đang chạy: {url}  (dữ liệu: {db})")
    print("Nhấn Ctrl+C để tắt.")
    if not args.no_browser:
        threading.Timer(0.6, webbrowser.open, (url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    sys.modules.setdefault("app", sys.modules[__name__])  # để "import app" trong dfloadout dùng chung module này
    main()
