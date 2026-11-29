"""Tách tên vật phẩm + giá từ kết quả OCR (ocr.ps1) của ảnh chụp Sàn đấu giá.

ocr.ps1 trả về 2 lượt đọc, mỗi lượt là danh sách dòng {text, words: [{text, x, y, w, h}]}:
  - lines:        ảnh gốc đã làm sạch -> dùng để lấy TÊN vật phẩm
  - number_lines: ảnh đã xoá dấu phẩy/chấm -> dùng để lấy GIÁ ("16 426 664"),
                  vì Windows OCR hay bỏ sót hẳn số có dấu phân cách như "16,426,664"
"""
import difflib
import re
import unicodedata
from statistics import median

import analysis

# Ký tự OCR hay đọc nhầm khi đọc chữ số
_DIGIT_FIX = str.maketrans({
    "o": "0", "O": "0", "D": "0", "Q": "0", "U": "0",
    "I": "1", "l": "1", "i": "1", "|": "1", "!": "1",
    "S": "5", "s": "5", "B": "8", "Z": "2", "z": "2", "g": "9",
})
_FULL_PRICE_RE = re.compile(r"^\d{1,3}(?:[.,]\d{3})+$")
_SUFFIX_PRICE_RE = re.compile(r"^\d+(?:[.,]\d+)?(?:k|m|b)$", re.IGNORECASE)
MIN_PRICE = 1000  # số trơn nhỏ hơn mức này thường là số lượng, cấp độ… chứ không phải giá


class Box:
    def __init__(self, text, x, y, w, h):
        self.text, self.x, self.y, self.w, self.h = text, x, y, w, h

    @property
    def right(self):
        return self.x + self.w

    @property
    def bottom(self):
        return self.y + self.h

    @property
    def cy(self):
        return self.y + self.h / 2

    @staticmethod
    def union(boxes, text):
        x, y = min(b.x for b in boxes), min(b.y for b in boxes)
        r, btm = max(b.right for b in boxes), max(b.bottom for b in boxes)
        return Box(text, x, y, r - x, btm - y)


def _strip_edges(t):
    return t.strip("()[]{}:;\"'`*~_")


def _as_group(text):
    """Một từ có thể là một nhóm chữ số không? Trả về (chữ số, số ký tự là chữ số thật) hoặc None."""
    t = _strip_edges(text)
    if not t or len(t) > 4:
        return None
    fixed = t.translate(_DIGIT_FIX)
    if not fixed.isdigit():
        return None
    return fixed, sum(c.isdigit() for c in t)


def _price_runs(words):
    """Tìm các giá trong một dòng. words: danh sách Box đã sắp theo x.

    Trả về danh sách (Box giá, giá trị, nghi_ngờ, các chỉ số từ đã dùng).
    """
    out = []
    i = 0
    while i < len(words):
        t = _strip_edges(words[i].text)
        # giá viết liền: "16,426,664" hoặc "16.4M"
        # hoặc số dài không dấu ngăn cách: "16426664", "04357158" (biểu tượng tiền bị đọc thành 0)
        if _FULL_PRICE_RE.match(t) or _SUFFIX_PRICE_RE.match(t) or (t.isdigit() and len(t) >= 5):
            value = analysis.parse_price(t)
            if value >= 100:
                out.append((words[i], value, False, {i}))
            i += 1
            continue
        # giá bị tách thành nhiều nhóm: "16 426 664", "IO 258 809", "2650 ooo"
        g = _as_group(words[i].text)
        if not g:
            i += 1
            continue
        digits, real = g[0], g[1]
        total_chars = len(g[0])
        used = [i]
        j = i + 1
        while j < len(words):
            prev, cur = words[j - 1], words[j]
            if cur.x - prev.right > 0.9 * max(prev.h, cur.h):
                break
            g2 = _as_group(cur.text)
            if not g2 or len(g2[0]) != 3:
                break
            digits += g2[0]
            real += g2[1]
            total_chars += 3
            used.append(j)
            j += 1
        suspicious = False
        if j < len(words):
            nxt = _strip_edges(words[j].text)
            near = words[j].x - words[j - 1].right <= 0.9 * max(words[j].h, words[j - 1].h)
            # ngay sau là một nhóm 3 ký tự nhiều chữ số nhưng không đọc được ("n58") -> giá có thể bị cụt
            if near and len(nxt) == 3 and sum(c.isdigit() for c in nxt) >= 2:
                suspicious = True
        value = int(digits)
        if real * 2 >= total_chars and real >= 3 and value >= (MIN_PRICE if len(used) == 1 else 100):
            box = Box.union([words[k] for k in used], " ".join(words[k].text for k in used))
            out.append((box, value, suspicious, set(used)))
            i = j
        else:
            i += 1
    return out


def _words(line):
    ws = [Box(w["text"], float(w["x"]), float(w["y"]), float(w["w"]), float(w["h"])) for w in line.get("words", [])]
    return sorted(ws, key=lambda b: b.x)


