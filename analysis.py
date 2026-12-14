"""Phân tích giá Sàn đấu giá: đọc giá, lọc giá ảo, tính các mốc giá và tín hiệu mua/bán."""
import math
import re
from datetime import datetime, timedelta
from statistics import mean, median, pstdev

_SUFFIX = {
    "k": 1e3,
    "m": 1e6, "tr": 1e6, "triệu": 1e6, "trieu": 1e6,
    "b": 1e9, "tỷ": 1e9, "ty": 1e9,
}
_PRICE_RE = re.compile(r"^([\d.,]+)(k|m|tr|triệu|trieu|b|tỷ|ty)?$")


def parse_price(text):
    """Đọc giá kiểu "1.234.567", "1,234,567", "850k", "1.5m", "2tr" thành số nguyên.

    Không có hậu tố thì dấu . và , đều là dấu phân cách hàng nghìn (giá trong game luôn là số nguyên).
    Có hậu tố (k/m/tr/b) thì dấu . hoặc , là dấu thập phân.
    """
    if isinstance(text, (int, float)) and not isinstance(text, bool):
        value = float(text)
    else:
        s = str(text).strip().lower().replace(" ", "").replace(" ", "")
        m = _PRICE_RE.match(s)
        if not m:
            raise ValueError(f"Giá không hợp lệ: {text!r}")
        num, suffix = m.groups()
        try:
            if suffix:
                value = float(num.replace(",", ".")) * _SUFFIX[suffix]
            else:
                value = float(num.replace(".", "").replace(",", ""))
        except ValueError:
            raise ValueError(f"Giá không hợp lệ: {text!r}") from None
    value = round(value)
    if value <= 0:
        raise ValueError(f"Giá phải lớn hơn 0: {text!r}")
    return int(value)


def percentile(sorted_vals, p):
    """Phân vị p (0..1) có nội suy tuyến tính trên danh sách đã sắp xếp."""
    if not sorted_vals:
        return None
    k = (len(sorted_vals) - 1) * p
    lo, hi = math.floor(k), math.ceil(k)
    if lo == hi:
        return sorted_vals[lo]
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (k - lo)


def outlier_flags(prices, threshold=3.5):
    """Đánh dấu giá ảo (người treo giá troll quá cao/quá thấp) bằng modified z-score dựa trên MAD.

    Cần ít nhất 5 mẫu mới lọc, ít hơn thì coi tất cả là hợp lệ.
    """
    if len(prices) < 5:
        return [False] * len(prices)
    med = median(prices)
    mad = median(abs(p - med) for p in prices)
    if mad == 0:
        return [False] * len(prices)
    return [abs(p - med) / (1.4826 * mad) > threshold for p in prices]


def _trend_pct_per_day(points, ref):
    """Độ dốc hồi quy tuyến tính của giá theo thời gian, quy ra % mỗi ngày so với giá tham chiếu."""
    t0 = points[0][0]
    xs = [(t - t0).total_seconds() / 86400 for t, _ in points]
    ys = [p for _, p in points]
    if xs[-1] - xs[0] < 0.25:  # dưới 6 tiếng thì chưa đủ để nói về xu hướng
        return None
    mx, my = mean(xs), mean(ys)
    var = sum((x - mx) ** 2 for x in xs)
    if var == 0:
        return None
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / var
    return slope / ref * 100


def _hour_profile(points):
    """Giá trung vị theo từng giờ trong ngày (chỉ giờ có từ 2 mẫu trở lên)."""
    by_hour = {}
    for t, p in points:
        by_hour.setdefault(t.hour, []).append(p)
    return {h: median(v) for h, v in sorted(by_hour.items()) if len(v) >= 2}


def backtest(points, fee_rate, buy_level, horizon_hours=24):
    """Thử lại trên lịch sử: mỗi lần giá rơi xuống <= buy_level thì "mua" ở giá đó, rồi xem horizon_hours sau.

    points: (thời điểm, giá) đã bỏ giá ảo, sắp theo thời gian. Giá là giá rao thấp nhất, nên:
      - mua ở giá đó là làm được ngay (mua của người đang rao rẻ nhất);
      - bán thì phải rao ngang giá rẻ nhất lúc đó mới chắc có người mua.
    Trả về:
      trades      số lần có cơ hội mua (có đủ dữ liệu horizon_hours phía sau)
      win_rate    tỉ lệ lần mà trong horizon_hours có lúc bán được lời sau phí
      hold_ret    lãi/lỗ trung vị (%) nếu cứ giữ đúng horizon_hours rồi bán
      best_ret    lãi trung vị (%) nếu bán đúng lúc giá cao nhất trong horizon_hours (lạc quan)
      hours_to_profit  số giờ trung vị tới lúc bán được lời (trong các lần thắng)
    """
    horizon = horizon_hours * 3600
    end = points[-1][0] if points else None
    trades = wins = 0
    hold, best, waits = [], [], []
    for i, (t, p) in enumerate(points):
        if p > buy_level or (end - t).total_seconds() < horizon:
            continue
        future = []
        for ft, fp in points[i + 1:]:
            if (ft - t).total_seconds() > horizon:
                break
            future.append((ft, fp))
        if not future:
            continue
        trades += 1
        net = [(ft, fp * (1 - fee_rate)) for ft, fp in future]
        hold.append(net[-1][1] / p - 1)
        best.append(max(n for _, n in net) / p - 1)
        first_win = next((ft for ft, n in net if n > p), None)
        if first_win:
            wins += 1
            waits.append((first_win - t).total_seconds() / 3600)
    if not trades:
        return {"trades": 0}
    return {
        "trades": trades,
        "win_rate": round(wins / trades * 100),
        "hold_ret": round(median(hold) * 100, 1),
        "best_ret": round(median(best) * 100, 1),
        "hours_to_profit": round(median(waits), 1) if waits else None,
    }


def hourly_prices(points):
    """{(ngày, giờ): giá ghi đầu tiên trong giờ đó}."""
    first = {}
    for t, p in sorted(points):
        first.setdefault((t.date(), t.hour), p)
    return first


def hour_pair_trades(first, fee_rate, buy_hour, sell_hour, days=None):
    """Lãi/lỗ (tỉ lệ) từng ngày nếu mua lúc buy_hour rồi bán lúc sell_hour kế tiếp (cùng ngày, hoặc hôm sau
    nếu sell_hour <= buy_hour). first: kết quả hourly_prices(). days: chỉ tính những ngày mua này."""
    out = []
    for (d, h), p in first.items():
        if h != buy_hour or (days is not None and d not in days):
            continue
        sell_day = d if sell_hour > buy_hour else d + timedelta(days=1)
        s = first.get((sell_day, sell_hour))
        if s is not None:
            out.append(s * (1 - fee_rate) / p - 1)
    return out


def best_hours(points, fee_rate, min_days=4, days=None):
    """Cặp giờ mua -> bán (trong vòng 24h) cho lãi trung vị cao nhất sau phí, trên các ngày đã có.

    Trả về None khi chưa đủ dữ liệu. Thử 24x23 cặp giờ trên vài ngày dễ "trúng may", nên người dùng nên xem
    thêm tỉ lệ ngày lời (win_rate) và số ngày (days) trước khi tin.
    """
    best = None
    first = hourly_prices(points)
    for b in range(24):
        for s in range(24):
            if s == b:
                continue
            r = hour_pair_trades(first, fee_rate, b, s, days)
            if len(r) < min_days:
                continue
            cand = (median(r), sum(x > 0 for x in r) / len(r), b, s, len(r))
            if best is None or cand[:2] > best[:2]:
                best = cand
    if not best:
        return None
    med, win, b, s, n = best
    # nhịp chung của chợ đạn: rẻ lúc rạng sáng, đắt buổi tối/nửa đêm. Kiểm tra chéo (chọn giờ bằng 4 ngày đầu,
    # thử trên 3 ngày sau) cho thấy cặp giờ theo nhịp này giữ lãi tốt hơn hẳn các cặp giờ "lạ".
    rhythm = 4 <= b <= 7 and (s >= 19 or s <= 2)
    if med >= 0.05 and win >= 0.8 and n >= 5 and rhythm:
        confidence = "high"
    elif med >= 0.02 and win >= 0.7:  # lãi mỏng hơn 2% thì không đáng công (giá còn nhảy theo từng lượt)
        confidence = "medium"
    else:
        confidence = "low"
    def at(hour):
        return median([p for (_, h), p in first.items() if h == hour])

    return {"buy_hour": b, "sell_hour": s, "next_day": s <= b, "ret": round(med * 100, 1),
            "win_rate": round(win * 100), "days": n, "rhythm": rhythm, "confidence": confidence,
            "buy_price": round(at(b)), "sell_price": round(at(s))}


