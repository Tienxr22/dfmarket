"""Xuất số liệu của app ra file JSON cho trang chỉ xem (trang tĩnh, không cần máy chủ).

    py static_export.py --db market.db --out _site_data

Dùng lại đúng các đường /api/... của app.py (cùng cách tính), với cài đặt đang lưu trong dữ liệu:
    <out>/main.json            các trang tổng quan, lệnh, giờ hành chính, thứ, chế tạo, cơ hội
    <out>/item-<id>.json       chi tiết từng vật phẩm (chỉ món có giá trong khung thời gian)
"""
import argparse
import json
import os
import sys
from datetime import datetime, timedelta

import app

PAGES = ["state", "analysis", "window", "favorites", "weekday", "recipes", "trades", "dashboard"]


class _Capture(app.Handler):
    """Gọi thẳng hàm xử lý GET của app, giữ lại kết quả thay vì gửi qua mạng."""

    def __init__(self, path):  # không mở kết nối mạng như BaseHTTPRequestHandler
        self.path = path
        self.result = None

    def json(self, obj, status=200):
        self.result = (status, obj)

    def send(self, status, data, ctype="application/json; charset=utf-8", extra=None):
        self.result = (status, data)


def get(path):
    h = _Capture(path)
    h._get()
    status, obj = h.result
    if status != 200:
        raise ValueError(f"{path}: {status} {obj}")
    return obj


def query_string(store):
    s = store.settings()
    fee = round(float(s["fee_pct"] or 0) + float(s["deposit_pct"] or 0), 2)
    return f"days={s['days']}&fee={fee}&min={s['min_samples']}"


def item_ids(store):
    days = float(store.settings()["days"])
    since = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
    rows = store.query("SELECT DISTINCT item_id FROM prices WHERE observed_at >= ?", (since,))
    return sorted(r["item_id"] for r in rows)


def export(db, out, log=print):
    store = app.Store(db)
    import dfloadout  # cần module "app" trước (xem cuối file)

    dfloadout.ensure_schema(store)
    app.Handler.store, app.Handler.sync = store, None
    os.makedirs(out, exist_ok=True)
    q = query_string(store)
    prices_at = store.query("SELECT MAX(observed_at) AS t FROM prices WHERE source = ?", (dfloadout.SOURCE,))[0]["t"]
    main = {"exported_at": datetime.now().isoformat(timespec="seconds"), "prices_at": prices_at, "query": q, "pages": {}}
    for page in PAGES:
        main["pages"][f"/api/{page}"] = get(f"/api/{page}?{q}" if page not in ("state", "favorites") else f"/api/{page}")
    ids = item_ids(store)
    main["item_ids"] = ids
    main["web_ops"] = {r["id"]: r["error"] for r in store.query("SELECT id, error FROM web_ops")}  # lệnh ghi từ web đã áp
    main["targets"] = app.target_options(store, float(store.settings()["days"]))  # đổi đạn đang bắn trên điện thoại
    for item_id in ids:
        with open(os.path.join(out, f"item-{item_id}.json"), "w", encoding="utf-8") as f:
            json.dump(get(f"/api/item/{item_id}?{q}"), f, ensure_ascii=False, separators=(",", ":"))
    with open(os.path.join(out, "main.json"), "w", encoding="utf-8") as f:
        json.dump(main, f, ensure_ascii=False, separators=(",", ":"))
    log(f"Đã xuất {len(PAGES)} trang + {len(ids)} vật phẩm vào {out}")
    return main


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Xuất số liệu cho trang chỉ xem")
    ap.add_argument("--db", default=os.path.join(app.BASE, "market.db"))
    ap.add_argument("--out", default=os.path.join(app.BASE, "_site_data"))
    args = ap.parse_args()
    export(args.db, args.out)


if __name__ == "__main__":
    main()
