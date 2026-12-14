import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta

import analysis
import app


class ParsePriceTest(unittest.TestCase):
    def test_formats(self):
        cases = {
            "1.234.567": 1234567, "1,234,567": 1234567, "16400000": 16400000,
            "850k": 850000, "1.5m": 1500000, "1,5tr": 1500000, "2 triệu": 2000000,
            "16.4M": 16400000, "2b": 2_000_000_000, 5000: 5000,
        }
        for text, expected in cases.items():
            self.assertEqual(analysis.parse_price(text), expected, text)

    def test_invalid(self):
        for text in ["", "abc", "0", "-5", "1.2.3m", "."]:
            with self.assertRaises(ValueError, msg=text):
                analysis.parse_price(text)


class AnalyzeTest(unittest.TestCase):
    def points(self, prices):
        t0 = datetime(2026, 10, 1, 0, 0)
        return [(t0 + timedelta(hours=3 * i), p) for i, p in enumerate(prices)]

    def test_levels_and_signal(self):
        prices = [100, 110, 90, 105, 95, 100, 102, 98, 85]
        r = analysis.analyze(self.points(prices), fee_rate=0.1)
        self.assertEqual(r["min"], 85)
        self.assertEqual(r["max"], 110)
        self.assertEqual(r["normal"], 100)
        self.assertEqual(r["low_all"], 95)
        self.assertEqual(r["high"], 102)
        # mức mua = thấp hơn của P25 và mức còn lời >= 5% khi bán ở mức cao (102 x 0.9 / 1.05 = 87.4)
        self.assertEqual(r["low"], 87)
        self.assertEqual(r["signal"], "cheap")  # 85 <= 87
        self.assertEqual(r["profit_per_unit"], round(102 * 0.9 - 102 * 0.9 / 1.05))

    def test_cheap_but_fee_eats_profit(self):
        prices = [100, 110, 90, 105, 95, 100, 102, 98, 85]
        r = analysis.analyze(self.points(prices), fee_rate=0.2)  # 102 * 0.8 = 81.6 < 85
        self.assertEqual(r["signal"], "cheap_no_profit")

    def test_outlier_excluded(self):
        prices = [100, 101, 99, 100, 102, 98, 100, 999]  # 999: người treo giá troll
        r = analysis.analyze(self.points(prices), fee_rate=0.0)
        self.assertEqual(r["outliers"], 1)
        self.assertEqual(r["max"], 102)
        self.assertEqual(r["signal"], "very_high")
        self.assertTrue(r["last_is_outlier"])

    def test_insufficient(self):
        r = analysis.analyze(self.points([100, 120]), fee_rate=0.1)
        self.assertEqual(r["signal"], "insufficient")
        self.assertEqual(analysis.analyze([], 0.1)["signal"], "insufficient")

    def test_recent_levels_safe_side(self):
        # 2 ngày đầu giá ~100-120, 2 ngày sau giảm còn ~80-96: mức mua/bán lấy phía thấp (48 giờ gần nhất)
        old = [100, 110, 120, 105, 100, 115, 120, 110] * 2
        new = [80, 88, 96, 84, 80, 92, 96, 88] * 2
        r = analysis.analyze(self.points(old + new), fee_rate=0.1)
        self.assertLess(r["low_recent"], r["low_all"])
        self.assertEqual(r["low"], min(r["low_recent"], r["low_cap"]))  # còn phải đủ lời >= 5% khi bán ở mức cao
        self.assertEqual(r["high"], min(r["high_all"], r["high_recent"]))
        self.assertTrue(r["falling"])
        # giá lên thì mức cả lịch sử thấp hơn -> vẫn dùng mức cả lịch sử (không đuổi theo giá)
        r = analysis.analyze(self.points(new + old), fee_rate=0.1)
        self.assertEqual(r["low"], min(r["low_all"], r["low_cap"]))
        self.assertGreater(r["low_recent"], r["low_all"])
        self.assertFalse(r["falling"])

    def test_thin_margin_not_cheap(self):
        # rẻ nhưng bán ở mức cao chỉ lời ~2% sau phí -> chưa gọi là "nên mua"
        prices = [100, 104, 98, 103, 99, 101, 102, 100, 97]
        r = analysis.analyze(self.points(prices), fee_rate=0.02)
        self.assertEqual(r["signal"], "cheap_thin")

    def test_trend_up(self):
        r = analysis.analyze(self.points([100 + 5 * i for i in range(10)]), fee_rate=0.1)
        self.assertGreater(r["trend_pct_per_day"], 0)