def _name_segments(words, skip):
    """Gom các từ còn lại thành cụm tên, tách khi có khoảng trống lớn."""
    segs, cur = [], []
    for k, w in enumerate(words):
        if k in skip:
            if cur:
                segs.append(cur)
            cur = []
            continue
        if cur and w.x - cur[-1].right > 1.5 * max(w.h, cur[-1].h):
            segs.append(cur)
            cur = []
        cur.append(w)
    if cur:
        segs.append(cur)
    out = []
    for seg in segs:
        # bỏ ký tự lẻ ở đầu/cuối cụm (biểu tượng tiền tệ hay bị đọc thành "e", "0", "@")
        while seg and len(_strip_edges(seg[0].text)) <= 1:
            seg = seg[1:]
        while seg and len(_strip_edges(seg[-1].text)) <= 1:
            seg = seg[:-1]
        text = " ".join(w.text for w in seg).strip(" -:|")
        if sum(c.isalpha() for c in text) >= 2:
            out.append(Box.union(seg, text))
    return out


def normalize(s):
    s = unicodedata.normalize("NFD", str(s).replace("đ", "d").replace("Đ", "D"))
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


def match_known(name, known):
    """Tìm tên vật phẩm đã có gần giống nhất (OCR tiếng Anh làm mất dấu tiếng Việt, đọc nhầm vài chữ)."""
    target = normalize(name)
    best, best_score = None, 0.0
    for k in known:
        score = difflib.SequenceMatcher(None, target, normalize(k)).ratio()
        if score > best_score:
            best, best_score = k, score
    return (best, best_score) if best_score >= 0.82 else (None, best_score)


def _same_row(a, b):
    return abs(a.cy - b.cy) <= 0.6 * max(a.h, b.h)


def _overlap_x(a, b):
    return min(a.right, b.right) - max(a.x, b.x)


def extract(ocr, known_names=()):
    """Trả về danh sách {name, price, raw_name, matched, uncertain} theo thứ tự trên màn hình."""
    names, prices = [], []
    for line in ocr.get("lines", []):
        ws = _words(line)
        runs = _price_runs(ws)
        used = set().union(*(r[3] for r in runs)) if runs else set()
        prices.extend((r[0], r[1], r[2], "text") for r in runs)
        names.extend(_name_segments(ws, used))

    # giá từ lượt đọc số: bổ sung những giá lượt đầu bỏ sót
    for line in ocr.get("number_lines", []):
        for box, value, suspicious, _ in _price_runs(_words(line)):
            dup = next((k for k, p in enumerate(prices)
                        if _same_row(p[0], box) and _overlap_x(p[0], box) > 0), None)
            if dup is None:
                prices.append((box, value, suspicious, "numbers"))
            elif prices[dup][2] and not suspicious:
                prices[dup] = (box, value, suspicious, "numbers")

    # chữ của ô giá không được coi là tên
    names = [n for n in names if not any(_same_row(n, p[0]) and _overlap_x(n, p[0]) > 0 for p in prices)]

    prices.sort(key=lambda p: (round(p[0].cy), p[0].x))
    rows = []
    paired_in_row = []  # các giá đã ghép được tên cùng hàng
    for box, value, suspicious, _ in prices:
        prev_right = max((p.right for p in paired_in_row if _same_row(p, box) and p.right <= box.x), default=None)
        left = [n for n in names if _same_row(n, box) and n.right <= box.x + 2
                and (prev_right is None or n.x >= prev_right)]
        chosen = None
        if left:
            known_hits = [n for n in left if match_known(n.text, known_names)[0]]
            chosen = min(known_hits or left, key=lambda n: n.x)  # cột tên thường nằm ngoài cùng bên trái
            paired_in_row.append(box)
        elif not any(_same_row(p, box) for p in paired_in_row):
            # bố cục dạng thẻ: tên nằm ngay phía trên giá
            above = [n for n in names if n.bottom <= box.y + 0.3 * box.h and box.y - n.bottom <= 3 * max(n.h, box.h)
                     and (_overlap_x(n, box) > 0 or abs((n.x + n.w / 2) - (box.x + box.w / 2)) < max(n.w, box.w))]
            if above:
                chosen = min(above, key=lambda n: (box.y - n.bottom, abs(n.x - box.x)))
        elif paired_in_row:
            continue  # cột số khác trong một hàng đã có giá (giá trung bình, số lượng…)

        raw = chosen.text if chosen else ""
        known, _ = match_known(raw, known_names) if raw else (None, 0)
        rows.append({
            "name": known or raw,
            "raw_name": raw,
            "matched": bool(known),
            "price": value,
            "uncertain": suspicious or not raw,
        })

    seen, unique = set(), []
    for r in rows:
        key = (normalize(r["name"]), r["price"])
        if key not in seen:
            seen.add(key)
            unique.append(r)
    return unique
