"""背包 / 仓库 / 绘卷容器的离线清单与清理动作（PC 3.x v3.0.2–v3.1.1 布局）。

解析布局与隔壁配装工坊公开文档同源、独立实现：
* 背包：``0x270306`` 起 2500 × 0xF0；``+0xE8/+0xEC`` 是武士/忍者穿戴槽（0x11=未装备）。
* 仓库：``0x18D9FA`` 起 4000 × 0xE8（前 12 字节容器签名）。
* 绘卷：400 × 0xE8 独立容器，见 :mod:`scrolls`。

**清理动作的现实边界**：离线改写只负责把选中的物品记录恢复为游戏原生空槽
（背包 0xF0 / 仓库 0xE8 模板、绘卷清空类型字），从而腾出位置；不会结算游戏内
分解材料、炼魂材料、奉献精华/道具或供养常世残思（奖励表未验证，拒绝凭空加资源）。
因此这些按钮在 UI 中明确标注“离线清理，不结算奖励”。受保护（锁定/喜好/穿戴/
阴阳台装备）的物品拒绝移除。所有改动只落在内存副本，仍由主窗口统一备份/写回。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import struct

from . import equipmentdb, records, scrolls
from .checksum import USER_CHECKSUM_VALUE_OFFSET, patch_user_checksum

__all__ = [
    "BAG_START", "BAG_STRIDE", "BAG_SLOTS", "STORE_START", "STORE_STRIDE", "STORE_SLOTS",
    "InventoryView", "InventoryError", "ACTION_LABELS", "ALLOWED_ACTIONS", "CLEANUP_ACTIONS",
    "inventory_supported", "list_inventory", "apply_cleanup", "suggest_duplicate_cleanup",
    "build_empty_bag_record", "build_empty_store_record",
]

BAG_START = 0x270306
BAG_STRIDE = 0xF0
BAG_SLOTS = 2500
STORE_START = 0x18D9FA
STORE_STRIDE = 0xE8
STORE_SLOTS = 4000
_BAG_HEADER = bytes.fromhex("dd618a93c4270900c0270900")
_STORE_HEADER = bytes.fromhex("502a42fe04290e0000290e00")
_ONMYO_HINT = 0x36E59E
_ONMYO_TAG = bytes.fromhex("b6e4bf3604000000")

ACTION_LABELS = {
    "dismantle": "分解（离线清理）",
    "soul_forge": "炼魂（离线清理）",
    "offer": "奉献（离线清理）",
    "soul_offer": "供养魂核（离线清理）",
    "delete": "直接删除",
}
ALLOWED_ACTIONS = {
    "dismantle": frozenset({"武器", "防具"}),
    "soul_forge": frozenset({"武器", "防具"}),
    "offer": frozenset({"武器", "防具", "饰品", "魂核", "绘卷"}),
    "soul_offer": frozenset({"魂核"}),
    "delete": frozenset({"武器", "防具", "饰品", "魂核", "绘卷"}),
}
CLEANUP_ACTIONS = ("dismantle", "soul_forge", "offer", "soul_offer", "delete")


class InventoryError(ValueError):
    """离线清理被拒绝。"""


@dataclass(frozen=True, slots=True)
class InventoryView:
    location: str          # 背包 / 仓库 / 绘卷
    slot_index: int
    offset: int
    uid: int
    inv_index: int
    item_id: int
    name: str
    big: str
    small: str
    level: int
    plus: int
    rarity: int
    locked: bool
    favourite: bool
    equipped: bool
    effects: tuple[records.EffectSlot, ...]
    reason: str = ""

    @property
    def rarity_name(self) -> str:
        return records.RARITY_NAMES[self.rarity] if 0 <= self.rarity < len(records.RARITY_NAMES) else f"未知({self.rarity})"

    @property
    def star_count(self) -> int:
        return sum(1 for e in self.effects if not e.is_empty and bool(e.metadata & 0x040000))

    @property
    def key(self) -> tuple[str, int]:
        return self.location, self.slot_index

    @property
    def protected(self) -> bool:
        return bool(self.reason)


def _item_db() -> equipmentdb.EquipmentItemDb:
    return equipmentdb.load_equipment_item_db()


def inventory_supported(decrypted: bytes) -> bool:
    return (len(decrypted) >= max(BAG_START + BAG_SLOTS * BAG_STRIDE,
                                  STORE_START + STORE_SLOTS * STORE_STRIDE)
            and decrypted[BAG_START - 12:BAG_START] == _BAG_HEADER
            and decrypted[STORE_START - 12:STORE_START] == _STORE_HEADER)


def _onmyo_slots(decrypted: bytes) -> set[int]:
    out: set[int] = set()
    for i in range(10):
        at = _ONMYO_HINT + i * 12
        if at + 12 > len(decrypted) or decrypted[at:at + 8] != _ONMYO_TAG:
            break
        value = struct.unpack_from("<I", decrypted, at + 8)[0]
        if value != 0xFFFFFFFF and value < BAG_SLOTS:
            out.add(value)
    return out


def _equipped(decrypted: bytes, offset: int) -> bool:
    a, b = decrypted[offset + 0xE8], decrypted[offset + 0xEC]
    return (a not in (0, 0x11)) or (b not in (0, 0x11))


def _bag_view(decrypted: bytes, slot: int, db, onmyo: set[int]) -> InventoryView | None:
    off = BAG_START + slot * BAG_STRIDE
    raw = decrypted[off:off + records.SCROLL_RECORD_SIZE]
    item_id = struct.unpack_from("<H", raw, 0)[0]
    if not item_id:
        return None
    item = db.lookup(item_id)
    if item is None or item.big not in ("武器", "防具", "饰品", "魂核"):
        return None
    uid = struct.unpack_from("<I", raw, 0x28)[0]
    inv = struct.unpack_from("<I", raw, 0x1C)[0]
    flags1, flags2 = raw[0x18], raw[0x1A]
    rarity = raw[0x30]
    if rarity == 0:
        rarity = raw[0x31]
    equipped = _equipped(decrypted, off)
    reasons = []
    if flags1 & 0x04: reasons.append("已锁定")
    if flags2 & 0x02: reasons.append("已加入喜好")
    if equipped: reasons.append("穿戴中")
    if slot in onmyo: reasons.append("装备于阴阳箱")
    return InventoryView("背包", slot, off, uid, inv, item_id, item.name, item.big, item.small,
                         struct.unpack_from("<H", raw, 6)[0], struct.unpack_from("<H", raw, 10)[0],
                         rarity & 0x0F, bool(flags1 & 4), bool(flags2 & 2), equipped,
                         records.read_effect_slots(raw), " / ".join(reasons))


def _store_view(decrypted: bytes, slot: int, db) -> InventoryView | None:
    off = STORE_START + slot * STORE_STRIDE
    raw = decrypted[off:off + records.SCROLL_RECORD_SIZE]
    item_id = struct.unpack_from("<H", raw, 0)[0]
    if not item_id:
        return None
    item = db.lookup(item_id)
    if item is None or item.big not in ("武器", "防具", "饰品", "魂核"):
        return None
    uid = struct.unpack_from("<I", raw, 0x28)[0]
    inv = struct.unpack_from("<I", raw, 0x1C)[0]
    flags1, flags2 = raw[0x18], raw[0x1A]
    rarity = raw[0x30] or raw[0x31]
    reasons = []
    if flags1 & 0x04: reasons.append("已锁定")
    if flags2 & 0x02: reasons.append("已加入喜好")
    return InventoryView("仓库", slot, off, uid, inv, item_id, item.name, item.big, item.small,
                         struct.unpack_from("<H", raw, 6)[0], struct.unpack_from("<H", raw, 10)[0],
                         rarity & 0x0F, bool(flags1 & 4), bool(flags2 & 2), False,
                         records.read_effect_slots(raw), " / ".join(reasons))


def _scroll_view(decrypted: bytes, view: scrolls.ScrollView, db) -> InventoryView:
    item = db.lookup(view.record_type)
    name = item.name if item is not None else f"绘卷 {view.record_type:#06x}"
    uid = struct.unpack_from("<I", decrypted, view.offset + 0x28)[0]
    inv = struct.unpack_from("<I", decrypted, view.offset + 0x1C)[0]
    return InventoryView("绘卷", view.slot_index, view.offset, uid, inv, view.record_type,
                         name, "绘卷", "绘卷", view.level, 0, view.rarity, False, False, False,
                         view.effects, "")


def list_inventory(decrypted: bytes) -> tuple[InventoryView, ...]:
    """只读列出背包、仓库里可识别的五类物品 + 独立绘卷容器里的绘卷。"""
    if not inventory_supported(decrypted):
        raise InventoryError("当前存档不是受支持的 PC 3.x 背包/仓库布局（需要 0x270306 背包与 0x18D9FA 仓库签名）")
    db = _item_db()
    onmyo = _onmyo_slots(decrypted)
    out: list[InventoryView] = []
    for slot in range(BAG_SLOTS):
        view = _bag_view(decrypted, slot, db, onmyo)
        if view is not None:
            out.append(view)
    for slot in range(STORE_SLOTS):
        view = _store_view(decrypted, slot, db)
        if view is not None:
            out.append(view)
    for sv in scrolls.list_scrolls(decrypted):
        out.append(_scroll_view(decrypted, sv, db))
    return tuple(out)


def build_empty_bag_record() -> bytes:
    rec = bytearray(BAG_STRIDE)
    rec[0x0F] = 0x40
    rec[0x18] = 0x02
    rec[0x28:0x31] = b"\xff" * 9
    for i in range(7):
        rec[0x38 + i * 0x18:0x38 + i * 0x18 + 4] = b"\xff\xff\xff\xff"
    rec[0xE8] = 0x11
    rec[0xEC] = 0x11
    return bytes(rec)


def build_empty_store_record() -> bytes:
    return build_empty_bag_record()[:STORE_STRIDE]


def apply_cleanup(decrypted: bytes, targets, *, action: str) -> tuple[bytes, int, int]:
    """把 targets 按 action 做离线清理（仅移除，不结算奖励），重算校验和。

    返回 ``(新明文字节, 清理数, 新校验和)``。每条目标都重新核对原始头部，任何一条
    不受该动作支持、受保护或数据不一致都会拒绝整批（不做部分写入）。
    """
    if action not in ALLOWED_ACTIONS:
        raise InventoryError(f"未知清理动作：{action}")
    if not targets:
        raise InventoryError("没有选中任何物品")
    db = _item_db()
    allowed_bigs = ALLOWED_ACTIONS[action]
    out = bytearray(decrypted)
    seen: set[tuple[str, int]] = set()
    removed = 0
    onmyo = _onmyo_slots(decrypted)
    for target in targets:
        if not isinstance(target, InventoryView):
            raise InventoryError("清理目标必须是 InventoryView")
        if target.key in seen:
            continue
        seen.add(target.key)
        if target.big not in allowed_bigs:
            raise InventoryError(f"「{target.name}」属于{target.big}，不能执行「{ACTION_LABELS[action]}」")
        if target.protected:
            raise InventoryError(f"「{target.name}」{target.protected}，受保护，拒绝{ACTION_LABELS[action]}；请先在游戏内解除保护或选择其它物品")
        if target.location == "背包":
            if not target.offset == BAG_START + target.slot_index * BAG_STRIDE:
                raise InventoryError("背包目标偏移不一致")
            current = _bag_view(bytes(out), target.slot_index, db, onmyo)
            if current is None or (current.uid, current.inv_index, current.item_id) != (target.uid, target.inv_index, target.item_id):
                raise InventoryError(f"背包槽 {target.slot_index + 1} 数据已变化，已中止整批清理")
            out[target.offset:target.offset + BAG_STRIDE] = build_empty_bag_record()
        elif target.location == "仓库":
            if not target.offset == STORE_START + target.slot_index * STORE_STRIDE:
                raise InventoryError("仓库目标偏移不一致")
            current = _store_view(bytes(out), target.slot_index, db)
            if current is None or (current.uid, current.inv_index, current.item_id) != (target.uid, target.inv_index, target.item_id):
                raise InventoryError(f"仓库槽 {target.slot_index + 1} 数据已变化，已中止整批清理")
            out[target.offset:target.offset + STORE_STRIDE] = build_empty_store_record()
        elif target.location == "绘卷":
            # 游戏原生删除绘卷：清空类型字，陈旧 payload 不再被视为已持有。
            current = next((v for v in scrolls.list_scrolls(bytes(out)) if v.slot_index == target.slot_index), None)
            if current is None or current.offset != target.offset or current.record_type != target.item_id:
                raise InventoryError(f"绘卷槽 {target.slot_index} 数据已变化，已中止整批清理")
            out[target.offset:target.offset + 2] = b"\x00\x00"
        else:
            raise InventoryError(f"未知物品位置：{target.location}")
        removed += 1
    patch_user_checksum(out)
    return bytes(out), removed, struct.unpack_from("<I", out, USER_CHECKSUM_VALUE_OFFSET)[0]


def suggest_duplicate_cleanup(views, *, keep_best: bool = True) -> tuple[InventoryView, ...]:
    """快速清理候选：同名同大类同小类里按 品质/加值/等级/星数 排序，仅保留第一件。

    锁定、喜好、穿戴中、阴阳箱中的物品永不列为候选。返回**待清理**的非保护重复件。
    """
    groups: dict[tuple[str, str, str], list[InventoryView]] = {}
    for view in views:
        if view.protected:
            continue
        groups.setdefault((view.big, view.small, view.name), []).append(view)
    out: list[InventoryView] = []
    for items in groups.values():
        if len(items) < 2:
            continue
        items.sort(key=lambda v: (v.rarity, v.plus, v.level, v.star_count), reverse=keep_best)
        out.extend(items[1:])
    return tuple(out)
