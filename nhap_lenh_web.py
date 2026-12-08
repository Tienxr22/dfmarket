"""Áp các thao tác "Lệnh của tôi" ghi từ trang web (đã giải mã ra JSON) vào dữ liệu. Dùng trong workflow GitHub:

    python3 nhap_lenh_web.py --db market.db <thư mục JSON>

Mỗi file là một thao tác {"id", "ts", "kind": "add" | "sell" | "delete", "uid", ...}. Thao tác đã áp thì bỏ qua.
"""
import argparse
import json
import os
import sys

import app


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default="market.db")
    ap.add_argument("folder")
    args = ap.parse_args()
    ops = []
    for name in sorted(os.listdir(args.folder)):
        if name.endswith(".json"):
            try:
                with open(os.path.join(args.folder, name), encoding="utf-8") as f:
                    ops.append(json.load(f))
            except (OSError, ValueError) as e:
                print(f"Bỏ qua {name}: {e}", file=sys.stderr)
    ok, bad = app.Store(args.db).apply_web_ops(ops)
    print(f"Lệnh từ web: {len(ops)} thao tác, áp mới {ok}" + (f", {bad} lỗi" if bad else "") + ".")


if __name__ == "__main__":
    main()