def hour_grid(points, max_days=60):
    """Bảng giá từng giờ gọn cho trang tự tính: {"d0": ngày đầu, "n": số ngày, "p": "giá,giá,,giá..."} — 24 ô mỗi ngày
    (giá ghi đầu tiên trong giờ đó, ô trống = không có giá), chỉ max_days ngày gần nhất."""
    first = hourly_prices(points)
    if not first:
        return None
    last = max(d for d, _ in first)
    d0 = max(min(d for d, _ in first), last - timedelta(days=max_days - 1))
    n = (last - d0).days + 1
    cells = []
    for i in range(n):
        d = d0 + timedelta(days=i)
        cells += [str(round(first[(d, h)])) if (d, h) in first else "" for h in range(24)]
    return {"d0": d0.isoformat(), "n": n, "p": ",".join(cells)}


def cheapest_to_priciest(points, fee_rate):
    """Trả lời: "mua vào giờ rẻ nhất rồi bán vào giờ đắt nhất thì có lãi không?"

    Giờ rẻ nhất / đắt nhất = giờ có giá trung vị thấp nhất / cao nhất (theo hồ sơ giá theo giờ).
    Thử lại từng ngày: mua ở giá thật lúc giờ rẻ nhất, bán ở giá thật lúc giờ đắt nhất kế tiếp (cùng ngày,
    hoặc hôm sau nếu giờ đắt nhất đến trước), trừ phí. points: (thời điểm, giá) đã bỏ giá ảo.
    """
    prof = _hour_profile(points)
    if len(prof) < 3:
        return None
    b, s = min(prof, key=prof.get), max(prof, key=prof.get)
    if b == s:
        return None
    first = hourly_prices(points)
    trades = []
    for (d, h), p in sorted(first.items()):
        if h != b:
            continue
        sell_day = d if s > b else d + timedelta(days=1)
        sp = first.get((sell_day, s))
        if sp is not None:
            net = sp * (1 - fee_rate)
            trades.append({"date": d.isoformat(), "sell_date": sell_day.isoformat(), "buy": p, "sell": sp,
                           "profit": round(net - p), "ret": round((net / p - 1) * 100, 1)})
    typical_buy, typical_sell = prof[b], prof[s]
    out = {"buy_hour": b, "sell_hour": s, "next_day": s <= b,
           "typical_buy": round(typical_buy), "typical_sell": round(typical_sell),
           "typical_profit": round(typical_sell * (1 - fee_rate) - typical_buy),
           "typical_ret": round((typical_sell * (1 - fee_rate) / typical_buy - 1) * 100, 1),
           "days": len(trades), "trades": trades}
    if not trades:
        out["verdict"] = "unknown"
        return out
    rets = [t["ret"] for t in trades]
    win = sum(r > 0 for r in rets) / len(rets) * 100
    med = median(rets)
    out.update(win_rate=round(win), median_ret=round(med, 1),
               avg_profit=round(mean(t["profit"] for t in trades)),
               worst_ret=min(rets), best_ret=max(rets))
    # có lãi: đa số ngày lời và lãi trung vị đủ bù rủi ro; lỗ: trung vị âm hoặc đa số ngày lỗ
    if len(trades) < 3:
        out["verdict"] = "unknown"
    elif med >= 2 and win >= 60:
        out["verdict"] = "profit"
    elif med < 0 or win < 40:
        out["verdict"] = "loss"
    else:
        out["verdict"] = "thin"
    return out


def _half(hour):
    """Buổi trong ngày như biểu đồ của dfloadout: 0 = 01h–13h, 1 = 13h–01h."""
    return 0 if 1 <= hour < 13 else 1


def _peaks_after(points, horizon_hours=24, keep=None):
    """[(lúc t, giá lúc t, giá rao thấp nhất cao nhất trong horizon_hours sau t)] cho mỗi lúc có đủ dữ liệu phía sau.
    keep(t, p): chỉ lấy những lúc thoả điều kiện (vd giờ mua được, giá đang rẻ)."""
    points = sorted(points)
    if not points:
        return []
    end, horizon = points[-1][0], horizon_hours * 3600
    out = []
    for i, (t, p) in enumerate(points):
        if (end - t).total_seconds() < horizon:
            break
        if keep is not None and not keep(t, p):
            continue
        peak = None
        for ft, fp in points[i + 1:]:
            if (ft - t).total_seconds() > horizon:
                break
            peak = fp if peak is None else max(peak, fp)
        if peak is not None:
            out.append((t, p, peak))
    return out


# Treo 24h: lịch sử cùng thứ + cùng buổi tính đủ, các lúc khác chỉ 15%; tuần càng cũ càng nhẹ (nửa đời 7 ngày).
# Thử lại trên 86 loại đạn, 30 ngày (11–12/2026): gộp mọi ngày đoán bán được 82% nhưng thực tế 69%;
# xét thứ + buổi + tuần gần đây: đoán 82%, thực tế 87%.
SAME_SLOT_W, OTHER_SLOT_W, HALF_LIFE_DAYS = 1.0, 0.15, 7


def _slot_of(t):
    """(thứ, buổi) của lúc t; 0h–1h thuộc buổi tối hôm trước."""
    return (t - timedelta(hours=1)).weekday(), _half(t.hour)


def _slot_weights(samples, wd, half, end):
    return [(SAME_SLOT_W if _slot_of(t) == (wd, half) else OTHER_SLOT_W)
            * 0.5 ** ((end - t).total_seconds() / 86400 / HALF_LIFE_DAYS) for t, *_ in samples]


def _slots():
    return [(wd, half) for wd in range(7) for half in (0, 1)]


