"""aegis-lib-fdma (Python 版): 消防庁被害報 (災害情報) の取り込みライブラリ。

Node 版 aegis-lib-fdma の Python 移植。公開 API は Node 版の
index.ts (types / convert / source / pdf の全公開) と揃え、
同一フィクスチャに対する出力の一致を契約テストで固定して
いる。
"""

from .convert import (
    FDMA_BASE_URL,
    FDMA_INDEX_URL,
    PREFECTURES,
    FdmaIndexEntry,
    FdmaParse,
    FdmaReportData,
    fdma_file_stem,
    fdma_index_title_core,
    fdma_key_stem,
    is_hash_file_stem,
    normalize_digits,
    parse_fdma_index,
    parse_fdma_number,
    parse_fdma_report,
)
from .pdf import Glyph, extract_glyphs
from .source import (
    FdmaFailure,
    FdmaSnapshots,
    FdmaSource,
    FdmaSourceError,
    fetch_fdma_snapshots,
)
from .types import (
    FdmaDamage,
    FdmaDamageRow,
    FdmaDraft,
    FdmaEvacuation,
    FdmaEvacuationRow,
    FdmaEvent,
    FdmaHqEntry,
    FdmaHqMoment,
)

# Node 版 pdf.ts の PdfGlyph と名前を揃える (実体は pdf.Glyph)
PdfGlyph = Glyph

__all__ = [
    "FDMA_BASE_URL",
    "FDMA_INDEX_URL",
    "PREFECTURES",
    "FdmaDamage",
    "FdmaDamageRow",
    "FdmaDraft",
    "FdmaEvacuation",
    "FdmaEvacuationRow",
    "FdmaEvent",
    "FdmaFailure",
    "FdmaHqEntry",
    "FdmaHqMoment",
    "FdmaIndexEntry",
    "FdmaParse",
    "FdmaReportData",
    "FdmaSnapshots",
    "FdmaSource",
    "FdmaSourceError",
    "PdfGlyph",
    "extract_glyphs",
    "fdma_file_stem",
    "fdma_index_title_core",
    "fdma_key_stem",
    "fetch_fdma_snapshots",
    "is_hash_file_stem",
    "normalize_digits",
    "parse_fdma_index",
    "parse_fdma_number",
    "parse_fdma_report",
]

__version__ = "0.1.1"
