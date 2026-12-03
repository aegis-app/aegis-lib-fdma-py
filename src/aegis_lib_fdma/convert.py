"""消防庁被害報の変換 (索引 HTML と被害報 PDF の構造化解釈)。

Node 版 aegis-lib-fdma の convert.ts の移植。公開関数・検証
規則・失敗理由の文面は Node 版と一致させ、同一フィクスチャ
に対する出力の一致を tests/test_contract.py で固定している
(言語間契約)。

📌 出典の形 (2026-12-03 実地調査):
- 索引: https://www.fdma.go.jp/disaster/info の HTML 一覧。
  災害ごとに最新報の PDF へのリンクが1件ずつ載る。RSS
  (index.xml) もあるが掲載が HTML より遅れるため使わない
- 被害報 PDF: 機械可読な版 (API・Excel・CSV・HTML 表) は
  存在せず、PDF の定型表を座標ベースで解釈する。抽出は
  pdf.py (標準ライブラリのみの最小解釈器) が担う
📌 解釈健全性 (parse-health): 標準様式の人的・住家被害表が
見つからない、合計が内訳と合わない等の場合は ok=False を
返し、呼び出し側はその災害の更新を見送る (誤った数値を
流さない)。特殊災害室の自由様式文書 (とりまとめ等) は
様式が異なるため意図的に解釈失敗となる
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from typing import Generic, TypeVar

from .pdf import Glyph, extract_glyphs
from .types import (
    FdmaDamage,
    FdmaDamageRow,
    FdmaEvacuation,
    FdmaEvacuationRow,
    FdmaHqEntry,
    FdmaHqMoment,
)

# 🌐 被害報の索引ページ
FDMA_INDEX_URL = "https://www.fdma.go.jp/disaster/info"
# 🌐 索引ページの基底 (PDF リンクの解決用)
FDMA_BASE_URL = "https://www.fdma.go.jp"

T = TypeVar("T")


@dataclass
class FdmaParse(Generic[T]):
    """パース結果 (Node 版の判別共用体 {ok, value} | {ok, reason} 相当)。"""

    ok: bool
    value: T | None = None
    reason: str | None = None


def _fail(reason: str) -> FdmaParse:
    return FdmaParse(ok=False, reason=reason)


class ParseFail(Exception):
    """解釈健全性を満たさない場合の内部例外 (FdmaParse へ変換する)。"""


# ---------- 索引 (HTML 一覧) ----------
@dataclass
class FdmaIndexEntry:
    """索引の1エントリ (災害ごとの最新報)。"""

    title: str
    title_core: str
    report_no: int | None
    pdf_url: str
    file_stem: str
    key_stem: str

    def to_dict(self) -> dict:
        return {
            "title": self.title,
            "titleCore": self.title_core,
            "reportNo": self.report_no,
            "pdfUrl": self.pdf_url,
            "fileStem": self.file_stem,
            "keyStem": self.key_stem,
        }


def fdma_file_stem(file_name: str) -> str:
    """PDF ファイル名から stem を作る (末尾の報数数字を除去)。"""
    base = re.sub(r"\.pdf$", "", file_name, flags=re.IGNORECASE)
    return re.sub(r"\d+$", "", base)


def is_hash_file_stem(file_name: str) -> bool:
    """ハッシュ形式のファイル名かどうか (16進32文字以上)。"""
    stem = re.sub(r"\.pdf$", "", file_name, flags=re.IGNORECASE)
    return re.fullmatch(r"[0-9a-f]{32,}", stem, flags=re.IGNORECASE) is not None


def fdma_key_stem(file_name: str, title_core: str) -> str:
    """同一視キー素材を決める。

    📌 構造化ファイル名の stem は報をまたいで安定する (実測:
    202606240624ooame7 → …ooame10 で stem 不変)。一方ハッシュ
    形式のファイル名は内容ハッシュとみられ報ごとに変わる
    ため、災害の同一視には使えない。その場合は標題中核の
    sha256 先頭16桁をキーにする (標題中核は原則不変。稀な
    標題変更時の付け替えは DESIGN.md に記録)。
    """
    if is_hash_file_stem(file_name):
        hex_digest = hashlib.sha256(title_core.encode("utf-8")).hexdigest()
        return f"title-{hex_digest[:16]}"
    return fdma_file_stem(file_name)


def normalize_digits(s: str) -> str:
    """全角数字を半角へ。"""
    out = []
    for ch in s:
        o = ord(ch)
        if 0xFF10 <= o <= 0xFF19:
            out.append(chr(o - 0xFF10 + 0x30))
        else:
            out.append(ch)
    return "".join(out)


def _strip_all_whitespace(s: str) -> str:
    return re.sub(r"[\s　]+", "", s)


def fdma_index_title_core(title: str) -> str:
    """索引標題から中核を取り出す。

    📌 末尾の報数表記は「（第5報・R8.11.26更新）」「（第67報.
    R8.11.18更新）」「（第6報）（R8.5.7更新）」など表記ゆれが
    大きいため、「第N報」の最初の出現位置で切り取る。
    """
    t = _strip_all_whitespace(normalize_digits(title))
    t = re.sub(r"^令和\d+年\d+月\d+日", "", t)
    m = re.search(r"[（(]第\d+報", t)
    if m:
        t = t[: m.start()]
    return t


def parse_fdma_index(html: str) -> FdmaParse[list[FdmaIndexEntry]]:
    """索引 HTML を解釈する。

    被害報 PDF へのリンクが1件も見つからない場合は解釈失敗
    (ページ様式の変更を疑う)。
    """
    entries: list[FdmaIndexEntry] = []
    seen: set[str] = set()
    anchor_re = re.compile(r'<a\s[^>]*href="(/disaster/info/items/[^"]+\.pdf)"[^>]*>(.*?)</a>', re.S)
    for m in anchor_re.finditer(html):
        path = m.group(1)
        if path in seen:
            continue
        seen.add(path)
        raw_title = re.sub(r"<[^>]*>", "", m.group(2)).replace("&nbsp;", " ").replace("&amp;", "&")
        title = _strip_all_whitespace(normalize_digits(raw_title))
        title_core = fdma_index_title_core(raw_title)
        rm = re.search(r"第(\d+)報", title)
        file_name = path.rsplit("/", 1)[-1]
        entries.append(
            FdmaIndexEntry(
                title=title,
                title_core=title_core,
                report_no=int(rm.group(1)) if rm else None,
                pdf_url=FDMA_BASE_URL + path,
                file_stem=fdma_file_stem(file_name),
                key_stem=fdma_key_stem(file_name, title_core),
            )
        )
    if not entries:
        return _fail("索引ページに被害報 PDF へのリンクが見つかりません")
    return FdmaParse(ok=True, value=entries)


# ---------- 被害報 PDF ----------
PREFECTURES = [
    "北海道", "青森県", "岩手県", "宮城県", "秋田県", "山形県", "福島県",
    "茨城県", "栃木県", "群馬県", "埼玉県", "千葉県", "東京都", "神奈川県",
    "新潟県", "富山県", "石川県", "福井県", "山梨県", "長野県", "岐阜県",
    "静岡県", "愛知県", "三重県", "滋賀県", "京都府", "大阪府", "兵庫県",
    "奈良県", "和歌山県", "鳥取県", "島根県", "岡山県", "広島県", "山口県",
    "徳島県", "香川県", "愛媛県", "高知県", "福岡県", "佐賀県", "長崎県",
    "熊本県", "大分県", "宮崎県", "鹿児島県", "沖縄県",
]

DAMAGE_KEYS = [
    "deaths", "deaths_related", "missing", "injured_serious", "injured_minor",
    "injured_total", "human_total",
    "houses_destroyed", "houses_half_destroyed", "houses_flood_above",
    "houses_flood_below", "houses_partial", "houses_total",
]

EVAC_KEYS = [
    "emergency_municipalities", "emergency_households", "emergency_persons",
    "instruction_municipalities", "instruction_households", "instruction_persons",
]


def _char_width(g: Glyph) -> float:
    """グリフの実インク幅の推定。

    📌 描画上の前進量 (dx) は使わない。Word 由来 PDF では
    セル位置合わせに Tc (文字間隔) が使われ、前進量が実幅より
    大きく膨らむことがあるため (被害表の数字で実測)。
    """
    return g.size if unicodedata.east_asian_width(g.ch) in ("W", "F") else g.size * 0.55


def _glyph_center(g: Glyph) -> float:
    return g.x + _char_width(g) / 2


def parse_fdma_number(tok: str) -> int | None:
    """数値文字列を解釈する (カンマ区切り・全角数字を許容)。"""
    t = normalize_digits(tok).replace(",", "").replace("，", "")
    if re.fullmatch(r"\d+", t):
        return int(t)
    return None


@dataclass
class Line:
    page: int
    y: float
    glyphs: list[Glyph]

    @property
    def compact(self) -> str:
        return "".join(g.ch for g in self.glyphs)


def build_lines(glyphs: list[Glyph]) -> list[Line]:
    lines: list[Line] = []
    by_page: dict[int, list[Glyph]] = {}
    for g in glyphs:
        by_page.setdefault(g.page, []).append(g)
    for page in sorted(by_page):
        gs = sorted(by_page[page], key=lambda g: (-g.y, g.x))
        cur: list[Glyph] = []
        cy: float | None = None
        for g in gs:
            if cy is None or abs(g.y - cy) > max(1.2, g.size * 0.3):
                if cur:
                    lines.append(Line(page, cy, sorted(cur, key=lambda h: h.x)))
                cur, cy = [g], g.y
            else:
                cur.append(g)
        if cur:
            lines.append(Line(page, cy, sorted(cur, key=lambda h: h.x)))
    return lines


def _collect_numbers(glyphs: list[Glyph], centers: list[float], keys: list[str], where: str) -> dict[str, int | None]:
    """数字グリフを最寄りの列へ割り当て、列ごとに連結して数値化する。

    📌 トークン単位ではなくグリフ単位で割り当てる。隣接セルの
    数字が Tc で間隔を開けた1ランにまとめられる様式があり、
    隙間によるトークン分割では桁が結合してしまうため。
    """
    if len(centers) != len(keys):
        raise ParseFail(f"{where}: 列数が想定と異なります ({len(centers)})")
    gaps = [centers[i + 1] - centers[i] for i in range(len(centers) - 1)]
    tol = min(gaps) * 0.62 if gaps else 20.0
    per_col: dict[int, list[Glyph]] = {}
    for g in glyphs:
        if not (g.ch.isdigit() or g.ch in (",", "，") or "０" <= g.ch <= "９"):
            continue
        dists = sorted((abs(_glyph_center(g) - c), i) for i, c in enumerate(centers))
        if dists[0][0] > tol:
            raise ParseFail(f"{where}: 数値グリフ {g.ch} を列へ対応付けできません")
        per_col.setdefault(dists[0][1], []).append(g)
    values: dict[str, int | None] = {k: None for k in keys}
    for i, gs in per_col.items():
        text = "".join(g.ch for g in sorted(gs, key=lambda h: h.x))
        num = parse_fdma_number(text)
        if num is None:
            raise ParseFail(f"{where}: 数値を解釈できません ({text})")
        values[keys[i]] = num
    return values


def _check_figures(f: dict[str, int | None], where: str) -> None:
    """被害数値の整合検証 (出典自身の合計と内訳の一致)。"""
    d, mis = f["deaths"], f["missing"]
    s, mi, it, ht = f["injured_serious"], f["injured_minor"], f["injured_total"], f["human_total"]
    if s is not None and mi is not None:
        subtotal = s + mi
        if it is not None and it != subtotal:
            raise ParseFail(f"{where}: 負傷者小計が合いません ({s}+{mi} != {it})")
        it = subtotal if it is None else it
    if d is not None and mis is not None and it is not None and ht is not None:
        if d + mis + it != ht:
            raise ParseFail(f"{where}: 人的合計が合いません ({d}+{mis}+{it} != {ht})")
    parts = [f[k] for k in ("houses_destroyed", "houses_half_destroyed", "houses_flood_above", "houses_flood_below", "houses_partial")]
    ht2 = f["houses_total"]
    if all(p is not None for p in parts) and ht2 is not None and sum(parts) != ht2:
        raise ParseFail(f"{where}: 住家合計が合いません ({sum(parts)} != {ht2})")


def _check_damage_row(row: FdmaDamageRow) -> None:
    """行の整合検証 (Node 版 checkFigures と同じ規則)。"""
    vals = {
        "deaths": row.deaths, "deaths_related": row.deaths_related, "missing": row.missing,
        "injured_serious": row.injured_serious, "injured_minor": row.injured_minor,
        "injured_total": row.injured_total, "human_total": row.human_total,
        "houses_destroyed": row.houses_destroyed, "houses_half_destroyed": row.houses_half_destroyed,
        "houses_flood_above": row.houses_flood_above, "houses_flood_below": row.houses_flood_below,
        "houses_partial": row.houses_partial, "houses_total": row.houses_total,
    }
    _check_figures(vals, row.name)


@dataclass
class FdmaReportData:
    """被害報1件の解釈結果 (下書きのうち PDF 自身から決まる部分)。"""

    title: str
    title_core: str
    report_no: int
    published_at: str
    issuer: str | None
    areas: list[str]
    damage: FdmaDamage
    evacuation: FdmaEvacuation
    hq: list[FdmaHqEntry]
    time: str

    def to_dict(self) -> dict:
        return {
            "title": self.title,
            "titleCore": self.title_core,
            "reportNo": self.report_no,
            "publishedAt": self.published_at,
            "issuer": self.issuer,
            "areas": list(self.areas),
            "damage": self.damage.to_dict(),
            "evacuation": self.evacuation.to_dict(),
            "hq": [h.to_dict() for h in self.hq],
            "time": self.time,
        }


def _wareki_to_iso(m: re.Match) -> str:
    era_year, month, day, hh, mm = (int(m.group(i)) for i in range(1, 6))
    return f"{2018 + era_year:04d}-{month:02d}-{day:02d}T{hh:02d}:{mm:02d}:00+09:00"


def _hq_moment(month: int, day: int, hour: int, minute: int, published_at: str) -> FdmaHqMoment:
    """本部の時点 (年は公表日時から推定する)。"""
    pm = re.match(r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})", published_at)
    year = int(pm.group(1)) if pm else 0
    if pm:
        pub = tuple(int(pm.group(i)) for i in range(2, 6))
        cand = (month, day, hour, minute)
        if cand > pub:
            year -= 1
    return FdmaHqMoment(
        text=f"{month}月{day}日{hour}時{minute}分",
        at_iso=f"{year:04d}-{month:02d}-{day:02d}T{hour:02d}:{minute:02d}:00+09:00",
    )


_HQ_BODY_RE = re.compile(r"(災害対策本部|災害警戒本部|災害対策室|災害連絡本部|災害即応体制|連絡本部|警戒本部|対策本部|即応体制)")


_HQ_ENTRY_RE = re.compile("【(.+?)】(.*)")


def parse_fdma_report(data: bytes) -> FdmaParse[FdmaReportData]:
    """被害報 PDF を解釈する。標準様式でない文書は ok=False。"""
    try:
        return FdmaParse(ok=True, value=_parse_report_or_raise(data))
    except ParseFail as e:
        return _fail(str(e))
    except Exception as e:  # Node 版と同じく想定外も解釈失敗へ寄せる
        return _fail(f"被害報 PDF の解釈中に想定外の失敗をしました: {e}")


def _parse_report_or_raise(data: bytes) -> FdmaReportData:
    glyphs = extract_glyphs(data)
    lines = build_lines(glyphs)
    if not lines:
        raise ParseFail("テキストを抽出できませんでした")
    p0 = [ln for ln in lines if ln.page == 0]

    # --- 標題と報数 ---
    title_lines: list[str] = []
    for ln in p0:
        c = ln.compact
        if c.startswith("（これは速報") or c.startswith("※"):
            break
        if c.strip():
            title_lines.append(c)
    title = _strip_all_whitespace(normalize_digits("".join(title_lines)))
    rm = re.search(r"第(\d+)報", title)
    if not rm:
        raise ParseFail("標題に報数が見つかりません")
    report_no = int(rm.group(1))
    title_core = re.sub(r"（第\d+報）$", "", title)
    title_core = re.sub(r"\(第\d+報\)$", "", title_core)

    # --- 公表日時と発行主体 ---
    published = None
    issuer = None
    date_re = re.compile(r"令和\s*(\d+)\s*年\s*(\d+)\s*月\s*(\d+)\s*日\s*[（(].[）)]\s*(\d+)\s*時\s*(\d+)\s*分")
    for ln in p0:
        c = normalize_digits(ln.compact)
        m = date_re.search(c)
        if m and published is None:
            published = _wareki_to_iso(m)
        im = re.search(r"消防庁(応急対策室|災害対策室|災害対策本部|特殊災害室)", c)
        if im and issuer is None:
            issuer = "消防庁" + im.group(1)
    if published is None:
        raise ParseFail("公表日時が見つかりません")

    # --- 被害表 (単位行 = 人×7 + 棟×6) と避難表 ---
    damage_rows: list[FdmaDamageRow] = []
    damage_total: FdmaDamageRow | None = None
    centers: list[float] | None = None
    last_table: str | None = None  # 'damage' | 'evac'
    evac_centers: list[float] | None = None
    evac_rows: list[FdmaEvacuationRow] = []
    evac_total: FdmaEvacuationRow | None = None
    evac_note: str | None = None

    def find_label_centers(line: Line, labels: list[str]) -> list[float] | None:
        """行のグリフ列からラベル文字列の中心 x を順に探す。"""
        compact = line.compact
        centers_out = []
        pos = 0
        for lab in labels:
            idx = compact.find(lab, pos)
            if idx == -1:
                return None
            gs = line.glyphs[idx : idx + len(lab)]
            centers_out.append((gs[0].x + gs[-1].x + _char_width(gs[-1])) / 2)
            pos = idx + len(lab)
        return centers_out

    section_words = ("状況", "概要", "対応", "活動", "問い合わせ", "被害", "気象", "情報")
    for ln in lines:
        compact = ln.compact
        stripped = compact.strip()
        # 節見出し・小ブロック見出しでは表の帰属を解除する
        # (他節の合計行などを被害表と誤認しないため)
        if (re.match(r"^[０-９0-9]+\s*\D", compact)
                and any(w in compact for w in section_words)
                and "設置状況" not in compact) or stripped.startswith("≪"):
            last_table = None
            evac_centers = None
        # 単位行の検出
        unit = [g for g in ln.glyphs if g.ch in ("人", "棟")]
        if len(unit) == 13 and "".join(g.ch for g in unit) == "人" * 7 + "棟" * 6:
            centers = [_glyph_center(g) for g in unit]
            last_table = "damage"
            continue
        # 避難表のサブヘッダ行 (市区町村 / 市町村 の両表記がある)
        if ("市区町村" in compact or "市町村" in compact) and "世帯" in compact and "人数" in compact:
            cs = find_label_centers(ln, ["市区町村", "世帯", "人数", "市区町村", "世帯", "人数"])
            if cs is None:
                cs = find_label_centers(ln, ["市町村", "世帯", "人数", "市町村", "世帯", "人数"])
            if cs:
                evac_centers = cs
                last_table = "evac"
                continue
        # 避難の注記 (全て解除)
        if "避難指示" in compact and "全て解除" in compact:
            evac_note = stripped
            continue
        # データ行: 行頭グリフが都道府県名 or 合計で始まる行
        acc = ""
        name: str | None = None
        used = 0
        for i, g in enumerate(ln.glyphs):
            if g.ch in (" ", "　"):
                continue
            acc += g.ch
            used = i + 1
            if acc in PREFECTURES or acc == "合計":
                name = acc
                break
            if len(acc) > 4:
                break
        if name is None:
            continue
        rest_glyphs = ln.glyphs[used:]
        nums = [g for g in rest_glyphs if g.ch.isdigit() or "０" <= g.ch <= "９"]
        if not nums:
            continue
        if last_table == "damage" and centers is not None:
            vals = _collect_numbers(rest_glyphs, centers, DAMAGE_KEYS, name)
            _check_figures(vals, name)
            row = FdmaDamageRow(name=name, **vals)
            if name == "合計":
                damage_total = row
            else:
                damage_rows.append(row)
        elif last_table == "evac" and evac_centers is not None:
            evac_vals = _collect_numbers(rest_glyphs, evac_centers, EVAC_KEYS, f"避難表 {name}")
            row = FdmaEvacuationRow(name=name, **evac_vals)
            if name == "合計":
                evac_total = row
            else:
                evac_rows.append(row)

    if centers is None:
        raise ParseFail("標準様式の人的・住家被害表 (単位行) が見つかりません")
    if damage_total is None:
        raise ParseFail("被害表の合計行が見つかりません")
    _check_damage_row(damage_total)

    # --- 災害対策本部等の設置状況 ---
    hq: list[FdmaHqEntry] = []
    in_hq = False
    cur_pref: str | None = None
    cur_text = ""

    def flush_hq() -> None:
        nonlocal cur_pref, cur_text
        if cur_pref is None:
            return
        events = []
        for m in re.finditer(
            r"(\d+)\s*月\s*(\d+)\s*日\s*(\d+)\s*時\s*(\d+)\s*分\s*([^→]*?)\s*(設置|廃止)",
            normalize_digits(cur_text),
        ):
            raw_body = re.sub(r"\s+", "", m.group(5) or "")
            bm = _HQ_BODY_RE.search(raw_body)
            events.append({
                "month": int(m.group(1)), "day": int(m.group(2)),
                "hour": int(m.group(3)), "minute": int(m.group(4)),
                "body": bm.group(1) if bm else None, "type": m.group(6),
            })
        # 設置ごとに1エントリへ (設置→廃止を組にする)
        pending: FdmaHqEntry | None = None
        for ev in events:
            moment = _hq_moment(ev["month"], ev["day"], ev["hour"], ev["minute"], published)
            if ev["type"] == "設置":
                if pending is not None:
                    hq.append(pending)
                pending = FdmaHqEntry(prefecture=cur_pref, body=ev["body"], established=moment, abolished=None)
            else:
                if pending is not None:
                    pending.abolished = moment
                    hq.append(pending)
                    pending = None
                else:
                    hq.append(FdmaHqEntry(prefecture=cur_pref, body=ev["body"], established=None, abolished=moment))
        if pending is not None:
            hq.append(pending)
        cur_pref, cur_text = None, ""

    section_re = re.compile(r"^[０-９0-9]+\s")
    for ln in lines:
        c = ln.compact
        if "災害対策本部等の設置状況" in c or "災害対策本部の設置状況" in c:
            flush_hq()
            in_hq = True
            continue
        if in_hq:
            if section_re.match(c) and "設置状況" not in c:
                flush_hq()
                in_hq = False
                continue
            m = _HQ_ENTRY_RE.match(c)
            if m:
                flush_hq()
                cur_pref = m.group(1).replace(" ", "").replace("　", "")
                cur_text = m.group(2)
            elif cur_pref is not None:
                cur_text += c
    flush_hq()

    areas: list[str] = []
    for row in damage_rows:
        if row.name not in areas:
            areas.append(row.name)
    for h in hq:
        if h.prefecture not in areas:
            areas.append(h.prefecture)

    return FdmaReportData(
        title=title,
        title_core=title_core,
        report_no=report_no,
        published_at=published,
        issuer=issuer,
        areas=areas,
        damage=FdmaDamage(prefectures=damage_rows, total=damage_total),
        evacuation=FdmaEvacuation(note=evac_note, prefectures=evac_rows, total=evac_total),
        hq=hq,
        time=published,
    )
