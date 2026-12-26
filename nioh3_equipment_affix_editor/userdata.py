"""本机用户词条库：分池喜爱词条 + 槽位预设（只存 id，不存存档数据）。

* 喜爱词条按 **武器 / 防具（装备）/ 饰品 / 绘卷 / 魂核** 五池完全隔离；同一 id 可在
  不同池各自收藏，互不共享。
* 槽位预设按 **武器 / 饰品 / 绘卷 / 魂核 / 防具-头 / 防具-胸 / 防具-手臂 /
  防具-腿 / 防具-足** 九个范围隔离。预设保存选定记录第 1..N 槽（N 由用户保存时指定）
  的**可编辑、非固定、已占用**词条 id。套用时按相同槽号一一对应；目标槽是固定词条则
  跳过该槽，后面的槽仍按自己的槽号套，不把预设前移。
* 文件是纯本机 JSON（state_root/user-library.json），不写存档、不上传网络。
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

__all__ = [
    "USERDATA_SCHEMA", "FAVORITE_CATEGORIES", "PRESET_SCOPES", "PRESET_SCOPE_LABELS",
    "ARMOR_SCOPE_BY_SMALL", "PresetSlot", "Preset", "UserDataError", "UserDataStore",
    "userdata_path", "favorite_category_for_big", "preset_scope_for_armor_small",
    "preset_scope_for_big", "preset_edits_for_target",
]

USERDATA_SCHEMA = "nioh3-equipment-user-library/v1"
FAVORITE_CATEGORIES = ("武器", "防具", "饰品", "绘卷", "魂核")
PRESET_SCOPES = ("weapon", "accessory", "scroll", "soul",
                 "armor_head", "armor_body", "armor_arms", "armor_legs", "armor_feet")
PRESET_SCOPE_LABELS = {
    "weapon": "武器", "accessory": "饰品", "scroll": "绘卷", "soul": "魂核",
    "armor_head": "防具·头", "armor_body": "防具·胸", "armor_arms": "防具·手臂",
    "armor_legs": "防具·腿", "armor_feet": "防具·足",
}
ARMOR_SCOPE_BY_SMALL = {"头部": "armor_head", "身体": "armor_body", "手臂": "armor_arms",
                        "腿部": "armor_legs", "足部": "armor_feet",
                        # 兼容可能的简称
                        "头": "armor_head", "胸": "armor_body", "腿": "armor_legs", "足": "armor_feet"}


class UserDataError(ValueError):
    """用户词条库格式/操作错误。"""


@dataclass(frozen=True, slots=True)
class PresetSlot:
    slot_index: int  # 0-based
    effect_id: int


@dataclass(frozen=True, slots=True)
class Preset:
    name: str
    slots: tuple[PresetSlot, ...] = ()


@dataclass(slots=True)
class UserDataStore:
    path: Path
    favorites: dict[str, list[int]] = field(default_factory=lambda: {k: [] for k in FAVORITE_CATEGORIES})
    presets: dict[str, list[Preset]] = field(default_factory=lambda: {k: [] for k in PRESET_SCOPES})
    error: str = ""

    # ---------------------------------------------------------------- load/save
    @classmethod
    def open(cls, path: Path) -> "UserDataStore":
        store = cls(Path(path))
        target = Path(path)
        if not target.exists():
            return store
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or raw.get("schema") != USERDATA_SCHEMA:
                raise UserDataError("schema 不匹配")
            fav = raw.get("favorites", {})
            pre = raw.get("presets", {})
            if not isinstance(fav, dict) or not isinstance(pre, dict):
                raise UserDataError("favorites/presets 必须是对象")
            for category in FAVORITE_CATEGORIES:
                values = fav.get(category, [])
                if not isinstance(values, list):
                    raise UserDataError(f"favorites.{category} 必须是列表")
                ids: list[int] = []
                for value in values:
                    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 0xFFFFFFFE:
                        raise UserDataError(f"favorites.{category} 含非法词条 id")
                    if value not in ids:
                        ids.append(value)
                store.favorites[category] = ids
            for scope in PRESET_SCOPES:
                values = pre.get(scope, [])
                if not isinstance(values, list):
                    raise UserDataError(f"presets.{scope} 必须是列表")
                items: list[Preset] = []
                for item in values:
                    if not isinstance(item, dict):
                        raise UserDataError("预设必须是对象")
                    name = item.get("name")
                    slots = item.get("slots")
                    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 40:
                        raise UserDataError("预设名称必须是 1..40 个字符")
                    if not isinstance(slots, list):
                        raise UserDataError("预设 slots 必须是列表")
                    parsed: list[PresetSlot] = []
                    seen: set[int] = set()
                    for slot in slots:
                        if not isinstance(slot, dict):
                            raise UserDataError("预设槽必须是对象")
                        si, eid = slot.get("slot_index"), slot.get("effect_id")
                        if (not isinstance(si, int) or isinstance(si, bool) or not 0 <= si < 7
                                or not isinstance(eid, int) or isinstance(eid, bool)
                                or not 0 <= eid <= 0xFFFFFFFE or si in seen):
                            raise UserDataError("预设槽字段非法或重复")
                        seen.add(si)
                        parsed.append(PresetSlot(si, eid))
                    parsed.sort(key=lambda s: s.slot_index)
                    items.append(Preset(name.strip(), tuple(parsed)))
                store.presets[scope] = items
            return store
        except (OSError, ValueError, TypeError, UserDataError) as error:
            store.favorites = {k: [] for k in FAVORITE_CATEGORIES}
            store.presets = {k: [] for k in PRESET_SCOPES}
            store.error = f"用户喜爱词条/预设文件无法解析（已忽略，不会覆盖原文件）：{error}"
            return store

    def save(self, path: Path | None = None) -> None:
        target = self.path if path is None else Path(path)
        document = {
            "schema": USERDATA_SCHEMA,
            "favorites": {k: list(self.favorites.get(k, [])) for k in FAVORITE_CATEGORIES},
            "presets": {scope: [{"name": p.name, "slots": [
                {"slot_index": s.slot_index, "effect_id": s.effect_id} for s in p.slots]}
                for p in self.presets.get(scope, [])] for scope in PRESET_SCOPES},
        }
        text = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(prefix="user-library-", suffix=".tmp", dir=str(target.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(text)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_name, target)
        finally:
            try:
                os.unlink(temp_name)
            except FileNotFoundError:
                pass

    # ---------------------------------------------------------------- favorites
    def favorite_ids(self, category: str) -> tuple[int, ...]:
        if category not in FAVORITE_CATEGORIES:
            raise UserDataError(f"未知喜爱词条池：{category}")
        return tuple(self.favorites.get(category, ()))

    def is_favorite(self, category: str, effect_id: int) -> bool:
        return effect_id in self.favorite_ids(category)

    def toggle_favorite(self, category: str, effect_id: int) -> bool:
        if category not in FAVORITE_CATEGORIES:
            raise UserDataError(f"未知喜爱词条池：{category}")
        if not isinstance(effect_id, int) or isinstance(effect_id, bool) or not 0 <= effect_id <= 0xFFFFFFFE:
            raise UserDataError("词条 id 非法")
        ids = self.favorites.setdefault(category, [])
        if effect_id in ids:
            ids.remove(effect_id)
            self.save()
            return False
        ids.append(effect_id)
        self.save()
        return True

    def clear_favorites(self, category: str) -> None:
        if category not in FAVORITE_CATEGORIES:
            raise UserDataError(f"未知喜爱词条池：{category}")
        self.favorites[category] = []
        self.save()

    # ---------------------------------------------------------------- presets
    def presets_for(self, scope: str) -> tuple[Preset, ...]:
        if scope not in PRESET_SCOPES:
            raise UserDataError(f"未知预设范围：{scope}")
        return tuple(self.presets.get(scope, ()))

    def find_preset(self, scope: str, name: str) -> Preset | None:
        return next((p for p in self.presets_for(scope) if p.name == name), None)

    def save_preset(self, scope: str, name: str, slots: list[PresetSlot] | dict[int, int]) -> Preset:
        if scope not in PRESET_SCOPES:
            raise UserDataError(f"未知预设范围：{scope}")
        name = (name or "").strip()
        if not name or len(name) > 40:
            raise UserDataError("预设名称必须是 1..40 个字符")
        pairs = slots.items() if isinstance(slots, dict) else ((s.slot_index, s.effect_id) for s in slots)
        normalized: dict[int, int] = {}
        for slot_index, effect_id in pairs:
            if (not isinstance(slot_index, int) or isinstance(slot_index, bool)
                    or not 0 <= slot_index < 7):
                raise UserDataError("预设槽号必须在 1..7")
            if (not isinstance(effect_id, int) or isinstance(effect_id, bool)
                    or not 0 <= effect_id <= 0xFFFFFFFE):
                raise UserDataError("预设词条 id 非法")
            if slot_index in normalized:
                raise UserDataError("预设槽号重复")
            normalized[slot_index] = effect_id
        if not normalized:
            raise UserDataError("预设至少要包含一个可保存的词条槽；固定/空槽不会存入预设")
        preset = Preset(name, tuple(PresetSlot(i, normalized[i]) for i in sorted(normalized)))
        items = self.presets.setdefault(scope, [])
        for index, existing in enumerate(items):
            if existing.name == name:
                items[index] = preset
                break
        else:
            items.append(preset)
        self.save()
        return preset

    def delete_preset(self, scope: str, name: str) -> bool:
        items = self.presets.setdefault(scope, [])
        for index, existing in enumerate(items):
            if existing.name == name:
                del items[index]
                self.save()
                return True
        return False


def userdata_path(state_root: Path) -> Path:
    return Path(state_root) / "user-library.json"


def favorite_category_for_big(big: str) -> str | None:
    return {"武器": "武器", "防具": "防具", "装备": "防具", "饰品": "饰品",
            "魂核": "魂核", "绘卷": "绘卷"}.get(big)


def preset_scope_for_armor_small(small: str) -> str | None:
    return ARMOR_SCOPE_BY_SMALL.get(small)


def preset_scope_for_big(big: str, small: str = "") -> str | None:
    if big == "武器": return "weapon"
    if big == "饰品": return "accessory"
    if big == "魂核": return "soul"
    if big == "绘卷": return "scroll"
    if big in ("防具", "装备"): return preset_scope_for_armor_small(small)
    return None


def preset_edits_for_target(preset: Preset, *, target_effect_ids: tuple[int, ...] | list[int],
                            fixed_slots: frozenset[int] | set[int]) -> tuple[dict[str, int], ...]:
    """把预设按**原槽号**映射到目标记录；目标固定槽跳过，不向前补位。

    只返回需要改的槽（与目标当前 id 相同也保留，由引擎决定同词条同值是否算改动）；
    调用方再按目标词条目录补上合法默认数值。
    """
    edits: list[dict[str, int]] = []
    for item in preset.slots:
        i = item.slot_index
        if i in fixed_slots or i >= len(target_effect_ids):
            continue
        edits.append({"slot_index": i, "effect_id": item.effect_id})
    return tuple(edits)
