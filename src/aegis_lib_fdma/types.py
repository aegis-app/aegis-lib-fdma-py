"""消防庁被害報のイベント型 (Python 版)。

Node 版 aegis-lib-fdma の types.ts の移植。属性は snake_case
とし、to_dict() で Node 版と同一の camelCase 辞書を返す
(SPLIT-PLAN §7.4)。

📌 封筒 (id / source / sources / received_at / updated_at) は
ハブ側が付けるため、下書き (FdmaDraft) には含めない。kind
"fdma-report" と経路 "fdma" は aegis-lib-core の語彙に未収録
(v0.1.1 時点) で、ハブ組み込みの段で core へ追加する前提
(DESIGN.md 参照)。
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class FdmaDamageRow:
    """被害表の1行 (都道府県ごと。合計行は name が "合計")。

    数値13項目は人的・住家被害表の列。空欄 = 未報告のため
    None とし、出典が明示した 0 とは区別する。
    """

    name: str
    deaths: int | None = None
    deaths_related: int | None = None
    missing: int | None = None
    injured_serious: int | None = None
    injured_minor: int | None = None
    injured_total: int | None = None
    human_total: int | None = None
    houses_destroyed: int | None = None
    houses_half_destroyed: int | None = None
    houses_flood_above: int | None = None
    houses_flood_below: int | None = None
    houses_partial: int | None = None
    houses_total: int | None = None

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "deaths": self.deaths,
            "deathsRelated": self.deaths_related,
            "missing": self.missing,
            "injuredSerious": self.injured_serious,
            "injuredMinor": self.injured_minor,
            "injuredTotal": self.injured_total,
            "humanTotal": self.human_total,
            "housesDestroyed": self.houses_destroyed,
            "housesHalfDestroyed": self.houses_half_destroyed,
            "housesFloodAbove": self.houses_flood_above,
            "housesFloodBelow": self.houses_flood_below,
            "housesPartial": self.houses_partial,
            "housesTotal": self.houses_total,
        }


@dataclass
class FdmaEvacuationRow:
    """避難指示等の状況の1行 (都道府県ごと)。

    緊急安全確保と避難指示の2群 × (市区町村数・世帯・人数)。
    発令の無い群は全項目 None。
    """

    name: str
    emergency_municipalities: int | None = None
    emergency_households: int | None = None
    emergency_persons: int | None = None
    instruction_municipalities: int | None = None
    instruction_households: int | None = None
    instruction_persons: int | None = None

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "emergencyMunicipalities": self.emergency_municipalities,
            "emergencyHouseholds": self.emergency_households,
            "emergencyPersons": self.emergency_persons,
            "instructionMunicipalities": self.instruction_municipalities,
            "instructionHouseholds": self.instruction_households,
            "instructionPersons": self.instruction_persons,
        }


@dataclass
class FdmaHqMoment:
    """本部の設置・廃止の時点。

    出典に年が無いため、text は出典表記 (月日時分) のまま
    保持し、at_iso は公表年からの推定年で補った ISO 8601
    (DESIGN.md 参照)。
    """

    text: str
    at_iso: str

    def to_dict(self) -> dict:
        return {"text": self.text, "atIso": self.at_iso}


@dataclass
class FdmaHqEntry:
    """都道府県における災害対策本部等の設置状況の1件。"""

    prefecture: str
    body: str | None = None
    established: FdmaHqMoment | None = None
    abolished: FdmaHqMoment | None = None

    def to_dict(self) -> dict:
        return {
            "prefecture": self.prefecture,
            "body": self.body,
            "established": self.established.to_dict() if self.established else None,
            "abolished": self.abolished.to_dict() if self.abolished else None,
        }


@dataclass
class FdmaDamage:
    """人的・住家被害 (都道府県行と合計行)。"""

    prefectures: list[FdmaDamageRow] = field(default_factory=list)
    total: FdmaDamageRow | None = None

    def to_dict(self) -> dict:
        return {
            "prefectures": [r.to_dict() for r in self.prefectures],
            "total": self.total.to_dict() if self.total else None,
        }


@dataclass
class FdmaEvacuation:
    """避難指示等の状況。"""

    note: str | None = None
    prefectures: list[FdmaEvacuationRow] = field(default_factory=list)
    total: FdmaEvacuationRow | None = None

    def to_dict(self) -> dict:
        return {
            "note": self.note,
            "prefectures": [r.to_dict() for r in self.prefectures],
            "total": self.total.to_dict() if self.total else None,
        }


def _draft_dict(d) -> dict:
    """FdmaDraft / FdmaEvent 共通の下書き部分の辞書化。"""
    return {
        "kind": d.kind,
        "key": d.key,
        "stem": d.stem,
        "title": d.title,
        "titleCore": d.title_core,
        "reportNo": d.report_no,
        "publishedAt": d.published_at,
        "issuer": d.issuer,
        "areas": list(d.areas),
        "damage": d.damage.to_dict(),
        "evacuation": d.evacuation.to_dict(),
        "hq": [h.to_dict() for h in d.hq],
        "time": d.time,
        "sourceUrl": d.source_url,
    }


@dataclass
class FdmaDraft:
    """消防庁被害報の下書き (封筒を除く FdmaEvent)。"""

    kind: str
    key: str
    stem: str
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
    source_url: str

    def to_dict(self) -> dict:
        return _draft_dict(self)


@dataclass
class FdmaEvent:
    """消防庁被害報 (1災害 = 1イベント)。封筒付きの完全形。"""

    kind: str
    key: str
    stem: str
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
    source_url: str
    id: str = ""
    source: str = ""
    sources: list[str] = field(default_factory=list)
    received_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict:
        out = _draft_dict(self)
        out.update(
            {
                "id": self.id,
                "source": self.source,
                "sources": list(self.sources),
                "receivedAt": self.received_at,
                "updatedAt": self.updated_at,
            }
        )
        return out
