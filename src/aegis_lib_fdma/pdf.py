"""PDF テキスト抽出 (座標付き、標準ライブラリのみ)。

消防庁の被害報 PDF から、文字・ページ・座標・実効サイズを
持つグリフ列を取り出すための最小 PDF 解釈器。外部依存を
持たず、FlateDecode 展開は zlib で行う。

📌 対応範囲は被害報の生成系2種に限る:
- Word → Acrobat Distiller (オブジェクトストリーム + xref
  ストリーム、Type0 + ToUnicode CMap、BT 単位の Tm 配置)
- Word ネイティブのタグ付き PDF (フォント参照・/W・/Widths
  が間接参照、表が Form XObject 内に描画される)
暗号化 PDF・画像化された PDF・Type3 フォント等は対象外で、
その場合はグリフが得られず変換側が解釈失敗として扱う。

📌 Node 版 (aegis-lib-fdma) の pdf.ts と同じ実装で、出力の
一致は契約テストで固定している。
"""
from __future__ import annotations

import re
import zlib
from dataclasses import dataclass, field


# ---------- オブジェクト収集 ----------
def _stream_bytes(body: bytes) -> bytes | None:
    m = re.search(rb'stream\r?\n', body)
    if not m:
        return None
    start = m.end()
    lm = re.search(rb'/Length\s+(\d+)', body[: m.start()])
    if lm:
        raw = body[start : start + int(lm.group(1))]
    else:
        end = body.find(b'endstream', start)
        raw = body[start:end].rstrip(b'\r\n')
    if b'FlateDecode' in body[: m.start()]:
        raw = zlib.decompress(raw)
    return raw


def collect_objects(data: bytes) -> dict[int, bytes]:
    objects: dict[int, bytes] = {}
    for m in re.finditer(rb'(\d+)\s+(\d+)\s+obj\b', data):
        num = int(m.group(1))
        end = data.find(b'endobj', m.end())
        if end == -1:
            continue
        objects[num] = data[m.end() : end]
    # オブジェクトストリーム展開
    for num, body in list(objects.items()):
        if b'/ObjStm' not in body[:300]:
            continue
        raw = _stream_bytes(body)
        if raw is None:
            continue
        first = int(re.search(rb'/First\s+(\d+)', body).group(1))
        header, content = raw[:first], raw[first:]
        pairs = [(int(a), int(b)) for a, b in re.findall(rb'(\d+)\s+(\d+)', header)]
        for i, (onum, off) in enumerate(pairs):
            end_off = pairs[i + 1][1] if i + 1 < len(pairs) else len(content)
            objects.setdefault(onum, content[off:end_off])
    return objects


def _ref(body: bytes, key: bytes) -> int | None:
    m = re.search(key + rb'\s+(\d+)\s+\d+\s+R', body)
    return int(m.group(1)) if m else None


# ---------- ToUnicode CMap ----------
def parse_tounicode(cmap: bytes) -> dict[int, str]:
    text = cmap.decode('latin1')
    table: dict[int, str] = {}

    def un(hexs: str) -> str:
        b = bytes.fromhex(hexs)
        return b.decode('utf-16-be', errors='replace')

    for m in re.finditer(r'beginbfchar(.*?)endbfchar', text, re.S):
        for src, dst in re.findall(r'<([0-9a-fA-F]+)>\s*<([0-9a-fA-F]+)>', m.group(1)):
            table[int(src, 16)] = un(dst)
    for m in re.finditer(r'beginbfrange(.*?)endbfrange', text, re.S):
        body = m.group(1)
        entry_re = re.compile(
            r'<([0-9a-fA-F]+)>\s*<([0-9a-fA-F]+)>\s*(?:<([0-9a-fA-F]+)>|\[(.*?)\])',
            re.S,
        )
        for em in entry_re.finditer(body):
            lo_i, hi_i = int(em.group(1), 16), int(em.group(2), 16)
            if em.group(3) is not None:
                dst = em.group(3)
                dst_i = int(dst, 16)
                for code in range(lo_i, hi_i + 1):
                    v = dst_i + (code - lo_i)
                    table[code] = un(f'{v:0{len(dst)}x}' if v.bit_length() <= len(dst) * 4 else f'{v:x}')
            else:
                for j, dst in enumerate(re.findall(r'<([0-9a-fA-F]+)>', em.group(4))):
                    if lo_i + j <= hi_i:
                        table[lo_i + j] = un(dst)
    return table