class ForecastTest(unittest.TestCase):
    def series(self, keep=0.8, days=14, seed=3):
        """Giá theo giờ: tối (18h+) đắt hơn 20%, cộng phần lệch giữ lại `keep` mỗi giờ."""
        import random
        rnd, t0, r, pts = random.Random(seed), datetime(2026, 11, 1), 0.0, []
        for i in range(24 * days):
            t = t0 + timedelta(hours=i)
            r = keep * r + rnd.gauss(0, 0.05)
            pts.append((t + timedelta(minutes=5), round((120 if t.hour >= 18 else 100) * (1 + r))))
        return pts

    def test_learns_persistence_and_beats_hour_profile(self):
        f = analysis.price_forecast(self.series())
        self.assertGreater(f["phi"], 0.5)                  # lệch kéo dài nhiều giờ: học được
        self.assertLess(f["err"], f["err_prof"])            # đoán sát hơn chỉ dùng giá theo giờ
        self.assertEqual((f["prof"]["10"] < f["prof"]["20"]), True)
        self.assertEqual(f["at"], "2026-11-14T23:00")

    def test_no_persistence_falls_back_to_profile(self):
        f = analysis.price_forecast(self.series(keep=0.0))
        self.assertLess(f["phi"], 0.25)

    def test_too_little_data(self):
        self.assertIsNone(analysis.price_forecast([(datetime(2026, 11, 1, 8), 100)]))
        f = analysis.price_forecast([(datetime(2026, 11, 1, 8), 100), (datetime(2026, 11, 2, 8), 110)])
        self.assertEqual(f["phi"], 0.0)                     # chưa đủ cặp giờ liền nhau thì không đoán lệch


