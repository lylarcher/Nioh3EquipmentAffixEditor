"""绘卷（Picture Scroll）容器的只读定位与词条编辑。

PC 3.x 的绘卷不在装备记录表里，而是存档内独立的 400×0xE8 容器（v3.1.1 起始
``0x176F6E``，前置 ``0xD73A7C7F / size+4 / size`` 框架）。空槽定义为类型字
``+0x00 == 0``；有效记录的类型为 ``0xE604`` / ``0xD523`` 等绘制类型。

本模块只做**词条槽**（+0x34 起 7×0x18）的替换/新开槽写入，供绘卷页签的喜爱词条与
槽位预设使用；不实现绘卷重掷、生成、种子/等级编辑。固定词条与普通槽位规则沿用
主引擎的 AffixDb 校验。
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

from . import limits, records
from .affixdb import AffixDb

__all__ = [
    "SCROLL_START_PC3",
    "SCROLL_START_LEGACY",
    "ScrollView",
    "ScrollEditPlan",
    "ScrollEditError",
    "scroll_layout_info",
    "list_scrolls",
    "plan_scroll_edits",
    "apply_scroll_edits",
]

SCROLL_START_PC3 = 0x176F6E
SCROLL_START_LEGACY = records.SCROLL_GROUP_OFFSET
_KNOWN_TYPES = frozenset(records.SCROLL_TYPES - {0x0000})


class ScrollEditError(ValueError):
    """绘卷词条改动被拒绝。"""


@dataclass(frozen=True, slots=True)
class ScrollView:
    slot_index: int
    offset: int
    record_type: int
    level: int
    rarity: int
    effects: tuple[records.EffectSlot, ...]

    @property
    def is_empty(self) -> bool:
        return False

    @property
    def rarity_name(self) -> str:
        return (records.RARITY_NAMES[self.rarity]
                if 0 <= self.rarity < len(records.RARITY_NAMES)
                else f"未知({self.rarity})")

    @property
    def occupied_effects(self) -> tuple[records.EffectSlot, ...]:
        return tuple(e for e in self.effects if not e.is_empty)

    def slot_is_fixed(self, slot_index: int, db: AffixDb) -> bool:
        if not 0 <= slot_index < len(self.effects):
            return False
        effect = self.effects[slot_index]
        if effect.is_empty:
            return False
        entry = db.lookup(effect.effect_id)
        if entry is not None and entry.is_fixed:
            return not (entry.is_star or bool(effect.metadata & 0x040000))
        return bool(effect.metadata & 0x4000) and not bool(effect.metadata & 0x040000)

    def fixed_slots(self, db: AffixDb) -> frozenset[int]:
        return frozenset(i for i, e in enumerate(self.effects)
                         if not e.is_empty and self.slot_is_fixed(i, db))


@dataclass(frozen=True, slots=True)
class ScrollEditPlan:
    record_index: int
    offset: int
    edits: tuple[dict[str, int], ...]
    before: tuple[records.EffectSlot, ...]
    after: tuple[records.EffectSlot, ...]


def _candidate_starts(data: bytes):
    size = records.SCROLL_SLOT_COUNT * records.SCROLL_RECORD_SIZE
    for start in (SCROLL_START_PC3, SCROLL_START_LEGACY):
        if start < 12 or start + size > len(data):
            continue
        framed = struct.unpack_from("<III", data, start - 12) == (0xD73A7C7F, size + 4, size)
        first_type = struct.unpack_from("<H", data, start)[0]
        if framed or first_type in _KNOWN_TYPES:
            yield start, framed


def scroll_layout_info(decrypted: bytes) -> tuple[int, int] | None:
    """返回 ``(起始偏移, 有效绘卷数)``；找不到容器返回 ``None``。"""
    for start, framed in _candidate_starts(decrypted):
        count = sum(1 for i in range(records.SCROLL_SLOT_COUNT)
                    if decrypted[start + i * records.SCROLL_RECORD_SIZE:
                                 start + i * records.SCROLL_RECORD_SIZE + 2] != b"\x00\x00")
        if framed or count:
            return start, count
    return None


def list_scrolls(decrypted: bytes) -> tuple[ScrollView, ...]:
    for start, framed in _candidate_starts(decrypted):
        views: list[ScrollView] = []
        size = records.SCROLL_RECORD_SIZE
        for index in range(records.SCROLL_SLOT_COUNT):
            offset = start + index * size
            raw = decrypted[offset:offset + size]
            record_type = struct.unpack_from("<H", raw, 0)[0]
            if record_type == 0:
                continue
            if not framed and record_type not in _KNOWN_TYPES:
                continue
            level = struct.unpack_from("<H", raw, records.RECORD_LEVEL_OFFSET)[0]
            rarity = raw[records.RECORD_RARITY_OFFSET]
            if rarity == 0:
                rarity = raw[records.RECORD_RARITY_HIGH_OFFSET]
            views.append(ScrollView(slot_index=index, offset=offset,
                                    record_type=record_type, level=level,
                                    rarity=rarity & 0x0F,
                                    effects=records.read_effect_slots(raw)))
        if framed or views:
            return tuple(views)
    return ()


def _normalize(edit: dict, db: AffixDb) -> dict[str, int]:
    if not isinstance(edit, dict):
        raise ScrollEditError("编辑项必须是字典")
    index = edit.get("slot_index")
    if not isinstance(index, int) or isinstance(index, bool):
        raise ScrollEditError("绘卷槽索引必须是整数")
    if not 0 <= index < records.EFFECT_COUNT:
        raise ScrollEditError(f"绘卷槽索引必须位于 0..{records.EFFECT_COUNT - 1}")
    effect_id = edit.get("effect_id")
    if not isinstance(effect_id, int) or isinstance(effect_id, bool):
        raise ScrollEditError("绘卷词条必须是整数 id")
    if effect_id == records.EMPTY_EFFECT_ID:
        return {"slot_index": index, "effect_id": effect_id, "value": 0, "metadata": 0}
    entry = db.lookup(effect_id)
    if entry is None:
        raise ScrollEditError(f"词条 {effect_id:#010x} 不在绘卷词条表（data/scroll_affixes.json）里")
    if entry.is_fixed:
        raise ScrollEditError(f"词条「{entry.name}」是固定词条，不能手动写入绘卷")
    value = edit.get("value", entry.value)
    if not isinstance(value, int) or isinstance(value, bool):
        raise ScrollEditError("绘卷词条数值必须是整数")
    if value != entry.value:
        allowed = entry.has_value_range and entry.allows_value(value)
        if not allowed:
            raise ScrollEditError(f"词条「{entry.name}」只允许目录值 {entry.value}"
                                  if not entry.has_value_range else
                                  f"词条「{entry.name}」数值须在 {entry.describe_value_range()} 内，{value} 超出")
    out = {"slot_index": index, "effect_id": effect_id, "value": value}
    metadata = edit.get("metadata")
    if metadata is not None:
        if not isinstance(metadata, int) or isinstance(metadata, bool):
            raise ScrollEditError("绘卷词条 metadata 必须是整数")
        out["metadata"] = metadata
    return out


def _opened_scroll_empty(view: ScrollView, profile: limits.Progression) -> int | None:
    from . import editor as _editor
    return _editor.opened_empty_slot_index(view, profile=profile, big="绘卷")


def plan_scroll_edits(decrypted: bytes, edits, *, scroll_db: AffixDb) -> tuple[ScrollEditPlan, ...]:
    if not edits:
        raise ScrollEditError("至少需要一个绘卷词条编辑项")
    views = {v.slot_index: v for v in list_scrolls(decrypted)}
    by_record: dict[int, list[dict]] = {}
    for raw in edits:
        if not isinstance(raw, dict):
            raise ScrollEditError("编辑项必须是字典")
        index = raw.get("record_index")
        if not isinstance(index, int) or isinstance(index, bool):
            raise ScrollEditError("绘卷编辑缺少 record_index")
        if index not in views:
            raise ScrollEditError(f"记录 #{index} 不是当前存档里的绘卷")
        by_record.setdefault(index, []).append(_normalize(dict(raw), scroll_db))
    from . import editor as _editor
    from . import progression
    profile = progression.progression_for_save(decrypted)
    plans: list[ScrollEditPlan] = []
    for index, record_edits in sorted(by_record.items()):
        view = views[index]
        opened = _opened_scroll_empty(view, profile)
        prepared = []
        for edit in record_edits:
            slot = edit["slot_index"]
            current = view.effects[slot]
            target = edit["effect_id"]
            if current.is_empty and target != records.EMPTY_EFFECT_ID and slot != opened:
                raise ScrollEditError(
                    "绘卷空槽不可修改：只有把绘卷品质提升 +1 后新开的最高空槽可写"
                    f"（本次可写槽：{'无' if opened is None else opened + 1}），"
                    f"拒绝 #{index} 槽{slot + 1}")
            if not current.is_empty and view.slot_is_fixed(slot, scroll_db):
                raise ScrollEditError(f"绘卷记录 #{index} 槽{slot + 1} 是固定词条，不能修改")
            if (target != records.EMPTY_EFFECT_ID and current.effect_id == target
                    and edit.get("value") == current.value and "metadata" not in edit):
                continue  # 同词条同值，不是改动
            with_meta = dict(edit)
            entry = scroll_db.lookup(target) if target != records.EMPTY_EFFECT_ID else None
            if entry is not None and "metadata" not in with_meta:
                with_meta["metadata"] = _editor.affix_metadata(current.metadata, entry)
            prepared.append(with_meta)
        if not prepared:
            continue
        changed = {e["slot_index"]: e["effect_id"] for e in prepared}
        seen_categories: set[str] = set()
        for i, effect in enumerate(view.effects):
            eid = changed.get(i, effect.effect_id)
            if eid in records.EMPTY_EFFECT_IDS:
                continue
            entry = scroll_db.lookup(eid)
            if entry is None or entry.category == "其他":
                continue
            if entry.category in seen_categories:
                raise ScrollEditError(f"绘卷记录 #{index} 同一「{entry.category}」种类只能有一条词条")
            seen_categories.add(entry.category)
        raw = decrypted[view.offset:view.offset + records.SCROLL_RECORD_SIZE]
        try:
            patched = records.patch_effect_slots(raw, [dict(e, record_index=index) for e in prepared],
                                                  allow_record_index=True)
        except records.RecordError as error:
            raise ScrollEditError(f"绘卷记录 #{index} 无法写入：{error}") from error
        plans.append(ScrollEditPlan(record_index=index, offset=view.offset,
                                    edits=tuple(prepared), before=view.effects,
                                    after=records.read_effect_slots(patched)))
    if not plans:
        raise ScrollEditError("没有实际改动的绘卷词条")
    return tuple(plans)


def apply_scroll_edits(decrypted: bytes, edits, *, scroll_db: AffixDb) -> bytes:
    plans = plan_scroll_edits(decrypted, edits, scroll_db=scroll_db)
    output = bytearray(decrypted)
    for plan in plans:
        raw = bytes(output[plan.offset:plan.offset + records.SCROLL_RECORD_SIZE])
        output[plan.offset:plan.offset + records.SCROLL_RECORD_SIZE] = records.patch_effect_slots(
            raw, [dict(e, record_index=plan.record_index) for e in plan.edits],
            allow_record_index=True)
        if records.read_effect_slots(bytes(output[plan.offset:plan.offset + records.SCROLL_RECORD_SIZE])) != plan.after:
            raise ScrollEditError(f"绘卷记录 #{plan.record_index} 的改动未能正确写入，已中止")
    return bytes(output)