def _balanced(text: bytes, start: int) -> bytes:
    """start 位置の '[' から対応する ']' までの部分を返す。"""
    depth = 0
    for i in range(start, len(text)):
        if text[i : i + 1] == b'[':
            depth += 1
        elif text[i : i + 1] == b']':
            depth -= 1
            if depth == 0:
                return text[start : i + 1]
    return text[start:]


def _array_for_key(body: bytes, key: bytes, objects: dict[int, bytes]) -> bytes | None:
    """辞書中の key に対応する配列 (直接 or 間接参照) の本文を返す。"""
    m = re.search(key + rb'\s*(\[|\d+\s+\d+\s+R)', body)
    if not m:
        return None
    if m.group(1) == b'[':
        return _balanced(body, m.start(1))
    ref = int(re.match(rb'(\d+)', m.group(1)).group(1))
    target = objects.get(ref)
    if target is None:
        return None
    lb = target.find(b'[')
    return _balanced(target, lb) if lb != -1 else None


def parse_widths(font_body: bytes, objects: dict[int, bytes]) -> tuple[dict[int, float], float]:
    """CIDFont の /W と /DW から CID → 幅 (1000 分率) を得る。"""
    dw_m = re.search(rb'/DW\s+(\d+(?:\.\d+)?)', font_body)
    dw = float(dw_m.group(1)) if dw_m else 1000.0
    widths: dict[int, float] = {}
    arr = _array_for_key(font_body, rb'/W', objects)
    if arr is None:
        return widths, dw
    # トークン列 (数値 or [数値...]) へ分解して文法どおりに読む
    tokens: list = []
    for m in re.finditer(rb'\[(?:[^\[\]])*\]|\d+(?:\.\d+)?', arr):
        tok = m.group(0)
        if tok.startswith(b'['):
            tokens.append([float(x) for x in re.findall(rb'\d+(?:\.\d+)?', tok)])
        else:
            tokens.append(float(tok))
    i = 0
    while i < len(tokens):
        if isinstance(tokens[i], list):
            i += 1
            continue
        start = int(tokens[i])
        if i + 1 < len(tokens) and isinstance(tokens[i + 1], list):
            for j, w in enumerate(tokens[i + 1]):
                widths[start + j] = w
            i += 2
        elif i + 2 < len(tokens):
            end = int(tokens[i + 1])
            w = float(tokens[i + 2])
            for code in range(start, end + 1):
                widths[code] = w
            i += 3
        else:
            break
    return widths, dw



def _descendant_num(body: bytes, objects: dict[int, bytes]) -> int | None:
    """Type0 フォントの DescendantFonts から CIDFont の番号を引く。

    形式は [N 0 R] / N 0 R (配列オブジェクトへの参照) の両方がある。
    """
    m = re.search(rb'/DescendantFonts\s*(\[[^\]]*\]|\d+\s+\d+\s+R)', body)
    if not m:
        return None
    refs = [int(x) for x in re.findall(rb'(\d+)\s+\d+\s+R', m.group(1))]
    if not refs:
        return None
    first = refs[0]
    target = objects.get(first, b'')
    if target.strip().startswith(b'['):
        inner = [int(x) for x in re.findall(rb'(\d+)\s+\d+\s+R', target)]
        return inner[0] if inner else None
    return first


@dataclass
class FontInfo:
    kind: str  # 'type0' | 'simple'
    tounicode: dict[int, str] = field(default_factory=dict)
    widths: dict[int, float] = field(default_factory=dict)
    default_width: float = 1000.0


def load_fonts(objects: dict[int, bytes]) -> dict[int, FontInfo]:
    fonts: dict[int, FontInfo] = {}
    for num, body in objects.items():
        if b'/BaseFont' not in body:
            continue
        flat = body.replace(b' ', b'')
        if b'/Subtype/CIDFontType2' in flat:
            continue  # 埋め込み先の Type0 側で幅ごと読む
        info = FontInfo(kind='type0' if b'/Subtype/Type0' in flat else 'simple')
        tu = _ref(body, rb'/ToUnicode')
        if tu is not None and tu in objects:
            raw = _stream_bytes(objects[tu])
            if raw:
                info.tounicode = parse_tounicode(raw)
        if info.kind == 'type0':
            desc_num = _descendant_num(body, objects)
            if desc_num is not None and desc_num in objects:
                info.widths, info.default_width = parse_widths(
                    objects[desc_num], objects
                )
        else:
            warr = _array_for_key(body, rb'/Widths', objects)
            fm = re.search(rb'/FirstChar\s+(\d+)', body)
            if warr is not None and fm:
                first = int(fm.group(1))
                for j, w in enumerate(re.findall(rb'\d+(?:\.\d+)?', warr)):
                    info.widths[first + j] = float(w)
        fonts[num] = info
    return fonts


