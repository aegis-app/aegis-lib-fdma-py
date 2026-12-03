"""取り込み (巡回と下書き化) のテスト。

索引は実フィクスチャ、PDF は実フィクスチャのある6件だけ
返し、残りは取得失敗を模す。災害単位の失敗はその災害だけ
を見送り、索引の失敗は全体を見送る (例外) ことを固定する。
Node 版 tests/source.test.ts の鏡像。
"""

import unittest
from pathlib import Path

import _bootstrap  # noqa: F401
from aegis_lib_fdma import FDMA_INDEX_URL, FdmaSource, FdmaSourceError

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "fdma"

KNOWN_PDFS = {
    "20260119kumamotoamakusajisin5.pdf",
    "20261108aichikentoubujishin4.pdf",
    "20260827ooame36.pdf",
    "202606240624ooame10.pdf",
    "5b59fd22bf143176cd7d412eb0349c79796eac56.pdf",
    "torimatome.pdf",
}


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def fake_fetch_text(url: str) -> str:
    assert url == FDMA_INDEX_URL
    return fixture("info.html").decode("utf-8")


def fake_fetch_bytes(url: str) -> bytes:
    name = url.rsplit("/", 1)[-1]
    if name not in KNOWN_PDFS:
        raise RuntimeError("404 を模した失敗")
    return fixture(name)


class TestSource(unittest.TestCase):
    def test_snapshots(self):
        source = FdmaSource(fetch_text_fn=fake_fetch_text, fetch_bytes_fn=fake_fetch_bytes)
        snapshots = source.fetch_snapshots()
        self.assertEqual(len(snapshots.drafts), 5)
        self.assertEqual(len(snapshots.fetched_scopes), 5)
        # 30災害中、成功5件を除く25件が失敗 (取得失敗24 + 様式外1)
        self.assertEqual(len(snapshots.failures), 25)
        torimatome = next(f for f in snapshots.failures if f.scope == "torimatome")
        self.assertIn("単位行", torimatome.message)

    def test_draft_key_and_content(self):
        source = FdmaSource(fetch_text_fn=fake_fetch_text, fetch_bytes_fn=fake_fetch_bytes)
        snapshots = source.fetch_snapshots()
        ooame = next(d for d in snapshots.drafts if d.stem == "20260827ooame")
        self.assertEqual(ooame.kind, "fdma-report")
        self.assertEqual(ooame.key, "fdma-report:20260827ooame")
        self.assertEqual(ooame.report_no, 36)
        self.assertEqual(
            ooame.source_url,
            "https://www.fdma.go.jp/disaster/info/items/20260827ooame36.pdf",
        )
        self.assertEqual(ooame.time, ooame.published_at)
        self.assertEqual(ooame.damage.total.houses_total, 4660)

    def test_hash_named_key(self):
        source = FdmaSource(fetch_text_fn=fake_fetch_text, fetch_bytes_fn=fake_fetch_bytes)
        snapshots = source.fetch_snapshots()
        kumamoto67 = next(d for d in snapshots.drafts if d.report_no == 67)
        self.assertRegex(kumamoto67.key, r"^fdma-report:title-[0-9a-f]{16}$")
        self.assertIn(kumamoto67.stem, snapshots.fetched_scopes)

    def test_index_fetch_failure_raises(self):
        def failing_text(url: str) -> str:
            raise RuntimeError("接続失敗を模した例外")

        source = FdmaSource(fetch_text_fn=failing_text, fetch_bytes_fn=fake_fetch_bytes)
        with self.assertRaises(RuntimeError):
            source.fetch_snapshots()

    def test_index_parse_failure_raises(self):
        source = FdmaSource(
            fetch_text_fn=lambda url: "<html><body>様式変更を模したページ</body></html>",
            fetch_bytes_fn=fake_fetch_bytes,
        )
        with self.assertRaises(FdmaSourceError):
            source.fetch_snapshots()


if __name__ == "__main__":
    unittest.main()
