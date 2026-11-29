"""Nhập một lần mọi công thức chế tạo có trên web (yunmaku.com) vào dữ liệu.

    py nhap_cong_thuc.py                 nhập vào market.db, xưởng Lv.3
    py nhap_cong_thuc.py --level 2 --db duong/dan/market.db

Nguyên liệu không bán trên chợ VN (Fuel, Premium Fuel, Intermediate Ammo Production Part, Titanium Alloy, Ceramic Armor...)
tính theo cách đổi ở Quân Nhu (data/doi-quan-nhu.json) với giá chợ của đồ đem đổi; giá này tự cập nhật mỗi lần lấy giá.
Công thức đã có cùng thành phẩm được thay bằng bản web (giữ nguyên yêu thích).
"""
import argparse
import os
import sys

import app


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Nhập mọi công thức chế tạo từ web")
    ap.add_argument("--db", default=os.path.join(app.BASE, "market.db"))
    ap.add_argument("--level", type=int, default=3, help="cấp xưởng (mặc định 3)")
    args = ap.parse_args()
    store = app.Store(args.db)
    import dfloadout  # bảng ext_items (mã game) cần cho việc ghép tên

    dfloadout.ensure_schema(store)
    res = app.import_all_web_recipes(store, args.level)
    for name, why in res["skipped"]:
        print(f"  bỏ qua {name}: {why}")
    print(f"Giờ có {len(store.recipes())} công thức.")


if __name__ == "__main__":
    main()
