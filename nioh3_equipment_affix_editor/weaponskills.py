"""Weapon-only enhanced martial arts (+0x12) and Hell arts (+0x10, +0x1A bit 0x10)."""
from __future__ import annotations

import json
import struct
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from . import limits, records
from .checksum import patch_user_checksum
from .paths import resource_root


class WeaponSkillError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class SkillEntry:
    skill: int
    family: int
    name: str
    name_en: str
    kind: str = ""
    flags: int = 0


@dataclass(frozen=True, slots=True)
class WeaponInfo:
    item_id: int
    name: str
    mode: int
    family: int
    weapon_word: int
    hell_eligible: bool

    @property
    def melee(self) -> bool:
        return self.mode == 1 and 0 <= self.family <= 15


class WeaponSkillDb:
    def __init__(self, path: Path | None = None) -> None:
        target = (resource_root() / "data" / "weapon_skills.json") if path is None else Path(path)
        raw = json.loads(target.read_text(encoding="utf-8"))
        if raw.get("schema") != "nioh3-weapon-skills/v1":
            raise ValueError("weapon skill catalog schema mismatch")
        self.enhanced = tuple(SkillEntry(int(x["skill"]), int(x["family"]), x["name"], x.get("name_en", x["name"]), x.get("kind", ""), int(x.get("flags", 0))) for x in raw["enhanced"])
        self.hell = tuple(SkillEntry(int(x["skill"]), int(x["family"]), x["name"], x.get("name_en", x["name"]), "hell", int(x.get("flags", 0))) for x in raw["hell"])
        self._enh = {x.skill: x for x in self.enhanced}
        self._hell = {x.skill: x for x in self.hell}
        self.hell_pool = {int(x["effect_id"]): x for x in raw.get("hell_pool", [])}
        if len(self.hell_pool) != 14:
            raise ValueError("weapon skill catalog requires 14 native Hell-pool affixes")
        self.weapons = {int(k): WeaponInfo(int(k), v["name"], int(v["mode"]), int(v["family"]), int(v["weapon_word"]), bool(v["hell_eligible"])) for k, v in raw["weapons"].items()}

    def enhanced_entry(self, skill: int) -> SkillEntry | None:
        return self._enh.get(skill)

    def hell_entry(self, skill: int) -> SkillEntry | None:
        return self._hell.get(skill)

    def enhanced_for_family(self, family: int) -> tuple[SkillEntry, ...]:
        return tuple(x for x in self.enhanced if x.family == family)

    def hell_for_family(self, family: int) -> tuple[SkillEntry, ...]:
        return tuple(x for x in self.hell if x.family == family)


@lru_cache(maxsize=1)
def load_skill_db() -> WeaponSkillDb:
    return WeaponSkillDb()


def read_weapon_skills(raw: bytes | bytearray | memoryview) -> tuple[bool, int, int]:
    return bool(raw[0x1A] & 0x10), struct.unpack_from("<H", raw, 0x10)[0], struct.unpack_from("<H", raw, 0x12)[0]


def _validate_enhanced(db, info, skill, profile, rarity, index):
    if not profile.dlc2_unlocked:
        raise WeaponSkillError(f"记录 #{index}：DLC2 + 修罗战场尚未解锁，不能修改或添加强化武技")
    if not info.melee:
        raise WeaponSkillError(f"记录 #{index}：{info.name} 不是近战武器，不能设置强化武技")
    if rarity < 5:
        raise WeaponSkillError(f"记录 #{index}：只有品质 5 的普通近战武器才能拥有强化武技（当前品质 {rarity}）")
    entry = db.enhanced_entry(skill)
    if entry is None:
        raise WeaponSkillError(f"记录 #{index}：{skill:#06x} 不是原生可选强化武技")
    if entry.family != info.family:
        raise WeaponSkillError(f"记录 #{index}：强化武技「{entry.name}」属于其他武器种类，不能写入 {info.name}")


