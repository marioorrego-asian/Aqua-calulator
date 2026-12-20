import unittest

import points as p


class PointsTests(unittest.TestCase):
    def test_base_time_is_1000(self):
        self.assertEqual(p.points_from_time(46.40, 46.40), 1000)

    def test_cubic(self):
        self.assertEqual(p.points_from_time(100, 200), 125)
        self.assertEqual(p.points_from_time(50, 100), 125)

    def test_floor_not_round(self):
        # (100/101)^3 * 1000 = 970.5 -> 970 (rounding would give 971)
        self.assertEqual(p.points_from_time(100, 101), 970)

    def test_time_from_points_roundtrip(self):
        for base in (20.88, 46.40, 219.96):
            for pts in (400, 575, 649, 1000, 1010):
                t = p.time_from_points(base, pts)
                self.assertGreaterEqual(p.points_from_time(base, t), pts)
                self.assertLess(p.points_from_time(base, round(t + 0.01, 2)), pts)

    def test_parse_and_format(self):
        self.assertEqual(p.parse_time("00:54.80"), 54.8)
        self.assertEqual(p.parse_time("1:05,50"), 65.5)
        self.assertIsNone(p.parse_time("abc"))
        self.assertIsNone(p.parse_time(""))
        self.assertEqual(p.format_time(219.96), "3:39.96")
        self.assertEqual(p.format_time(57.09), "57.09")
        self.assertEqual(p.format_time(60.0), "1:00.00")

    def test_gender(self):
        self.assertEqual(p.normalize_gender("Herrar"), "M")
        self.assertEqual(p.normalize_gender("Damer"), "F")
        self.assertEqual(p.normalize_gender("Female"), "F")
        self.assertEqual(p.normalize_gender("Male"), "M")
        self.assertIsNone(p.normalize_gender("???"))

    def test_real_swims_2026_scm_men(self):
        # Real results checked against what the site shows (SCM 2026 table, men).
        cases = [
            ("Freestyle", 200, "1:54.75", 634),
            ("Backstroke", 100, "58.31", 563),
            ("Breaststroke", 100, "1:07.74", 543),
            ("Butterfly", 100, "53.95", 690),
            ("Individual Medley", 200, "2:06.69", 634),  # 634.77: rounding would give 635
        ]
        total = 0
        for cat, dist, time, expected in cases:
            base, year = p.lookup_base_time(2026, "SCM", "M", dist, cat)
            self.assertEqual(year, 2026)
            pts = p.points_from_time(base, p.parse_time(time))
            self.assertEqual(pts, expected, f"{dist} {cat}")
            total += pts
        self.assertEqual(total, 3064)

    def test_base_time_tables_complete(self):
        tables = p.load_base_times()["tables"]["2026"]
        for course, n in (("SCM", 18), ("LCM", 17)):
            for gender in ("M", "F"):
                self.assertEqual(len(tables[course][gender]), n, f"{course} {gender}")

    def test_importer_handles_stray_space_before_colon(self):
        import sys, os
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools"))
        from import_base_times import parse_tables
        text = "LCM (50m) 2025\n200m Medley 1 :54.00 114.00 2 :06.12 126.12\n"
        got = parse_tables(text)[("2025", "LCM")]
        self.assertEqual(got["M"]["200 Individual Medley"], 114.0)
        self.assertEqual(got["F"]["200 Individual Medley"], 126.12)

    def test_january_scm_swim_uses_previous_year_table(self):
        year = p.table_year("SCM", 2026, 1)
        base, used = p.lookup_base_time(year, "SCM", "M", 100, "Backstroke")
        self.assertEqual((base, used), (48.33, 2025))

    def test_2004_table_is_complete_and_historical(self):
        data = p.load_base_times()
        self.assertIn("2004", data["historical"])
        for course, n in (("LCM", 17), ("SCM", 18)):
            for gender in ("M", "F"):
                self.assertEqual(len(data["tables"]["2004"][course][gender]), n, f"{course} {gender}")
        self.assertEqual(data["tables"]["2004"]["LCM"]["M"]["100 Freestyle"], 48.30)
        self.assertEqual(data["tables"]["2004"]["SCM"]["F"]["1500 Freestyle"], 956.32)   # 15:56.32
        self.assertEqual(data["tables"]["2004"]["LCM"]["F"]["100 Backstroke"], 60.29)    # 1:00.29

    def test_2004_only_used_when_asked_for_explicitly(self):
        # exact year -> 2004 table
        self.assertEqual(p.lookup_base_time(2004, "LCM", "M", 100, "Freestyle"), (48.30, 2004))
        # years without a table must NOT fall back to 2004 (nearest regular table is used instead)
        for year in (2003, 2010, 2020, 2024):
            _, used = p.lookup_base_time(year, "LCM", "M", 100, "Freestyle")
            self.assertEqual(used, 2025, year)

    def test_scm_table_year(self):
        self.assertEqual(p.table_year("SCM", 2026, 1), 2025)
        self.assertEqual(p.table_year("SCM", 2026, 10), 2026)
        self.assertEqual(p.table_year("LCM", 2026, 1), 2026)


if __name__ == "__main__":
    unittest.main()