class BacktestTest(unittest.TestCase):
    def hourly(self, prices):
        t0 = datetime(2026, 10, 1)
        return [(t0 + timedelta(hours=i), p) for i, p in enumerate(prices)]

    def test_daily_cycle_is_profitable(self):
        # rẻ ban sáng (80), đắt buổi tối (120), lặp 4 ngày
        day = [80] * 6 + [100] * 6 + [120] * 6 + [100] * 6
        bt = analysis.backtest(self.hourly(day * 4), fee_rate=0.1, buy_level=80)
        self.assertEqual(bt["win_rate"], 100)
        self.assertGreater(bt["best_ret"], 30)  # 120 * 0.9 / 80 - 1 = 35%

    def test_falling_price_loses(self):
        bt = analysis.backtest(self.hourly([200 - i for i in range(80)]), fee_rate=0.1, buy_level=190)
        self.assertEqual(bt["win_rate"], 0)
        self.assertLess(bt["hold_ret"], 0)

    def test_best_hours_finds_daily_cycle(self):
        # rẻ nhất lúc 5h (80), đắt nhất lúc 21h (130), 6 ngày
        day = [100] * 24
        day[5], day[21] = 80, 130
        bh = analysis.best_hours(self.hourly(day * 6), fee_rate=0.1)
        self.assertEqual((bh["buy_hour"], bh["sell_hour"], bh["next_day"]), (5, 21, False))
        self.assertEqual(bh["win_rate"], 100)
        self.assertAlmostEqual(bh["ret"], 46.2, places=1)  # 130 * 0.9 / 80 - 1
        self.assertEqual(bh["confidence"], "high")
        self.assertEqual((bh["buy_price"], bh["sell_price"]), (80, 130))

    def test_best_hours_next_day_and_insufficient(self):
        day = [100] * 24
        day[21], day[1] = 80, 130  # mua 21h, bán 1h hôm sau
        bh = analysis.best_hours(self.hourly(day * 6), fee_rate=0.1)
        self.assertEqual((bh["buy_hour"], bh["sell_hour"], bh["next_day"]), (21, 1, True))
        self.assertNotEqual(bh["confidence"], "high")  # không theo nhịp chung của chợ
        self.assertIsNone(analysis.best_hours(self.hourly(day * 2), fee_rate=0.1))

    def test_cheapest_to_priciest(self):
        day = [100] * 24
        day[5], day[21] = 80, 130
        r = analysis.cheapest_to_priciest(self.hourly(day * 6), fee_rate=0.1)
        self.assertEqual((r["buy_hour"], r["sell_hour"], r["next_day"]), (5, 21, False))
        self.assertEqual(r["days"], 6)
        self.assertEqual(r["trades"][0]["profit"], 37)  # 130 * 0.9 - 80
        self.assertEqual((r["win_rate"], r["verdict"]), (100, "profit"))
        # chênh lệch nhỏ hơn phí: lỗ
        day[5], day[21] = 98, 104
        r = analysis.cheapest_to_priciest(self.hourly(day * 6), fee_rate=0.1)
        self.assertEqual(r["verdict"], "loss")
        self.assertLess(r["typical_profit"], 0)

    def test_best_in_window_office_hours(self):
        # rẻ nhất 5h (ngoài giờ làm), trong giờ làm rẻ nhất 9h (90), đắt nhất 21h (130), 2h đêm còn đắt hơn (140)
        day = [100] * 24
        day[5], day[9], day[21], day[2], day[23] = 70, 90, 130, 140, 110
        r = analysis.best_in_window(self.hourly(day * 6), fee_rate=0.132, buy_from=8, buy_to=17, sell_until=24)
        self.assertEqual((r["buy_hour"], r["sell_hour"]), (9, 21))  # không chọn 5h sáng hay 2h đêm
        self.assertEqual(r["days"], 6)
        self.assertEqual(r["verdict"], "profit")
        self.assertEqual(r["late_hour"], 23)
        self.assertAlmostEqual(r["late_ret"], (110 * 0.868 / 90 - 1) * 100, places=1)
        self.assertIsNone(analysis.best_in_window(self.hourly(day), fee_rate=0.132))  # 1 ngày: chưa đủ
        # mua tối (18–23h) → bán sáng hôm sau (8–11h): tối 22h rẻ (80), sáng 10h đắt (120) -> lời; ngày thường thì lỗ
        night = [100] * 24
        night[22], night[10] = 80, 120
        o = analysis.best_overnight(self.hourly(night * 6), fee_rate=0.132, buy_from=18, buy_to=23, sell_from=8, sell_to=11)
        self.assertEqual((o["buy_hour"], o["sell_hour"], o["next_day"]), (22, 10, True))
        self.assertEqual(o["days"], 5)  # ngày cuối không có sáng hôm sau
        self.assertAlmostEqual(o["median_ret"], (120 * 0.868 / 80 - 1) * 100, places=1)
        o2 = analysis.best_overnight(self.hourly(day * 6), fee_rate=0.132)  # tối đắt hơn sáng: lỗ
        self.assertEqual(o2["verdict"], "loss")

    def test_craft_analysis(self):
        # nguyên liệu A rẻ lúc 6h (8 thay vì 10), trong giờ hành chính rẻ nhất lúc 9h (9);
        # thành phẩm đắt lúc 21h (130 thay vì 100); chế 4 giờ; công thức: 5 A + 1 B (giá tự nhập 20) -> 1 thành phẩm
        a = [10] * 24; a[6], a[9] = 8, 9
        o = [100] * 24; o[21] = 130
        mats = [{"name": "A", "qty": 5, "points": self.hourly(a * 5)}, {"name": "B", "qty": 1, "points": [], "manual_price": 20}]
        r = analysis.craft_analysis(mats, self.hourly(o * 5), output_qty=1, craft_minutes=240, fee_rate=0.132)
        self.assertTrue(r["ok"])
        self.assertEqual((r["best"]["buy_hour"], r["office"]["buy_hour"], r["sell_hour"]), (6, 9, 21))
        self.assertEqual(r["best"]["cost"], 60)  # 5 x 8 + 20
        self.assertEqual(r["office"]["cost"], 65)  # 5 x 9 + 20
        self.assertEqual(r["best"]["profit"], round(130 * 0.868 - 60))
        self.assertEqual(r["best"]["profit_per_hour"], round((130 * 0.868 - 60) / 4))
        self.assertEqual(r["best"]["win_rate"], 100)
        self.assertGreaterEqual(r["best"]["days"], 4)
        self.assertEqual(r["office"]["sell_hour"], 21)
        self.assertEqual(r["verdict"], "craft")
        # 2 nguyên liệu rẻ ở 2 giờ khác nhau: mua mỗi món đúng giờ của nó, chế sau khi mua xong món cuối
        c = [10] * 24; c[16] = 6
        mats2 = [{"name": "A", "qty": 5, "points": self.hourly(a * 5)}, {"name": "C", "qty": 2, "points": self.hourly(c * 5)}]
        r3 = analysis.craft_analysis(mats2, self.hourly(o * 5), 1, 240, 0.132)
        hrs = {m["name"]: m["hour"] for m in r3["office"]["mat_hours"]}
        self.assertEqual(hrs, {"A": 9, "C": 16})
        self.assertEqual(r3["office"]["buy_hour"], 16)  # bắt đầu chế lúc 16h
        self.assertEqual(r3["office"]["cost"], 5 * 9 + 2 * 6)
        self.assertGreater(r3["office"]["saving"], 0)  # rẻ hơn mua cùng một giờ
        # thành phẩm đắt nhất lúc 2h đêm (đang ngủ): kế hoạch cho người đi làm bán lúc còn thức (trước 24h)
        o2 = [100] * 24; o2[2], o2[22] = 150, 120
        r2 = analysis.craft_analysis(mats, self.hourly(o2 * 5), 1, 240, 0.132, sell_until=24)
        self.assertEqual((r2["sell_hour"], r2["office"]["sell_hour"]), (2, 22))
        # thiếu giá nguyên liệu: báo thiếu, không tính bừa
        r = analysis.craft_analysis([{"name": "C", "qty": 1, "points": []}], self.hourly(o), 1, 60, 0.132)
        self.assertEqual((r["ok"], r["missing"]), (False, ["C"]))

    def test_list_24h(self):
        # mua lúc 9h giá 100; trong 24h sau, giá lên 130 lúc 21h -> treo dưới +30% thì bán được
        # (chạm đúng 130 chưa chắc tới lượt lệnh của bạn: phải vượt hẳn mới tính là bán được)
        day = [110] * 24
        day[9], day[21] = 100, 130
        r = analysis.list_24h(self.hourly(day * 8), fee_rate=0.132, deposit_rate=0.03, buy_hours={9})
        self.assertEqual(r["breakeven_markup_pct"], 15.2)  # 1 / 0.868 - 1
        self.assertEqual(r["best"]["markup_pct"], 29.5)   # ngay dưới mức giá lên cao nhất
        self.assertEqual(r["best"]["fill_pct"], 100)
        self.assertAlmostEqual(r["best"]["profit_pct"], (1.295 * 0.868 - 1) * 100, places=1)
        self.assertIsNone(r["safe"])  # mức tốt nhất đã bán được 100%: không cần mức "chắc ăn" riêng
        self.assertEqual(set(r["by_slot"]), {f"{d}-{h}" for d in range(7) for h in (0, 1)})
        # giá trong ngày chỉ nhích 5%: treo cao bao nhiêu cũng không bù được phí -> không có mức lời
        flat = [100] * 24
        flat[21] = 105
        r2 = analysis.list_24h(self.hourly(flat * 8), fee_rate=0.132, buy_hours={9})
        self.assertIsNone(r2["best"])
        self.assertIsNone(analysis.list_24h(self.hourly(day * 1), fee_rate=0.132))  # chưa đủ dữ liệu
        # mua rẻ hơn mọi lần trong lịch sử: không học được từ lần nào giá thấp như vậy -> chưa tính (không đoán bừa)
        self.assertIsNone(analysis.list_24h(self.hourly(day * 8), fee_rate=0.132, buy_hours={9}, max_buy=50))

    def test_weekly_flip(self):
        # 4 tuần: sáng thứ 4 rẻ (80, rẻ nhất lúc 6h = 70), tối thứ 7 đắt (130, đắt nhất lúc 21h = 140), còn lại 100
        t0 = datetime(2026, 11, 2)  # thứ 2
        pts = []
        for d in range(28):
            day = t0 + timedelta(days=d)
            for h in range(24):
                p = 100
                if day.weekday() == 2 and 1 <= h < 13:
                    p = 70 if h == 6 else 80
                if day.weekday() == 5 and h >= 13:
                    p = 140 if h == 21 else 130
                pts.append((day + timedelta(hours=h), p))
        w = analysis.weekly_flip(pts, fee_rate=0.132)
        b = w["best"][0]
        self.assertEqual((b["buy"], b["sell"]), ("2-0", "5-1"))   # mua sáng thứ 4, bán tối thứ 7
        self.assertEqual((b["buy_hour"], b["sell_hour"]), (6, 21))
        self.assertAlmostEqual(b["median_pct"], (130 * 0.868 / 80 - 1) * 100, places=0)
        self.assertEqual(b["win_pct"], 100)
        self.assertIsNone(analysis.weekly_flip(pts[:24 * 5], fee_rate=0.132))  # chưa đủ dữ liệu

    def test_list_24h_weekday(self):
        # 5 tuần: chỉ tối thứ 7 giá vọt lên 130, ngày khác đi ngang 100 -> mua sáng thứ 7 treo +20% thì bay,
        # mua sáng thứ 3 treo +20% thì gần như không bán được (gộp mọi ngày sẽ đoán sai cho thứ 3)
        t0 = datetime(2026, 11, 2)  # thứ 2
        pts = []
        for d in range(35):
            day = t0 + timedelta(days=d)
            pts += [(day + timedelta(hours=h), 130 if day.weekday() == 5 and h == 21 else 100) for h in range(24)]
        r = analysis.list_24h(pts, fee_rate=0.132, buy_hours={9}, when=datetime(2026, 12, 8, 9))  # thứ 3
        sat, tue = r["by_slot"]["5-0"], r["by_slot"]["1-0"]
        self.assertGreaterEqual(sat["max_fill_profitable"], 50)   # cùng thứ được tính nặng hơn hẳn
        self.assertLessEqual(tue["max_fill_profitable"], 25)
        self.assertGreater(sat["max_fill_profitable"], 2 * tue["max_fill_profitable"])
        self.assertEqual(r["max_fill_profitable"], tue["max_fill_profitable"])  # trường ngoài = lúc `when`

    def test_sell_24h(self):
        # giá thường 100; ngày nào cũng có lúc lên 120 -> treo 120 vẫn bán được hết trong 24 giờ
        day = [100] * 24
        day[20] = 120
        r = analysis.sell_24h(self.hourly(day * 8), fee_rate=0.132, deposit_rate=0.03)
        self.assertEqual(r["normal"], 100)
        self.assertEqual(r["best"]["price"], 120)            # ngay dưới 120 (giá chợ lúc treo 100 x 1,195)
        self.assertGreaterEqual(r["best"]["fill_pct"], 90)   # treo lúc giá đang 120 thì không vượt được nữa
        self.assertAlmostEqual(r["best"]["net"], 100 * r["best"]["m"] * 0.868, places=1)
        self.assertIsNone(r["safe"])
        # chỉ 1/4 số ngày lên 140: treo 140 rủi ro cao, mức tốt nhất vẫn là 120
        days = []
        for d in range(8):
            x = list(day)
            if d % 4 == 0:
                x[20] = 140
            days += x
        r2 = analysis.sell_24h(self.hourly(days), fee_rate=0.132)
        self.assertEqual(r2["best"]["price"], 120)
        self.assertIsNone(analysis.sell_24h(self.hourly(day), fee_rate=0.132))  # chưa đủ dữ liệu

    def test_weekday_profile(self):
        # 3 tuần, giá tăng dần đều (xu hướng) + Chủ nhật đắt hơn 10%, Thứ 3 rẻ hơn 5%
        t0 = datetime(2026, 10, 5)  # Thứ 2
        pts = []
        for d in range(21):
            day = t0 + timedelta(days=d)
            level = 100 * (1 + 0.01 * d) * (1.10 if day.weekday() == 6 else 0.95 if day.weekday() == 1 else 1)
            pts += [(day + timedelta(hours=h), level) for h in range(24)]
        w = analysis.weekday_profile(pts)
        self.assertEqual(max(w, key=lambda k: w[k]["pct"]), 6)   # Chủ nhật bán tốt nhất
        self.assertEqual(min(w, key=lambda k: w[k]["pct"]), 1)   # Thứ 3 rẻ nhất
        self.assertAlmostEqual(w[6]["pct"], 10, delta=2)         # không bị xu hướng tăng làm lệch nhiều
        self.assertEqual(w[2]["days"], 3)
        # ngày thiếu giờ (ít hơn 18 giờ có giá) không tính
        self.assertEqual(analysis.weekday_profile(pts[:24 * 2] + [(t0 + timedelta(days=5, hours=1), 999)]), {})

    def test_craft_plan(self):
        a = {"id": "A", "minutes": 480, "profit": 100, "cost": 10}   # 8 giờ
        b = {"id": "B", "minutes": 960, "profit": 150, "cost": 20}   # 16 giờ
        # vào game 8h-24h: món 8 giờ chế 08:00 và 16:00 (xong 00:00 lúc ngủ, sáng mới chế tiếp) -> 2 lần/ngày
        p = analysis.craft_plan([a], 8, 24)
        self.assertEqual((p["profit_per_day"], p["crafts_per_day"], p["period_days"]), (200, 2, 1))
        self.assertEqual([x["start"] for x in p["plan"]], [480, 960])
        self.assertEqual(analysis.craft_plan([b], 8, 24)["profit_per_day"], 150)  # 16 giờ: 1 lần/ngày
        # xen 2 món: 08:00 chế 8 giờ, 16:00 chế 16 giờ chạy qua đêm -> dùng kín 24 giờ
        p = analysis.craft_plan([a, b], 8, 24)
        self.assertEqual(p["profit_per_day"], 250)
        self.assertEqual([(x["id"], x["start"]) for x in p["plan"]], [("A", 480), ("B", 960)])
        self.assertEqual((p["busy_pct"], p["cost_per_day"]), (100, 30))
        # món 30 giờ: 08:00 -> 14:00 hôm sau -> 20:00 ngày 3 -> 02:00 (ngủ) -> 08:00: 3 lần / 4 ngày
        p = analysis.craft_plan([{"id": "C", "minutes": 1800, "profit": 400}], 8, 24)
        self.assertEqual((p["profit_per_day"], p["period_days"]), (300, 4))
        # món lỗ thì không chế
        self.assertIsNone(analysis.craft_plan([{"id": "D", "minutes": 60, "profit": -5}], 8, 24))

    def test_assess_verdicts(self):
        day = [80] * 6 + [100] * 6 + [120] * 6 + [100] * 6
        pts = self.hourly(day * 4 + [78])
        a = analysis.analyze(pts, 0.1)
        self.assertEqual(analysis.assess(a, pts, 0.1)["verdict"], "buy")
        pts = self.hourly(day * 4 + [125])
        a = analysis.analyze(pts, 0.1)
        self.assertEqual(analysis.assess(a, pts, 0.1)["verdict"], "wait")
        self.assertEqual(analysis.assess(analysis.analyze(pts[:2], 0.1), pts[:2], 0.1)["verdict"], "unknown")