def apply_weapon_skill_edits(decrypted: bytes, edits, *, profile=None, db=None) -> bytes:
    """Atomically edit weapon skill fields and recompute checksum.
    Each edit: record_index plus optional hell(bool), hell_skill(u16), enhanced_skill(u16; 0 clears).
    """
    if not edits:
        raise WeaponSkillError("至少需要一个武器技能编辑项")
    if isinstance(edits, dict):
        edits = [edits]
    if len(edits) == 1 and isinstance(edits[0], dict) and "record_index" not in edits[0]:
        edits = [dict(edits[0], record_index=0)]
    db = load_skill_db() if db is None else db
    profile = limits.LEGACY if profile is None else profile
    layout = records.locate_layout(decrypted)
    out = bytearray(decrypted)
    seen = set()
    for edit in edits:
        if not isinstance(edit, dict):
            raise WeaponSkillError("武器技能编辑项必须是字典")
        index = edit.get("record_index")
        if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < layout.slot_count:
            raise WeaponSkillError("武器技能编辑缺少合法 record_index")
        if index in seen:
            raise WeaponSkillError(f"记录 #{index} 在同一次请求中重复出现")
        seen.add(index)
        record = records.read_item_record(decrypted, index, layout=layout)
        if record is None:
            raise WeaponSkillError(f"记录 #{index} 不是有效物品")
        info = db.weapons.get(record.record_type)
        if info is None:
            raise WeaponSkillError(f"记录 #{index} 的物品种类 {record.record_type:#06x} 不在武器表")
        raw = record.record
        hell_now, hs_now, es_now = read_weapon_skills(raw)
        target_hell, target_hs, target_es = hell_now, hs_now, es_now
        unknown = set(edit) - {"record_index", "hell", "hell_skill", "enhanced_skill", "hell_affix"}
        if unknown:
            raise WeaponSkillError("未知武器技能字段：" + ", ".join(sorted(unknown)))
        if "hell" in edit and not isinstance(edit["hell"], bool):
            raise WeaponSkillError("hell 必须是 true/false")
        for field in ("hell_skill", "enhanced_skill", "hell_affix"):
            if field in edit and edit[field] is not None:
                value = edit[field]
                if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 0xFFFF:
                    raise WeaponSkillError(f"{field} 必须是 16 位整数 ID")
        if edit.get("hell") is True:
            if not info.hell_eligible:
                raise WeaponSkillError(f"记录 #{index}：{info.name} 没有原生地狱武器资格（item +0xB0 bit0x02 未开放），不能改为地狱武器")
            target_hell = True
        elif edit.get("hell") is False:
            target_hell = False
            target_hs = 0
        if edit.get("hell_skill") not in (None, 0):
            value = edit["hell_skill"]
            if not target_hell:
                raise WeaponSkillError(f"记录 #{index}：普通武器不能写入地狱武技，请先改为地狱武器")
            entry = db.hell_entry(value)
            if entry is None:
                raise WeaponSkillError(f"记录 #{index}：{value:#06x} 不是地狱武技")
            if entry.family != info.family:
                raise WeaponSkillError(f"记录 #{index}：地狱武技「{entry.name}」不属于 {info.name} 的武器种类")
            target_hs = value
        if target_hell:
            if target_hs == 0:
                raise WeaponSkillError(f"记录 #{index}：地狱武器必须选择一个属于 {info.name} 的地狱武技")
            entry = db.hell_entry(target_hs)
            if entry is None or entry.family != info.family:
                raise WeaponSkillError(f"记录 #{index}：地狱武技 {target_hs:#06x} 不属于 {info.name} 的武器种类")
            if edit.get("enhanced_skill") not in (None, 0):
                raise WeaponSkillError(f"记录 #{index}：地狱武器不能拥有强化武技")
            target_es = 0
            if not hell_now and edit.get("hell_affix") in (None, 0):
                raise WeaponSkillError(f"记录 #{index}：转为地狱武器时必须选择一个地狱武器词条（第一槽将变为该词条）")
            if edit.get("hell_affix") not in (None, 0) and edit.get("hell_affix") not in db.hell_pool:
                raise WeaponSkillError(f"记录 #{index}：{edit.get('hell_affix'):#06x} 不是原生地狱武器词条")
        else:
            target_hs = 0
            if edit.get("enhanced_skill") is not None:
                value = edit["enhanced_skill"]
                if value == 0:
                    if not profile.dlc2_unlocked:
                        raise WeaponSkillError(f"记录 #{index}：DLC2 + 修罗战场尚未解锁，不能修改强化武技")
                    target_es = 0
                else:
                    _validate_enhanced(db, info, value, profile, record.rarity, index)
                    target_es = value
        first = records.read_effect_slots(raw)[0]
        target_affix = first.effect_id
        clear_first = False
        replace_first = False
        if target_hell:
            if edit.get("hell_affix") in db.hell_pool:
                target_affix = edit["hell_affix"]
                replace_first = first.is_empty or first.effect_id != target_affix
        elif hell_now:
            # Hell -> ordinary: the innate Hell affix in slot 1 disappears,
            # together with the Hell marker and Hell art.
            clear_first = not first.is_empty
            target_affix = records.EMPTY_EFFECT_ID
        if (target_hell, target_hs, target_es, target_affix) == (hell_now, hs_now, es_now, first.effect_id) and not clear_first:
            continue
        raw_out = bytearray(raw)
        raw_out[0x1A] = (raw_out[0x1A] & ~0x10) | (0x10 if target_hell else 0)
        struct.pack_into("<HH", raw_out, 0x10, target_hs, target_es)
        if read_weapon_skills(raw_out) != (target_hell, target_hs, target_es):
            raise WeaponSkillError(f"记录 #{index} 武器技能回读不一致")
        if clear_first:
            raw_out = bytearray(records.patch_effect_slots(bytes(raw_out), [{"slot_index": 0, "effect_id": records.EMPTY_EFFECT_ID, "value": 0, "metadata": 0}]))
        elif replace_first:
            from .editor import affix_metadata
            entry = db.hell_pool[target_affix]
            # Hell-pool affixes carry the category code in bits 0x1F00.
            # Derive it from the native catalog by looking up the matching
            # melee affix entry; never copy a previous affix's icon bits.
            from . import equipmentdb
            me = equipmentdb.load_pool(equipmentdb.POOL_MELEE).db.lookup(target_affix)
            if me is None:
                raise WeaponSkillError(f"地狱武器词条 {target_affix:#06x} 不在近战词条表")
            metadata = affix_metadata(first.metadata, me)
            raw_out = bytearray(records.patch_effect_slots(bytes(raw_out), [{"slot_index": 0, "effect_id": target_affix, "value": int(entry["value"]), "metadata": metadata}]))
        out[record.offset:record.offset + records.SCROLL_RECORD_SIZE] = raw_out
    patch_user_checksum(out)
    return bytes(out)
