"""Công thức chế tạo Black Site có sẵn trên yunmaku.com.

Đây là dữ liệu server Trung Quốc nhưng dùng chung mã vật phẩm với game (vd 11050005001 = Giáp Tinh Anh), nên ghép được với
tên tiếng Việt trên chợ dfloadout.gg. Trang nhúng sẵn dữ liệu dạng JSON (window.CRAFTING_CONFIG.initialRecipes), 50 công
thức mỗi trang. Tên tiếng Anh lấy từ data/ten-tieng-anh.json (df-ops-companion.pages.dev, cũng theo mã game).
"""
import json
import os
import re
import time
import urllib.request
from datetime import datetime

SOURCE = "https://www.yunmaku.com/crafting"
HERE = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(HERE, "data", "cong-thuc-web.json")
EN_FILE = os.path.join(HERE, "data", "ten-tieng-anh.json")
# xưởng trên web -> xưởng trong app
PLACE_TO_WORKSHOP = {"workbench": "ammo", "armory": "armor", "pharmacy": "med", "tech": "gear"}

_RECIPES_RE = re.compile(r"initialRecipes:\s*(\[.*?\]),\s*\n\s*initialPagination", re.S)
_PAGES_RE = re.compile(r"totalPages:\s*(\d+)")
_FETCHED_RE = re.compile(r'fetchedAt:\s*"([^"]*)"')


def _game_id(object_id):
    """'11050005001-1' -> '11050005001'"""
    return str(object_id or "").split("-")[0] or None


def parse_page(page):
    """Đọc một trang công thức. Trả về (danh sách công thức đã chuẩn hoá, tổng số trang, lúc web cập nhật)."""
    m = _RECIPES_RE.search(page)
    if not m:
        raise ValueError("Không thấy dữ liệu công thức trên trang — có thể yunmaku.com đã đổi giao diện")
    out = []
    for r in json.loads(m.group(1)):
        level = int(r.get("requiredLevel") or 1)
        durations = {int(lv): int(d["duration_seconds"]) // 60 for lv, d in (r.get("durationsByLevel") or {}).items()
                     if d.get("duration_seconds")}
        if not durations and r.get("durationSeconds"):
            durations = {level: int(r["durationSeconds"]) // 60}
        out.append({
            "key": r["id"],
            "workshop": PLACE_TO_WORKSHOP.get(r.get("place")),
            "place_cn": r.get("placeCn"),
            "required_level": level,
            "durations": {str(k): v for k, v in sorted(durations.items())},  # cấp xưởng -> phút
            "output": {"id": _game_id(r["output"].get("objectId")), "cn": r["output"].get("name"),
                       "category": r["output"].get("category")},
            "qty": int(r.get("perCount") or 1),
            "materials": [{"id": _game_id(x.get("objectId")), "cn": x.get("name"), "qty": int(x.get("requiredCount") or 1),
                           "cn_price": x.get("unitPrice")} for x in r.get("materials") or []],
        })
    pages = _PAGES_RE.search(page)
    fetched = _FETCHED_RE.search(page)
    return out, int(pages.group(1)) if pages else 1, fetched.group(1) if fetched else None


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) DeltaForceMarket"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8")


def fetch_all(get=_get, delay=1.0):
    """Tải mọi trang công thức. Trả về (danh sách công thức, lúc web cập nhật)."""
    recipes, page_no, pages, fetched = {}, 1, 1, None
    while page_no <= pages:
        if page_no > 1:
            time.sleep(delay)
        items, pages, fetched = parse_page(get(f"{SOURCE}?sort=estimated_profit&order=desc&p={page_no}"))
        for r in items:
            recipes.setdefault(r["key"], r)
        page_no += 1
    return list(recipes.values()), fetched


def load():
    """Công thức đã lưu: {"source", "fetched_at", "saved_at", "recipes"} hoặc None."""
    if not os.path.exists(DATA_FILE):
        return None
    with open(DATA_FILE, encoding="utf-8") as f:
        return json.load(f)


def save(recipes, fetched_at=None):
    os.makedirs(os.path.dirname(DATA_FILE), exist_ok=True)
    data = {"source": SOURCE, "fetched_at": fetched_at, "saved_at": datetime.now().isoformat(timespec="seconds"),
            "recipes": recipes}
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    return data


def english_names():
    """mã game -> tên tiếng Anh"""
    if not os.path.exists(EN_FILE):
        return {}
    with open(EN_FILE, encoding="utf-8") as f:
        return {k: v.get("en") for k, v in json.load(f).items()}
