"""変換 (索引と PDF) のテスト。

フィクスチャは 2026-12-03 に実際に取得した索引 HTML と
被害報 PDF (tests/fixtures/fdma/、出典は同 CAPTURE.md)。
Node 版 tests/convert.test.ts の鏡像。
"""

import unittest
from pathlib import Path

import _bootstrap  # noqa: F401
from aegis_lib_fdma import (
    fdma_file_stem,
    fdma_key_stem,
    is_hash_file_stem,
    parse_fdma_index,
    parse_fdma_number,
    parse_fdma_report,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "fdma"


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


class TestIndex(unittest.TestCase):
    def test_entries(self):
        index = parse_fdma_index(fixture("info.html").decode("utf-8"))
        self.assertTrue(index.ok)
        self.assertEqual(len(index.value), 30)

    def test_structured_stem(self):
        index = parse_fdma_index(fixture("info.html").decode("utf-8"))
        ooame = next(e for e in index.value if e.file_stem == "20260827ooame")
        self.assertEqual(ooame.report_no, 36)
        self.assertEqual(ooame.key_stem, "20260827ooame")
        self.assertEqual(
            ooame.pdf_url,
            "https://www.fdma.go.jp/disaster/info/items/20260827ooame36.pdf",
        )

    def test_hash_stem_uses_title(self):
        index = parse_fdma_index(fixture("info.html").decode("utf-8"))
        kumamoto67 = next(
            e for e in index.value if e.file_stem == "5b59fd22bf143176cd7d412eb0349c79796eac"
        )
        self.assertEqual(kumamoto67.report_no, 67)
        self.assertRegex(kumamoto67.key_stem, r"^title-[0-9a-f]{16}$")
        report = parse_fdma_report(fixture("5b59fd22bf143176cd7d412eb0349c79796eac56.pdf"))
        self.assertTrue(report.ok)
        self.assertEqual(kumamoto67.title_core, report.value.title_core)

    def test_no_links_fails(self):
        index = parse_fdma_index("<html><body>被害報はありません</body></html>")
        self.assertFalse(index.ok)


class TestStemAndNumber(unittest.TestCase):
    def test_file_stem(self):
        self.assertEqual(fdma_file_stem("20260827ooame36.pdf"), "20260827ooame")
        self.assertEqual(fdma_file_stem("202606240624ooame10.pdf"), "202606240624ooame")
        self.assertEqual(fdma_file_stem("20260918taihuu25gou26.pdf"), "20260918taihuu25gou")
        self.assertEqual(fdma_file_stem("torimatome.pdf"), "torimatome")

    def test_hash_detection(self):
        self.assertTrue(is_hash_file_stem("5b59fd22bf143176cd7d412eb0349c79796eac56.pdf"))
        self.assertFalse(is_hash_file_stem("20260827ooame36.pdf"))
        self.assertEqual(fdma_key_stem("20260827ooame36.pdf", "令和8年8月27日からの大雨"), "20260827ooame")
        self.assertRegex(
            fdma_key_stem("5b59fd22bf143176cd7d412eb0349c79796eac56.pdf", "令和8年熊本地震"),
            r"^title-[0-9a-f]{16}$",
        )

    def test_number(self):
        self.assertEqual(parse_fdma_number("89,705"), 89705)
        self.assertEqual(parse_fdma_number("４３"), 43)
        self.assertEqual(parse_fdma_number("0"), 0)
        self.assertIsNone(parse_fdma_number(""))
        self.assertIsNone(parse_fdma_number("―"))


class TestReports(unittest.TestCase):
    def test_kumamoto5(self):
        report = parse_fdma_report(fixture("20260119kumamotoamakusajisin5.pdf"))
        self.assertTrue(report.ok)
        v = report.value
        self.assertEqual(v.report_no, 5)
        self.assertEqual(v.published_at, "2026-11-26T17:00:00+09:00")
        self.assertEqual(len(v.damage.prefectures), 1)
        row = v.damage.prefectures[0]
        self.assertEqual(row.name, "熊本県")
        self.assertEqual(row.injured_minor, 3)
        self.assertEqual(row.houses_partial, 27)
        # 空欄は未報告 (None) で、0 とは区別される
        self.assertIsNone(row.deaths)
        self.assertEqual(v.evacuation.note, "発令されていた避難指示は全て解除")
        self.assertEqual(len(v.hq), 1)
        self.assertEqual(v.hq[0].body, "災害警戒本部")
        self.assertIsNone(v.hq[0].abolished)

    def test_aichi_form_xobject(self):
        report = parse_fdma_report(fixture("20261108aichikentoubujishin4.pdf"))
        self.assertTrue(report.ok)
        aichi = next(r for r in report.value.damage.prefectures if r.name == "愛知県")
        self.assertEqual(aichi.injured_serious, 1)
        self.assertEqual(aichi.injured_minor, 20)
        self.assertEqual(aichi.houses_partial, 3)

    def test_ooame36_evacuation(self):
        report = parse_fdma_report(fixture("20260827ooame36.pdf"))
        self.assertTrue(report.ok)
        v = report.value
        self.assertEqual(v.damage.total.deaths, 2)
        self.assertEqual(v.damage.total.houses_total, 4660)
        self.assertEqual(len(v.evacuation.prefectures), 2)
        self.assertEqual(v.evacuation.total.instruction_persons, 18)
        # 避難表の行が被害表へ混入していないこと
        self.assertFalse(
            any(r.name == "静岡県" and r.injured_total == 1 for r in v.damage.prefectures)
        )

    def test_ooame10_explicit_zero(self):
        report = parse_fdma_report(fixture("202606240624ooame10.pdf"))
        self.assertTrue(report.ok)
        kagoshima = next(r for r in report.value.damage.prefectures if r.name == "鹿児島県")
        self.assertEqual(kagoshima.injured_minor, 0)
        self.assertEqual(kagoshima.human_total, 0)

    def test_kumamoto67_comma_and_tc(self):
        report = parse_fdma_report(fixture("5b59fd22bf143176cd7d412eb0349c79796eac56.pdf"))
        self.assertTrue(report.ok)
        v = report.value
        self.assertEqual(v.damage.total.deaths, 43)
        self.assertEqual(v.damage.total.houses_total, 89725)
        fukuoka = next(r for r in v.damage.prefectures if r.name == "福岡県")
        # Tc で間隔を開けた単独数字が隣のセルと結合していないこと
        self.assertEqual(fukuoka.injured_serious, 1)
        self.assertEqual(fukuoka.injured_minor, 1)
        self.assertEqual(fukuoka.houses_total, 8)
        self.assertEqual(len(v.hq), 2)
        self.assertEqual(v.hq[0].established.at_iso, "2026-07-28T16:27:00+09:00")

    def test_torimatome_fails(self):
        report = parse_fdma_report(fixture("torimatome.pdf"))
        self.assertFalse(report.ok)
        self.assertIn("単位行", report.reason)

    def test_non_pdf_fails(self):
        report = parse_fdma_report("これは PDF ではありません".encode("utf-8"))
        self.assertFalse(report.ok)


if __name__ == "__main__":
    unittest.main()
