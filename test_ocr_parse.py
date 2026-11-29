import json
import os
import shutil
import tempfile
import unittest

import ocr_parse

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLE_PNG = os.path.join(HERE, "samples", "san-dau-gia-mau.png")
SAMPLE_OCR = os.path.join(HERE, "samples", "san-dau-gia-mau.ocr.json")
SAMPLE_EXPECTED = [
    ("Heart of Africa", 16426664), ("Micro Reactor", 10258809), ("Medical Ventilator", 9373361),
    ("Armored Vehicle Battery", 7703082), ("Laptop", 5242811), ("High-Power Vacuum Cleaner", 4357158),
    ("Portable Military Radar", 2908945), ("Eastern Suspension Bridge", 2650000),
]


def line(*words, y=100, h=16):
    """Dựng một dòng OCR giả: mỗi từ là (chữ, x). Độ rộng ước lượng 9px/ký tự."""
    return {"text": " ".join(t for t, _ in words),
            "words": [{"text": t, "x": x, "y": y, "w": 9 * len(t), "h": h} for t, x in words]}


class PriceRunTest(unittest.TestCase):
    def prices(self, *words):
        return [r["price"] for r in ocr_parse.extract({"lines": [line(("Laptop", 10), *words)]})]

    def test_formats(self):
        self.assertEqual(self.prices(("16,426,664", 300)), [16426664])
        self.assertEqual(self.prices(("16.426.664", 300)), [16426664])
        self.assertEqual(self.prices(("16.4M", 300)), [16400000])
        self.assertEqual(self.prices(("850k", 300)), [850000])

    def test_split_groups_and_ocr_confusions(self):
        self.assertEqual(self.prices(("16", 300), ("426", 322), ("664", 352)), [16426664])
        self.assertEqual(self.prices(("IO", 300), ("258", 322), ("809", 352)), [10258809])
        self.assertEqual(self.prices(("2650", 300), ("ooo", 340)), [2650000])
        self.assertEqual(self.prices(("04357158", 300)), [4357158])  # biểu tượng tiền bị đọc thành 0

    def test_coin_icon_prefix_is_ignored(self):
        self.assertEqual(self.prices(("e", 280), ("9", 300), ("373", 312), ("361", 342)), [9373361])
        self.assertEqual(self.prices(("0", 280), ("10", 300), ("258", 322), ("809", 352)), [10258809])

    def test_small_numbers_are_not_prices(self):
        self.assertEqual(self.prices(("25", 300)), [])
        self.assertEqual(self.prices(("x3", 300)), [])
        self.assertEqual(self.prices(("12:30", 300)), [])

    def test_far_apart_numbers_are_not_merged(self):
        rows = ocr_parse.extract({"lines": [line(("Laptop", 10), ("5,242,811", 300), ("128", 700))]})
        self.assertEqual([r["price"] for r in rows], [5242811])

    def test_truncated_price_is_flagged(self):
        rows = ocr_parse.extract({"lines": [line(("Laptop", 10), ("4", 300), ("357", 312), ("n58", 342))]})
        self.assertEqual(rows[0]["price"], 4357)
        self.assertTrue(rows[0]["uncertain"])


class PairingTest(unittest.TestCase):
    def test_list_layout_picks_leftmost_name_not_category(self):
        ocr = {"lines": [
            line(("Vật", 110), ("phẩm", 140), ("Loại", 560), ("Giá", 820), y=90),
            line(("Heart", 110), ("of", 163), ("Africa", 185), y=150),
            line(("Collectible", 560), y=151),
            line(("16,426,664", 846), y=148),
            line(("Laptop", 110), y=220),
            line(("Electronics", 560), y=221),
            line(("5,242,811", 846), y=218),
        ]}
        rows = ocr_parse.extract(ocr)
        self.assertEqual([(r["name"], r["price"]) for r in rows],
                         [("Heart of Africa", 16426664), ("Laptop", 5242811)])
        self.assertFalse(any(r["uncertain"] for r in rows))

    def test_card_layout_name_above_price(self):
        ocr = {"lines": [
            line(("Micro", 100), ("Reactor", 155), y=100),
            line(("Laptop", 400), y=100),
            line(("10,258,809", 100), y=124),
            line(("5,242,811", 400), y=124),
        ]}
        rows = ocr_parse.extract(ocr)
        self.assertEqual([(r["name"], r["price"]) for r in rows],
                         [("Micro Reactor", 10258809), ("Laptop", 5242811)])

    def test_price_from_number_pass_fills_gap(self):
        ocr = {"lines": [line(("Laptop", 10))],
               "number_lines": [line(("5", 300), ("242", 312), ("811", 342))]}
        self.assertEqual(ocr_parse.extract(ocr)[0]["price"], 5242811)

    def test_number_pass_does_not_duplicate(self):
        ocr = {"lines": [line(("Laptop", 10), ("5,242,811", 300))],
               "number_lines": [line(("5", 300), ("242", 312), ("811", 342))]}
        self.assertEqual(len(ocr_parse.extract(ocr)), 1)

    def test_price_without_name_is_kept_for_user_to_fill(self):
        rows = ocr_parse.extract({"lines": [line(("5,242,811", 300))]})
        self.assertEqual(rows, [{"name": "", "raw_name": "", "matched": False, "price": 5242811, "uncertain": True}])

    def test_known_name_restores_vietnamese(self):
        rows = ocr_parse.extract({"lines": [line(("Bang", 10), ("gac", 60), ("35,000", 300))]},
                                 known_names=["Băng gạc", "Thuốc hồi máu"])
        self.assertEqual((rows[0]["name"], rows[0]["matched"]), ("Băng gạc", True))


class SampleTest(unittest.TestCase):
    def check(self, rows):
        got = {(r["name"], r["price"]) for r in rows}
        exact = [e for e in SAMPLE_EXPECTED if e in got]
        self.assertGreaterEqual(len(exact), 7, rows)
        # giá nào sai thì phải được đánh dấu để người dùng kiểm tra
        for r in rows:
            if (r["name"], r["price"]) not in SAMPLE_EXPECTED:
                self.assertTrue(r["uncertain"], r)

    def test_saved_ocr_output(self):
        with open(SAMPLE_OCR, encoding="utf-8") as f:
            self.check(ocr_parse.extract(json.load(f)))

    @unittest.skipUnless(os.name == "nt" and shutil.which("powershell"), "cần Windows OCR")
    def test_windows_ocr_on_sample_image(self):
        import app
        with tempfile.TemporaryDirectory() as tmp:
            out = app.run_ocr(SAMPLE_PNG, tmp)
        self.check(ocr_parse.extract(out))


if __name__ == "__main__":
    unittest.main()