class ImportTest(unittest.TestCase):
    def setUp(self):
        fd, self.db = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.store = app.Store(self.db)
        import dfloadout
        dfloadout.ensure_schema(self.store)  # app tạo các bảng này lúc khởi động

    def tearDown(self):
        self.store.conn.close()
        os.remove(self.db)

    def test_paste_lines(self):
        text = "Heart of Africa: 16.400.000\nMicro Reactor 10.2m\nLaptop; 5,240,000\nAK-47 Mag 30, 1.2m\n# ghi chú\nhỏng"
        added, errors = app.import_text(self.store, text)
        self.assertEqual(added, 4)
        self.assertEqual(len(errors), 1)
        got = {r["item"]: r["price"] for r in self.store.export_rows()}
        self.assertEqual(got, {"Heart of Africa": 16400000, "Micro Reactor": 10200000,
                               "Laptop": 5240000, "AK-47 Mag 30": 1200000})

    def test_trades_buy_partial_sell(self):
        tid = self.store.add_trade("5.56x45mm M855", 240, total="129.840", bought_at="2026-10-17 05:10")
        t = self.store.trades()[0]
        self.assertEqual((t["qty"], t["buy_price"], t["item"]), (240, 541, "5.56x45mm M855"))
        self.store.sell_trade(tid, 100, "760", sold_at="2026-10-18 00:30")
        open_, sold = sorted(self.store.trades(), key=lambda r: r["sold_at"] is not None)
        self.assertEqual((open_["qty"], open_["sold_at"]), (140, None))
        self.assertEqual((sold["qty"], sold["sell_price"], sold["buy_price"]), (100, 760, 541))
        self.store.sell_trade(tid, None, "770")  # bán nốt phần còn lại
        self.assertTrue(all(r["sold_at"] for r in self.store.trades()))
        with self.assertRaises(ValueError):
            self.store.sell_trade(tid, 1, "770")  # đã bán hết
        with self.assertRaises(ValueError):
            self.store.add_trade("M855", 0, price="500")

    def test_save_and_edit_recipe(self):
        rid = self.store.save_recipe({"workshop": "ammo", "output": "5.56x45mm M855A1", "output_qty": "60",
                                      "craft_hours": "2", "craft_minutes": "30",
                                      "materials": [{"item": "Thuốc súng", "qty": "3"}, {"item": "Vỏ đạn", "qty": "2", "price": "1.5k"},
                                                    {"item": "", "qty": ""}]})
        r = self.store.recipes()[0]
        self.assertEqual((r["output"], r["output_qty"], r["craft_minutes"]), ("5.56x45mm M855A1", 60, 150))
        self.assertEqual([(m["name"], m["qty"], m["manual_price"]) for m in r["materials"]],
                         [("Thuốc súng", 3, None), ("Vỏ đạn", 2, 1500)])
        self.store.save_recipe({"id": rid, "workshop": "ammo", "output": "5.56x45mm M855A1", "output_qty": "60",
                                "craft_hours": "3", "materials": [{"item": "Thuốc súng", "qty": "4"}]})
        r = self.store.recipes()
        self.assertEqual(len(r), 1)
        self.assertEqual((r[0]["craft_minutes"], len(r[0]["materials"])), (180, 1))
        with self.assertRaises(ValueError):
            self.store.save_recipe({"workshop": "ammo", "output": "X", "output_qty": "1", "craft_hours": "1", "materials": []})

    def test_backup_once_per_day_and_keep_limit(self):
        import shutil
        self.store.add_price("Laptop", 5000)
        target = app.backup_db(self.store, self.db, keep=3)
        self.assertTrue(os.path.exists(target))
        self.assertEqual(app.backup_db(self.store, self.db, keep=3), target)  # cùng ngày: không sao lưu lại
        folder = os.path.dirname(target)
        stem = os.path.splitext(os.path.basename(self.db))[0]
        for d in ("2026-01-01", "2026-01-02", "2026-01-03"):  # bản cũ giả
            shutil.copy(target, os.path.join(folder, f"{stem}-{d}.db"))
        app.backup_db(self.store, self.db, keep=3)
        left = sorted(f for f in os.listdir(folder) if f.startswith(stem + "-"))
        self.assertEqual(len(left), 3)
        self.assertNotIn(f"{stem}-2026-01-01.db", left)
        import sqlite3
        c = sqlite3.connect(target)
        self.assertEqual(c.execute("SELECT COUNT(*) FROM prices").fetchone()[0], 1)  # bản sao có dữ liệu
        c.close()
        shutil.rmtree(folder)

    def test_failed_listings(self):
        # bán sau 3 lần treo: 2 lần đầu (2.300, 2.250) không bán được -> mỗi lần mất cọc; ghi kèm lúc bán hoặc sửa sau
        tid = self.store.add_trade("Đạn A", 100, price="1.800")
        self.store.sell_trade(tid, 100, "2.200", failed="2.300 2.250")
        t = self.store.trades()[0]
        self.assertEqual(json.loads(t["failed_listings"]), [2300, 2250])
        self.store.set_failed_listings(tid, "")  # sửa: thật ra bán ngay lần đầu
        self.assertIsNone(self.store.trades()[0]["failed_listings"])
        with self.assertRaises(ValueError):
            self.store.set_failed_listings(tid, "2.300 abc")
        # từ trang web
        self.assertEqual(self.store.apply_web_ops([{"id": "x1", "ts": "1", "kind": "listings", "uid": t["uid"], "failed": [2400]}]), (1, 0))
        self.assertEqual(json.loads(self.store.trades()[0]["failed_listings"]), [2400])

    def test_web_trade_ops(self):
        # lệnh ghi từ trang web: mua, bán một phần, bán hết phần còn lại, xoá — theo mã lệnh, áp lại không bị trùng
        ops = [
            {"id": "o1", "ts": "2026-12-09T08:00", "kind": "add", "uid": "w1", "item": "Đạn A", "qty": 100, "price": "1.000",
             "bought_at": "2026-12-09T08:00"},
            {"id": "o2", "ts": "2026-12-09T09:00", "kind": "sell", "uid": "w1", "qty": 40, "price": "1.300",
             "sold_at": "2026-12-09T20:00"},
            {"id": "o3", "ts": "2026-12-09T10:00", "kind": "add", "uid": "w2", "item": "Đạn B", "qty": 5, "total": "500"},
            {"id": "o4", "ts": "2026-12-09T11:00", "kind": "delete", "uid": "w2"},
            {"id": "o5", "ts": "2026-12-09T12:00", "kind": "sell", "uid": "khong-co", "qty": 1, "price": 1},
        ]
        self.assertEqual(self.store.apply_web_ops(ops), (4, 1))
        trades = {t["uid"]: t for t in self.store.trades()}
        self.assertEqual(set(trades), {"w1", "w1:o2"})
        self.assertEqual((trades["w1"]["qty"], trades["w1"]["sold_at"]), (60, None))       # còn giữ 60
        self.assertEqual((trades["w1:o2"]["qty"], trades["w1:o2"]["sell_price"]), (40, 1300))
        self.assertEqual(self.store.apply_web_ops(ops), (0, 0))                              # đã áp: bỏ qua
        err = self.store.query("SELECT error FROM web_ops WHERE id = 'o5'")[0]["error"]
        self.assertIn("không thấy lệnh", err)
        # máy nhà đẩy bản dữ liệu khác lên (chưa có các thao tác này): áp lại ra đúng như trên
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        other = app.Store(path)
        try:
            self.assertEqual(other.apply_web_ops(list(reversed(ops))), (4, 1))
            self.assertEqual({t["uid"]: t["qty"] for t in other.trades()}, {"w1": 60, "w1:o2": 40})
        finally:
            other.conn.close()
            os.remove(path)

    def test_prune_old_prices(self):
        now = datetime(2026, 12, 31, 12)
        for d in (1, 50, 95, 200):  # giá cách đây 1, 50, 95, 200 ngày
            self.store.add_price("Đạn A", 100, observed_at=(now - timedelta(days=d)).isoformat())
        self.store.save_settings({"keep_days": "90", "days": "7"})
        self.assertEqual(self.store.prune_prices(now), 2)          # bỏ 2 giá cũ hơn 90 ngày
        self.store.save_settings({"keep_days": "30", "days": "90"})
        self.assertEqual(self.store.prune_prices(now), 0)          # khung thời gian 90 ngày: vẫn giữ đủ 90 ngày
        self.store.save_settings({"keep_days": "30", "days": "7"})
        self.assertEqual(self.store.prune_prices(now), 1)
        self.store.save_settings({"keep_days": "0"})
        self.assertEqual(self.store.prune_prices(now + timedelta(days=999)), 0)  # 0 = không xoá
        self.assertEqual(self.store.query("SELECT COUNT(*) AS n FROM prices")[0]["n"], 1)

    def test_favorites(self):
        self.store.add_price("Đạn A", 100, observed_at=datetime(2026, 10, 1).isoformat())
        iid = self.store.items()[0]["id"]
        self.store.set_favorite("item", iid)
        self.store.set_favorite("item", iid)  # bấm 2 lần không bị trùng
        self.assertEqual(len(self.store.favorites()), 1)
        self.store.execute("DELETE FROM items WHERE id = ?", (iid,))
        self.assertEqual(self.store.favorites(), [])  # món đã xoá thì không còn trong yêu thích
        with self.assertRaises(ValueError):
            self.store.set_favorite("x", 1)

    def test_target_ammo(self):
        self.assertIsNone(app.target_info(self.store, 7))  # chưa chọn
        t0 = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=5)
        for d in range(4):  # rẻ nhất lúc 5h (ngoài giờ làm), trong giờ hành chính rẻ nhất lúc 10h
            for h in range(24):
                self.store.add_price("5.56 M855", 400 if h == 5 else 450 if h == 10 else 500,
                                     observed_at=(t0 + timedelta(days=d, hours=h)).isoformat())
        self.store.save_settings({"target_item": "  5.56   M855 ", "target_qty": "300"})
        self.assertEqual(self.store.settings()["target_item"], "5.56 M855")  # chữ: không bị kiểm tra là số
        t = app.target_info(self.store, 30)
        self.assertEqual((t["name"], t["qty"], t["buy_hour"], t["price"]), ("5.56 M855", 300, 10, 450))
        self.assertEqual((t["cheapest_hour"], t["cheapest_price"]), (5, 400))
        with self.assertRaises(ValueError):
            self.store.save_settings({"target_qty": "abc"})
        # trang chỉ xem: tính sẵn cho mọi loại đạn để đổi trên điện thoại (đồ không phải đạn thì bỏ)
        self.store.add_price("Băng gạc", 100, observed_at=t0.isoformat())
        for ext, name, cat in (("1", "5.56 M855", "Đạn súng trường"), ("2", "Băng gạc", "Y tế")):
            iid = self.store.query("SELECT id FROM items WHERE name = ?", (name,))[0]["id"]
            self.store.execute("INSERT INTO ext_items(ext_id, item_id, category) VALUES (?, ?, ?)", (ext, iid, cat))
        opts = app.target_options(self.store, 30)
        self.assertEqual(list(opts), ["5.56 M855"])
        self.assertEqual(opts["5.56 M855"]["buy_hour"], 10)
        self.assertEqual(app.target_info(self.store, 30, "")["name"] if app.target_info(self.store, 30, "") else None, None)

    def test_csv_roundtrip_and_case_insensitive_names(self):
        csv_text = "item,price,observed_at,qty,note\nLaptop,5000000,2026-10-01T10:00:00,2,\nlaptop,5100000,2026-10-01 12:00,,re\n"
        added, errors = app.import_text(self.store, csv_text)
        self.assertEqual((added, errors), (2, []))
        items = self.store.items()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["last_price"], 5100000)


if __name__ == "__main__":
    unittest.main()