def list_24h(points, fee_rate, deposit_rate=0.03, buy_hours=None, horizon_hours=24, safe_fill=80, max_buy=None, when=None):
    """Mua xong treo bán ngay, để 24 giờ: treo cao hơn giá mua bao nhiêu %, khả năng bán được, rủi ro.

    Bán được nếu trong 24 giờ sau lúc mua, giá rao thấp nhất trên chợ có lúc VƯỢT giá treo (mọi lệnh rẻ hơn hoặc bằng
    đã bị mua hết — chỉ chạm bằng thì chưa chắc tới lượt lệnh của bạn). Thử lại trên mọi lần có thể mua (giờ trong
    buy_hours, giá ≤ max_buy) có đủ 24 giờ dữ liệu phía sau. Giá đạn có nhịp theo tuần (tối cuối tuần đắt, sáng thứ 3–5
    rẻ) nên khả năng bán được tính riêng cho từng thứ + buổi lúc treo: by_slot["<thứ 0–6>-<buổi 0/1>"]; các trường
    ở ngoài là cho lúc `when` (mặc định: bây giờ).
    Không bán được: tính thận trọng là mất tiền cọc (deposit_rate x giá treo) và vẫn giữ món đó.
    fee_rate: tổng phần bị trừ khi bán được (phí + cọc).
    """
    keep = lambda t, p: (buy_hours is None or t.hour in buy_hours) and (max_buy is None or p <= max_buy)
    samples = [(t, pk / p) for t, p, pk in _peaks_after(points, horizon_hours, keep)]
    if len(samples) < 5:
        return None
    end = max(t for t, _ in points)
    ratios = [r for _, r in samples]
    breakeven = 1 / (1 - fee_rate)
    grid = sorted({round(1 + k / 200, 3) for k in range(0, 401)} | {round(r, 3) for r in ratios})
    grid = [m for m in grid if breakeven < m < max(ratios)]

    def solve(wd, half):
        w = _slot_weights(samples, wd, half, end)
        tot = sum(w)

        def at(markup):  # markup: 1.10 = treo cao hơn giá mua 10%
            fill = sum(wi for wi, r in zip(w, ratios) if r > markup) / tot
            win = markup * (1 - fee_rate) - 1          # lời / giá mua nếu bán được
            expected = fill * win - (1 - fill) * deposit_rate * markup
            return {"markup_pct": round((markup - 1) * 100, 1), "fill_pct": round(fill * 100),
                    "risk_pct": round((1 - fill) * 100), "profit_pct": round(win * 100, 1),
                    "expected_pct": round(expected * 100, 1), "_m": markup}

        cands = [at(m) for m in grid]
        best = max(cands, key=lambda c: c["expected_pct"]) if cands else None
        # mức "chắc ăn" chỉ cần khi mức tốt nhất bán được dưới safe_fill%: treo cao nhất mà vẫn bán được ≥ safe_fill%
        safe = None if not best or best["fill_pct"] >= safe_fill else max(
            (c for c in cands if c["fill_pct"] >= safe_fill), key=lambda c: c["_m"], default=None)
        for c in (best, safe):
            if c:
                c.pop("_m", None)
        # khả năng bán được ngay ở mức vừa đủ hoà vốn: thấp nghĩa là lúc này khó lướt kiểu treo 24h
        return {"best": best, "safe": safe, "max_fill_profitable": round(at(breakeven)["fill_pct"])}

    when = when or datetime.now()
    by_slot = {f"{wd}-{half}": solve(wd, half) for wd, half in _slots()}
    return {"samples": len(samples), "breakeven_markup_pct": round((breakeven - 1) * 100, 1),
            **by_slot["%d-%d" % _slot_of(when)], "by_slot": by_slot}


def sell_24h(points, fee_rate, deposit_rate=0.03, horizon_hours=24, safe_fill=80, when=None):
    """Hàng có sẵn (vd đạn vừa chế xong) treo bán ngay, để 24 giờ: treo cao hơn giá chợ lúc treo bao nhiêu %.

    Tính theo tỉ lệ so với giá lúc treo (không theo giá tuyệt đối của 90 ngày — giá đã xuống thì giá cũ cao không làm
    ảo khả năng bán). Bán được nếu trong 24 giờ sau, giá rao thấp nhất có lúc VƯỢT giá treo. Khả năng bán được tính
    riêng cho từng thứ + buổi lúc treo (by_slot), ưu tiên tuần gần đây. Không bán được: mất cọc, giữ hàng rồi bán ở
    giá thường. markup "m": giá treo = giá chợ lúc treo × m; "price" = giá treo nếu treo theo giá chợ mới nhất.
    """
    samples = [(t, pk / p, p) for t, p, pk in _peaks_after(points, horizon_hours)]
    if len(samples) < 5:
        return None
    pts = sorted(points)
    end, ref = pts[-1][0], pts[-1][1]
    normal = median(p for _, p in pts)
    ratios = [r for _, r, _ in samples]
    grid = sorted({round(0.85 + k / 200, 3) for k in range(0, 151)} | {round(r, 3) for r in ratios})
    grid = [m for m in grid if m < max(ratios)] or [1.0]

    def solve(wd, half):
        w = _slot_weights(samples, wd, half, end)
        tot = sum(w)

        def at(m):
            fill = sum(wi for wi, r in zip(w, ratios) if r > m) / tot
            sold = m * (1 - fee_rate)  # nhận về / giá lúc treo, nếu bán được
            expected = fill * sold + (1 - fill) * (normal / ref * (1 - fee_rate) - deposit_rate * m)
            return {"m": round(m, 4), "price": round(ref * m), "markup_pct": round((m - 1) * 100, 1),
                    "fill_pct": round(fill * 100), "risk_pct": round((1 - fill) * 100),
                    "net": round(ref * sold, 1), "expected": round(ref * expected, 1)}

        cands = [at(m) for m in grid]
        best = max(cands, key=lambda c: (c["expected"], -c["m"]))
        # mức "chắc bay": cao nhất mà vẫn bán được ≥ safe_fill% (chỉ cần khi mức tốt nhất bán được ít hơn)
        safe = None if best["fill_pct"] >= safe_fill else max(
            (c for c in cands if c["fill_pct"] >= safe_fill), key=lambda c: c["m"], default=None)
        return {"best": best, "safe": safe}

    when = when or datetime.now()
    by_slot = {f"{wd}-{half}": solve(wd, half) for wd, half in _slots()}
    return {"samples": len(samples), "normal": round(normal), "normal_net": round(normal * (1 - fee_rate), 1),
            "ref": ref, **by_slot["%d-%d" % _slot_of(when)], "by_slot": by_slot}


