"""绘卷（Picture Scroll）容器的只读定位与词条编辑。

PC 3.x 的绘卷不在装备记录表里，而是存档内独立的 400×0xE8 容器（v3.1.1 起始
``0x176F6E``，前置 ``0xD73A7C7F / size+4 / size`` 框架）。空槽定义为类型字
``+0x00 == 0``；有效记录的类型为 ``0xE604`` / ``0xD523`` 等绘制类型。

本模块支持**词条槽**（+0x34 起 7×0x18）以及绘卷头部的**等级 / 稀有度**（参考
Nioh3-Scroll-Generator 的 ``patch_local_scroll_header``）。等级同时写 +0x06 与
+0x08 镜像；稀有度同时写 +0x30/+0x31；推荐等级、种子、周目类型、转移次数保持
原字节。不实现绘卷重掷/生成。固定词条与普通槽位规则沿用 AffixDb 校验。
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

from . import limits, records
from .affixdb import AffixDb
from .checksum import patch_user_checksum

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
    "ScrollHeaderPlan",
    "plan_scroll_header_edits",
    "apply_scroll_header_edits",
    "SCROLL_LEVEL_MIN", "SCROLL_LEVEL_MAX", "SCROLL_RARITY_MIN", "SCROLL_RARITY_MAX",
    "SCROLL_TYPE_NAMES",
    "SCROLL_RARITY_TEMPLATE_IDS",
    "scroll_type_name",
    "target_scroll_type_for_rarity",
    "scroll_type_name_after_rarity",
    "ScrollNameRepair",
    "plan_scroll_name_repairs",
    "apply_scroll_name_repairs",
]

SCROLL_START_PC3 = 0x176F6E

#: PC 3.1.1 ``archive_03 ord 282`` 中 ``byte +0x182 == 18`` 的 5 个绘卷模板，
#: 名称经本机 ``archive_17`` 简体中文消息表逐字核对（游戏显示名由 +0x00 模板 ID 决定）。
SCROLL_TYPE_NAMES = {
    0x1E82: "百境百怪绘卷",
    0x516D: "百境百怪绘卷·将军",
    0xE604: "百境百怪绘卷·顿悟",
    0xDD82: "百境百怪绘卷·仁王",
    0xD523: "百境百怪绘卷·战界",
}

#: 非灾厄普通绘卷的品质名称 ↔ 稀有度固定对应：
#: 品质 3（特大名器）→ 将军(0x516D)，品质 4（神器）→ 顿悟(0xE604)，品质 5（神宝）→ 仁王(0xDD82)。
#: 战界（0xD523，Calamity）是独立灾厄类型，始终保留自身模板与名称。
SCROLL_RARITY_TEMPLATE_IDS = {3: 0x516D, 4: 0xE604, 5: 0xDD82}


def scroll_type_name(record_type: int) -> str:
    return SCROLL_TYPE_NAMES.get(record_type, f"绘卷 {record_type:#06x}")


def target_scroll_type_for_rarity(record_type: int, rarity: int) -> int:
    """按当前品质返回应有的模板 ID：3→将军、4→顿悟、5→仁王；战界 0xD523 保持自身。"""
    if record_type == 0xD523:
        return record_type
    return SCROLL_RARITY_TEMPLATE_IDS.get(rarity, record_type)


def scroll_type_name_after_rarity(record_type: int, old_rarity: int, new_rarity: int) -> int:
    """返回提升品质后对应的模板 ID：按目标稀有度对齐（3将军/4顿悟/5仁王）。

    只在**提升品质**时按新稀有度对齐到固定模板（例如 0xE604「顿悟」升到 5 →
    0xDD82「仁王」）。降低品质不改名；战界 0xD523 保留自身灾厄模板。
    """
    if new_rarity <= old_rarity:
        return record_type
    return target_scroll_type_for_rarity(record_type, new_rarity)
SCROLL_START_LEGACY = records.SCROLL_GROUP_OFFSET
_KNOWN_TYPES = frozenset(records.SCROLL_TYPES - {0x0000})
SCROLL_LEVEL_MIN = 0
SCROLL_LEVEL_MAX = 200       # PC 3.1.1 reference workshop editor bound
SCROLL_RARITY_MIN = 3        # native scroll rarity domain
SCROLL_RARITY_MAX = 5        # R5 (Ethereal) reachable through native upgrades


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


@dataclass(frozen=True, slots=True)
class ScrollHeaderPlan:
    record_index: int
    offset: int
    before_level: int
    after_level: int
    before_rarity: int
    after_rarity: int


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


def _normalize(edit: dict, db: AffixDb, grace_db=None) -> dict[str, int]:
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
        return {"slot_index": index, "effect_id": effect_id, "value": 0,
                "metadata": 0, "prefix": 0, "tail_0": 0, "tail_1": 0}
    entry = db.lookup(effect_id)
    if entry is None and grace_db is not None:
        from . import editor as _editor
        grace_entry = grace_db.lookup(effect_id)
        if grace_entry is not None:
            if _editor.grace_family_of(grace_entry.category) != "恩宠":
                raise ScrollEditError(
                    f"绘卷只能有恩宠，不能给套装词条：「{grace_entry.name}」属于"
                    f"「{grace_entry.category}」，不能写入绘卷；只能使用恩宠/上位恩宠")
            value = edit.get("value", grace_entry.value)
            if value != grace_entry.value:
                raise ScrollEditError(
                    f"恩宠「{grace_entry.name}」只允许写目录值 {grace_entry.value}，不能改成 {value}")
            return {"slot_index": index, "effect_id": effect_id, "value": value}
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


def _opened_scroll_empty(view: ScrollView, profile: limits.Progression,
                         grace_db=None) -> int | None:
    from . import editor as _editor
    return _editor.opened_empty_slot_index(view, profile=profile, big="绘卷",
                                          grace_db=grace_db)


def _scroll_special_kind(entry) -> tuple[str, str]:
    """Classify a scroll-only special affix by its displayed name.

    ``x之深奥`` and ``通往xx道的指引`` share the workbook's catch-all 其他
    category, but have an extra rule: multiple *different* deep insights may
    coexist (for example 刚之深奥 + 心之深奥) and one guidance may coexist with
    them; the same insight name must not be repeated, even through two catalog
    ids that display the same name.  Returns ``(kind, canonical_name)``.
    """
    name = "".join(entry.name.replace("(星)", "").replace("（星）", "").split())
    if name.endswith("之深奥"):
        return "insight", name
    if name.startswith("通往") and name.endswith("的指引"):
        return "guidance", name
    return "", name


def plan_scroll_edits(decrypted: bytes, edits, *, scroll_db: AffixDb,
                      grace_db=None) -> tuple[ScrollEditPlan, ...]:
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
        by_record.setdefault(index, []).append(
            _normalize(dict(raw), scroll_db, grace_db=grace_db))
    from . import editor as _editor
    from . import progression
    profile = progression.progression_for_save(decrypted)
    plans: list[ScrollEditPlan] = []
    for index, record_edits in sorted(by_record.items()):
        view = views[index]
        opened = _opened_scroll_empty(view, profile, grace_db=grace_db)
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
            family = ""
            if not current.is_empty and grace_db is not None:
                family = _editor.grace_family_for_id(current.effect_id, grace_db)
                # 绘卷不能留下套装：若某张绘卷已有套装，允许把它换成恩宠/普通词条或清空。
                if (family in ("恩宠", "套装") and target != records.EMPTY_EFFECT_ID
                        and scroll_db.lookup(target) is None):
                    replacement_grace = grace_db.lookup(target)
                    if (_editor.grace_family_of(replacement_grace.category)
                            if replacement_grace is not None else "") != "恩宠":
                        raise ScrollEditError(
                            f"绘卷记录 #{index} 槽{slot + 1} 的特殊词条槽可以清空、改为绘卷普通词条"
                            "或换成恩宠/上位恩宠；绘卷只能有恩宠，不能给套装词条")
            # 用户规则（v1.7.12 更正）：绘卷原固定词条槽可以修改（或清空），但替换后必须
            # **继续保留原槽的固定标记 0x4000**（与原生固定槽一致）。
            if (target != records.EMPTY_EFFECT_ID and current.effect_id == target
                    and edit.get("value") == current.value and "metadata" not in edit):
                continue  # 同词条同值，不是改动
            with_meta = dict(edit)
            entry = scroll_db.lookup(target) if target != records.EMPTY_EFFECT_ID else None
            target_grace = grace_db.lookup(target) if (
                grace_db is not None and target != records.EMPTY_EFFECT_ID) else None
            if target_grace is not None:
                current_family = (_editor.grace_family_for_id(current.effect_id, grace_db)
                                  if grace_db is not None else "")
                if current_family not in ("恩宠", "套装"):
                    raise ScrollEditError(
                        f"绘卷记录 #{index} 槽{slot + 1} 原本不是恩宠（特殊组合槽）：不能把普通词条"
                        "或空槽改成恩宠；只允许把原有恩宠换成另一个恩宠")
                if current_family == "恩宠" and not view.slot_is_fixed(slot, scroll_db):
                    # 恩宠换恩宠只写 id/value，原槽 metadata（族标记/逐件字节）保持。
                    with_meta = {"slot_index": slot, "effect_id": target,
                                 "value": edit["value"], "metadata": current.metadata}
                    prepared.append(with_meta)
                    continue
                # 把套装槽/固定槽改为恩宠：写入恩宠角色位（byte +0x0E 低两位 = 0x02），
                # 清掉原 Set/普通角色位与原独立 ★ 位；固定槽同时保留 0x4000 固定标记。
                meta = (current.metadata & ~0x030000 & ~0x040000) | 0x020000
                if view.slot_is_fixed(slot, scroll_db):
                    meta |= (records.EFFECT_FIXED_MARKER_BIT
                             << records.EFFECT_FIXED_MARKER_SHIFT)
                else:
                    meta &= ~(records.EFFECT_FIXED_MARKER_BIT
                              << records.EFFECT_FIXED_MARKER_SHIFT)
                with_meta = {"slot_index": slot, "effect_id": target,
                             "value": edit["value"], "metadata": meta}
            elif entry is not None and "metadata" not in with_meta:
                metadata = _editor.affix_metadata(current.metadata, entry)
                was_fixed = view.slot_is_fixed(slot, scroll_db)
                if was_fixed:
                    # 原固定槽换普通词条：保留 0x4000 固定位，角色位归普通 0；与真实固定星词条
                    # 元数据一致（0x4000 置位、byte2 不带独立 ★ 位，故 slot_is_fixed 仍为真）。
                    metadata = ((metadata & ~0x030000 & ~0x040000)
                                | (records.EFFECT_FIXED_MARKER_BIT
                                   << records.EFFECT_FIXED_MARKER_SHIFT))
                elif _editor.grace_family_for_id(current.effect_id, grace_db) == "恩宠":
                    metadata &= ~(records.EFFECT_FIXED_MARKER_BIT
                                  << records.EFFECT_FIXED_MARKER_SHIFT)
                elif family == "套装":
                    metadata &= ~0x030000  # 套装槽角色位清回普通词条
                with_meta["metadata"] = metadata
            prepared.append(with_meta)
        if not prepared:
            continue
        changed = {e["slot_index"]: e["effect_id"] for e in prepared}
        seen_categories: set[str] = set()
        insight_slots: dict[str, int] = {}
        guidance_slots: list[tuple[int, str]] = []
        for i, effect in enumerate(view.effects):
            eid = changed.get(i, effect.effect_id)
            if eid in records.EMPTY_EFFECT_IDS:
                continue
            if grace_db is not None and _editor.grace_family_for_id(eid, grace_db) == "套装":
                raise ScrollEditError(
                    f"绘卷记录 #{index} 槽{i + 1} 是套装词条「{grace_db.describe(eid)}」："
                    "绘卷只能有恩宠，不能给套装词条；请清空或替换为恩宠/普通词条")
            entry = scroll_db.lookup(eid)
            if entry is None:
                continue
            kind, special_name = _scroll_special_kind(entry)
            if kind == "insight":
                if special_name in insight_slots:
                    first = insight_slots[special_name]
                    raise ScrollEditError(
                        f"绘卷记录 #{index} 不能有多个相同的「{special_name}」："
                        f"槽{first + 1} 与槽{i + 1} 是同一深奥词条"
                        "（即使来自不同词条 ID，显示同名也算重复）；不同的深奥可以并存")
                insight_slots[special_name] = i
            elif kind == "guidance":
                guidance_slots.append((i, special_name))
            if entry.category == "其他" or kind in ("insight", "guidance"):
                continue
            if entry.category in seen_categories:
                raise ScrollEditError(f"绘卷记录 #{index} 同一「{entry.category}」种类只能有一条词条")
            seen_categories.add(entry.category)
        if len(guidance_slots) > 1:
            listed = "、".join(f"槽{i + 1} {name}" for i, name in guidance_slots)
            raise ScrollEditError(
                f"绘卷记录 #{index} 最多只能有一个「通往…的指引」词条（{listed}）；"
                "一个指引可以与多个不同的 x之深奥 并存")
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


def apply_scroll_edits(decrypted: bytes, edits, *, scroll_db: AffixDb,
                       grace_db=None) -> bytes:
    plans = plan_scroll_edits(decrypted, edits, scroll_db=scroll_db,
                              grace_db=grace_db)
    output = bytearray(decrypted)
    for plan in plans:
        raw = bytes(output[plan.offset:plan.offset + records.SCROLL_RECORD_SIZE])
        output[plan.offset:plan.offset + records.SCROLL_RECORD_SIZE] = records.patch_effect_slots(
            raw, [dict(e, record_index=plan.record_index) for e in plan.edits],
            allow_record_index=True)
        if records.read_effect_slots(bytes(output[plan.offset:plan.offset + records.SCROLL_RECORD_SIZE])) != plan.after:
            raise ScrollEditError(f"绘卷记录 #{plan.record_index} 的改动未能正确写入，已中止")
    patched = bytearray(output)
    patch_user_checksum(patched)
    return bytes(patched)


def plan_scroll_header_edits(decrypted: bytes, edits) -> tuple[ScrollHeaderPlan, ...]:
    """计划绘卷等级/稀有度改写；未提供的字段或与当前相同的字段保持原字节。

    参考 Nioh3-Scroll-Generator PC 3.x workshop 编辑器校验：等级改动范围 0..200
    （真实存档中已有 180+ 的绘卷合法；不改时原样保留）；稀有度只允许原生
    绘卷域 3..5。种子、推荐等级（+0x10/+0x12）与转移次数不动；写入阶段在提升品质时
    同步按规则更新模板 ID（+0x00，决定游戏内名称），降级或只改等级不改模板。
    """
    if not edits:
        raise ScrollEditError("至少需要一个绘卷等级或稀有度编辑项")
    views = {v.slot_index: v for v in list_scrolls(decrypted)}
    plans: list[ScrollHeaderPlan] = []
    seen: set[int] = set()
    for edit in edits:
        if not isinstance(edit, dict):
            raise ScrollEditError("绘卷头部编辑项必须是字典")
        index = edit.get("record_index")
        if not isinstance(index, int) or isinstance(index, bool) or index not in views:
            raise ScrollEditError(f"记录 #{index!r} 不是当前存档里的绘卷")
        if index in seen:
            raise ScrollEditError(f"绘卷 #{index} 在同一次请求里重复出现")
        seen.add(index)
        view = views[index]
        level, rarity = view.level, view.rarity
        raw = decrypted[view.offset:view.offset + records.SCROLL_RECORD_SIZE]
        low = struct.unpack_from("<H", raw, 0x06)[0]
        mirror = struct.unpack_from("<H", raw, 0x08)[0]
        if low != mirror or view.level != low:
            raise ScrollEditError(f"绘卷 #{index} 的等级镜像字段不一致（{low}/{mirror}），拒绝改写")
        if "level" in edit and edit["level"] is not None:
            value = edit["level"]
            if not isinstance(value, int) or isinstance(value, bool):
                raise ScrollEditError("绘卷等级必须是整数")
            if not SCROLL_LEVEL_MIN <= value <= SCROLL_LEVEL_MAX:
                raise ScrollEditError(f"绘卷等级必须在 {SCROLL_LEVEL_MIN}..{SCROLL_LEVEL_MAX} 之间")
            level = value
        if "rarity" in edit and edit["rarity"] is not None:
            value = edit["rarity"]
            if not isinstance(value, int) or isinstance(value, bool):
                raise ScrollEditError("绘卷稀有度必须是整数")
            if not SCROLL_RARITY_MIN <= value <= SCROLL_RARITY_MAX:
                raise ScrollEditError(f"绘卷稀有度只允许 {SCROLL_RARITY_MIN}..{SCROLL_RARITY_MAX}（特大名器/神器/神宝）")
            if raw[0x30] != raw[0x31] or raw[0x30] & 0x0F != view.rarity:
                raise ScrollEditError(f"绘卷 #{index} 的稀有度镜像字段不一致（{raw[0x30]}/{raw[0x31]}），拒绝改写")
            rarity = value
        if level == view.level and rarity == view.rarity:
            continue
        plans.append(ScrollHeaderPlan(index, view.offset, view.level, level, view.rarity, rarity))
    if not plans:
        raise ScrollEditError("没有实际改动的绘卷等级或稀有度")
    return tuple(plans)


def apply_scroll_header_edits(decrypted: bytes, edits, *, grace_db=None) -> bytes:
    """Write scroll level/rarity, update its template name on rarity up, and migrate grace.

    ``grace_db`` is optional for backward compatibility with plain fixtures.
    With it, raising rarity moves the catalogue-recognised 恩宠 into the newly
    available last slot of the target quality and clears its old slot. Raising
    rarity also aligns the +0x00 template name to the new rarity (R3 将军 /
    R4 顿悟 / R5 仁王, e.g. 顿悟 -> 仁王; 战界 stays 战界).
    """
    plans = plan_scroll_header_edits(decrypted, edits)
    output = bytearray(decrypted)
    from . import editor as _editor
    expected: dict[int, bytes] = {}
    expected_types: dict[int, int] = {}
    for plan in plans:
        at = plan.offset
        original = decrypted[at:at + records.SCROLL_RECORD_SIZE]
        raw_bytes = original
        if plan.after_level != plan.before_level:
            raw_bytes = bytearray(raw_bytes)
            struct.pack_into("<HH", raw_bytes, 0x06, plan.after_level, plan.after_level)
        if plan.after_rarity != plan.before_rarity:
            raw_bytes = bytearray(raw_bytes)
            raw_bytes[0x30] = plan.after_rarity
            raw_bytes[0x31] = plan.after_rarity
            if plan.after_rarity > plan.before_rarity and grace_db is not None:
                # 绘卷只能有恩宠：若当前还带套装（且未在本次前一步清掉），拒绝带着套装升品质。
                for idx, slot_effect in enumerate(records.read_effect_slots(bytes(raw_bytes))):
                    if (not slot_effect.is_empty
                            and _editor.grace_family_for_id(slot_effect.effect_id, grace_db) == "套装"):
                        raise ScrollEditError(
                            f"绘卷 #{plan.record_index} 槽{idx + 1} 带套装词条「"
                            f"{grace_db.describe(slot_effect.effect_id)}」：绘卷只能有恩宠，"
                            "不能给套装词条；请先清空或替换该套装再提升品质")
                try:
                    raw_bytes, _migration = _editor.relocate_grace_for_rarity_upgrade(
                        bytes(raw_bytes), old_rarity=plan.before_rarity,
                        new_rarity=plan.after_rarity, grace_db=grace_db)
                except _editor.EditorError as error:
                    raise ScrollEditError(f"绘卷 #{plan.record_index}：{error}") from error
        after_type = scroll_type_name_after_rarity(
            struct.unpack_from("<H", original, 0)[0], plan.before_rarity, plan.after_rarity)
        if after_type != struct.unpack_from("<H", bytes(raw_bytes), 0)[0]:
            raw_bytes = bytearray(raw_bytes)
            struct.pack_into("<H", raw_bytes, 0x00, after_type)
        expected_types[plan.record_index] = after_type
        raw = bytes(raw_bytes)
        output[at:at + records.SCROLL_RECORD_SIZE] = raw
        expected[plan.record_index] = raw

    # Post-write verification: exact expected record (header + optional move).
    for plan in plans:
        at = plan.offset
        raw = bytes(output[at:at + records.SCROLL_RECORD_SIZE])
        if raw != expected[plan.record_index]:
            raise ScrollEditError(f"绘卷 #{plan.record_index} 出现越界字节改动，已中止")
        if struct.unpack_from("<HH", raw, 0x06) != (plan.after_level, plan.after_level):
            raise ScrollEditError(f"绘卷 #{plan.record_index} 等级未能正确写入")
        if (raw[0x30], raw[0x31]) != (plan.after_rarity, plan.after_rarity):
            raise ScrollEditError(f"绘卷 #{plan.record_index} 稀有度未能正确写入")
        if struct.unpack_from("<H", raw, 0)[0] != expected_types[plan.record_index]:
            raise ScrollEditError(f"绘卷 #{plan.record_index} 品质名称（模板类型）未能正确写入")
    patched = bytearray(output)
    patch_user_checksum(patched)
    return bytes(patched)


@dataclass(frozen=True, slots=True)
class ScrollNameRepair:
    """One scroll whose template name (``+0x00``) does not match its current rarity."""

    slot_index: int
    offset: int
    rarity: int
    record_type: int
    old_name: str
    target_record_type: int
    new_name: str

    def describe(self) -> str:
        return (f"绘卷 #{self.slot_index}（品质 {self.rarity}）："
                f"{self.old_name} → {self.new_name}")


def plan_scroll_name_repairs(decrypted: bytes) -> tuple[ScrollNameRepair, ...]:
    """找出绘卷容器里「名称模板与当前稀有度不对应」的非战界绘卷（只读扫描独立容器）。

    对应关系：品质3=将军(0x516D)、品质4=顿悟(0xE604)、品质5=仁王(0xDD82)。
    战界（0xD523，Calamity）始终保留自身模板与名称；已对应的自动跳过（幂等）。
    """
    out: list[ScrollNameRepair] = []
    for view in list_scrolls(decrypted):
        target = target_scroll_type_for_rarity(view.record_type, view.rarity)
        if target == view.record_type:
            continue
        out.append(ScrollNameRepair(
            slot_index=view.slot_index, offset=view.offset, rarity=view.rarity,
            record_type=view.record_type, old_name=scroll_type_name(view.record_type),
            target_record_type=target, new_name=scroll_type_name(target)))
    out.sort(key=lambda item: item.slot_index)
    return tuple(out)


def apply_scroll_name_repairs(decrypted: bytes, plans=None) -> bytes:
    """按 ``plan_scroll_name_repairs`` 修正 ``+0x00`` 模板 ID（名称）并更新校验和。

    只写每条计划记录的 ``+0x00..+0x01`` 两字节模板 ID；``+0x02``、品质、等级、
    种子、词条槽等全部不动。``plans`` 为空时原样返回；带严格白名单字节比对。
    """
    if plans is None:
        plans = plan_scroll_name_repairs(decrypted)
    if not plans:
        return bytes(decrypted)
    from .checksum import USER_CHECKSUM_VALUE_OFFSET
    output = bytearray(decrypted)
    intervals: list[tuple[int, int]] = []
    done: set[int] = set()
    expected_type: dict[int, int] = {}
    for plan in plans:
        if plan.offset in done:
            continue
        done.add(plan.offset)
        if plan.offset < 0 or plan.offset + records.SCROLL_RECORD_SIZE > len(output):
            raise ScrollEditError(f"绘卷 #{plan.slot_index} 记录偏移越界")
        struct.pack_into("<H", output, plan.offset, plan.target_record_type)
        intervals.append((plan.offset, plan.offset + 2))
        expected_type[plan.offset] = plan.target_record_type
    patch_user_checksum(output)
    result = bytes(output)
    intervals.append((USER_CHECKSUM_VALUE_OFFSET, USER_CHECKSUM_VALUE_OFFSET + 4))
    intervals.sort()
    cursor = 0
    for start, end in intervals:
        if start > cursor and decrypted[cursor:start] != result[cursor:start]:
            raise ScrollEditError("绘卷名称修复检测到非预期字节改动，已中止")
        cursor = max(cursor, end)
    if cursor < len(decrypted) and decrypted[cursor:] != result[cursor:]:
        raise ScrollEditError("绘卷名称修复检测到尾部非预期字节改动，已中止")
    for offset, target in expected_type.items():
        if struct.unpack_from("<H", result, offset)[0] != target:
            raise ScrollEditError("绘卷名称模板写入后校验不一致，已中止")
    from .checksum import verify_user_checksum
    if not verify_user_checksum(result):
        raise ScrollEditError("绘卷名称修复后存档校验和无效，已中止")
    # 终态复核：所有非战界绘卷的名称模板都必须与当前品质一致。
    for view in list_scrolls(result):
        if target_scroll_type_for_rarity(view.record_type, view.rarity) != view.record_type:
            raise ScrollEditError(f"绘卷 #{view.slot_index} 修复后名称仍未对应品质，已中止")
    return result