# ---------- コンテンツストリーム解釈 ----------
@dataclass
class Glyph:
    page: int
    x: float
    y: float
    size: float
    ch: str
    dx: float = 0.0  # このグリフのページ空間での x 前進量


def _tokenize(content: bytes):
    """PDF コンテンツストリームの簡易トークナイザ。"""
    i, n = 0, len(content)
    while i < n:
        c = content[i : i + 1]
        if c.isspace() or c == b'\x00':
            i += 1
            continue
        if c == b'%':  # コメント
            j = content.find(b'\n', i)
            i = n if j == -1 else j + 1
            continue
        if c == b'(':
            depth, j, out = 1, i + 1, bytearray()
            while j < n and depth:
                ch = content[j : j + 1]
                if ch == b'\\' and j + 1 < n:
                    nxt = content[j + 1 : j + 2]
                    mp = {b'n': b'\n', b'r': b'\r', b't': b'\t', b'(': b'(', b')': b')', b'\\': b'\\'}
                    if nxt in mp:
                        out += mp[nxt]
                        j += 2
                        continue
                    if nxt.isdigit():
                        k = j + 1
                        oct_digits = b''
                        while k < n and content[k : k + 1].isdigit() and len(oct_digits) < 3:
                            oct_digits += content[k : k + 1]
                            k += 1
                        out.append(int(oct_digits, 8))
                        j = k
                        continue
                    out += nxt
                    j += 2
                    continue
                if ch == b'(':
                    depth += 1
                elif ch == b')':
                    depth -= 1
                    if depth == 0:
                        j += 1
                        break
                out += ch
                j += 1
            yield ('str', bytes(out))
            i = j
            continue
        if c == b'<':
            if content[i : i + 2] == b'<<':
                yield ('op', '<<')
                i += 2
                continue
            j = content.find(b'>', i)
            hexs = re.sub(rb'\s+', b'', content[i + 1 : j])
            if len(hexs) % 2:
                hexs += b'0'
            yield ('str', bytes.fromhex(hexs.decode('latin1')))
            i = j + 1
            continue
        if c == b'>':
            yield ('op', '>>')
            i += 2 if content[i : i + 2] == b'>>' else 1
            continue
        if c == b'[':
            yield ('arr_open', None)
            i += 1
            continue
        if c == b']':
            yield ('arr_close', None)
            i += 1
            continue
        if c == b'/':
            m = re.match(rb'/[^\s<>\[\](){}/%]+', content[i:])
            yield ('name', m.group(0)[1:].decode('latin1'))
            i += len(m.group(0))
            continue
        m = re.match(rb'[+-]?(?:\d+\.?\d*|\.\d+)', content[i:])
        if m:
            yield ('num', float(m.group(0)))
            i += len(m.group(0))
            continue
        m = re.match(rb'[^\s<>\[\](){}/%]+', content[i:])
        if m:
            yield ('op', m.group(0).decode('latin1'))
            i += len(m.group(0))
            continue
        i += 1


def _multiply(m1: "_Matrix", m2: "_Matrix") -> "_Matrix":
    """m1 × m2 (点には m2 を先に適用する合成)。"""
    return _Matrix(
        m1.a * m2.a + m1.b * m2.c,
        m1.a * m2.b + m1.b * m2.d,
        m1.c * m2.a + m1.d * m2.c,
        m1.c * m2.b + m1.d * m2.d,
        m1.e * m2.a + m1.f * m2.c + m2.e,
        m1.e * m2.b + m1.f * m2.d + m2.f,
    )


class _Matrix:
    __slots__ = ('a', 'b', 'c', 'd', 'e', 'f')

    def __init__(self, a=1, b=0, c=0, d=1, e=0, f=0):
        self.a, self.b, self.c, self.d, self.e, self.f = a, b, c, d, e, f

    def copy(self):
        return _Matrix(self.a, self.b, self.c, self.d, self.e, self.f)

    def translate(self, tx, ty):
        # テキスト空間での平行移動を合成 (e/f のみ更新)
        self.e += self.a * tx + self.c * ty
        self.f += self.b * tx + self.d * ty