def weekly_flip(points, fee_rate, max_hold_halves=13, min_weeks=3, top=3):
    """Mua tích trữ theo tuần: mua vào buổi nào (thứ + sáng 01–13h / chiều tối 13–01h), giữ rồi bán vào buổi nào trong
    6,5 ngày sau thì lời nhất. Giá đạn có nhịp tuần (tối cuối tuần đắt, sáng thứ 3–5 rẻ) nên mua giữa tuần bán cuối tuần
    có thể lời dù trong 24 giờ không lời.

    Mỗi buổi lấy giá thường gặp = trung vị các giờ có giá trong buổi (cần ≥ 4 giờ). Thử lại trên từng tuần: mua ở giá
    thường gặp buổi mua, bán ở giá thường gặp buổi bán (đã trừ phí + cọc fee_rate) — không giả định mua đúng đáy / bán đúng
    đỉnh. Trả về các cặp lời trung vị cao nhất (cần ≥ min_weeks tuần), giá thường gặp gần đây (4 lần gần nhất) của từng buổi.
    """
    halves, by_wd_hour = {}, {}
    for (d, h), p in hourly_prices(points).items():
        day = (datetime(d.year, d.month, d.day, h) - timedelta(hours=1)).date()
        halves.setdefault((day, _half(h)), []).append(p)
        by_wd_hour.setdefault((day.weekday(), h), []).append(p)  # giá từng giờ theo thứ (0h–1h tính cho tối hôm trước)
    typical = {k: median(v) for k, v in halves.items() if len(v) >= 4}
    if len(typical) < 14:
        return None
    day0 = min(day for day, _ in typical)
    idx = {(day - day0).days * 2 + half: p for (day, half), p in typical.items()}
    slot_of_idx = lambda i: ((day0 + timedelta(days=i // 2)).weekday(), i % 2)
    trials = {}
    for i, pb in idx.items():
        sb = slot_of_idx(i)
        for hold in range(1, max_hold_halves + 1):
            ps = idx.get(i + hold)
            if ps is not None:
                trials.setdefault((sb, hold), []).append(ps * (1 - fee_rate) / pb - 1)
    recent = {}
    for i in sorted(idx, reverse=True):
        k = "%d-%d" % slot_of_idx(i)
        if len(recent.setdefault(k, [])) < 4:
            recent[k].append(idx[i])
    pairs = []
    for (sb, hold), v in trials.items():
        if len(v) < min_weeks:
            continue
        j = sb[0] * 2 + sb[1] + hold
        pairs.append({"buy": "%d-%d" % sb, "sell": "%d-%d" % ((j // 2) % 7, j % 2), "hold_h": hold * 12, "weeks": len(v),
                      "median_pct": round(median(v) * 100, 1), "win_pct": round(sum(x > 0 for x in v) / len(v) * 100),
                      "worst_pct": round(min(v) * 100, 1)})
    pairs.sort(key=lambda x: (x["median_pct"], x["win_pct"]), reverse=True)

    def pick_hour(slot, cheapest):  # giờ thường rẻ nhất / đắt nhất trong buổi đó của đúng thứ đó (cần ≥ 2 tuần có giá giờ đó)
        wd, half = map(int, slot.split("-"))
        hours = range(1, 13) if half == 0 else [*range(13, 24), 0]
        cand = [(median(by_wd_hour[(wd, h)]), h) for h in hours if len(by_wd_hour.get((wd, h), [])) >= 2]
        if not cand:
            return None, None
        price, hour = (min if cheapest else max)(cand)
        return hour, round(price)

    for x in pairs[:top]:
        x["buy_hour"], x["buy_hour_price"] = pick_hour(x["buy"], True)
        x["sell_hour"], x["sell_hour_price"] = pick_hour(x["sell"], False)
    return {"best": pairs[:top], "slot_price": {k: round(median(v)) for k, v in recent.items()},
            "breakeven_pct": round((1 / (1 - fee_rate) - 1) * 100, 1)}


def craft_plan(jobs, online_from=8, online_to=24, step=30, max_days=None):
    """Lịch chế lặp lại cho 1 xưởng (mỗi lúc chỉ chế được 1 món) sao cho lời mỗi ngày cao nhất.

    jobs: [{"id", "minutes", "profit", "cost"}] — thời gian chế, lời và tiền nguyên liệu mỗi lần chế.
    Chỉ bắt đầu chế được lúc bạn vào game (giờ online_from..online_to, vd 8..24). Chế xong lúc bạn ngủ thì sáng hôm sau
    mới lấy đồ và chế tiếp. Có thể xen nhiều món (vd ban ngày chế món 8 giờ, tối chế món 16 giờ chạy qua đêm).
    Lịch lặp lại mỗi P ngày (thử P = 1..max_days); thời gian chế làm tròn lên theo step phút.
    Trả về lịch tốt nhất: lời/ngày, số lần chế/ngày, các lần chế (phút tính từ 00:00 ngày đầu chu kỳ) — hoặc None nếu
    không món nào có lời.
    """
    jobs = [j for j in jobs if j["profit"] > 0 and j["minutes"] > 0]
    if not jobs:
        return None
    day = 1440
    a, b = online_from * 60, min(online_to, 24) * 60

    def online(m):
        m %= day
        return a <= m < b if a < b else (m >= a or m < b)

    steps_of = {id(j): -(-j["minutes"] // step) for j in jobs}  # số ô thời gian, làm tròn lên
    longest = max(j["minutes"] for j in jobs)
    max_days = max_days or min(7, max(4, -(-longest // day) + 3))
    best = None
    for days in range(1, max_days + 1):
        n = days * day // step
        if min(steps_of.values()) > n:
            continue
        for s0 in range(0, day, step):
            if not online(s0):
                continue
            # đi ngược từ cuối chu kỳ: f[i] = lời nhiều nhất từ ô i tới hết chu kỳ; hoà thì ưu tiên chế ngay (chế sớm nhất)
            f, pick = [0] * (n + 1), [None] * (n + 1)
            for i in range(n - 1, -1, -1):
                f[i] = f[i + 1]
                if online(s0 + i * step):
                    for j in jobs:
                        k = i + steps_of[id(j)]
                        if k <= n and j["profit"] + f[k] >= f[i] and (pick[i] is None or j["profit"] + f[k] > f[i]):
                            f[i], pick[i] = j["profit"] + f[k], j
            per_day = f[0] / days
            if best is not None and per_day <= best[0] + 1e-9:
                continue
            plan, i = [], 0
            while i < n:
                j = pick[i]
                if j is None:
                    i += 1
                    continue
                start = s0 + i * step
                plan.append({"id": j["id"], "start": start, "end": start + j["minutes"]})
                i += steps_of[id(j)]
            best = (per_day, days, plan)
    if best is None or not best[2]:
        return None
    per_day, days, plan = best
    by_id = {j["id"]: j for j in jobs}
    busy = sum(by_id[p["id"]]["minutes"] for p in plan)
    return {"profit_per_day": round(per_day), "period_days": days, "crafts_per_day": round(len(plan) / days, 2),
            "cost_per_day": round(sum(by_id[p["id"]].get("cost", 0) for p in plan) / days),
            "busy_pct": round(busy / (days * day) * 100), "plan": plan}


WEEKDAYS = ["Thứ 2", "Thứ 3", "Thứ 4", "Thứ 5", "Thứ 6", "Thứ 7", "Chủ nhật"]


def weekday_profile(points, min_hours=18, window_days=3):
    """Giá từng thứ trong tuần so với các ngày quanh đó (bỏ ảnh hưởng của xu hướng tăng/giảm).

    Ngày đủ dữ liệu (có giá ở >= min_hours giờ khác nhau): mức của ngày = trung vị giá trong ngày, so với trung vị mức
    các ngày khác trong khoảng ±window_days ngày (cần ít nhất 2 ngày). Trả về {thứ (0 = Thứ 2): {"pct": lệch trung bình %,
    "days": số ngày}} — pct > 0: thứ đó giá cao hơn mấy ngày quanh nó (hợp để bán), < 0: rẻ hơn (hợp để mua).
    """
    by_day = {}
    for t, p in points:
        by_day.setdefault(t.date(), []).append((t.hour, p))
    level = {d: median(p for _, p in v) for d, v in by_day.items() if len({h for h, _ in v}) >= min_hours}
    days = sorted(level)
    out = {}
    for d in days:
        around = [level[x] for x in days if x != d and abs((x - d).days) <= window_days]
        if len(around) >= 2:
            out.setdefault(d.weekday(), []).append(level[d] / median(around) - 1)
    return {wd: {"pct": round(mean(v) * 100, 2), "days": len(v)} for wd, v in sorted(out.items())}


hour_profile = _hour_profile  # dùng bên ngoài (app.build_window)


def _peak_verdict(rets):
    """Có lãi / hên xui / lỗ cho một chuỗi lãi từng ngày (%). Cùng ngưỡng với cheapest_to_priciest."""
    if len(rets) < 3:
        return "unknown"
    med, win = median(rets), sum(r > 0 for r in rets) / len(rets) * 100
    if med >= 2 and win >= 60:
        return "profit"
    if med < 0 or win < 40:
        return "loss"
    return "thin"


def _best_pair(points, fee_rate, buy_hours, sell_hours, min_days=3, late_hour=None, same_day=False):
    """Thử mọi cặp (giờ mua trong buy_hours, giờ bán trong sell_hours) trên từng ngày; bán cùng ngày nếu giờ bán sau giờ mua,
    không thì hôm sau. Chọn cặp lãi trung vị cao nhất (hoà thì lấy cặp nhiều ngày lời hơn). late_hour: giờ bán muộn nhất
    được (để báo nếu chỉ kịp bán lúc đó)."""
    first = hourly_prices(points)
    best = None
    for b in buy_hours:
        for s in sell_hours:
            if s == b or (same_day and s < b):
                continue
            r = hour_pair_trades(first, fee_rate, b, s)
            if len(r) < min_days:
                continue
            cand = (median(r), sum(x > 0 for x in r) / len(r), b, s)
            if best is None or cand[:2] > best[:2]:
                best = cand
    if not best:
        return None
    _, _, b, s = best
    next_day = s <= b

    def at(hour):
        return median([p for (_, h), p in first.items() if h == hour])

    trades = []
    for (d, h), p in sorted(first.items()):
        if h != b:
            continue
        sp = first.get((d + timedelta(days=1) if next_day else d, s))
        if sp is not None:
            net = sp * (1 - fee_rate)
            trades.append({"date": d.isoformat(), "buy": p, "sell": sp, "profit": round(net - p),
                           "ret": round((net / p - 1) * 100, 1)})
    rets = [t["ret"] for t in trades]
    typical_buy, typical_sell = at(b), at(s)
    late_hour = s if late_hour is None else late_hour
    late = [x * 100 for x in hour_pair_trades(first, fee_rate, b, late_hour)] if late_hour != s else rets
    return {
        "buy_hour": b, "sell_hour": s, "next_day": next_day, "days": len(trades), "trades": trades,
        "typical_buy": round(typical_buy), "typical_sell": round(typical_sell),
        "typical_profit": round(typical_sell * (1 - fee_rate) - typical_buy),
        "median_profit": round(median(t["profit"] for t in trades)),  # lời/viên trung vị từng ngày (cùng chiều với median_ret)
        "median_ret": round(median(rets), 1), "win_rate": round(sum(r > 0 for r in rets) / len(rets) * 100),
        "worst_ret": min(rets), "best_ret": max(rets), "verdict": _peak_verdict(rets),
        "late_hour": late_hour,
        "late_ret": round(median(late), 1) if late else None,
        "late_win_rate": round(sum(r > 0 for r in late) / len(late) * 100) if late else None,
    }


def best_in_window(points, fee_rate, buy_from=8, buy_to=17, sell_until=24, min_days=3):
    """Người đi làm: chỉ mua được trong giờ [buy_from, buy_to] (tính cả hai đầu), phải bán trước giờ sell_until
    cùng ngày (24 = trước nửa đêm, tức bán muộn nhất lúc 23:xx). Trả thêm "late": nếu mua đúng giờ mua tốt nhất
    nhưng chỉ kịp bán ở giờ muộn nhất (sell_until - 1)."""
    last_sell = min(23, sell_until - 1)
    return _best_pair(points, fee_rate, range(max(0, buy_from), min(23, buy_to) + 1), range(max(0, buy_from), last_sell + 1),
                      min_days, late_hour=last_sell, same_day=True)


def best_overnight(points, fee_rate, buy_from=18, buy_to=23, sell_from=8, sell_to=11, min_days=3):
    """Mua buổi tối sau giờ làm (giờ buy_from..buy_to, vd 18h–23h, tới nửa đêm), giữ qua đêm, bán sáng hôm sau
    (giờ sell_from..sell_to, vd 8h–11h). Giá đạn thường rẻ nhất lúc rạng sáng và lên dần tới tối, nên kiểu này hợp
    với món buổi tối rẻ hơn buổi sáng. "late": nếu chỉ kịp bán lúc sell_to (muộn nhất buổi sáng)."""
    if buy_from > buy_to or sell_from > sell_to:
        return None
    return _best_pair(points, fee_rate, range(buy_from, buy_to + 1), range(sell_from, sell_to + 1), min_days,
                      late_hour=sell_to)


def craft_verdict(p, output_hourly=True):
    """Nên chế / cân nhắc / không nên chế cho một kế hoạch chế tạo, kèm lý do."""
    reasons = []

    def why(good, text):
        reasons.append(("+" if good else "-", text))

    def fmt(v):
        return f"{v:,}".replace(",", ".")

    if p["profit"] <= 0:
        why(False, f"Lỗ {fmt(abs(p['profit']))} mỗi lần chế sau phí")
    else:
        why(p["ret"] >= 5, f"Lời {fmt(p['profit'])} mỗi lần chế ({p['ret']:+g}%), {fmt(p['profit_per_hour'] or 0)}/giờ chế")
    if p["days"] >= 3:
        why(p["win_rate"] >= 60, f"Thử lại {p['days']} ngày: {p['win_rate']}% số ngày có lời")
    else:
        why(False, "Chưa đủ ngày có giá theo giờ để thử lại (cần ít nhất 3)")
    if p.get("saving", 0) > 0:
        why(True, f"Mua từng nguyên liệu đúng giờ rẻ của nó: rẻ hơn {fmt(p['saving'])} so với mua cùng một lúc")
    if not output_hourly:
        why(False, "Thành phẩm chưa có giá theo giờ: giờ bán chỉ là ước tính")
    if p["profit"] <= 0 or (p["days"] >= 3 and p["win_rate"] < 40):
        verdict = "skip"
    elif p["days"] >= 3 and p["win_rate"] >= 60 and p["ret"] >= 5:
        verdict = "craft"
    else:
        verdict = "consider"
    return verdict, reasons


def _week_cells(points, prof, med):
    """{"<thứ>-<buổi>": [lệch trung bình từng buổi của từng ngày so với giá thường gặp theo giờ]}."""
    by_day = {}
    for (d, h), p in hourly_prices(points).items():
        t = datetime(d.year, d.month, d.day, h)
        day = (t - timedelta(hours=1)).date()  # buổi 13h–01h tính cho ngày bắt đầu (01h hôm sau vẫn là buổi tối hôm trước)
        by_day.setdefault((day, _half(h)), []).append(p / prof.get(h, med) - 1)
    cells = {}
    for (day, half), v in by_day.items():
        if len(v) >= 3:
            cells.setdefault(f"{day.weekday()}-{half}", []).append(sum(v) / len(v))
    return cells


def week_prior(series, max_days=28):
    """Nhịp tuần chung của cả chợ (vd mọi loại đạn): {"<thứ>-<buổi>": trung vị lệch so với giá thường gặp theo giờ}.
    Biểu đồ 30 ngày (11–12/2026) của 86 loại đạn: tối thứ 7 / CN cao hơn ~4–5%, sáng thứ 3–5 thấp hơn ~3–4%."""
    vals = {}
    for points in series:
        if not points:
            continue
        start = max(t for t, _ in points) - timedelta(days=max_days)
        points = [(t, p) for t, p in points if t >= start]
        prof = _hour_profile(points)
        if not prof:
            continue
        med = median(p for _, p in points)
        for c, v in _week_cells(points, prof, med).items():
            vals.setdefault(c, []).append(sum(v) / len(v))
    return {c: round(median(v), 4) for c, v in vals.items() if len(v) >= 3}


def price_forecast(points, prior=None, use_week="auto", **kw):
    """Dự đoán giá (xem _forecast_core). use_week="auto": mỗi món tự chọn có dùng hệ số thứ trong tuần hay không —
    thử lại trên lịch sử của chính món đó, cách nào đoán sai ít hơn thì dùng (thử trên 86 loại đạn: thêm thứ trong tuần
    giúp khi đoán xa 2–7 ngày ở 30 ngày gần đây, gần như không khác ở tháng 10–11)."""
    if use_week != "auto":
        return _forecast_core(points, prior=prior, use_week=use_week, **kw)
    plain = _forecast_core(points, use_week=False, **kw)
    weekly = _forecast_core(points, prior=prior, use_week=True, **kw)
    if not plain or not weekly:
        return weekly or plain
    use = weekly["err"] is not None and plain["err"] is not None and weekly["err"] < plain["err"]
    best = weekly if use else plain
    return {**best, "week_used": use, "err_other": (plain if use else weekly)["err"]}


def _forecast_core(points, min_pairs=12, horizons=(1, 2, 4, 8, 12, 16, 24), max_days=28, prior=None, prior_days=4,
                   use_week=True, min_hours=500, cap_days=90):
    """Mô hình dự đoán giá một món trong 1–2 ngày tới (cho "chế xong lúc đó bán được bao nhiêu").

    giá(t) ≈ giá thường gặp lúc giờ của t × (1 + mức + (lệch − mức) × phi^k), k = số giờ kể từ giá gần nhất
    - giá thường gặp theo giờ: trung vị từng giờ trong ngày (giá lên xuống theo giờ lặp lại mỗi ngày).
    - lệch: giá 3 giờ gần nhất cao / thấp hơn giá thường gặp đúng giờ đó bao nhiêu (+0.08 = cao hơn 8%).
    - mức: lệch trung bình 24 giờ qua (giá cả ngày nay đang cao / thấp hơn thường lệ) × beta — phần mức giữ được sang
      hôm sau, học từ lịch sử (món giá trôi theo ngày thì beta gần 1, món chỉ dao động quanh giá thường lệ thì gần 0).
    - phi: phần lệch ngắn hạn còn giữ lại sang giờ sau, học từ lịch sử của chính món đó (0 = về ngay mức,
      gần 1 = kéo dài nhiều giờ). Đoán càng xa thì lệch ngắn hạn càng nhỏ, chỉ còn mức 24 giờ.
    - thứ + buổi trong tuần (week): giá đạn lên dần tới tối cuối tuần, xuống từ chiều thứ 2 tới sáng thứ 5. Mỗi món tự
      học từ các tuần của nó, kéo về nhịp chung của cả chợ `prior` (như thêm prior_days ngày giống nhịp chung) — món
      ít dữ liệu thì gần như theo nhịp chung. Thử lại trên 86 loại đạn: đoán 2–7 ngày sau sai 7,8% thay vì 8,3%.
    Kèm sai số khi thử lại trên lịch sử (đứng ở từng giờ, đoán giá 1–24 giờ sau) so với chỉ dùng giá thường gặp theo giờ.
    """
    # học từ 4 tuần gần nhất (nhịp giá trong ngày trôi dần); thiếu giá từng giờ (máy tắt, chưa lấy) thì lùi thêm từng tuần
    # cho đủ min_hours giờ có giá. Thử lại trên 86 loại đạn (12/2026): cố định 4 tuần sai 7,8% / 9,8% / 14,4% (1–4 giờ /
    # 12–24 giờ / 2–3 ngày) vì tháng 11 thiếu giá từng giờ; lùi cho đủ 500 giờ: 6,7% / 8,5% / 11,4% (bằng học 8 tuần).
    if points:
        end = max(t for t, _ in points)
        hours = sorted({t.replace(minute=0, second=0, microsecond=0) for t, _ in points}, reverse=True)  # các giờ có giá
        days = max_days
        while days < cap_days and sum(1 for h in hours if h >= end - timedelta(days=days)) < min_hours:
            days += 7
        start = end - timedelta(days=days)
        points = [(t, p) for t, p in points if t >= start]
    prof = _hour_profile(points)
    if not prof:
        return None
    med = median(p for _, p in points)
    price = {datetime(d.year, d.month, d.day, h): p for (d, h), p in hourly_prices(points).items()}
    times = sorted(price)

    prior = prior or {}
    cells = _week_cells(points, prof, med)
    week = {f"{wd}-{half}": (sum(cells.get(f"{wd}-{half}", [])) + prior_days * prior.get(f"{wd}-{half}", 0.0))
            / (len(cells.get(f"{wd}-{half}", [])) + prior_days) if use_week else 0.0
            for wd in range(7) for half in (0, 1)}

    base_cache = {}

    def base(t):  # giá thường gặp lúc t (giờ trong ngày x thứ trong tuần); nhớ lại vì thử lại gọi rất nhiều lần
        b = base_cache.get(t)
        if b is None:
            b = base_cache[t] = prof.get(t.hour, med) * (1 + (week_at(week, t) if use_week else 0.0))
        return b

    res = {t: price[t] / base(t) - 1 for t in times}

    def avg(t, hours):  # lệch trung bình các giờ có giá trong `hours` giờ tới t
        v = [res[x] for x in (t - timedelta(hours=k) for k in range(hours)) if x in res]
        return sum(v) / len(v) if v else 0.0

    level = {t: avg(t, 24) for t in times}
    num = den = 0.0
    pairs = 0
    for t in times:
        r1 = res.get(t + timedelta(hours=1))
        if r1 is not None:
            num += (res[t] - level[t]) * (r1 - level[t])
            den += (res[t] - level[t]) ** 2
            pairs += 1
    phi = min(0.98, max(0.0, num / den)) if den > 0 and pairs >= min_pairs else 0.0
    # mức 24 giờ có giữ được sang hôm sau không: học hệ số beta (0 = không, 1 = giữ nguyên) từ lịch sử
    num = den = 0.0
    pairs = 0
    for t in times:
        r24 = res.get(t + timedelta(hours=24))
        if r24 is not None:
            num += level[t] * r24
            den += level[t] ** 2
            pairs += 1
    beta = min(1.0, max(0.0, num / den)) if den > 0 and pairs >= min_pairs else 0.0

    err_m = err_p = 0.0
    n = 0
    for t in times:
        lech, muc = avg(t, 3), beta * level[t]
        for k in horizons:
            actual = price.get(t + timedelta(hours=k))
            if actual:
                b = base(t + timedelta(hours=k))
                err_m += abs(b * (1 + muc + (lech - muc) * phi ** k) - actual) / actual
                b0 = prof.get((t + timedelta(hours=k)).hour, med)  # để so: chỉ giá thường gặp theo giờ
                err_p += abs(b0 - actual) / actual
                n += 1
    last = times[-1]
    return {"prof": {str(h): round(v) for h, v in prof.items()}, "med": round(med),
            "lech": round(avg(last, 3), 4), "muc": round(beta * level[last], 4), "phi": round(phi, 3), "beta": round(beta, 3),
            "at": last.isoformat(timespec="minutes"), "week": {c: round(v, 4) for c, v in week.items()},
            "err": round(err_m / n * 100, 1) if n else None, "err_prof": round(err_p / n * 100, 1) if n else None,
            "tests": n}


def week_at(week, t):
    """Hệ số thứ trong tuần lúc t, chuyển dần theo giờ: nội suy giữa tâm hai buổi gần nhất (07h buổi sáng, 19h buổi
    chiều tối) để giá dự đoán không nhảy bậc lúc 13h / 01h."""
    if not week:
        return 0.0
    x = t - timedelta(hours=7)  # tính từ tâm buổi sáng 07h
    c0 = x.replace(minute=0, second=0, microsecond=0) - timedelta(hours=x.hour % 12)  # tâm buổi ngay trước (07h hoặc 19h)
    frac = (x - c0).total_seconds() / (12 * 3600)
    a, b = c0 + timedelta(hours=7), c0 + timedelta(hours=19)
    return (1 - frac) * week.get("%d-%d" % _slot_of(a), 0.0) + frac * week.get("%d-%d" % _slot_of(b), 0.0)


def forecast_at(f, t):
    """Giá dự đoán lúc t từ kết quả price_forecast (giống forecastAt trên trang)."""
    b = f["prof"].get(str(t.hour), f["med"]) * (1 + week_at(f.get("week"), t))
    k = max(0.0, (t - datetime.fromisoformat(f["at"])).total_seconds() / 3600)
    return b * (1 + f["muc"] + (f["lech"] - f["muc"]) * f["phi"] ** k)


def craft_analysis(materials, output_points, output_qty, craft_minutes, fee_rate, buy_from=8, buy_to=17, sell_until=24,
                   prior=None):
    """Chế tạo ở Black Site: mua nguyên liệu giờ nào, bán thành phẩm giờ nào, lời bao nhiêu.

    materials: [{"name", "qty", "points": [(thời điểm, giá)] đã bỏ giá ảo, "manual_price": giá tự nhập hoặc None}]
    output_points: giá thành phẩm (đã bỏ giá ảo). Đồ chế xong để dành được, nên giờ bán là giờ đắt nhất trong ngày,
    lần gần nhất sau khi chế xong.
    Kế hoạch "office" (người đi làm): mua trong [buy_from, buy_to], bán lúc còn thức: [buy_from, sell_until - 1].
    """
    def item_model(points, manual=None):
        first = hourly_prices(points) if points else {}
        prof = _hour_profile(points) if points else {}
        med = median(p for _, p in points) if points else manual
        return {"first": first, "prof": prof, "med": manual if manual is not None else med,
                "last": points[-1][1] if points else manual, "manual": manual is not None,
                "last_at": points[-1][0].isoformat(timespec="minutes") if points and manual is None else None}

    mats = [{**m, **item_model(m["points"], m.get("manual_price"))} for m in materials]
    out = item_model(output_points)
    missing = [m["name"] for m in mats if m["med"] is None]
    if missing or out["med"] is None:
        return {"ok": False, "missing": missing + ([] if out["med"] is not None else ["(thành phẩm)"])}

    def mat_price(m, h):  # giá nguyên liệu thường gặp lúc h giờ (giá tự nhập thì cố định)
        return m["med"] if m["manual"] else m["prof"].get(h, m["med"])

    cost_by_hour = {h: sum(m["qty"] * mat_price(m, h) for m in mats) for h in range(24)}
    value_by_hour = {h: output_qty * out["prof"].get(h, out["med"]) * (1 - fee_rate) for h in range(24)}
    office = [h for h in range(24) if buy_from <= h <= buy_to]
    best_sell = max(value_by_hour, key=value_by_hour.get)
    awake = [h for h in range(24) if buy_from <= h <= min(23, sell_until - 1)] or list(range(24))
    best_sell_awake = max(awake, key=value_by_hour.get)
    hours_needed = craft_minutes / 60

    # Nguyên liệu để dành được: mỗi món mua vào giờ rẻ nhất của chính nó (trong các giờ được phép),
    # mua xong món cuối thì bắt đầu chế.
    def mat_hours(allowed):
        return [None if m["manual"] else min(allowed, key=lambda h, m=m: mat_price(m, h)) for m in mats]

    # thử lại từng ngày d: mỗi nguyên liệu mua ở giá thật lúc giờ của nó (không có thì giá thường gặp của giờ đó),
    # bắt đầu chế lúc start giờ, xong sau craft_minutes, bán lúc s giờ đầu tiên sau khi xong (giá thật của thành phẩm)
    def backtest(hours, start, s):
        days = sorted({d for d, _ in out["first"]} | {d for m in mats for d, _ in m["first"]})
        trades = []
        for d in days:
            cost = 0
            for m, h in zip(mats, hours):
                p = None if h is None else m["first"].get((d, h))
                cost += m["qty"] * (p if p is not None else mat_price(m, start if h is None else h))
            done = datetime(d.year, d.month, d.day, start) + timedelta(minutes=craft_minutes)
            sell_at = datetime(done.year, done.month, done.day, s)
            if sell_at < done:
                sell_at += timedelta(days=1)
            sp = out["first"].get((sell_at.date(), s))
            if sp is None:
                continue
            net = output_qty * sp * (1 - fee_rate)
            trades.append({"date": d.isoformat(), "sell_at": sell_at.isoformat(timespec="minutes"),
                           "cost": round(cost), "value": round(net), "profit": round(net - cost)})
        profits = [t["profit"] for t in trades]
        return {"trades": trades, "days": len(trades),
                "win_rate": round(sum(p > 0 for p in profits) / len(profits) * 100) if profits else None,
                "median_profit": round(median(profits)) if profits else None}

    def plan(allowed, s):
        hours = mat_hours(allowed)
        start = max((h for h in hours if h is not None), default=min(allowed))
        cost = sum(m["qty"] * mat_price(m, start if h is None else h) for m, h in zip(mats, hours))
        single = min(allowed, key=cost_by_hour.get)  # để so: mua tất cả cùng một giờ
        profit = value_by_hour[s] - cost
        return {"buy_hour": start, "sell_hour": s, "value": round(value_by_hour[s]),
                "sell_price": round(out["prof"].get(s, out["med"])), "cost": round(cost), "profit": round(profit),
                "ret": round(profit / cost * 100, 1) if cost else None,
                "profit_per_hour": round(profit / hours_needed) if hours_needed else None,
                "mat_hours": [{"name": m["name"], "qty": m["qty"], "hour": h, "last": m["last"], "last_at": m["last_at"],
                               "price": round(mat_price(m, start if h is None else h)),
                               "total": round(m["qty"] * mat_price(m, start if h is None else h))} for m, h in zip(mats, hours)],
                "single_hour": single, "single_cost": round(cost_by_hour[single]),
                "saving": round(cost_by_hour[single] - cost), **backtest(hours, start, s)}

    office_plan = plan(office or list(range(24)), best_sell_awake)
    verdict, reasons = craft_verdict(office_plan, bool(out["prof"]))

    cost_now = sum(m["qty"] * m["last"] for m in mats)
    value_now = output_qty * out["last"] * (1 - fee_rate)
    return {
        "ok": True, "sell_hour": best_sell, "value": round(value_by_hour[best_sell]),
        "sell_price": round(out["prof"].get(best_sell, out["med"])), "output_last": out["last"],
        "best": plan(list(range(24)), best_sell), "office": office_plan, "verdict": verdict, "reasons": reasons,
        "now": {"cost": round(cost_now), "value": round(value_now), "profit": round(value_now - cost_now),
                "price": out["last"], "at": output_points[-1][0].isoformat(timespec="minutes")},
        "cost_by_hour": {str(h): round(v) for h, v in cost_by_hour.items()},
        "value_by_hour": {str(h): round(v) for h, v in value_by_hour.items()},
        "materials": [{"name": m["name"], "item_id": m.get("item_id"), "qty": m["qty"], "manual": m["manual"], "median": round(m["med"]),
                       "last": m["last"], "last_at": m["last_at"], "price_note": m.get("price_note"),
                       "cheapest_hour": None if m["manual"] or not m["prof"] else min(m["prof"], key=m["prof"].get),
                       "cheapest_price": None if m["manual"] or not m["prof"] else round(min(m["prof"].values())),
                       "hourly": bool(m["prof"])} for m in mats],
        "output_hourly": bool(out["prof"]),
        "forecast": price_forecast(output_points, prior=prior),  # dự đoán giá thành phẩm lúc chế xong
    }


VERDICTS = ("buy", "consider", "wait", "avoid", "unknown")


def assess(a, points, fee_rate, stocks=()):
    """Kết luận nên mua hay không cho một vật phẩm, kèm lý do dễ hiểu.

    a: kết quả analyze(); points: (thời điểm, giá) đã bỏ giá ảo; stocks: số lượng đang rao mỗi lần ghi (nếu có).
    """
    if a.get("signal") == "insufficient" or a.get("low") is None:
        return {"verdict": "unknown", "score": None, "reasons": [("-", "Chưa đủ dữ liệu để kết luận")], "backtest": {}}
    bt = backtest(sorted(points), fee_rate, a["low"])
    reasons = []

    def why(good, text):
        reasons.append(("+" if good else "-", text))

    cheap = a["signal"] in ("cheap", "very_cheap")
    pricey = a["signal"] in ("high", "very_high")
    if cheap:
        why(True, f"Giá đang thấp: {a['last_price']:,} ≤ vùng rẻ {a['low']:,}".replace(",", "."))
    elif a["signal"] == "cheap_no_profit":
        why(False, "Giá rẻ nhưng chênh lệch không đủ bù phí sàn")
    elif a["signal"] == "cheap_thin":
        why(False, f"Giá rẻ nhưng lời dự kiến chỉ {a.get('expected_pct', 0):g}% (dưới {MIN_MARGIN * 100:g}%): "
                   "lỡ không bán kịp là lỗ")
    elif pricey:
        why(False, "Giá đang ở vùng cao, mua lúc này dễ lỗ")
    else:
        why(False, "Giá đang ở mức bình thường, chưa phải lúc mua rẻ")

    if a["profit_per_unit"] <= 0:
        why(False, f"Mua vùng rẻ, bán vùng cao vẫn lỗ sau phí {fee_rate * 100:g}%")

    win = bt.get("win_rate")
    if bt.get("trades", 0) >= 3:
        if win >= 60:
            why(True, f"Lịch sử: {win}% số lần mua rẻ có lúc bán lời trong 24h"
                      + (f" (sau khoảng {bt['hours_to_profit']:g} giờ)" if bt.get("hours_to_profit") else ""))
        else:
            why(False, f"Lịch sử: chỉ {win}% số lần mua rẻ bán được lời trong 24h")
        if bt["hold_ret"] < 0:
            why(False, f"Lỡ giờ bán, để đến cùng giờ hôm sau mới bán: trung bình lỗ {abs(bt['hold_ret']):g}% "
                       "(lúc đó giá thường lại rẻ như lúc mua, còn bị trừ phí + cọc) — nhớ bán đúng giờ đắt")
    else:
        why(False, "Lịch sử chưa đủ lần giá rơi vào vùng rẻ để kiểm chứng")

    if a.get("falling"):
        why(False, f"24 giờ qua giá thấp hơn bình thường hơn {FALLING_PCT * 100:g}%: đang giảm, chờ thêm cho chắc")
    if a.get("low_recent") is not None and a["low_recent"] < a.get("low_all", a["low"]):
        why(False, f"Mấy ngày gần đây giá thấp hơn trước: hạ mức mua cho chắc (mua ≤ {a['low']:,})".replace(",", "."))
    trend = a.get("trend_pct_per_day")
    if trend is not None and trend <= -2:
        why(False, f"Xu hướng giảm {abs(trend):g}%/ngày: có thể còn rẻ nữa")
    elif trend is not None and trend >= 2:
        why(True, f"Xu hướng tăng {trend:g}%/ngày")
    if a.get("volatility_pct", 0) >= 25:
        why(False, f"Giá dao động mạnh ({a['volatility_pct']:g}%): lời nhiều nhưng rủi ro cao")
    stock = median(stocks) if stocks else None
    if stock is not None and stock < 20:
        why(False, f"Ít hàng đang rao (khoảng {stock:g}): khó mua/bán số lượng lớn ở giá này")

    win, best_ret = win or 0, bt.get("best_ret", 0)
    if (a["signal"] in ("cheap", "very_cheap") and a["profit_per_unit"] > 0 and win >= 60 and best_ret >= 2
            and (trend or 0) > -2 and not a.get("falling")):
        verdict = "buy"
    elif pricey:
        verdict = "wait"
    elif a["profit_per_unit"] > 0 and win >= 50 and a["signal"] != "cheap_no_profit":
        verdict = "consider"
    else:
        verdict = "avoid"
    # điểm xếp hạng = lãi kỳ vọng (%): thắng thì bán được lúc giá lên, thua thì đành bán sau 24h
    score = round(win / 100 * best_ret + (1 - win / 100) * bt["hold_ret"], 1) if bt.get("trades") else None
    return {"verdict": verdict, "score": score, "reasons": reasons, "backtest": bt, "median_stock": stock}


RECENT_HOURS = 48     # "gần đây" = 48 giờ gần nhất
MIN_MARGIN = 0.05     # chỉ coi là đáng mua khi lời dự kiến sau phí >= 5% giá mua
FALLING_PCT = 0.05    # 24 giờ gần nhất thấp hơn giá thường >5% = đang giảm


def analyze(points, fee_rate, min_samples=5):
    """Phân tích một vật phẩm.

    points: danh sách (datetime, giá) trong khung thời gian đang xem.
    fee_rate: phí sàn khi bán, ví dụ 0.1 = 10%.

    Mốc giá (sau khi bỏ giá ảo):
      - low  = giá "rẻ" - vùng nên mua: thấp hơn của P25 cả lịch sử và P25 48 giờ gần nhất
      - normal = trung vị: giá bình thường
      - high = giá "cao" - vùng nên bán: thấp hơn của P75 cả lịch sử và P75 48 giờ gần nhất
      - min / max: thấp nhất / cao nhất từng thấy
    Lấy phía thận trọng vì giá đang lên/xuống thì mốc cả lịch sử bị lệch. Chạy thử trên lịch sử đạn (mua khi giá <= mức rẻ,
    treo bán ở mức cao 24 giờ): cách này + chỉ mua khi lời dự kiến >= 5% + bỏ qua loại đang giảm giá lỗ 15% số lần,
    lời trung bình +10.7%/lượt; cách cũ (chỉ dùng cả lịch sử) lỗ 22% số lần, lời trung bình +2.7%.
    """
    points = sorted(points)
    flags = outlier_flags([p for _, p in points])
    clean = [pt for pt, bad in zip(points, flags) if not bad]
    vals = sorted(p for _, p in clean)

    res = {"samples": len(points), "outliers": sum(flags)}
    if not vals:
        res["signal"] = "insufficient"
        return res

    last_time, last_price = points[-1]
    p25, med, p75 = percentile(vals, 0.25), percentile(vals, 0.5), percentile(vals, 0.75)
    avg = mean(vals)

    def since(hours):
        return sorted(p for t, p in clean if (last_time - t).total_seconds() <= hours * 3600)

    recent, day1 = since(RECENT_HOURS), since(24)
    has_recent = len(recent) >= 8 and len(day1) >= 4
    r25, r50, r75 = (percentile(recent, f) for f in (0.25, 0.5, 0.75)) if has_recent else (p25, med, p75)
    level, sell = min(p25, r25), min(p75, r75)
    falling = has_recent and percentile(day1, 0.5) < med * (1 - FALLING_PCT)
    net_sell = sell * (1 - fee_rate)
    cap = net_sell / (1 + MIN_MARGIN)   # mua cao hơn mức này thì bán ở mức cao lời dưới 5%
    buy = min(level, cap)
    profit = net_sell - buy

    if len(points) < min_samples:
        signal = "insufficient"
    elif (flags[-1] and last_price < med) or last_price < vals[0]:
        signal = "very_cheap"   # rẻ bất thường: có thể là cơ hội hời, hoặc nhập sai - kiểm tra lại
    elif (flags[-1] and last_price > med) or last_price > vals[-1]:
        signal = "very_high"
    elif last_price <= buy:
        signal = "cheap"
    elif last_price <= level:
        # rẻ nhưng bán lại ở mức cao không bù được phí, hoặc lời dự kiến < 5% (dễ lỗ khi không bán kịp)
        signal = "cheap_thin" if net_sell - last_price > 0 else "cheap_no_profit"
    elif last_price >= sell:
        signal = "high"
    else:
        signal = "normal"

    hours = _hour_profile(clean)
    cheapest_hour = priciest_hour = None
    if len(hours) >= 3:
        cheapest_hour = min(hours, key=hours.get)
        priciest_hour = max(hours, key=hours.get)

    res.update(
        signal=signal,
        last_price=last_price,
        last_seen=last_time.isoformat(timespec="seconds"),
        last_is_outlier=flags[-1],
        min=vals[0],
        low=round(buy),
        normal=round(med),
        high=round(sell),
        # mốc cả lịch sử và 48 giờ gần nhất, để thấy giá đang đi hướng nào
        low_all=round(p25), high_all=round(p75), low_recent=round(r25), high_recent=round(r75), low_cap=round(cap),
        normal_recent=round(r50) if has_recent else None, falling=falling,
        expected_pct=round((net_sell - last_price) / last_price * 100, 1),
        max=vals[-1],
        mean=round(avg),
        volatility_pct=round(pstdev(vals) / avg * 100, 1) if len(vals) > 1 else 0.0,
        spread_pct=round((p75 - p25) / med * 100, 1),
        trend_pct_per_day=(
            round(t, 2) if (t := _trend_pct_per_day(clean, med)) is not None and len(clean) >= min_samples else None
        ),
        buy_target=round(buy),
        sell_target=round(sell),
        breakeven_sell=round(buy / (1 - fee_rate)) if fee_rate < 1 else None,
        profit_per_unit=round(profit),
        roi_pct=round(profit / buy * 100, 1),
        profit_if_buy_now=round(net_sell - last_price),
        cheapest_hour=cheapest_hour,
        priciest_hour=priciest_hour,
        hour_profile={str(h): round(v) for h, v in hours.items()},
    )
    return res
