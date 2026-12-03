"""消防庁被害報の取り込み (Python 版)。

Node 版 aegis-lib-fdma の source.ts の移植。消防庁「災害情報」
の索引ページを巡回し、災害ごとの最新報 PDF を解釈して
下書きを作る。

📌 作法は有効集合型 (停電・通信障害と同じ):
- 災害 (同一視キー素材) をスコープとし、健全に取得・解釈
  できた災害だけを fetched_scopes に入れる
- 索引の取得や解釈に失敗した場合は FdmaSourceError として
  全体を見送る (ハブ側が前回状態を保持する)
- 災害単位の失敗 (PDF の取得失敗・標準様式でない文書) は
  その災害だけを見送り、他の災害の更新は続ける
📌 巡回量: 索引1ページ + 災害ごとの PDF (通常30件前後、
各最大でも数百KB)。被害報の更新は数時間〜1日単位のため、
ハブ側の巡回間隔は1時間程度を想定する (間隔の管理はハブ)
📌 PDF のバイト列取得は aegis-lib-core-py に無いため、本
パッケージ内で最小実装を持つ (User-Agent と15秒タイム
アウトは core の作法に合わせる。SPLIT-PLAN §7.5 の方針
どおり、core は必要になるまで広げない)
"""

from __future__ import annotations

import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Callable

from aegis_lib_core import fetch_text, log_warn
from aegis_lib_core.util import USER_AGENT

from .convert import FDMA_INDEX_URL, parse_fdma_index, parse_fdma_report
from .types import FdmaDraft

# ⏱️ 取得タイムアウト (core の作法と同じ15秒)
FETCH_TIMEOUT_SECONDS = 15.0


class FdmaSourceError(Exception):
    """索引の取得・解釈の失敗 (全体を見送る)。"""


def _fetch_bytes_default(url: str) -> bytes:
    """PDF バイト列の既定取得 (core に無いため本パッケージで持つ)。"""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT_SECONDS) as res:
            return res.read()
    except urllib.error.HTTPError as e:
        raise FdmaSourceError(f"消防庁が {e.code} を返しました ({url})") from e
    except urllib.error.URLError as e:
        raise FdmaSourceError(f"消防庁の取得に失敗しました ({url}): {e.reason}") from e
    except TimeoutError as e:
        raise FdmaSourceError(f"消防庁の取得がタイムアウトしました ({url})") from e


def _fetch_text_default(url: str) -> str:
    return fetch_text(url, label="消防庁")


@dataclass
class FdmaFailure:
    """スコープ (災害) 単位の失敗。"""

    scope: str
    message: str


@dataclass
class FdmaSnapshots:
    drafts: list[FdmaDraft] = field(default_factory=list)
    fetched_scopes: list[str] = field(default_factory=list)
    failures: list[FdmaFailure] = field(default_factory=list)


class FdmaSource:
    """消防庁被害報の巡回ソース。取得関数は差し替え可能。"""

    def __init__(
        self,
        fetch_text_fn: Callable[[str], str] | None = None,
        fetch_bytes_fn: Callable[[str], bytes] | None = None,
    ) -> None:
        self._fetch_text = fetch_text_fn or _fetch_text_default
        self._fetch_bytes = fetch_bytes_fn or _fetch_bytes_default

    def fetch_snapshots(self) -> FdmaSnapshots:
        """索引に載る全災害を巡回してスナップショットを作る。"""
        # 索引は全体の前提のため、失敗したら全体を見送る
        index = parse_fdma_index(self._fetch_text(FDMA_INDEX_URL))
        if not index.ok:
            raise FdmaSourceError(f"消防庁の索引を解釈できませんでした: {index.reason}")

        snapshots = FdmaSnapshots()
        for entry in index.value or []:
            scope = entry.key_stem
            try:
                report = parse_fdma_report(self._fetch_bytes(entry.pdf_url))
                if not report.ok:
                    snapshots.failures.append(FdmaFailure(scope=scope, message=report.reason or ""))
                    log_warn(
                        f"消防庁被害報: 災害 {scope} ({entry.title_core}) の被害報を解釈できませんでした (この災害は見送ります): {report.reason}",
                        "fdma",
                    )
                    continue
                r = report.value
                assert r is not None
                snapshots.drafts.append(
                    FdmaDraft(
                        kind="fdma-report",
                        key=f"fdma-report:{scope}",
                        stem=scope,
                        title=r.title,
                        title_core=r.title_core,
                        report_no=r.report_no,
                        published_at=r.published_at,
                        issuer=r.issuer,
                        areas=r.areas,
                        damage=r.damage,
                        evacuation=r.evacuation,
                        hq=r.hq,
                        time=r.time,
                        source_url=entry.pdf_url,
                    )
                )
                snapshots.fetched_scopes.append(scope)
            except Exception as e:  # 災害単位の失敗はその災害だけ見送る
                snapshots.failures.append(FdmaFailure(scope=scope, message=str(e)))
                log_warn(
                    f"消防庁被害報: 災害 {scope} ({entry.title_core}) の取得に失敗しました (この災害は見送ります): {e}",
                    "fdma",
                )
        return snapshots


_default_source: FdmaSource | None = None


def fetch_fdma_snapshots() -> FdmaSnapshots:
    """既定インスタンスでの取得 (ハブの既定取得関数)。"""
    global _default_source
    if _default_source is None:
        _default_source = FdmaSource()
    return _default_source.fetch_snapshots()