def _decode_codes(font: FontInfo, raw: bytes) -> list[int]:
    if font.kind == 'type0':
        return [int.from_bytes(raw[i : i + 2], 'big') for i in range(0, len(raw) - 1, 2)]
    return list(raw)


def _char_of(font: FontInfo, code: int) -> str:
    if code in font.tounicode:
        return font.tounicode[code]
    if font.kind == 'simple':
        try:
            return bytes([code]).decode('cp1252')
        except Exception:
            return ''
    return ''



def _page_order(objects: dict[int, bytes]) -> list[tuple[int, bytes]]:
    """Pages ツリーを Kids の順に辿ってページオブジェクトを並べる。"""
    catalog = None
    for num, body in objects.items():
        if re.search(rb'/Type\s*/Catalog', body):
            catalog = body
            break
    ordered: list[tuple[int, bytes]] = []

    def walk(num: int) -> None:
        body = objects.get(num)
        if body is None:
            return
        if re.search(rb'/Type\s*/Page(?![s\w])', body):
            ordered.append((num, body))
            return
        km = re.search(rb'/Kids\s*\[([^\]]*)\]', body)
        if km:
            for ref in re.findall(rb'(\d+)\s+\d+\s+R', km.group(1)):
                walk(int(ref))

    if catalog is not None:
        root = _ref(catalog, rb'/Pages')
        if root is not None:
            walk(root)
    if not ordered:
        ordered = [
            (num, body)
            for num, body in sorted(objects.items())
            if re.search(rb'/Type\s*/Page(?![s\w])', body)
        ]
    return ordered


def _font_map(res_body: bytes, fonts: dict[int, FontInfo]) -> dict[str, FontInfo]:
    font_map: dict[str, FontInfo] = {}
    fm = re.search(rb'/Font\s*<<(.*?)>>', res_body, re.S)
    if fm:
        for name, ref in re.findall(rb'/(\w+)\s+(\d+)\s+\d+\s+R', fm.group(1)):
            fo = fonts.get(int(ref))
            if fo:
                font_map[name.decode('latin1')] = fo
    return font_map


def _xobject_map(res_body: bytes) -> dict[str, int]:
    xo: dict[str, int] = {}
    xm = re.search(rb'/XObject\s*<<(.*?)>>', res_body, re.S)
    if xm:
        for name, ref in re.findall(rb'/(\w+)\s+(\d+)\s+\d+\s+R', xm.group(1)):
            xo[name.decode('latin1')] = int(ref)
    return xo


def _resources_body(pbody: bytes, objects: dict[int, bytes]) -> bytes:
    res_num = _ref(pbody, rb'/Resources')
    if res_num is not None and res_num in objects:
        return objects[res_num]
    return pbody


def extract_glyphs(data: bytes) -> list[Glyph]:
    objects = collect_objects(data)
    fonts = load_fonts(objects)
    glyphs: list[Glyph] = []
    for page_index, (pnum, pbody) in enumerate(_page_order(objects)):
        res_body = _resources_body(pbody, objects)
        content_refs: list[int] = []
        cm = re.search(rb'/Contents\s*\[([^\]]*)\]', pbody)
        if cm:
            content_refs = [int(x) for x in re.findall(rb'(\d+)\s+\d+\s+R', cm.group(1))]
        else:
            cref = _ref(pbody, rb'/Contents')
            if cref is not None:
                content_refs = [cref]
        content = b''
        for cref in content_refs:
            raw = _stream_bytes(objects.get(cref, b''))
            if raw:
                content += raw + b'\n'
        ctx = _Ctx(objects, fonts)
        _run_content(content, res_body, ctx, page_index, _Matrix(), glyphs, 0)
    return glyphs


@dataclass
class _Ctx:
    objects: dict[int, bytes]
    fonts: dict[int, FontInfo]


