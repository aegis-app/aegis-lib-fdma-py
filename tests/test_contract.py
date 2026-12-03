"""言語間契約テスト。

共有フィクスチャに対する Python 版の出力 (to_dict) が、
Node 版の出力そのものである期待値 JSON
(tests/fixtures/expected/) と完全一致することを固定する
(SPLIT-PLAN §7.2)。
"""

import json
import unittest
from pathlib import Path

import _bootstrap  # noqa: F401
from aegis_lib_fdma import parse_fdma_index, parse_fdma_report

ROOT = Path(__file__).resolve().parent
FIXTURES = ROOT / "fixtures" / "fdma"
EXPECTED = ROOT / "fixtures" / "expected"


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def expected(name: str):
    return json.loads((EXPECTED / name).read_text(encoding="utf-8"))


class TestContract(unittest.TestCase):
    def test_index(self):
        index = parse_fdma_index(fixture("info.html").decode("utf-8"))
        self.assertTrue(index.ok)
        self.assertEqual([e.to_dict() for e in index.value], expected("index.json"))

    def test_reports(self):
        cases = [
            ("20260119kumamotoamakusajisin5.pdf", "report_20260119kumamotoamakusajisin.json"),
            ("20261108aichikentoubujishin4.pdf", "report_20261108aichikentoubujishin.json"),
            ("20260827ooame36.pdf", "report_20260827ooame.json"),
            ("202606240624ooame10.pdf", "report_202606240624ooame.json"),
            ("5b59fd22bf143176cd7d412eb0349c79796eac56.pdf", "report_kumamoto-jishin-67.json"),
        ]
        for pdf, json_name in cases:
            with self.subTest(pdf=pdf):
                report = parse_fdma_report(fixture(pdf))
                self.assertTrue(report.ok, report.reason)
                self.assertEqual(report.value.to_dict(), expected(json_name))


if __name__ == "__main__":
    unittest.main()