def _run_content(
    content: bytes,
    res_body: bytes,
    ctx: _Ctx,
    page: int,
    ctm0: _Matrix,
    out: list[Glyph],
    depth: int,
) -> None:
    font_map = _font_map(res_body, ctx.fonts)
    xobject_map = _xobject_map(res_body)
    stack: list = []
    tm = _Matrix()
    tlm = _Matrix()
    ctm = ctm0.copy()
    gstack: list[tuple[_Matrix, float, float, float, float]] = []
    font: FontInfo | None = None
    font_size = 1.0
    tc = 0.0
    tw = 0.0
    tz = 100.0
    tl = 0.0

    def page_point(m: _Matrix) -> tuple[float, float]:
        return (
            ctm.a * m.e + ctm.c * m.f + ctm.e,
            ctm.b * m.e + ctm.d * m.f + ctm.f,
        )

    def show(raw: bytes) -> None:
        nonlocal tm
        if font is None:
            return
        for code in _decode_codes(font, raw):
            ch = _char_of(font, code)
            x, y = page_point(tm)
            # 実効サイズ (y 方向のスケールで代表させる)
            total = _multiply(tm, ctm)
            size = font_size * (abs(total.d) if total.d else abs(total.a))
            w = font.widths.get(code, font.default_width) / 1000.0
            tx = ((w * font_size) + tc + (tw if code == 32 else 0.0)) * tz / 100.0
            tm.translate(tx, 0.0)
            x2, _ = page_point(tm)
            if ch:
                out.append(Glyph(page, x, y, size, ch, max(0.0, x2 - x)))

    arr: list | None = None
    for kind, val in _tokenize(content):
        if kind == 'arr_open':
            arr = []
            continue
        if kind == 'arr_close':
            stack.append(arr)
            arr = None
            continue
        if arr is not None:
            arr.append(val)
            continue
        if kind in ('num', 'name', 'str'):
            stack.append(val)
            continue
        op = val
        try:
            if op == 'q':
                gstack.append((ctm.copy(), tc, tw, tz, tl))
            elif op == 'Q':
                if gstack:
                    ctm, tc, tw, tz, tl = gstack.pop()
            elif op == 'cm':
                vals = [float(x) for x in stack[-6:]]
                ctm = _multiply(_Matrix(*vals), ctm)
            elif op == 'BT':
                tm = _Matrix()
                tlm = _Matrix()
            elif op == 'Tf':
                font = font_map.get(stack[-2])
                font_size = float(stack[-1])
            elif op == 'Tm':
                vals = [float(x) for x in stack[-6:]]
                tm = _Matrix(*vals)
                tlm = tm.copy()
            elif op in ('Td', 'TD'):
                tx, ty = float(stack[-2]), float(stack[-1])
                if op == 'TD':
                    tl = -ty
                tlm.translate(tx, ty)
                tm = tlm.copy()
            elif op == 'TL':
                tl = float(stack[-1])
            elif op == 'T*':
                tlm.translate(0.0, -tl)
                tm = tlm.copy()
            elif op == 'Tc':
                tc = float(stack[-1])
            elif op == 'Tw':
                tw = float(stack[-1])
            elif op == 'Tz':
                tz = float(stack[-1])
            elif op == 'Tj':
                show(stack[-1])
            elif op == 'TJ':
                items = stack[-1] or []
                for it in items:
                    if isinstance(it, (bytes, bytearray)):
                        show(bytes(it))
                    elif isinstance(it, (int, float)):
                        tm.translate((-float(it) / 1000.0) * font_size * tz / 100.0, 0.0)
            elif op == "'":
                tlm.translate(0.0, -tl)
                tm = tlm.copy()
                show(stack[-1])
            elif op == '"':
                tw = float(stack[-3])
                tc = float(stack[-2])
                tlm.translate(0.0, -tl)
                tm = tlm.copy()
                show(stack[-1])
            elif op == 'Do' and depth < 4:
                name = stack[-1]
                ref = xobject_map.get(name)
                if ref is not None and ref in ctx.objects:
                    fbody = ctx.objects[ref]
                    if b'/Subtype/Form' in fbody.replace(b' ', b'') or b'/Subtype /Form' in fbody:
                        fcontent = _stream_bytes(fbody)
                        if fcontent:
                            mm = re.search(
                                rb'/Matrix\s*\[([^\]]*)\]', fbody
                            )
                            fmat = _Matrix()
                            if mm:
                                nums = [float(x) for x in re.findall(rb'-?\d+(?:\.\d+)?', mm.group(1))]
                                if len(nums) == 6:
                                    fmat = _Matrix(*nums)
                            fres = _resources_body(fbody, ctx.objects)
                            _run_content(
                                fcontent,
                                fres,
                                ctx,
                                page,
                                _multiply(fmat, ctm),
                                out,
                                depth + 1,
                            )
        except Exception:
            pass
        stack = []
