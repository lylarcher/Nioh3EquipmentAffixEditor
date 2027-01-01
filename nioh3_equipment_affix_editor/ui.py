"""Tkinter GUI for Nioh 3 Equipment Affix Editor (zero third-party dependencies).

Workflow:
1. 刷新 -> discover saves, decrypt the selected one, scan accessory records.
2. Pick an accessory record in the tree, edit its 7 affix slots with searchable
   legal-affix dropdowns, click 应用修改, then 写入存档.
3. Every write: quiescence re-check, checksum recompute, plaintext backup,
   staged verification, atomic durable replacement, post-write verification.

The window shows the required disclaimer permanently.
"""

from __future__ import annotations

import os
import queue
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from . import editor, equipmentdb, limits, paths, records
from .affixdb import (
    AffixDb,
    AffixError,
    GraceDb,
    ItemDb,
    keyword_tokens,
    load_soul_catalog,
    text_matches_all_keywords,
)
from .bootstrap import ensure_once, last_report
from .config import ConfigError, EditorConfig, load_config
from .editor import (
    apply_equipment_grace_edit,
    grace_family_of,
    grace_family_for_id,
    describe_grace_with_plus,
    is_grace_slot_replaceable,
    is_set_slot,
    equipment_grace_availability,
    plan_equipment_grace_edit,
    AccessoryView,
    CreationError,
    EditorError,
    EquipmentView,
    GraceEditError,
    SaveDescriptor,
    SoulCoreView,
    accessory_catalog_ids,
    apply_creations,
    apply_equipment_creations,
    apply_equipment_edits,
    class_limits_for_record,
    equipment_affix_allowed,
    find_free_slots,
    plan_creation,
    new_record_violations,
    apply_edits,
    apply_grace_edit,
    apply_kind_swaps,
    apply_level_edits,
    apply_plus_edits,
    apply_rarity_edits,
    apply_soul_edits,
    collect_kind_samples,
    commit_save,
    discover_saves,
    grace_edit_availability,
    inspect_layout,
    list_accessories,
    list_backups,
    list_equipment,
    list_soul_cores,
    open_save,
    opened_empty_slot_index,
    plan_create_equipment,
    plan_equipment_edits,
    plan_kind_swap,
    plan_level_edit,
    plan_plus_edit,
    plan_rarity_edit,
    plan_edits,
    progression_for_save,
    rarity_upgrade_destination,
    resolve_grace_id,
    plan_soul_edits,
    restore_backup,
    save_checksum_is_valid,
    soul_catalog_ids,
    vacated_grace_slot_index,
)
from .paths import default_soul_items_path, resource_root
from .records import (
    EFFECT_COUNT,
    EMPTY_EFFECT_ID,
    MAX_ITEM_LEVEL,
    MAX_RECORD_PLUS,
    EffectSlot,
    InventoryLayout,
    RecordError,
    describe_diagnosis,
    layout_diagnosis,
)
from .savefile import (
    SAVE_WRITE_REQUIREMENT,
    BackupEntry,
    SaveCrypto,
    SaveError,
    backup_directory_for,
    create_backup,
    running_game_processes,
    save_root_directory,
)
from .version import UNKNOWN, version_banner, version_info
from .userdata import (
    ARMOR_SCOPE_BY_SMALL, FAVORITE_CATEGORIES, PRESET_SCOPE_LABELS, PresetSlot, UserDataError,
    UserDataStore, favorite_category_for_big, preset_edits_for_target,
    preset_scope_for_armor_small, userdata_path,
)
from . import scrolls as scroll_engine
from .theme import FONT_UI, PALETTE, configure_rarity_tags, install_theme, rarity_tag
from .checksum import patch_user_checksum
from .inventory_ui import InventoryTab, CodexTab
from .weaponskills import WeaponSkillDb, apply_weapon_skill_edits, load_skill_db, read_weapon_skills
from .preset_ui import PresetPanel
from .i18n import _WidgetI18n, language as ui_language, load_language, save_language, set_language_code, tr

DISCLAIMER = (
    "仅供测试学习用，不要用于联机影响游戏平衡。\n"
    "仁王3 为单机/纯 PVE 联机游戏，本工具不会影响其他玩家。"
)

#: One-line form of savefile.SAVE_WRITE_REQUIREMENT for the always-visible
#: status area; the full wording goes into the write-confirmation dialog.
WRITE_REQUIREMENT_SHORT = (
    "写入存档前请先退出游戏，或退回到游戏标题界面；在游戏内写入会被游戏下次保存覆盖。"
)

TITLE = "仁王3 装备词条修改器（仅供测试学习用）"
SUBTITLE = "武器 / 防具 / 饰品 / 魂核 / 绘卷 · 词条与属性工作台"
EMPTY_LABEL = "(空)"
#: Sentinel for "no filter" in the 种类 / 恩宠 filter comboboxes (需求 3).
ALL_FILTER = "(全部)"

#: 稀有度数值 -> 游戏内颜色的完整对照（显示用；数值本身来自 limits 这唯一来源）。
RARITY_COLOR_HINT = " / ".join(
    f"{value} {name}" for value, name in sorted(limits.RARITY_COLOR_BY_VALUE.items())
)


def rarity_color_of(value: object) -> str:
    """稀有度数值的游戏内颜色名；未知值返回空串（fail-soft，不抛异常）。"""
    return limits.rarity_color_name(value)


def rarity_label(rarity: int, name: str) -> str:
    """列表「品质」列只显示游戏稀有度名（如「神器」）。

    颜色改由整行前景色表达（:func:`theme.rarity_tag`），不再拼接「（绿色）」之类
    的文字后缀；未知品质也只显示原始名称。
    """
    return name

#: Game-process state line.  Writing needs the game closed *or* an explicit
#: acknowledgement that it sits on its title screen, so the state is shown
#: continuously instead of only when a write is refused.
GAME_STATUS_UNKNOWN = "游戏状态：检查中…"
#: 「还没读数」与「读了但没选」必须分开说：合并成一句时，在武器/防具页签点
#: 全局【应用修改】（旧行为只认饰品选中项）会得到一句完全误导的提示。
MSG_NEED_DATA = "还没有读取数据，请先点【读取数据】"
MSG_NEED_SELECTION = "还没有选中记录，请在左侧列表里点一行"


def affix_value_editable(entry) -> bool:
    """这条词条是否允许多个取值 —— 决定「数值」框能不能改（用户规则）。

    只有唯一合法取值的词条（``value_min == value_max``，或取值集合只有一个元素）
    数值框只显示、不可编辑；换词条后立刻按新词条重算。区间未知（原始表没给出）
    时同样按不可编辑处理：引擎也只接受它自己的目录值，让用户白打一遍没有意义。

    表外词条（``None``）保持**可编辑**，这是既有口径：这类槽要先在同一个槽里换成
    表内词条，才谈得上改数值，界面不额外加一层禁用（既有测试钉住了这一点）。
    """
    if entry is None:
        return True
    values = getattr(entry, "values", None)
    if values:
        return len(set(values)) > 1
    if not entry.has_value_range:
        return False
    return entry.value_min != entry.value_max


#: 空槽位不可写时写在槽位标签上的理由（开关见 ``limits.EMPTY_SLOT_EDITABLE``）。
EMPTY_SLOT_HINT = "空槽位不可改：提升品质 +1 后新开的那一个最高空槽才可写（其余空槽仍锁定）"
EMPTY_SLOT_UNLOCKED_HINT = "提升品质 +1 新开的空槽：可写入一个词条（其它空槽仍锁定）"


def apply_empty_slot_state(combo, label_var, value_entry, value_var, *,
                           allow_empty: bool = False) -> bool:
    """把"空槽位"这一格刷成当前周目该有的样子，返回它还能不能写。

    用户口径：空槽位（既没有词条、也没有值）在当前最高周目（三周目）下**不可修改**；
    四周目 / DLC2 开放后可能启用。界面这里只是把它置灰并写明理由 —— **真正的闸门在
    引擎**（``editor._assert_no_empty_slot_writes``），界面漏判也不会写进去。

    "清空一个已有词条的槽"不算修改空槽，那条路径不经过这里。
    """
    value_var.set("")
    if limits.EMPTY_SLOT_EDITABLE or allow_empty:
        combo.state(["!disabled"])
        value_entry.state(["!disabled"])
        label_var.set("" if limits.EMPTY_SLOT_EDITABLE and not allow_empty
                      else EMPTY_SLOT_UNLOCKED_HINT)
        return True
    combo.state(["disabled"])
    value_entry.state(["disabled"])
    label_var.set(EMPTY_SLOT_HINT)
    return False


def _card(parent, *, padx: int = 10, pady: int = 8):
    """White 1px-bordered card; returns ``(shell, body)`` where ttk children go in body."""
    shell = tk.Frame(parent, bg=PALETTE["panel"], highlightbackground=PALETTE["line"],
                     highlightthickness=1, borderwidth=0)
    body = ttk.Frame(shell, padding=(padx, pady))
    body.pack(fill=tk.BOTH, expand=True)
    return shell, body


def _paned_left_ratio(paned: ttk.Panedwindow, ratio: float = 0.28,
                      min_left: int = 320, max_left: int = 430) -> None:
    """Set the initial browser/editor split once from real mapped width (never 940:455)."""
    state = {"done": False}

    def sync(_event=None) -> None:
        if state["done"]:
            return
        width = paned.winfo_width()
        if width < 500:
            return
        target = max(min_left, min(max_left, int(width * ratio)))
        try:
            paned.sashpos(0, target)
            state["done"] = True
        except tk.TclError:
            pass

    paned.bind("<Configure>", sync, add="+")
    paned.after_idle(sync)


def _slot_box_parent(parent, index: int) -> ttk.Frame:
    box = ttk.Frame(parent)
    box.pack(fill=tk.X, pady=(0, 3))
    ttk.Label(box, text=f"槽{index + 1}", width=5, anchor=tk.W,
              font=(FONT_UI, 10, "bold"), foreground=PALETTE["accent"]).pack(side=tk.LEFT)
    return box



def _one_line(parent, var, *, width_px: int = 420, accent: bool = False,
                  on_canvas: bool = False, anchor: str = tk.W):
    """Single-line ttk.Label with bounded character width and no wrapping.

    Text longer than the label parcel is cleanly clipped on one line (never wraps or
    paints outside its widget rectangle); full text is shown in the adjacent detail bar
    or hover readout.
    """
    chars = max(6, int(width_px / 8.2))
    style = "CanvasBg.TLabel" if on_canvas else ("AccentText.TLabel" if accent else "Muted.TLabel")
    return ttk.Label(parent, textvariable=var, style=style, width=chars,
                     wraplength=0, anchor=anchor)


def _slot_badge_text(detail: str) -> str:
    """Short, fully visible state for a slot row; full detail stays in slot_labels."""
    text = detail.strip()
    if not text:
        return "空槽"
    if "空槽" in text:
        return "空槽"
    arrow = text.partition("←")[2].strip()
    if text.startswith("套装+") or arrow.startswith("套装+"):
        return "套装+ · 橙色"
    if arrow:
        # 族别以“←”后的实际槽类别为准；说明末尾常带“（套装不可手改）”，
        # 不能因此把真正承载恩宠的槽误标成“套装 · 锁定”。
        if arrow.startswith(("恩宠", "上位恩宠", "恩宠/套装")):
            return "恩宠 · 可换"
        if arrow.startswith(("武士套装", "忍者套装", "套装", "专属套装")):
            return "套装 · 锁定"
        if arrow.startswith("固定"):
            return "固定 · 不可改"
    if "不可替换" in text or "套装" in text:
        return "套装 · 锁定"
    if "恩宠" in text:
        return "恩宠 · 可换"
    if any(word in text for word in ("固定词条", "固定，不可修改", "固定，不可改")):
        return "固定 · 不可改"
    if "★" in text:
        return "★ 可改"
    if "固定值" in text or "数值不可改" in text:
        return "数值只读"
    if any(word in text for word in ("非本池", "不是表内", "非表内", "不在本装备", "表外")):
        return "表外词条"
    if "可改区间" in text or "合法数值" in text or "可换" in text:
        return "可改"
    if "不可改" in text:
        return "只读"
    return "已占用"


def _apply_set_plus_style(combo, hint_label, enabled: bool) -> None:
    """Show Set+ set rows in orange text (combo + badge) and reset cleanly otherwise."""
    try:
        combo.configure(style="SetPlus.TCombobox" if enabled else "TCombobox")
        if hint_label is not None:
            hint_label.configure(style="SetPlusBadge.TLabel" if enabled else "Muted.TLabel")
    except tk.TclError:
        pass


def _rarity_upgrade_moves_special(view, target, grace_db) -> bool:
    """Will raising this record to ``target`` automatically occupy the new slot?"""
    return (isinstance(target, int) and not isinstance(target, bool)
            and target > getattr(view, "rarity", target)
            and any(not effect.is_empty
                    and grace_family_for_id(effect.effect_id, grace_db) in ("恩宠", "套装")
                    for effect in getattr(view, "effects", ())))


def _rarity_upgrade_reserved_slot(view, target, grace_db) -> int | None:
    """Destination which will be occupied by automatic migration, if any."""
    if not _rarity_upgrade_moves_special(view, target, grace_db):
        return None
    return rarity_upgrade_destination(view.effects, view.rarity, target)


def _is_vacated_grace_slot(view, index, grace_db) -> bool:
    """The empty slot just below an already migrated trailing grace/set."""
    return isinstance(index, int) and vacated_grace_slot_index(view, grace_db) == index


class FavoritePanel(ttk.LabelFrame):
    """某一词条池的喜爱列表（各池独立，勾选后候选下拉只列本池收藏）。"""

    def __init__(self, parent, app, category: str, *, entries_cb, current_cb, on_filter):
        super().__init__(parent, text=f"★ 喜爱词条 · {category}（本池独立，不与其他池共享）",
                         padding=(8, 2))
        self.app = app
        self.category = category
        self._entries_cb = entries_cb
        self._current_cb = current_cb
        self._on_filter = on_filter
        self.only_var = tk.BooleanVar(value=False)
        header = ttk.Frame(self)
        header.pack(fill=tk.X, side=tk.TOP)
        ttk.Checkbutton(header, text="只从本池喜爱词条里选", variable=self.only_var,
                        command=self._filter_changed).pack(side=tk.LEFT)
        ttk.Button(header, text="清空本池", style="Small.TButton",
                   command=self.clear_all).pack(side=tk.RIGHT, padx=(2, 0))
        ttk.Button(header, text="移除选中", style="Small.TButton",
                   command=self.remove_selected).pack(side=tk.RIGHT, padx=2)
        ttk.Button(header, text="收藏/取消当前槽词条", style="Small.TButton",
                   command=self.toggle_current).pack(side=tk.RIGHT, padx=(2, 6))
        pick_row = ttk.Frame(self)
        pick_row.pack(fill=tk.X, side=tk.TOP, pady=(2, 0))
        ttk.Label(pick_row, text="本池词条:", font=(FONT_UI, 9)).pack(side=tk.LEFT)
        self.pick_var = tk.StringVar(value="")
        self.pick_combo = ttk.Combobox(pick_row, textvariable=self.pick_var, width=30, values=())
        self.pick_combo.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=4)
        self.pick_combo.bind("<Return>", lambda _event: self.toggle_picked())
        self.pick_combo.bind("<KeyRelease>", lambda _event: self._on_pick_typed())
        ttk.Button(pick_row, text="★ 收藏 / 取消所选", style="Small.TButton",
                   command=self.toggle_picked).pack(side=tk.LEFT, padx=2)
        self.listbox = tk.Listbox(self, height=1, exportselection=False,
                                  font=(FONT_UI, 9), activestyle="none")
        self.listbox.pack(fill=tk.X, side=tk.TOP, pady=(2, 0))
        self.status_var = tk.StringVar(value="本池收藏 0 条")
        # Direct child of FavoritePanel: test_i18n and callers locate it via fav.winfo_children().
        ttk.Label(self, textvariable=self.status_var, style="Muted.TLabel",
                  anchor=tk.W, width=64).pack(side=tk.TOP, fill=tk.X, pady=(1, 0))
        self.refresh()

    def _pick_choices(self) -> list[tuple[str, int, str]]:
        """(下拉显示文本, effect_id, 名称) —— 带十六进制 id，避免同名歧义。"""
        choices, seen = [], set()
        for effect_id, label in self._mapping().items():
            if effect_id in seen:
                continue
            seen.add(effect_id)
            choices.append((f"{label}  [{effect_id:#06x}]", effect_id, label))
        return choices

    def _mapping(self) -> dict[int, str]:
        try:
            return dict(self._entries_cb())
        except Exception:  # noqa: BLE001 - 词条表缺失时只显示 id
            return {}

    def _ids(self) -> list[int]:
        return list(self.app.userdata.favorite_ids(self.category))

    def refresh(self) -> None:
        mapping = self._mapping()
        ids = self._ids()
        self._shown = ids
        choices = self._pick_choices()
        self._pick_by_text = {text: (effect_id, label) for text, effect_id, label in choices}
        self.pick_combo.configure(values=tuple(text for text, _eid, _label in choices))
        self.listbox.delete(0, tk.END)
        for effect_id in ids:
            label = mapping.get(effect_id)
            self.listbox.insert(tk.END, (f"★ {label}   [{effect_id:#06x}]" if label
                                            else f"★ {effect_id:#010x}（当前词条表未收录）"))
        self.status_var.set(f"本池收藏 {len(ids)} 条"
                            + (" · 候选下拉现在只列这些收藏" if self.only_var.get() else " · 可在上方本池词条里搜索并收藏"))

    def _toggle_id(self, effect_id: int, label: str) -> None:
        try:
            added = self.app.userdata.toggle_favorite(self.category, effect_id)
        except Exception as error:  # noqa: BLE001
            messagebox.showerror("喜爱词条未保存", str(error))
            return
        self.refresh()
        self._filter_changed()
        self.status_var.set(("★ 已收藏" if added else "已取消收藏") + f"「{label}」[{effect_id:#06x}] · 本池共 {len(self._ids())} 条")
        self.pick_var.set("")
        self._on_pick_typed()

    def _on_pick_typed(self) -> None:
        """在收藏下拉里输入关键词时即时缩小本池候选（空格分词，逐词 AND）。"""
        typed = self.pick_var.get().strip()
        choices = self._pick_choices()
        if not keyword_tokens(typed):
            texts = tuple(text for text, _eid, _label in choices)
        else:
            texts = tuple(text for text, _eid, _label in choices
                          if text_matches_all_keywords(text, typed))
        self.pick_combo.configure(values=texts[:120] if typed else texts)

    def toggle_picked(self) -> None:
        """收藏/取消下拉里直接挑选的本池词条（无需先写进槽位）。"""
        typed = self.pick_var.get().strip()
        if not typed:
            messagebox.showinfo("选择词条", "请先从「本池词条」下拉里选择要收藏的词条；可直接输入名称关键词筛选。")
            self.pick_combo.focus_set()
            return
        found = getattr(self, "_pick_by_text", {}).get(typed)
        if found is None:
            # 容错：允许只输入名称，但同名必须用带 id 的完整下拉项消歧。
            matches = [(eid, label) for text, eid, label in self._pick_choices()
                       if label == typed or text_matches_all_keywords(text, typed)]
            if len(matches) == 1:
                found = matches[0]
            else:
                messagebox.showwarning("请选择具体词条", "请从下拉列表选择完整词条（带 [0x编号]）。"
                                       + (f"当前关键词匹配 {len(matches)} 条，请选更具体的。" if len(matches) > 1 else ""))
                self.pick_combo.focus_set()
                return
        self._toggle_id(found[0], found[1])

    def toggle_current(self) -> None:
        entry = self._current_cb()
        if entry is None:
            messagebox.showwarning("提示", "请先在词条槽下拉里选中一条词条，再收藏/取消收藏。")
            return
        self._toggle_id(entry.effect_id, entry.label)

    def remove_selected(self) -> None:
        picked = list(self.listbox.curselection())
        if not picked:
            return
        for index in picked:
            if index < len(self._shown):
                eid = self._shown[index]
                if eid in self.app.userdata.favorites[self.category]:
                    self.app.userdata.toggle_favorite(self.category, eid)
        self.refresh()
        self._filter_changed()
        self.status_var.set(f"已移除 {len(picked)} 条 · 本池共 {len(self._ids())} 条")

    def clear_all(self) -> None:
        try:
            self.app.userdata.clear_favorites(self.category)
        except Exception as error:  # noqa: BLE001
            messagebox.showerror("喜爱词条未清空", str(error))
            return
        self.refresh()
        self._filter_changed()

    def _filter_changed(self) -> None:
        self.refresh()
        self._on_filter()


GAME_STATUS_CLOSED = "游戏状态：未检测到仁王3 进程 —— 可以写入存档"
GAME_STATUS_RUNNING = (
    "游戏状态：{names} 正在运行 —— 写入会被拒绝；"
    "若游戏确实停在标题界面，请勾选窗口底部的确认框再写入"
)
#: How often the process list is re-checked (ms).  The check spawns tasklist, so
#: it runs on the worker thread and never blocks the window.
GAME_STATUS_INTERVAL_MS = 3000


class UiEditError(ValueError):
    """Raised when the current widget selection cannot be turned into an edit."""


def _load_image(path: Path, master: tk.Misc | None = None) -> tk.PhotoImage | None:
    """Load a PNG for the GUI, returning ``None`` when it is unavailable.

    The assets are generated by ``tools/make_icon.py`` and shipped next to the
    executable; a user who deletes them still gets a working window, just
    without the branding.  ``master`` must be passed when more than one Tk
    interpreter exists (a ``PhotoImage`` belongs to exactly one), which is why
    the application always passes itself.
    """
    try:
        if not path.is_file():
            return None
        return tk.PhotoImage(master=master, file=str(path))
    except Exception:  # noqa: BLE001 - cosmetic only, never break the window
        return None


#: 武器 / 防具两个页签：(大类, 页签标题)。
EQUIPMENT_TAB_KINDS = (("武器", "武器"), ("防具", "防具"))

#: 四个筛选轴在界面上的名字（顺序就是从左到右的排列顺序）。
EQUIPMENT_FILTER_AXES = ("small", "kind", "grace", "school")
EQUIPMENT_FILTER_LABELS = {
    "small": "类型",
    "kind": "种类",
    "grace": "恩宠/套装",
    "school": "武士/忍者",
}


class _quiet_dialogs:
    """批量应用期间把每个字段自己的确认/提示框静音（统一的一次确认已经问过）。

    ``abort_on_error=True`` 时进一步把错误框变成**中断信号**：某一项被规则拒绝
    （各字段处理器会把引擎的错误用 ``showerror`` 报出来）就抛
    :class:`ApplyRefused`，让批量应用整体回滚，而不是"部分成功还报成功"。
    """

    def __init__(self, *, abort_on_error: bool = False) -> None:
        self._abort = abort_on_error

    def __enter__(self) -> None:
        self._saved = (messagebox.askokcancel, messagebox.showinfo,
                       messagebox.showwarning, messagebox.showerror)
        messagebox.askokcancel = lambda *a, **k: True
        messagebox.showinfo = lambda *a, **k: None
        # 批量应用时某一字段"没有改动"不该再弹一次（统一确认里已经列过）。
        messagebox.showwarning = lambda *a, **k: None
        if self._abort:
            def _refuse(*args: object, **kwargs: object) -> None:
                message = args[1] if len(args) > 1 else ""
                raise ApplyRefused(str(message))
            messagebox.showerror = _refuse

    def __exit__(self, *exc: object) -> bool:
        (messagebox.askokcancel, messagebox.showinfo, messagebox.showwarning,
         messagebox.showerror) = self._saved
        return False


class ApplyRefused(Exception):
    """批量应用时某一项被合法规则拒绝 —— 用于让整批改动原子回滚。"""


def _grace_id_from_text(text: str) -> int | None:
    """从下拉文本里取出开头的 ``0xABCD``；取不到就返回 ``None``。"""
    head = (text or "").strip().split(" ", 1)[0]
    try:
        return int(head, 16)
    except ValueError:
        return None


class EquipmentTab(ttk.Frame):
    """武器 / 防具页签（同一个组件实例化两次，只有 ``big`` 不同）。

    与饰品页签同构：左边记录列表 + 四轴级联筛选，右边词条槽 / 等级 / +值 / 稀有度 /
    无中生有。差异只在**规则来源**：

    * 候选词条来自这件装备自己的词条池（远程武器 = 远程表，其余武器 = 近战表，
      防具 = 防具表），并且只列出「装备种类」标签相容的词条 —— 判定直接调用引擎的
      :func:`editor.equipment_affix_allowed`，界面里不重写一套规则；
    * 固定词条（目录标着同名固定，或存档标识带 0x4000）只读；恩宠/套装不在这排槽里改，
  用右下角的【恩宠 / 套装】栏替换；
    * 等级 / +值 / 稀有度 的上限取自 :func:`editor.class_limits_for_record` 与
      ``limits``（等级 180、+值按大类、稀有度按大类），不再写死。

    写入路径与其它页签共用：改动先落在内存里的 ``app.decrypted``，
    最后由窗口底部的「写入存档」写回副本。
    """

    def __init__(self, master: tk.Widget, app: "AccessoryEditorApp", *,
                 big: str, title: str) -> None:
        super().__init__(master, padding=(0, 0), style="CanvasBg.TFrame")
        self.app = app
        self.big = big
        self.title = title
        self.item_db = app.equipment_item_db
        #: 本大类的物品种类（标签 -> 条目），筛选与「无中生有」都用它。
        self.kind_choices = {
            entry.label: entry for entry in self.item_db.all() if entry.big == big
        }
        self.views: list[EquipmentView] = []
        self.selected: int | None = None
        self._pool = None
        self._pool_error = ""
        self._candidates: tuple[str, ...] = (EMPTY_LABEL,)
        self._candidate_entries: dict[str, object] = {}
        self._candidate_ids: frozenset[int] = frozenset()
        self._build()
        self.rarity_var.trace_add("write", self._on_rarity_changed)

    def _on_rarity_changed(self, *_args) -> None:
        """品质输入框改成 +1 后，立即开放随之新开的那一个最高空槽。"""
        if self.selected is None:
            return
        view = self._selected_view()
        if view is not None:
            self._refresh_newly_unlocked_slots(view)

    def _planned_rarity(self, view: EquipmentView) -> int | None:
        """稀有度框里与当前不同的合法整数；没改/非法时返回 ``None``。"""
        try:
            value = int(self.rarity_var.get().strip(), 10)
        except (TypeError, ValueError):
            return None
        return value if value != view.rarity else None

    def _refresh_newly_unlocked_slots(self, view: EquipmentView) -> None:
        """只刷新空槽可用性：新开最高槽可写，其余空槽照旧置灰。"""
        planned = self._planned_rarity(view)
        opened = opened_empty_slot_index(
            view, rarity_after=planned,
            profile=getattr(self.app, "progression", None), big=self.big,
            grace_db=getattr(self.app, "grace_db", None))
        reserved = _rarity_upgrade_moves_special(
            view, planned, getattr(self.app, "grace_db", None))
        reserved_index = _rarity_upgrade_reserved_slot(
            view, planned, getattr(self.app, "grace_db", None))
        for index, effect in enumerate(view.effects):
            if not effect.is_empty:
                continue
            can_write = index == opened and not reserved
            apply_empty_slot_state(
                self.slot_combos[index], self.slot_labels[index],
                self.value_entries[index], self.value_vars[index],
                allow_empty=can_write)
            if reserved_index is not None and index == reserved_index:
                self.slot_labels[index].set(
                    "提升品质后由原恩宠/套装自动迁入 · 此新增槽不可手写")
            elif can_write and _is_vacated_grace_slot(
                    view, index, getattr(self.app, "grace_db", None)):
                self.slot_labels[index].set(
                    "原恩宠/套装已迁到末槽，这里是迁出后的旧槽：可重新写入普通词条或数值")

    def _rarity_after_for_plan(self, view: EquipmentView) -> int | None:
        """传给引擎的“同批品质改成多少”；仅改稀有度输入框、尚未应用时有效。"""
        return self._planned_rarity(view)

    # ------------------------------------------------------------- 构 建
    def _build(self) -> None:
        mid = ttk.Panedwindow(self, orient=tk.HORIZONTAL)
        mid.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=8, pady=(6, 4))

        # 左栏：记录浏览卡片（2x2 筛选网格，杜绝横向挤出「清除筛选」按钮）
        left_shell, left = _card(mid, padx=10, pady=8)
        head = ttk.Frame(left)
        head.pack(fill=tk.X)
        ttk.Label(head, text=f"{self.title}记录", style="CardTitle.TLabel").pack(side=tk.LEFT)
        ttk.Button(head, text="清除筛选", style="Small.TButton",
                   command=self.clear_filters).pack(side=tk.RIGHT)

        filter_grid = ttk.Frame(left)
        filter_grid.pack(fill=tk.X, pady=(6, 4))
        for col in (0, 1):
            filter_grid.columnconfigure(col, weight=1, uniform="flt")
        self.filter_vars: dict[str, tk.StringVar] = {}
        self.filter_combos: dict[str, ttk.Combobox] = {}
        for pos, axis in enumerate(EQUIPMENT_FILTER_AXES):
            cell = ttk.Frame(filter_grid)
            cell.grid(row=pos // 2, column=pos % 2, sticky="ew",
                      padx=(0 if pos % 2 == 0 else 5, 0), pady=2)
            cell.columnconfigure(1, weight=1)
            ttk.Label(cell, text=f"{self._axis_label(axis)}:",
                      style="Muted.TLabel").grid(row=0, column=0, sticky="w")
            var = tk.StringVar(value=ALL_FILTER)
            combo = ttk.Combobox(cell, state="readonly", width=9,
                                 textvariable=var, values=(ALL_FILTER,))
            combo.grid(row=0, column=1, sticky="ew", padx=(4, 0))
            combo.bind("<<ComboboxSelected>>", lambda _event: self.refresh_tree())
            self.filter_vars[axis] = var
            self.filter_combos[axis] = combo

        tree_wrap = ttk.Frame(left)
        tree_wrap.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self.tree = ttk.Treeview(
            tree_wrap, columns=("small", "grace", "level", "plus", "rarity"),
            show="tree headings", height=15,
        )
        tree_bar = ttk.Scrollbar(tree_wrap, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=tree_bar.set)
        tree_bar.pack(side=tk.RIGHT, fill=tk.Y)
        configure_rarity_tags(self.tree)
        self.tree.heading("#0", text="记录")
        self.tree.heading("small", text=EQUIPMENT_FILTER_LABELS['small'])
        self.tree.heading("grace", text=EQUIPMENT_FILTER_LABELS["grace"])
        self.tree.heading("level", text="等级")
        self.tree.heading("plus", text="+值")
        self.tree.heading("rarity", text="品质")
        self.tree.column("#0", width=112, stretch=False, anchor=tk.W)
        self.tree.column("small", width=44, stretch=False, anchor=tk.W)
        self.tree.column("grace", width=62, stretch=True, anchor=tk.W)
        self.tree.column("level", width=36, stretch=False, anchor=tk.CENTER)
        self.tree.column("plus", width=32, stretch=False, anchor=tk.CENTER)
        self.tree.column("rarity", width=58, stretch=False, anchor=tk.CENTER)
        self.tree.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda _event: self._on_selected())
        self.filter_status_var = tk.StringVar(
            value="筛选会级联：四个轴互相收窄，选了任意一个，其余三个只列出还有记录的取值")
        ttk.Label(left, textvariable=self.filter_status_var, style="Muted.TLabel",
                  wraplength=320, justify=tk.LEFT).pack(anchor=tk.W, fill=tk.X, pady=(4, 0))
        mid.add(left_shell, weight=1)

        # 右侧编辑区：自然高度容器（无内部纵向滚动条），内部并排放七槽卡与检查器
        right_scroll = ttk.Frame(mid)
        right = self.app._scrollable(right_scroll, width=900, register=False, expand_natural=True)
        right.configure(style="CanvasBg.TFrame")
        work_row = tk.Frame(right, bg=PALETTE["bg"])
        work_row.pack(fill=tk.X)
        for _col in range(5):
            work_row.columnconfigure(_col, weight=1, uniform="wcols")

        slots_shell, slots_body = _card(work_row, padx=10, pady=6)
        slots_shell.grid(row=0, column=0, columnspan=3, sticky="nsew", padx=(0, 5))
        shead = ttk.Frame(slots_body)
        shead.pack(fill=tk.X)
        ttk.Label(shead, text="词条槽", style="CardTitle.TLabel").pack(side=tk.LEFT)

        self._build_note(shead)
        ttk.Label(slots_body, text="下拉选择，或在任槽输入关键词只筛选本槽；小框改数值",
                  style="Muted.TLabel").pack(anchor=tk.W, pady=(1, 4))
        self.slot_frame = ttk.Frame(slots_body)
        self.slot_frame.pack(fill=tk.X)
        self.slot_combos: list[ttk.Combobox] = []
        self.slot_hint_labels: list[ttk.Label] = []
        self.slot_labels: list[tk.StringVar] = []
        self.slot_badge_vars: list[tk.StringVar] = []
        self.value_vars: list[tk.StringVar] = []
        self.value_entries: list[ttk.Entry] = []
        self._slot_detail_var = tk.StringVar(value="悬停或聚焦某一槽，可在此查看该槽完整状态提示。")
        for index in range(EFFECT_COUNT):
            box = _slot_box_parent(self.slot_frame, index)
            combo = ttk.Combobox(box, width=34, values=(EMPTY_LABEL,))
            combo.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 8))
            combo.bind("<<ComboboxSelected>>",
                       lambda _event, slot=index: self._on_slot_picked(slot))
            combo.bind("<KeyRelease>",
                       lambda _event, slot=index: self._on_slot_typed(slot))
            combo.bind("<Return>",
                       lambda _event, slot=index: self._on_slot_return(slot))
            self.slot_combos.append(combo)
            self.slot_labels.append(tk.StringVar(value=""))
            badge_var = tk.StringVar(value="空槽")
            self.slot_badge_vars.append(badge_var)
            self.slot_labels[-1].trace_add(
                "write", lambda *_a, i=index, badge=badge_var: badge.set(
                    _slot_badge_text(self.slot_labels[i].get())))
            value_var = tk.StringVar(value="")
            entry = ttk.Entry(box, textvariable=value_var, width=7)
            entry.pack(side=tk.LEFT)
            self.value_vars.append(value_var)
            self.value_entries.append(entry)
            hint_label = _one_line(box, badge_var, width_px=120)
            hint_label.pack(side=tk.LEFT, padx=(8, 0))
            self.slot_hint_labels.append(hint_label)
            show_hint = lambda _e=None, i=index: self._slot_detail_var.set(
                f"槽{i + 1}：{self.slot_labels[i].get() or '可自由编辑的词条槽'}")
            for widget in (box, combo, hint_label):
                widget.bind("<Enter>", show_hint, add="+")
                widget.bind("<FocusIn>", show_hint, add="+")
        _one_line(slots_body, self._slot_detail_var, width_px=500).pack(fill=tk.X, pady=(2, 1))
        self.search_status_var = tk.StringVar(value=self._search_hint())
        self.search_status_label = _one_line(slots_body, self.search_status_var,
                                            width_px=500, accent=True)
        self.search_status_label.pack(anchor=tk.W, fill=tk.X)
        self.search_status_label.bind(
            "<Enter>", lambda _e: self._slot_detail_var.set(self.search_status_var.get()), add="+")

        # 检查器：当前选中摘要 + 等级/+值/稀有度紧凑网格 + 应用动作 + 武器技能
        inspector = tk.Frame(work_row, bg=PALETTE["bg"])
        inspector.grid(row=0, column=3, columnspan=2, sticky="nsew", padx=(5, 0))

        stats_grid = tk.Frame(inspector, bg=PALETTE["bg"])
        stats_grid.pack(fill=tk.X)
        for col in range(3):
            stats_grid.columnconfigure(col, weight=1, uniform="stat")
        self._build_level(stats_grid)
        self._build_plus(stats_grid)
        self._build_rarity(stats_grid)
        self.level_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 3))
        self.plus_frame.grid(row=0, column=1, sticky="nsew", padx=3)
        self.rarity_frame.grid(row=0, column=2, sticky="nsew", padx=(3, 0))
        self._field_hint_var = tk.StringVar(
            value="悬停数值框查看当前值与上限说明；改动统一应用。")
        _one_line(inspector, self._field_hint_var, width_px=330,
                  on_canvas=True).pack(fill=tk.X, pady=(3, 5))
        for _entry, _var in ((self.level_entry, self.level_status_var),
                             (self.plus_entry, self.plus_status_var),
                             (self.rarity_entry, self.rarity_status_var)):
            _entry.bind("<Enter>", lambda _e, v=_var: self._field_hint_var.set(v.get()), add="+")
            _entry.bind("<FocusIn>", lambda _e, v=_var: self._field_hint_var.set(v.get()), add="+")

        act_shell, act_body = _card(inspector, padx=10, pady=6)
        act_shell.pack(fill=tk.X, pady=(0, 6))
        self._build_actions(act_body)
        self._build_grace(right)
        if self.big == "武器":
            self._build_weapon_skills(inspector)

        sum_shell, sum_body = _card(inspector, padx=10, pady=6)
        sum_shell.pack(fill=tk.X, pady=(6, 0))
        self.item_var = tk.StringVar(
            value=f"选择一条{self.title}记录后，这里会显示它是什么装备。")
        ttk.Label(sum_body, textvariable=self.item_var, foreground=PALETTE["accent"],
                  font=(FONT_UI, 10, "bold"), wraplength=320, justify=tk.LEFT).pack(anchor=tk.W, fill=tk.X)
        self.detail_var = tk.StringVar(value="")
        ttk.Label(sum_body, textvariable=self.detail_var, style="Muted.TLabel",
                  wraplength=320, justify=tk.LEFT).pack(anchor=tk.W, fill=tk.X, pady=(2, 0))

        self.favorite_category = "武器" if self.big == "武器" else "防具"
        self.library_dock = ttk.Frame(self.app.library_host, style="CanvasBg.TFrame",
                                      padding=(8, 3, 8, 3))
        self.fav_panel = FavoritePanel(
            self.library_dock, self.app, self.favorite_category,
            entries_cb=self._favorite_entries, current_cb=self._current_favorite_entry,
            on_filter=self._on_favorite_filter_changed)
        self.fav_panel.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 6))
        self.preset_panel = PresetPanel(
            self.library_dock, self.app, get_view=self._selected_view,
            scope_for=self._preset_scope,
            apply_skip=self._preset_apply_skip, label_for=self._preset_label,
            apply_callback=self._apply_preset,
            author_scopes=(("weapon",) if self.big == "武器" else
                           ("armor_head", "armor_body", "armor_arms", "armor_legs", "armor_feet")),
            entries_for_scope=self._preset_entries_for_scope,
            favorite_only_cb=lambda: self.fav_panel.only_var.get())
        self.preset_panel.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(6, 0))

        mid.add(right_scroll, weight=3)
        self.app._bind_wheel_to_children(right, right.master)
        _paned_left_ratio(mid, ratio=0.28, min_left=340, max_left=430)

        # 无中生有自成一块，放在编辑区下方的外层大画布内（仍隔离在右侧编辑列之外）
        ttk.Separator(self, orient=tk.HORIZONTAL).pack(
            side=tk.TOP, fill=tk.X, padx=10, pady=(6, 0))
        self._build_create(self)

    # ------------------------------------------------- 喜爱词条 / 槽位预设
    def _favorite_entries(self) -> list[tuple[int, str]]:
        seen: dict[int, str] = {}
        if self.favorite_category == "武器":
            for key in (equipmentdb.POOL_MELEE, equipmentdb.POOL_RANGED):
                for entry in equipmentdb.load_pool(key).db.all():
                    seen.setdefault(entry.effect_id, entry.label)
        else:
            for entry in equipmentdb.load_pool(equipmentdb.POOL_ARMOR).db.all():
                seen.setdefault(entry.effect_id, entry.label)
        return list(seen.items())

    def _current_favorite_entry(self):
        active = getattr(self, "_active_slot_index", None)
        if active is not None and 0 <= active < len(self.slot_combos):
            entry = self._candidate_entries.get(self.slot_combos[active].get())
            if entry is not None:
                return entry
        for combo in self.slot_combos:
            text = combo.get()
            entry = self._candidate_entries.get(text)
            if entry is not None:
                return entry
        return None

    def _on_favorite_filter_changed(self) -> None:
        view = self._selected_view()
        if view is not None:
            self._set_candidates(view)
            self._reset_slot_lists()
            self._refresh_newly_unlocked_slots(view)
        self.preset_panel.refresh_editor_constraints()

    def _preset_scope(self, view) -> str | None:
        if view is None:
            return None
        if self.big == "武器":
            return "weapon"
        return preset_scope_for_armor_small(getattr(view, "small", ""))

    def _preset_save_skip(self, view) -> set[int]:
        pool = self.pool_for(view)
        skip = set(view.fixed_slots(pool, grace_db=self.app.grace_db))
        for index, effect in enumerate(view.effects):
            if effect.is_empty or pool.db.lookup(effect.effect_id) is None:
                skip.add(index)
            elif is_set_slot(effect.effect_id, self.app.grace_db):
                skip.add(index)
        return skip

    def _preset_apply_skip(self, view) -> set[int]:
        pool = self.pool_for(view)
        return set(view.fixed_slots(pool, grace_db=self.app.grace_db)) | {
            index for index, effect in enumerate(view.effects)
            if is_set_slot(effect.effect_id, self.app.grace_db)}

    def _preset_label(self, effect_id: int) -> str:
        for pool in self.app.equipment_pools.values():
            entry = pool.db.lookup(effect_id)
            if entry is not None:
                return entry.label
        return f"{effect_id:#010x}"

    def _preset_entries_for_scope(self, scope: str) -> list[tuple[int, str]]:
        """直接编排预设时可选的词条，按作者范围过滤装备种类标签。

        * ``weapon``：合并近战/远程池的非固定条目；套到具体武器时仍由引擎
          按目标真实种类标签校验。
        * ``armor_head/body/arms/legs/feet``：只列该部位能够出现的非固定词条
          （与引擎 :func:`equipment_affix_allowed` 同一判据）。头、胸、手臂、
          腿、足各自独立，不再把所有防具词条混在一起。
        * 勾选「只从本池喜爱词条里选」时，再与**本装备大类的收藏**取交集：
          武器只列已收藏的武器词条，防具只列已收藏且该部位能出的词条。
          未勾选时只按池/部位限制，不受收藏影响。
        * 未知范围 fail closed，返回空列表。
        """
        if scope == "weapon":
            keys = (equipmentdb.POOL_MELEE, equipmentdb.POOL_RANGED)
        elif scope in frozenset(ARMOR_SCOPE_BY_SMALL.values()):
            pool = equipmentdb.load_pool(equipmentdb.POOL_ARMOR)
            representative = next(
                (item for item in self.item_db.all()
                 if item.big == "防具" and ARMOR_SCOPE_BY_SMALL.get(item.small) == scope),
                None)
            if representative is None:
                return []
            entries: list[tuple[int, str]] = [
                (entry.effect_id, entry.label) for entry in pool.db.all()
                if not entry.is_fixed
                and equipment_affix_allowed(pool, representative, entry.effect_id)]
        else:
            return []
        if scope == "weapon":
            seen, out = set(), []
            for key in keys:
                for entry in equipmentdb.load_pool(key).db.all():
                    if entry.is_fixed or entry.effect_id in seen:
                        continue
                    seen.add(entry.effect_id)
                    out.append((entry.effect_id, entry.label))
            entries = out
        fav = getattr(self, "fav_panel", None)
        if fav is not None and fav.only_var.get():
            allowed = set(self.app.userdata.favorite_ids(self.favorite_category))
            entries = [(effect_id, label) for effect_id, label in entries
                       if effect_id in allowed]
        return entries

    def _apply_preset(self, view, scope: str, preset, edits) -> str:
        """把预设填进词条槽控件，只形成待应用的修改；不直接改内存/存档。

        先以 ``plan_equipment_edits`` 完整校验（词条池、装备种类标签、固定/套装、
        同种类唯一性、恩宠唯一、数值范围、空槽闸门等），任一不合法则整份拒绝、
        一个控件都不改。通过后按原槽号填入对应词条下拉并带出目录值，用户仍需
        自行点【应用修改】才会写入内存。
        """
        pool = self.pool_for(view)
        prepared: list[dict[str, int]] = []
        skipped_locked: list[int] = []
        for edit in edits:
            index = edit["slot_index"]
            if (index >= len(self.slot_combos)
                    or "disabled" in str(self.slot_combos[index].state())):
                skipped_locked.append(index)
                continue
            entry = pool.db.lookup(edit["effect_id"])
            if entry is None:
                raise EditorError(f"预设槽{edit['slot_index'] + 1} 的词条 {edit['effect_id']:#010x} "
                                  f"不在{self.title}词条表，已拒绝整份预设")
            prepared.append(dict(edit, record_index=view.slot_index, value=entry.value))
        if not prepared:
            raise EditorError("预设设置的槽位在当前物品上都不可写（固定、套装或未解锁的空槽），未套用")
        rarity_after = self._rarity_after_for_plan(view)
        plan_equipment_edits(
            self.app.decrypted, prepared, item_db=self.item_db,
            pools=self.app.equipment_pools, grace_db=self.app.grace_db,
            layout=self.app.layout, rarity_after=rarity_after)
        for edit in prepared:
            index = edit["slot_index"]
            entry = pool.db.lookup(edit["effect_id"])
            self.slot_combos[index].set(entry.label)
            self._on_slot_picked(index)
        kept = [i + 1 for i in sorted({e["slot_index"] for e in prepared})]
        skipped = sorted(i + 1 for i in self._preset_apply_skip(view))
        message = (f"已把预设「{preset.name}」填入{self.title} #{view.slot_index} 的词条槽 {kept}"
                   f"（仅填入控件，待应用；尚未修改内存）。目标固定/锁定槽 {skipped or '无'} 已跳过"
                   "（按原槽号对应，不前移）。请核对后点【应用修改】。")
        if skipped_locked:
            extra = sorted(set(skipped_locked) - set(self._preset_apply_skip(view)))
            if extra:
                message += f" 未解锁/不可写的空槽 {[i + 1 for i in extra]} 也已跳过。"
        self._slot_detail_var.set(message)
        self.app._status(message)
        return message

    def _build_note(self, parent: ttk.Frame) -> None:
        note = (
            f"{self.title}词条来自《仁王3词条装备库v2.21》的对应词条表，"
            "非表内词条一律拒绝。\n"
            "候选表按装备选：远程武器（弓 / 火枪 / 大炮）只看远程词条表，"
            "其余武器只看近战词条表，防具看防具词条表；并且只列出源表标着"
            "「装备种类」相容的词条 —— 例如只标「近战」的词条不会出现在弓的列表里。\n"
            "同名固定词条是该件装备固有的一部分，**禁止修改**（显示为「固定，不可修改」）；"
            "★（星号）词条可以改。原有恩宠词条可以在自己的槽里清空为(空)、换成另一个恩宠，"
            "或改为本装备可用的普通词条；套装词条不能手动清空或替换。\n"
            "提升品质时，仍在场的恩宠/套装词条会自动整槽移到新品质新增的最后可修改槽"
            "（品质4→5通常为第6槽），原先占用的槽变成空槽；若新槽已有其他词条则拒绝且不覆盖。\n"
            f"等级上限 {limits.LEVEL_CAP}；+值上限按大类（武器 / 防具都是 0..30，"
            f"上限表见 limits.py）；稀有度上限 {limits.rarity_cap(self.big)}"
            "（品质字段 +0x30）。\n"
            f"稀有度的游戏内颜色：{RARITY_COLOR_HINT}"
            "；橙色（5）在当前周目（三周目 / 本体+DLC1）不可达，DLC2 之后才可能开放。\n"
            f"上限来历：{limits.describe_origin()}\n"
            "武器技能规则：强化武技仅限普通（非地狱）品质5近战武器，且需 DLC2+修罗解锁；"
            "改为地狱武器会写地狱标记/所选地狱武技并清空强化武技（保留现有词条）；"
            "改回普通武器会移除全部名称带“地狱武器/地狱”的词条并清空地狱武技。"
            "修改先到内存，再统一写入存档。\n"
            "仅供测试学习用，不要用于联机影响游戏平衡。"
        )
        self.app._note_button(parent, note)

    def _build_level(self, right: ttk.Frame) -> None:
        self.level_frame = ttk.LabelFrame(right, text=f"等级（上限 {limits.LEVEL_CAP}）",
                                          padding=(5, 3))
        row = ttk.Frame(self.level_frame)
        row.pack(fill=tk.X)
        self.level_var = tk.StringVar(value="")
        self.level_entry = ttk.Entry(row, textvariable=self.level_var, width=6)
        self.level_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.level_button = ttk.Button(row, text="应用等级", command=self.apply_level)
        self.level_status_var = tk.StringVar(
            value=f"选择一条{self.title}记录后，这里会显示它的等级。")
        self.level_caption_label = ttk.Label(self.level_frame, text=f"上限 {limits.LEVEL_CAP}",
                                             style="Muted.TLabel", anchor=tk.W)
        self.level_caption_label.pack(fill=tk.X, pady=(2, 0))
        self._set_level_enabled(False)

    def _build_plus(self, right: ttk.Frame) -> None:
        caps = self._caps_for_big()
        self.plus_frame = ttk.LabelFrame(
            right, text=f"+值（0..{caps}）", padding=(5, 3))
        row = ttk.Frame(self.plus_frame)
        row.pack(fill=tk.X)
        self.plus_var = tk.StringVar(value="")
        self.plus_entry = ttk.Entry(row, textvariable=self.plus_var, width=6)
        self.plus_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.plus_button = ttk.Button(row, text="应用 +值", command=self.apply_plus)
        self.plus_status_var = tk.StringVar(
            value=f"选择一条{self.title}记录后，这里会显示它的 +值。")
        self.plus_caption_label = ttk.Label(self.plus_frame, text=f"范围 0..{caps}",
                                            style="Muted.TLabel", anchor=tk.W)
        self.plus_caption_label.pack(fill=tk.X, pady=(2, 0))
        self._set_plus_enabled(False)

    def _build_rarity(self, right: ttk.Frame) -> None:
        """稀有度（品质）修改：紧凑输入卡，范围按记录所属大类取。"""
        self.rarity_frame = ttk.LabelFrame(
            right, text=f"稀有度（0..{limits.rarity_cap(self.big)}）", padding=(5, 3))
        row = ttk.Frame(self.rarity_frame)
        row.pack(fill=tk.X)
        self.rarity_var = tk.StringVar(value="")
        self.rarity_entry = ttk.Entry(row, textvariable=self.rarity_var, width=6)
        self.rarity_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.rarity_button = ttk.Button(row, text="应用稀有度",
                                        command=self.apply_rarity)
        self.rarity_status_var = tk.StringVar(
            value=f"选择一条{self.title}记录后，这里会显示它的稀有度。")
        self.rarity_caption_label = ttk.Label(self.rarity_frame, text=f"品质 0..{limits.rarity_cap(self.big)}",
                                              style="Muted.TLabel", anchor=tk.W)
        self.rarity_caption_label.pack(fill=tk.X, pady=(2, 0))
        self._set_rarity_enabled(False)

    def _build_grace(self, right: ttk.Frame) -> None:
        self.grace_frame = ttk.LabelFrame(right, text="恩宠 / 套装（可替换）",
                                          padding=(6, 4))
        # 恩宠已并入上方词条槽（在那一条槽的下拉里直接换），这个独立栏不再显示；
        # 控件对象保留，避免既有的启用/禁用与快照逻辑引用到空对象。
        row = ttk.Frame(self.grace_frame)
        row.pack(fill=tk.X)
        ttk.Label(row, text="改成:").pack(side=tk.LEFT)
        self.grace_var = tk.StringVar(value="")
        # 只列**恩宠**族（GraceDb.labels() = 恩宠 + 上位恩宠，共 21 条，与饰品页签同一
        # 来源）：用户规则是套装槽锁死不可替换、恩宠槽只能换成另一个恩宠，所以下拉里
        # 根本不该出现套装，从源头上就选不到。
        self.grace_values = self.app.grace_db.labels()
        self.grace_combo = ttk.Combobox(row, state="readonly", width=40,
                                        textvariable=self.grace_var,
                                        values=self.grace_values)
        self.grace_combo.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=4)
        self.grace_button = ttk.Button(row, text="应用恩宠/套装",
                                       command=self.apply_grace)
        self.grace_status_var = tk.StringVar(
            value=f"选择一条{self.title}记录后，这里会显示它带的恩宠/套装词条。")
        ttk.Label(self.grace_frame, textvariable=self.grace_status_var,
                  foreground="#666666", wraplength=520,
                  justify=tk.LEFT).pack(anchor=tk.W, pady=(4, 0))
        self._set_grace_enabled(False)

    def _build_actions(self, right: ttk.Frame) -> None:
        """【预览改动】+【应用修改】：本记录的所有改动一次算完。"""
        self.actions_frame = ttk.Frame(right)
        self.actions_frame.pack(fill=tk.X)
        self.preview_button = ttk.Button(self.actions_frame, text="预览改动",
                                         style="Small.TButton",
                                         command=self.preview_edits)
        self.preview_button.pack(side=tk.LEFT)
        self.apply_button = ttk.Button(self.actions_frame, text="应用修改",
                                       style="AccentSmall.TButton",
                                       command=self.apply_all)
        self.apply_button.pack(side=tk.LEFT, padx=(6, 0))
        ttk.Label(right, text="词条、等级、+值、稀有度一次应用（只写真正改过的项）",
                  style="Muted.TLabel", wraplength=330,
                  justify=tk.LEFT).pack(anchor=tk.W, fill=tk.X, pady=(4, 0))

    def _build_create(self, parent: ttk.Frame) -> None:
        self.create_frame = ttk.LabelFrame(
            parent, text="无中生有（实验性：需要进游戏实测确认）", padding=(10, 6))
        row = ttk.Frame(self.create_frame)
        row.pack(fill=tk.X)
        ttk.Label(row, text="种类:").pack(side=tk.LEFT)
        self.create_kind_combo = ttk.Combobox(
            row, state="readonly", width=28,
            values=tuple(self.kind_choices))
        self.create_kind_combo.pack(side=tk.LEFT, padx=(4, 12), fill=tk.X, expand=True)
        ttk.Label(row, text="等级:").pack(side=tk.LEFT)
        self.create_level_var = tk.StringVar(value=str(MAX_ITEM_LEVEL))
        ttk.Entry(row, textvariable=self.create_level_var,
                  width=6).pack(side=tk.LEFT, padx=(4, 8))
        ttk.Label(row, text="+值:").pack(side=tk.LEFT)
        self.create_plus_var = tk.StringVar(value="0")
        ttk.Entry(row, textvariable=self.create_plus_var,
                  width=4).pack(side=tk.LEFT, padx=(4, 8))
        ttk.Label(row, text="稀有度:").pack(side=tk.LEFT)
        self.create_rarity_var = tk.StringVar(value="")
        self.create_rarity_combo = ttk.Combobox(
            row, state="readonly", width=3, textvariable=self.create_rarity_var,
            values=("",) + tuple(str(value)
                                 for value in range(0, limits.rarity_cap(self.big) + 1)))
        self.create_rarity_combo.pack(side=tk.LEFT, padx=(4, 8))
        self.create_button = ttk.Button(row, text="新建到空槽", style="Small.TButton",
                                        command=self.create_item)
        self.create_button.pack(side=tk.LEFT, padx=2)
        self.create_status_var = tk.StringVar(
            value="实验性功能：需要进游戏实测确认后才算数。这里新建的是**一条新记录**，"
                  "上方【应用修改】只作用于当前选中的已有记录，两者互不影响。"
                  "用法：在右侧槽位挑好词条，选种类并点「新建到空槽」；"
                  "稀有度留空表示沿用模板。模板优先取同种类；没有同种类时改用"
                  "同类型（小类）记录并清空不适用的槽，原因会写在这里。")
        ttk.Label(self.create_frame, textvariable=self.create_status_var,
                  style="Muted.TLabel", wraplength=1100,
                  justify=tk.LEFT).pack(anchor=tk.W, fill=tk.X, pady=(4, 0))
        self.create_frame.pack(side=tk.TOP, fill=tk.X, padx=10, pady=(6, 8))

    # ------------------------------------------------------- 列 表 / 筛 选
    def populate(self, views) -> None:
        """Replace the list (called on load and after every edit)."""
        self.views = list(views)
        self.refresh_tree()
        known = {view.slot_index for view in self.views}
        if self.selected not in known:
            self.selected = None
            self._reset_slot_widgets()
            self.item_var.set(f"选择一条{self.title}记录后，这里会显示它是什么装备。")
            self.detail_var.set("")
            self._set_level_enabled(False)
            self._set_plus_enabled(False)
            self._reset_rarity_widgets()

    def set_note(self, message: str) -> None:
        """Report a listing problem without raising (fail soft, per tab)."""
        self.filter_status_var.set(message)

    def reload(self) -> None:
        """Re-list this tab's records from the bytes already in memory."""
        if self.app.decrypted is None:
            self.populate(())
            return
        keep = self.selected
        views = list_equipment(self.app.decrypted, big=self.big,
                               layout=self.app.layout, item_db=self.item_db)
        self.views = list(views)
        self.refresh_tree()
        if keep is not None and any(v.slot_index == keep for v in self.views):
            self.selected = keep
            self.tree.selection_set(str(keep))
            self._on_selected()

    def clear_filters(self) -> None:
        for var in self.filter_vars.values():
            var.set(ALL_FILTER)
        self.refresh_tree()

    def _axis_label(self, axis: str) -> str:
        """筛选轴的名字（武士/忍者 这一轴按本大类实际的取值显示）。"""
        if axis == "school":
            schools = self.item_db.schools(self.big)
            if schools:
                return "/".join(schools)
        return EQUIPMENT_FILTER_LABELS[axis]

    def _view_value(self, axis: str, view: EquipmentView) -> str:
        """这条记录在某个筛选轴上的取值。"""
        if axis == "small":
            return view.small
        if axis == "kind":
            entry = self.item_db.lookup(view.record_type)
            return entry.label if entry is not None else f"{view.record_type:#06x}"
        if axis == "grace":
            return self.grace_name(view)
        return view.school

    def _static_values(self, axis: str) -> tuple[str, ...]:
        """该轴的候选取值：类型 / 种类 / 武士忍者 来自物品总目录，恩宠来自恩宠表。"""
        if axis == "small":
            return self.item_db.small_classes(self.big)
        if axis == "kind":
            return tuple(self.kind_choices)
        if axis == "school":
            return self.item_db.schools(self.big)
        # 恩宠/套装：只列出本页记录真正带着的那些，名字与 ``_view_value``
        # 用的是同一个来源（``GraceDb.describe``），否则筛选项和记录对不上。
        return tuple(sorted({self.grace_name(view) for view in self.views
                             if self.grace_name(view)}))

    def _passes(self, axis: str, view: EquipmentView) -> bool:
        choice = self.filter_vars[axis].get()
        if choice in ("", ALL_FILTER):
            return True
        return self._view_value(axis, view) == choice

    def _shown_views(self) -> list[EquipmentView]:
        return [view for view in self.views
                if all(self._passes(axis, view) for axis in EQUIPMENT_FILTER_AXES)]

    def _cascade_filter_values(self) -> None:
        """每个轴只列出**其余三个轴**仍然允许的取值。"""
        for axis in EQUIPMENT_FILTER_AXES:
            others = [name for name in EQUIPMENT_FILTER_AXES if name != axis]
            pool = [view for view in self.views
                    if all(self._passes(name, view) for name in others)]
            allowed = {self._view_value(axis, view) for view in pool}
            values = [ALL_FILTER] + [value for value in self._static_values(axis)
                                     if value in allowed]
            choice = self.filter_vars[axis].get()
            if choice and choice != ALL_FILTER and choice not in values:
                # 保留当前选择（并说明当前没有记录），而不是把它悄悄重置掉。
                values.append(f"{choice}（当前无记录）")
            self.filter_combos[axis].configure(values=tuple(values))

    def refresh_tree(self) -> None:
        self.tree.delete(*self.tree.get_children())
        shown = self._shown_views()
        self._cascade_filter_values()
        for view in shown:
            self.tree.insert(
                "", "end", iid=str(view.slot_index),
                text=f"#{view.slot_index} {view.item_name}",
                values=(view.small, self.grace_name(view), view.level,
                        str(view.plus_value),
                        rarity_label(view.rarity, view.rarity_name)),
                tags=rarity_tag(view.rarity),
            )
        total = len(self.views)
        if all(self.filter_vars[axis].get() in ("", ALL_FILTER)
               for axis in EQUIPMENT_FILTER_AXES):
            self.filter_status_var.set(f"共 {total} 条{self.title}记录（未筛选）")
        else:
            self.filter_status_var.set(f"筛选后 {len(shown)} / {total} 条{self.title}记录")

    def grace_name(self, view: EquipmentView) -> str:
        """这条记录带的恩宠/套装名（没有就空串）。"""
        index = self.grace_slot(view)
        if index is None:
            return ""
        return describe_grace_with_plus(
            self.app.grace_db, view.effects[index].effect_id,
            set_plus=getattr(view, "set_bonus_plus", False))

    def grace_slot(self, view: EquipmentView) -> int | None:
        """恩宠/套装词条所在的槽（词条 id 在恩宠表里才算）。"""
        for index, effect in enumerate(view.effects):
            if not effect.is_empty and self.app.grace_db.describe(effect.effect_id):
                return index
        return None

    # ------------------------------------------------------------ 词 条 槽
    def _caps_for_big(self) -> int:
        """+值上限：按大类查随包表（武器 / 防具 30），查不到退回文档值。"""
        profile = getattr(self.app, "progression", limits.LEGACY)
        return limits.plus_cap(self.big, profile) or MAX_RECORD_PLUS

    def apply_progression(self, profile: limits.Progression | None = None) -> None:
        """按当前存档刷新三个上限标题；旧存档仍显示旧上限。"""
        profile = getattr(self.app, "progression", limits.LEGACY) if profile is None else profile
        self.level_frame.configure(text=f"等级（上限 {limits.level_cap(self.big, profile)}）")
        self.plus_frame.configure(
            text=f"+值（0..{limits.plus_cap(self.big, profile) or MAX_RECORD_PLUS}）")
        self.rarity_frame.configure(
            text=f"稀有度（0..{limits.rarity_cap(self.big, profile)}）")
        self.level_caption_label.configure(text=f"上限 {limits.level_cap(self.big, profile)}")
        self.plus_caption_label.configure(text=f"范围 0..{limits.plus_cap(self.big, profile) or MAX_RECORD_PLUS}")
        self.rarity_caption_label.configure(text=f"品质 0..{limits.rarity_cap(self.big, profile)}")
        for name in ("create_level_var",):
            var = getattr(self, name, None)
            if var is not None:
                var.set(str(limits.level_cap(self.big, profile)))
        combo = getattr(self, "create_rarity_combo", None)
        if combo is not None:
            combo.configure(values=("",) + tuple(
                str(value) for value in range(limits.rarity_cap(self.big, profile) + 1)))

    def pool_for(self, view: EquipmentView):
        """这件装备的词条池（表 + 装备种类标签）。"""
        return self.app.equipment_pools.get(view.pool)

    def _set_candidates(self, view: EquipmentView | None) -> None:
        """候选词条 = 本池词条中「装备种类标签相容」且**可以手写**的那些。

        同名固定词条（表中 ``is_fixed``）不列进候选：引擎明确拒绝手写它们
        （只能由「改种类」自动带入），列出来只会让用户选了再被拒。占着槽位的
        固定词条照旧显示成「固定，不可修改」。
        """
        self._pool = self.pool_for(view) if view is not None else None
        self._pool_error = ""
        if view is None or self._pool is None:
            self._candidates = (EMPTY_LABEL,)
            self._candidate_entries = {}
            self._candidate_ids = frozenset()
            if view is not None:
                self._pool_error = (f"{view.big}的词条表不可用："
                                    f"{self.app.equipment_error or '未随包提供'}")
            return
        entries = [entry for entry in self._pool.db.all()
                   if not entry.is_fixed
                   and equipment_affix_allowed(self._pool, view.item, entry.effect_id)]
        fav = getattr(self, "fav_panel", None)
        if fav is not None and fav.only_var.get():
            allowed = set(self.app.userdata.favorite_ids(self.favorite_category))
            entries = [entry for entry in entries if entry.effect_id in allowed]
        self._candidates = (EMPTY_LABEL,) + tuple(entry.label for entry in entries)
        self._candidate_entries = {entry.label: entry for entry in entries}
        self._candidate_ids = frozenset(entry.effect_id for entry in entries)

    def _search_hint(self) -> str:
        if self.selected is None:
            return "选择一条记录后，这里会列出它自己的候选词条。"
        count = max(len(self._candidates) - 1, 0)
        pool = self._pool.label if self._pool is not None else "（词条表不可用）"
        return (f"可选 {count} 条 · {pool}表 · 已按种类过滤；"
                "输入关键词只缩小该槽的下拉列表。")

    def _show_slot_value(self, index: int, value: int | None, *,
                         editable: bool) -> None:
        """把一个槽的数值框整体刷成当前记录的取值，并决定它能不能改。

        切记录时**每个分支都必须走这里**：以前只有「固定词条」「恩宠」两个分支写了
        数值框，普通词条 / 空槽 / 不存在的槽都留着上一条记录的值 —— 于是切到新记录后
        词条变了、数值框还是旧的（用户实测的 bug）。
        """
        self.value_vars[index].set("" if value is None else str(value))
        self.value_entries[index].state(["!disabled"] if editable else ["disabled"])

    def _reset_slot_widgets(self) -> None:
        self._set_candidates(None)
        for index in range(EFFECT_COUNT):
            self.slot_combos[index].configure(values=(EMPTY_LABEL,))
            self.slot_combos[index].set("")
            self.slot_labels[index].set("")
            self._show_slot_value(index, None, editable=False)
        self.search_status_var.set("选择一条记录后，这里会列出它自己的候选词条。")

    def _reset_slot_lists(self) -> None:
        for combo in self.slot_combos:
            combo.configure(values=self._candidates)
        self.search_status_var.set(self._search_hint())

    def _search_candidates(self, keyword: str):
        """在本池里按关键词搜索，再按装备种类标签过滤（顺序与饰品页签一致）。"""
        if self._pool is None:
            return []
        fav = getattr(self, "fav_panel", None)
        allowed = (set(self.app.userdata.favorite_ids(self.favorite_category))
                   if fav is not None and fav.only_var.get() else None)
        return [entry for entry in self._pool.db.search(keyword.strip())
                if entry.effect_id in self._candidate_ids
                and entry.label in self._candidate_entries
                and (allowed is None or entry.effect_id in allowed)]

    def _filter_slot(self, index: int, keyword: str) -> int:
        combo = self.slot_combos[index]
        keyword = keyword.strip()
        if not keyword:
            combo.configure(values=self._candidates)
            return max(len(self._candidates) - 1, 0)
        matches = self._search_candidates(keyword)
        combo.configure(values=(EMPTY_LABEL,) + tuple(e.label for e in matches))
        return len(matches)

    def _on_slot_typed(self, index: int) -> None:
        self._active_slot_index = index
        typed = self.slot_combos[index].get()
        if typed in self._candidate_entries or typed == EMPTY_LABEL:
            return
        count = self._filter_slot(index, typed)
        if not typed.strip():
            self.search_status_var.set(self._search_hint())
        elif count:
            self.search_status_var.set(
                f"槽{index + 1}: 「{typed.strip()}」匹配 {count} 条，"
                "展开该槽的下拉列表选择（其它槽不受影响）")
        else:
            self.search_status_var.set(
                f"槽{index + 1}: 「{typed.strip()}」在本装备的候选词条里没有匹配 —— "
                "换个更短的关键词，或直接写词条 id（如 0x0b32）")

    def _on_slot_return(self, index: int) -> None:
        self._active_slot_index = index
        typed = self.slot_combos[index].get().strip()
        if not typed or typed == EMPTY_LABEL or typed in self._candidate_entries:
            return
        matches = self._search_candidates(typed)
        if len(matches) == 1:
            self.slot_combos[index].set(matches[0].label)
            self._on_slot_picked(index)
            self.slot_combos[index].configure(values=self._candidates)
            self.search_status_var.set(f"槽{index + 1}: 已选中 {matches[0].label}")
        elif matches:
            self._filter_slot(index, typed)
            self.search_status_var.set(
                f"槽{index + 1}: 「{typed}」匹配 {len(matches)} 条，"
                "请从该槽的下拉列表里选一条")
        else:
            self._filter_slot(index, typed)
            self.search_status_var.set(
                f"槽{index + 1}: 「{typed}」在本装备的候选词条里没有匹配")

    def _on_slot_picked(self, index: int) -> None:
        """Pick a value: show the affix's own value span and whether it may be typed.

        换词条后数值立刻跟着新词条走（用户规则）：有区间 → 可改；只有唯一取值 →
        只显示该值且不可编辑。
        """
        self._active_slot_index = index
        if self.selected is None:
            return
        _apply_set_plus_style(
            self.slot_combos[index],
            self.slot_hint_labels[index] if index < len(self.slot_hint_labels) else None, False)
        text = self.slot_combos[index].get()
        if not text or text == EMPTY_LABEL:
            self.slot_labels[index].set("")
            self._show_slot_value(index, None, editable=False)
            return
        entry = self._candidate_entries.get(text) or self._equipment_entry_from_exact_label(text)
        if entry is None:
            self.slot_labels[index].set("")
            return
        editable = affix_value_editable(entry)
        self._show_slot_value(index, entry.value, editable=editable)
        span = (f"可改区间 {entry.describe_value_range()}" if editable
                else entry.describe_value_range())
        self.slot_labels[index].set(
            span if editable else f"{span} ← 固定值，数值不可改（词条可换）")

    def _equipment_entry_from_exact_label(self, text: str):
        """Resolve an exact complete label already present in a slot widget.

        Normal dropdown candidates honour the favorite-only filter. A staged
        preset may contain an older non-favorite entry; it is still accepted
        when it is a legal non-fixed affix for this concrete item so preset
        application keeps its prior behaviour until the user chooses to apply.
        """
        if self._pool is None:
            return None
        try:
            effect_id = int(text.split(" ", 1)[0], 16)
        except (ValueError, AttributeError):
            return None
        entry = self._pool.db.lookup(effect_id)
        view = self._selected_view()
        if (entry is None or entry.label != text or entry.is_fixed or view is None
                or not equipment_affix_allowed(self._pool, view.item, effect_id)):
            return None
        return entry

    @staticmethod
    def _entry_from_id_text(text: str, db):
        for base in (16, 10):
            try:
                value = int(text, base)
            except ValueError:
                continue
            entry = db.lookup(value)
            if entry is not None:
                return entry
        return None

    def _resolve_slot_text(self, index: int) -> str:
        combo = self.slot_combos[index]
        if "disabled" in combo.state():
            return ""
        typed = combo.get().strip()
        if not typed or typed == EMPTY_LABEL or typed in self._candidate_entries:
            return typed
        if is_grace_slot_replaceable(_grace_id_from_text(typed), self.app.grace_db):
            return typed  # 恩宠槽里的另一个恩宠由 apply_grace 专用路径处理
        if self._equipment_entry_from_exact_label(typed) is not None:
            return typed  # 预设可填入历史上已保存的非收藏普通词条；仍须合法
        matches = self._search_candidates(typed)
        if len(matches) == 1:
            combo.set(matches[0].label)
            return matches[0].label
        if self._pool is not None:
            by_id = self._entry_from_id_text(typed, self._pool.db)
            if by_id is not None and by_id.label in self._candidate_entries:
                combo.set(by_id.label)
                return by_id.label
        raise EditorError(
            f"槽{index + 1} 的文本不是这件装备能用的词条：{typed!r}"
            f"（候选里匹配 {len(matches)} 条，请从该槽下拉列表里选一条）")

    def _slot_value(self, index: int):
        text = self.value_vars[index].get().strip()
        if not text:
            return None
        try:
            return int(text, 10)
        except ValueError as error:
            raise EditorError(f"槽{index + 1} 的数值必须是整数，实际 {text!r}") from error

    # ------------------------------------------------------------ 选 中
    def _selected_view(self) -> EquipmentView | None:
        return next((view for view in self.views
                     if view.slot_index == self.selected), None)

    def _on_selected(self) -> None:
        selection = self.tree.selection()
        if not selection:
            return
        self.selected = int(selection[0])
        view = self._selected_view()
        if view is None:
            return
        self._set_candidates(view)
        self._reset_slot_lists()
        grace = self.grace_slot(view)
        pool = self._pool
        for index in range(EFFECT_COUNT):
            combo = self.slot_combos[index]
            _apply_set_plus_style(
                combo, self.slot_hint_labels[index] if index < len(self.slot_hint_labels) else None, False)
            if index >= len(view.effects):
                combo.configure(values=(EMPTY_LABEL,))
                combo.set(EMPTY_LABEL)
                apply_empty_slot_state(combo, self.slot_labels[index],
                                       self.value_entries[index],
                                       self.value_vars[index])
                continue
            effect = view.effects[index]
            if effect.is_empty:
                combo.set(EMPTY_LABEL)
                apply_empty_slot_state(combo, self.slot_labels[index],
                                       self.value_entries[index],
                                       self.value_vars[index])
                continue
            entry = pool.db.lookup(effect.effect_id) if pool is not None else None
            # 先查恩宠/套装名表：名表条目的 0x40 是它自己的标记，不是"同名固定词条"，
            # 所以套装/恩宠绝不能落进下面的"固定，不可修改"分支（用户实测案例：#1206
            # 的槽5 是 0xd363 加贺百万石的荣华，被显示成"非本池词条（固定，不可修改）"）。
            grace_entry = self.app.grace_db.lookup(effect.effect_id)
            if grace_entry is not None:
                family = grace_family_of(grace_entry.category)
                named = self.app.grace_db.describe(effect.effect_id)
                kind = grace_entry.category
                combo.state(["disabled"])
                self._show_slot_value(index, effect.value, editable=False)
                if family == "套装":
                    is_plus = bool(getattr(view, "set_bonus_plus", False))
                    named = describe_grace_with_plus(
                        self.app.grace_db, effect.effect_id, set_plus=is_plus)
                    text_value = f"{effect.effect_id:#06x} {named}（不可替换）"
                    combo.configure(values=(text_value,))
                    combo.set(text_value)
                    if is_plus:
                        self.slot_labels[index].set(
                            f"数值={effect.value} 标识={effect.metadata:#010x}"
                            f" ← 套装+（{kind}）：已启用套装+（品质5橙色），名称带+、词条橙色；不可手改")
                        _apply_set_plus_style(
                            combo, self.slot_hint_labels[index] if index < len(self.slot_hint_labels) else None,
                            True)
                    else:
                        self.slot_labels[index].set(
                            f"数值={effect.value} 标识={effect.metadata:#010x}"
                            f" ← {kind}：套装与物品种类强绑定，任何替换都会被拒绝")
                else:
                    # 原有恩宠：可清空、改成普通词条，或换成另一个恩宠。
                    text_value = f"{effect.effect_id:#06x} {grace_entry.name}（{kind}）"
                    normal_labels = tuple(label for label in self._candidates
                                          if label != EMPTY_LABEL)
                    combo.configure(values=(EMPTY_LABEL,) + self.app.grace_db.labels()
                                           + normal_labels)
                    combo.set(text_value)
                    combo.state(["!disabled"])
                    self._show_slot_value(index, effect.value, editable=False)
                    self.slot_labels[index].set(
                        f"数值={effect.value} ← {kind}：在这一槽里换成另一个恩宠"
                        "、清空为(空)，或改为本装备可用的普通词条（套装不可手改）")
                continue
            if view.slot_is_fixed(index, pool):
                label = entry.label if entry is not None else                     f"{effect.effect_id:#06x}（非本池词条）"
                combo.configure(values=(f"{label}（固定，不可修改）",))
                combo.set(f"{label}（固定，不可修改）")
                combo.state(["disabled"])
                self._show_slot_value(index, effect.value, editable=False)
                self.slot_labels[index].set(
                    f"数值={effect.value} 标识={effect.metadata:#010x}"
                    " ← 固定词条，词条与数值都不能改")
                continue
            if index == grace:
                named = self.app.grace_db.describe(effect.effect_id)
                combo.configure(values=(f"{effect.effect_id:#06x} {named}",))
                combo.set(f"{effect.effect_id:#06x} {named}")
                combo.state(["disabled"])
                self._show_slot_value(index, effect.value, editable=False)
                self.slot_labels[index].set(
                    f"数值={effect.value} ← 恩宠/套装槽，但这一条不在名表里，"
                    "为安全起见不能替换")
                continue
            if entry is not None:
                combo.state(["!disabled"])
                combo.set(entry.label)
                # A star slot is editable on purpose (★ is never a fixed affix).
                marks = ("★ 词条（可改）" if view.slot_is_star(index) else "可改")
                editable = affix_value_editable(entry)
                self._show_slot_value(index, effect.value, editable=editable)
                span = (f"可改区间 {entry.describe_value_range()}" if editable
                        else entry.describe_value_range())
                self.slot_labels[index].set(
                    f"数值={effect.value} 标识={effect.metadata:#010x}"
                    f"（{span}）· {marks}"
                    + ("" if editable else " · 固定值，数值不可改（词条可换）"))
            else:
                combo.state(["!disabled"])
                outside = f"{effect.effect_id:#06x}（非本池词条）"
                combo.configure(values=(EMPTY_LABEL, outside))
                combo.set(outside)
                self._show_slot_value(index, effect.value,
                                      editable=affix_value_editable(entry))
                self.slot_labels[index].set(
                    f"数值={effect.value} 标识={effect.metadata:#010x}"
                    " ← 这条不在本装备的词条表里；换掉它才能改这一槽")
        limits = class_limits_for_record(
            view.record_type, item_db=self.item_db,
            progression=getattr(self.app, "progression", None))
        self.item_var.set(
            f"记录 #{view.slot_index}：{self.item_db.lookup(view.record_type).label} "
            f"（{view.big}/{view.category}/{view.small}）"
            f"  Lv{view.level} {view.rarity_name}  词条池 {view.pool_label}"
        )
        self.level_var.set(str(view.level))
        self.plus_var.set(str(view.plus_value))
        if limits is not None:
            self.level_frame.configure(text=f"等级（上限 {limits.max_level}）")
            self.plus_frame.configure(text=f"+值（0..{limits.max_plus}）")
            self.level_status_var.set(
                f"当前 Lv{view.level}；{limits.describe()}")
            self.plus_status_var.set(
                f"当前 +{view.plus_value}（字段 +0x0A，只写这两个字节）")
        self._set_level_enabled(True)
        self._set_plus_enabled(True)
        self._refresh_rarity_state(view)
        self._refresh_grace_state(view)
        self._refresh_newly_unlocked_slots(view)
        self.preset_panel.refresh_choices(view)
        if hasattr(self, "skill_frame"):
            self._refresh_weapon_skill_widgets(view)

    def _build_weapon_skills(self, right: ttk.Frame) -> None:
        self.skill_frame = ttk.LabelFrame(right, text="武器技能（强化武技 / 地狱武技）", padding=(8, 5))
        self.skill_frame.pack(fill=tk.X)
        self.skill_state_var = tk.StringVar(value="选择一把武器查看可修改的专属技能。")
        ttk.Label(self.skill_frame, textvariable=self.skill_state_var, style="AccentText.TLabel",
                  wraplength=290, justify=tk.LEFT).pack(anchor=tk.W, fill=tk.X)
        self.enhanced_var = tk.StringVar(value="")
        self.hell_var = tk.StringVar(value="")
        self.enhanced_skill_map: dict[str, int] = {}
        self.hell_skill_map: dict[str, int] = {}
        er = ttk.Frame(self.skill_frame)
        er.pack(fill=tk.X, pady=(4, 2))
        ttk.Label(er, text="强化武技:", width=8).pack(side=tk.LEFT)
        self.enhanced_combo = ttk.Combobox(er, state="readonly", width=20,
                                           textvariable=self.enhanced_var, values=())
        self.enhanced_combo.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(3, 0))
        hr = ttk.Frame(self.skill_frame)
        hr.pack(fill=tk.X, pady=(2, 4))
        ttk.Label(hr, text="地狱武技:", width=8).pack(side=tk.LEFT)
        self.hell_combo = ttk.Combobox(hr, state="readonly", width=20,
                                       textvariable=self.hell_var, values=())
        self.hell_combo.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(3, 0))
        br = ttk.Frame(self.skill_frame)
        br.pack(fill=tk.X)
        self.enhanced_button = ttk.Button(br, text="应用强化武技", style="Small.TButton",
                                          command=self._apply_enhanced_skill)
        self.enhanced_button.pack(side=tk.LEFT, padx=(0, 3))
        self.to_hell_button = ttk.Button(br, text="转为地狱武器", style="Small.TButton",
                                         command=self._convert_to_hell)
        self.to_hell_button.pack(side=tk.LEFT, padx=3)
        self.to_normal_button = ttk.Button(br, text="转为普通武器", style="Small.TButton",
                                           command=self._convert_to_normal)
        self.to_normal_button.pack(side=tk.LEFT, padx=(3, 0))

    def _refresh_weapon_skill_widgets(self, view: EquipmentView) -> None:
        if not hasattr(self, "skill_frame"):
            return
        db = self.app.weapon_skill_db
        info = db.weapons.get(view.item.item_id)
        self.enhanced_skill_map = {"（无）": 0}; self.hell_skill_map = {}
        for combo in (self.enhanced_combo, self.hell_combo):
            combo.state(["disabled"])
        for button in (self.enhanced_button, self.to_hell_button, self.to_normal_button):
            button.state(["disabled"])
        if info is None or not info.melee:
            self.skill_state_var.set("当前：远程武器/表外武器不支持强化武技或地狱武技。")
            self.enhanced_var.set(""); self.hell_var.set("")
            self.enhanced_combo.configure(values=()); self.hell_combo.configure(values=())
            return
        for entry in db.enhanced_for_family(info.family):
            label = f"{entry.name}  [{entry.skill:#06x}]"
            self.enhanced_skill_map[label] = entry.skill
        for entry in db.hell_for_family(info.family):
            label = f"{entry.name}  [{entry.skill:#06x}]"
            self.hell_skill_map[label] = entry.skill
        ev = {v: k for k, v in self.enhanced_skill_map.items()}
        hv = {v: k for k, v in self.hell_skill_map.items()}
        profile = self.app.progression
        if view.hell:
            hell_name = next((x.name for x in db.hell if x.skill == view.hell_skill), f"{view.hell_skill:#06x}")
            self.skill_state_var.set(f"当前：地狱武器（已锁定地狱状态）· 地狱武技：{hell_name} [{view.hell_skill:#06x}]。地狱武器不能设置强化武技；可改选本种类地狱武技，或转为普通武器。")
            self.enhanced_combo.configure(values=("地狱武器不可用",)); self.enhanced_var.set("地狱武器不可用")
            self.hell_combo.configure(values=tuple(self.hell_skill_map)); self.hell_combo.state(["!disabled"])
            self.hell_var.set(hv.get(view.hell_skill, next(iter(self.hell_skill_map), "")))
            cur_affix = view.effects[0].effect_id if view.effects else 0
            if self.hell_skill_map:
                self.to_hell_button.configure(text=tr("修改地狱武技")); self.to_hell_button.state(["!disabled"])
            self.to_normal_button.state(["!disabled"])
        else:
            en = next((x.name for x in db.enhanced if x.skill == view.enhanced_skill), f"{view.enhanced_skill:#06x}") if view.enhanced_skill else "无"
            state = f"当前：普通武器 · 强化武技：{en}" + (f" [{view.enhanced_skill:#06x}]" if view.enhanced_skill else "")
            self.enhanced_combo.configure(values=tuple(self.enhanced_skill_map))
            self.enhanced_var.set(ev.get(view.enhanced_skill, "（无）"))
            if not profile.dlc2_unlocked:
                state += "。未解锁 DLC2 + 修罗战场：不能修改或添加强化武技"
            elif view.rarity < 5:
                state += f"。当前品质 {view.rarity}：只有品质5普通近战武器可设置强化武技"
            else:
                self.enhanced_combo.state(["!disabled"]); self.enhanced_button.state(["!disabled"])
            if info.hell_eligible:
                state += "。可将此武器转为地狱武器并选择地狱武技。"
                self.hell_combo.configure(values=tuple(self.hell_skill_map)); self.hell_combo.state(["!disabled"])
                self.hell_var.set(next(iter(self.hell_skill_map), ""))
                self.to_hell_button.configure(text=tr("转为地狱武器")); self.to_hell_button.state(["!disabled"])
            else:
                state += "。此种类没有原生的地狱武器资格，不能转换。"
                self.hell_combo.configure(values=()); self.hell_var.set("")
            self.skill_state_var.set(state)
        self.to_normal_button.state(["disabled"] if not view.hell else ["!disabled"])

    def _apply_weapon_skill_change(self, edit: dict, message: str) -> None:
        view = self._selected_view()
        if view is None:
            return
        try:
            target = view.slot_index
            work = apply_weapon_skill_edits(self.app.decrypted, [dict(edit, record_index=target)],
                                            profile=self.app.progression, db=self.app.weapon_skill_db)
            self.app.decrypted = work
            self.app.checksum_ok = save_checksum_is_valid(work)
            self.reload()
            if self.tree.exists(str(target)):
                self.tree.selection_set(str(target)); self._on_selected()
            self.app._status(message + "（已写入内存，尚未保存到存档）")
        except Exception as error:  # noqa: BLE001
            messagebox.showerror("武器技能未修改", str(error))

    def _apply_enhanced_skill(self) -> None:
        view = self._selected_view()
        if view is None: return
        label = self.enhanced_var.get()
        if label not in self.enhanced_skill_map: return
        skill = self.enhanced_skill_map[label]
        self._apply_weapon_skill_change({"enhanced_skill": skill},
                                        f"武器技能：强化武技已设为 {label}")

    def _convert_to_hell(self) -> None:
        view = self._selected_view()
        if view is None: return
        label = self.hell_var.get()
        if label not in self.hell_skill_map:
            messagebox.showwarning("请选择地狱武技", "请先为这把武器选择一个属于其种类的狱武技，再转换为地狱武器。"); return
        self._apply_weapon_skill_change({"hell": True, "hell_skill": self.hell_skill_map[label]},
                                        f"武器技能：已转为地狱武器，地狱武技 {label}（强化武技已清空；现有词条保留）")

    def _convert_to_normal(self) -> None:
        self._apply_weapon_skill_change({"hell": False}, "武器技能：已转为普通武器：全部地狱词条、地狱武技与地狱标记已移除；现在可设置强化武技")
        self.detail_var.set("")

    # ------------------------------------------------------- 收 集 / 应 用
    def _pending_edit(self, index: int, view: EquipmentView):
        """把一个槽的控件状态变成一个改动；没有改动返回 ``None``。"""
        try:
            text = self._resolve_slot_text(index)
        except EditorError as error:
            raise UiEditError(str(error)) from error
        current = view.effects[index]
        if not text:
            return None
        if text == EMPTY_LABEL:
            if current.is_empty:
                return None
            return {"slot_index": index, "effect_id": EMPTY_EFFECT_ID}
        entry = self._candidate_entries.get(text) or self._equipment_entry_from_exact_label(text)
        if entry is None:
            return None  # 表外/不合法的文本：没有改动可收集
        if entry.effect_id == current.effect_id:
            typed = self._slot_value(index)
            if typed is None or typed == current.value:
                return None
            return {"slot_index": index, "effect_id": entry.effect_id, "value": typed}
        typed = self._slot_value(index)
        if typed is not None and typed == current.value                 and not entry.allows_value(typed):
            typed = None  # 预填的是旧词条的数值，对新词条没有意义
        return {"slot_index": index, "effect_id": entry.effect_id,
                "value": entry.value if typed is None else typed}

    def _editable_slots(self, view: EquipmentView) -> tuple[int, ...]:
        """能手动改的槽：固定/套装不可改；原有恩宠槽允许清空或换普通词条。"""
        pool = self.pool_for(view)
        return tuple(index for index in range(len(view.effects))
                     if not view.slot_is_fixed(index, pool, self.app.grace_db)
                     and not is_set_slot(view.effects[index].effect_id, self.app.grace_db))

    def current_edits(self) -> tuple[dict[str, int], ...]:
        view = self._selected_view()
        if view is None:
            return ()
        edits: list[dict[str, int]] = []
        skipped: list[str] = []
        for index in self._editable_slots(view):
            try:
                edit = self._pending_edit(index, view)
            except UiEditError as error:
                # 一格里是表外词条只影响它自己：记下来，其余槽的改动照常收集，
                # 不要因为一格而把整条记录的改动全丢掉（用户实测反馈）。
                skipped.append(f"槽{index + 1}（{error}）")
                continue
            if edit is not None:
                edits.append(dict(edit, record_index=view.slot_index))
        if skipped:
            messagebox.showwarning(
                "提示",
                "这些槽保持原样、没有收集改动：" + "；".join(skipped)
                + "。其它槽的改动照常应用。")
        return tuple(edits)

    def describe_edits(self, view: EquipmentView,
                       edits: tuple[dict[str, int], ...]) -> str:
        """改动预览：逐槽说清楚「从什么改成什么」。"""
        names: list[str] = []
        for edit in edits:
            index = int(edit["slot_index"])
            current = view.effects[index]
            new_id = int(edit["effect_id"])
            if new_id == EMPTY_EFFECT_ID:
                new_name = EMPTY_LABEL
            else:
                entry = (self._candidate_entries.get(self.slot_combos[index].get())
                         or (self._pool.db.lookup(new_id) if self._pool else None))
                new_name = entry.label if entry is not None else f"{new_id:#06x}"
            old_name = (self._pool.db.lookup(current.effect_id).label
                        if self._pool is not None
                        and self._pool.db.lookup(current.effect_id) is not None
                        else (EMPTY_LABEL if current.is_empty
                              else f"{current.effect_id:#06x}"))
            value = f"，数值 {current.value} → {edit['value']}" if "value" in edit else ""
            names.append(f"槽{index + 1}: {old_name} → {new_name}{value}")
        return "；".join(names)

    def _require_view(self) -> EquipmentView | None:
        """当前选中的记录；没有就给出**准确**的提示并返回 ``None``。

        「还没读取数据」和「读了但没选记录」是两件事，合并成一句话会把用户
        引向错误的操作（见 MSG_NEED_DATA / MSG_NEED_SELECTION）。
        """
        if self.app.decrypted is None:
            messagebox.showwarning("提示", MSG_NEED_DATA)
            return None
        view = self._selected_view()
        if view is None:
            messagebox.showwarning("提示", MSG_NEED_SELECTION)
            return None
        return view

    def preview_edits(self) -> None:
        view = self._require_view()
        if view is None:
            return
        edits = self.current_edits()
        if not edits:
            messagebox.showwarning("提示", "当前没有检测到改动")
            return
        rarity_after = self._rarity_after_for_plan(view)
        try:
            plan_equipment_edits(self.app.decrypted, edits,
                                 item_db=self.item_db,
                                 pools=self.app.equipment_pools,
                                 grace_db=self.app.grace_db,
                                 layout=self.app.layout,
                                 rarity_after=rarity_after)
        except Exception as error:  # noqa: BLE001 - 预览也要给出拒绝原因
            self.detail_var.set(f"预览被拒绝：{error}")
            messagebox.showerror("预览被拒绝", str(error))
            return
        text = self.describe_edits(view, edits)
        self.detail_var.set(f"预览（尚未写入）：{text}")
        self.app._status(f"{self.title}记录 #{view.slot_index} 预览：{text}")

    def apply_edits(self) -> None:
        view = self._require_view()
        if view is None:
            return
        edits = self.current_edits()
        if not edits:
            messagebox.showwarning("提示", "当前没有检测到改动")
            return
        target = view.slot_index
        rarity_after = self._rarity_after_for_plan(view)
        try:
            plan_equipment_edits(self.app.decrypted, edits, item_db=self.item_db,
                                 pools=self.app.equipment_pools,
                                 grace_db=self.app.grace_db, layout=self.app.layout,
                                 rarity_after=rarity_after)
            self.app.decrypted = apply_equipment_edits(
                self.app.decrypted, edits, item_db=self.item_db,
                pools=self.app.equipment_pools, grace_db=self.app.grace_db,
                layout=self.app.layout, rarity_after=rarity_after)
        except Exception as error:  # noqa: BLE001 - 通过对话框反馈
            messagebox.showerror("错误", str(error))
            return
        self.detail_var.set(f"已应用（内存中，尚未写入存档）：{self.describe_edits(view, edits)}")
        self.app._status(f"{self.title}记录 #{target} 的修改已应用到内存数据（尚未写入存档）")
        self.reload()

    # --------------------------------------------------- 等级 / +值 / 新建
    def _set_level_enabled(self, enabled: bool) -> None:
        state = ["!disabled"] if enabled else ["disabled"]
        self.level_entry.state(state)
        self.level_button.state(state)

    def _set_plus_enabled(self, enabled: bool) -> None:
        state = ["!disabled"] if enabled else ["disabled"]
        self.plus_entry.state(state)
        self.plus_button.state(state)

    # -- 稀 有 度 ----------------------------------------------------------
    def _set_rarity_enabled(self, enabled: bool) -> None:
        state = ["!disabled"] if enabled else ["disabled"]
        self.rarity_entry.state(state)
        self.rarity_button.state(state)

    def _reset_rarity_widgets(self) -> None:
        """没选记录：稀有度框清空并置灰，**不留上一条的值**。"""
        self.rarity_var.set("")
        self.rarity_status_var.set(
            f"选择一条{self.title}记录后，这里会显示它的稀有度。")
        self._set_rarity_enabled(False)

    def _refresh_rarity_state(self, view: EquipmentView) -> None:
        """把稀有度框刷成**这条记录**的值与可用范围（切记录时逐字段重置）。"""
        cap = self.app.rarity_cap_for_record(view.record_type)
        color = rarity_color_of(view.rarity)
        colored = f"（{color}）" if color else ""
        if cap is None:
            # 表外 id：引擎也会拒绝（fail closed），这里先说清楚，不猜一个上限。
            self.rarity_var.set("")
            self.rarity_frame.configure(
                text=f"稀有度（{view.record_type:#06x} 表外）")
            self.rarity_status_var.set(
                f"不可改：记录 #{view.slot_index} 的种类 {view.record_type:#06x} "
                "不在物品总目录（data/equipment_items.json）里，无法确定稀有度上限。")
            self._set_rarity_enabled(False)
            return
        self.rarity_var.set(str(view.rarity))
        self.rarity_frame.configure(text=f"稀有度（0..{cap}）")
        self.rarity_status_var.set(
            f"当前 {view.rarity}{colored}（{view.rarity_name}）。范围 0..{cap}"
            f"（按大类「{self.big}」）；颜色对照 {RARITY_COLOR_HINT}；"
            f"{limits.describe_origin(getattr(self.app, 'progression', None))}")
        self._set_rarity_enabled(True)

    def _snapshot_widgets(self) -> dict:
        """用户此刻在各控件里填的内容（批量应用期间用它在每步之前复原）。"""
        return {
            "slots": [combo.get() for combo in self.slot_combos],
            "values": [var.get() for var in self.value_vars],
            "level": self.level_var.get(),
            "plus": self.plus_var.get(),
            "rarity": self.rarity_var.get(),
            "grace": self.grace_var.get(),
        }

    def _restore_widgets(self, snapshot: dict) -> None:
        for combo, text in zip(self.slot_combos, snapshot["slots"]):
            combo.set(text)
        for var, text in zip(self.value_vars, snapshot["values"]):
            var.set(text)
        self.level_var.set(snapshot["level"])
        self.plus_var.set(snapshot["plus"])
        self.rarity_var.set(snapshot["rarity"])
        self.grace_var.set(snapshot["grace"])

    def _pending_changes(self) -> tuple[list[str], list]:
        """本次要应用的改动：文字说明 + 对应动作（只收真正改过的项）。"""
        view = self._selected_view()
        if view is None:
            return [], []
        parts: list[str] = []
        calls: list = []
        try:
            edits = self.current_edits()
        except UiEditError as error:
            messagebox.showwarning("提示", str(error))
            return [], []
        if edits:
            parts.append(self.describe_edits(view, edits))
            calls.append(self.apply_edits)
        level_text = self.level_var.get().strip()
        if level_text:
            try:
                level = int(level_text, 10)
            except ValueError:
                level = None
            if level is not None and level != view.level:
                parts.append(f"等级 {view.level} → {level}")
                calls.append(self.apply_level)
        plus_text = self.plus_var.get().strip()
        if plus_text:
            try:
                plus = int(plus_text, 10)
            except ValueError:
                plus = None
            if plus is not None and plus != view.plus_value:
                parts.append(f"+值 {view.plus_value} → {plus}")
                calls.append(self.apply_plus)
        rarity_text = self.rarity_var.get().strip()
        if rarity_text:
            try:
                rarity = int(rarity_text, 10)
            except ValueError:
                rarity = None
            if rarity is not None and rarity != view.rarity:
                parts.append(f"稀有度 {view.rarity} → {rarity}")
                calls.append(self.apply_rarity)
        # 恩宠/套装：改在词条槽里选，所以比较的是**那一槽的下拉文本**。
        grace_index = self.grace_slot(view)
        if grace_index is not None and grace_index < len(self.slot_combos):
            chosen_id = _grace_id_from_text(self.slot_combos[grace_index].get())
            current_id = view.effects[grace_index].effect_id
            if (chosen_id is not None and chosen_id != current_id
                    and self.app.grace_db.lookup(chosen_id) is not None):
                parts.append(f"恩宠/套装 {self.grace_name(view) or '（无）'} → "
                             f"{self.app.grace_db.describe(chosen_id)}")
                calls.append(self.apply_grace)
        return parts, calls

    def apply_all(self) -> None:
        """统一入口：词条 + 等级 + +值 + 稀有度 + 恩宠，一次确认、一次应用。"""
        if self._require_view() is None:
            return
        parts, calls = self._pending_changes()
        if not calls:
            messagebox.showwarning("提示", "当前没有检测到改动")
            return
        if not messagebox.askokcancel(
            "确认应用修改",
            "将应用以下改动（内存中，尚未写入存档）：\n\n· "
            + "\n· ".join(parts)
            + "\n\n· 只改这些字段，其余字节不动；点【写入存档】前会自动备份。",
            icon="warning",
        ):
            return
        # 每一步 apply 结束都会 reload（把输入框刷成记录当前值），所以调用前先把
        # 用户填写的快照放回去，否则后一步的输入会被前一步的刷新冲掉。
        # 原子化：见 App 侧同一处理 —— 任何一项被拒就整体回滚。
        original = self.app.decrypted
        snapshot = self._snapshot_widgets()
        try:
            with _quiet_dialogs(abort_on_error=True):
                for call in calls:
                    self._restore_widgets(snapshot)
                    call()
        except ApplyRefused as refusal:
            self.app.decrypted = original
            self._restore_widgets(snapshot)
            self.app._status(
                f"{self.title}记录 #{self.selected}：有改动被拒绝，本次未应用任何修改 —— {refusal}")
            self.reload()
            messagebox.showerror(
                "修改被拒绝（本次未应用）",
                f"{self.title}记录 #{self.selected} 的这批改动里有一项不符合合法规则，"
                f"因此本次没有应用任何修改（内存保持原样）：\n\n{refusal}")
            return
        self.app._status(
            f"{self.title}记录 #{self.selected} 的改动已应用到内存数据（尚未写入存档）")

    def apply_rarity(self) -> None:
        view = self._require_view()
        if view is None:
            return
        try:
            rarity = int(self.rarity_var.get().strip(), 10)
        except ValueError:
            messagebox.showwarning("提示", "稀有度必须是整数")
            return
        cap = self.app.rarity_cap_for_record(view.record_type)
        cap_text = "（这条记录的种类不在物品总目录里，引擎会拒绝）" if cap is None \
            else f"0..{cap}"
        grace_slot = self.grace_slot(view)
        raises_with_special = rarity > view.rarity and grace_slot is not None
        fixed_set_id = int(getattr(view, "fixed_set_id", 0) or 0)
        set_plus_rule = (
            "· 固定套装装备升品质到 5：写入原生套装+ 位（record+0x18 位19，保留其它标记），"
            "游戏内套装词条变为名称+ 并显示橙色；本工具的词条槽也以橙色显示 xxx+；\n"
            if rarity == 5 and rarity > view.rarity and fixed_set_id else "")
        slot_rule = (
            "· 提升品质会触发自动迁移：原恩宠/套装词条整槽（含标识）移到新品质新增的"
            "最后可修改槽（R4→R5 通常为第6槽），原槽变空；不会覆盖已有词条；\n"
            if raises_with_special else
            "· 只写入品质字段（+0x30 的低 4 位；写成 0 时才顺带清 +0x31 的低 4 位），"
            "词条、等级、+值、标识都不动；\n"
        )
        if not messagebox.askokcancel(
            "确认修改稀有度",
            f"把{self.title}记录 #{view.slot_index} 的稀有度改成 {rarity}？\n\n"
            + slot_rule +
            set_plus_rule +
            f"· 合法范围 {cap_text}（按大类取，上限表见 limits.py）；\n"
            f"· 颜色对照 {RARITY_COLOR_HINT}；橙色（5）是否可达以当前存档上限为准；\n"
            "· 存档写入前会自动备份，出问题可以用「恢复备份」恢复。",
            icon="warning",
        ):
            return
        try:
            plan = plan_rarity_edit(self.app.decrypted, view.slot_index, rarity,
                                    affix_db=self.app.affix_db,
                                    known_ids=self.app.known_ids,
                                    layout=self.app.layout)
            self.app.decrypted = apply_rarity_edits(
                self.app.decrypted, [plan], grace_db=self.app.grace_db)
        except Exception as error:  # noqa: BLE001 - 通过对话框反馈
            messagebox.showerror("错误", str(error))
            return
        self.detail_var.set(f"{plan.describe()}（内存中，尚未写入存档）")
        self.app._status(
            f"{self.title}记录 #{view.slot_index} 的稀有度改为 {plan.new_value}")
        self.reload()

    def apply_level(self) -> None:
        view = self._require_view()
        if view is None:
            return
        try:
            level = int(self.level_var.get().strip(), 10)
        except ValueError:
            messagebox.showwarning("提示", "等级必须是整数")
            return
        if not messagebox.askokcancel(
            "确认修改等级",
            f"把{self.title}记录 #{view.slot_index} 的等级改成 {level}？\n\n"
            "· 只写入等级字段（+0x06/+0x08），词条数值不会被改写；\n"
            "· 请谨慎修改：改完请进游戏确认显示与属性是否正常；\n"
            "· 存档写入前会自动备份，出问题可以用「恢复备份」恢复。",
            icon="warning",
        ):
            return
        try:
            plan = plan_level_edit(self.app.decrypted, view.slot_index, level,
                                   affix_db=self.app.affix_db,
                                   known_ids=self.app.known_ids,
                                   layout=self.app.layout)
            self.app.decrypted = apply_level_edits(self.app.decrypted, [plan])
        except Exception as error:  # noqa: BLE001 - 通过对话框反馈
            messagebox.showerror("错误", str(error))
            return
        self.detail_var.set(f"{plan.describe()}（内存中，尚未写入存档）")
        self.app._status(f"{self.title}记录 #{view.slot_index} 的等级改为 {plan.new_level}")
        self.reload()

    def apply_plus(self) -> None:
        view = self._require_view()
        if view is None:
            return
        try:
            plus = int(self.plus_var.get().strip(), 10)
        except ValueError:
            messagebox.showwarning("提示", "+值必须是整数")
            return
        limits = class_limits_for_record(
            view.record_type, item_db=self.item_db,
            progression=getattr(self.app, "progression", None))
        cap = limits.max_plus if limits is not None else MAX_RECORD_PLUS
        if not messagebox.askokcancel(
            "确认修改 +值",
            f"把{self.title}记录 #{view.slot_index} 的 +值改成 {plus}？\n\n"
            "· 只写入 +值 字段（+0x0A）与校验和，词条、等级、标识都不动；\n"
            f"· 合法范围 0..{cap}（按大类收集的上限）；\n"
            "· 存档写入前会自动备份，出问题可以用「恢复备份」恢复。",
            icon="warning",
        ):
            return
        try:
            plan = plan_plus_edit(self.app.decrypted, view.slot_index, plus,
                                  affix_db=self.app.affix_db,
                                  known_ids=self.app.known_ids,
                                  layout=self.app.layout)
            self.app.decrypted = apply_plus_edits(self.app.decrypted, [plan])
        except Exception as error:  # noqa: BLE001 - 通过对话框反馈
            messagebox.showerror("错误", str(error))
            return
        self.detail_var.set(f"{plan.describe()}（内存中，尚未写入存档）")
        self.app._status(f"{self.title}记录 #{view.slot_index} 的 +值改为 {plan.new_value}")
        self.reload()

    # --------------------------------------------------------- 恩 宠 / 套 装
    def _set_grace_enabled(self, enabled: bool) -> None:
        state = ["!disabled"] if enabled else ["disabled"]
        self.grace_combo.state(state)
        self.grace_button.state(state)

    def _refresh_grace_state(self, view: EquipmentView) -> None:
        availability = equipment_grace_availability(
            view, grace_db=self.app.grace_db, pool=self.pool_for(view))
        self.grace_availability = availability
        if not availability.allowed:
            self.grace_status_var.set(f"不可改：{availability.reason}")
            self.grace_combo.set("")
            self._set_grace_enabled(False)
            return
        self.grace_status_var.set(
            f"当前：{availability.describe_current()}"
            f"（槽{int(availability.slot_index) + 1}）。只能换成另一个恩宠"
            "（恩宠 10 条 + 上位恩宠 11 条）；套装与物品种类强绑定，不能替换。"
            "写入只改这一槽的词条 id 与数值。")
        self._set_grace_enabled(True)
        for index, label in enumerate(self.grace_values):
            if availability.current_id is not None and \
                    label.startswith(f"{availability.current_id:#06x} "):
                self.grace_combo.current(index)
                break

    def _grace_slot_text(self, view: EquipmentView | None) -> str:
        """恩宠/套装槽当前在下拉里显示的文本（恩宠已并入词条槽）。"""
        if view is None:
            return ""
        index = self.grace_slot(view)
        if index is None or index >= len(self.slot_combos):
            return ""
        return self.slot_combos[index].get().strip()

    def apply_grace(self) -> None:
        view = self._require_view()
        if view is None:
            return
        text_value = self._grace_slot_text(view)
        if not text_value:
            messagebox.showwarning("提示", "请先在下拉里选择要换成的恩宠")
            return
        try:
            try:
                grace_id = int(text_value.split(" ", 1)[0], 16)
            except ValueError as error:
                raise GraceEditError(
                    f"下拉里的值不是恩宠/套装 id：{text_value}") from error
            if self.app.grace_db.lookup(grace_id) is None:
                raise GraceEditError(
                    f"{text_value.split(' ', 1)[0]} 不在恩宠/套装名表里")
            availability = equipment_grace_availability(
                view, grace_db=self.app.grace_db, pool=self.pool_for(view))
            if not availability.allowed:
                raise GraceEditError(availability.reason)
        except (GraceEditError, EditorError) as error:
            messagebox.showerror("错误", str(error))
            return
        name = self.app.grace_db.describe(grace_id)
        if not messagebox.askokcancel(
            "确认修改恩宠",
            f"把{self.title}记录 #{view.slot_index} 的恩宠换成 {name}？\n\n"
            "· 只允许恩宠换恩宠；套装与物品种类强绑定，不能替换。\n"
            "· 只写这一槽的词条 id 与数值，槽里的其它标识（种类码、固定/★、byte 11）"
            "原样保留；\n"
            "· 一件装备只能有一个恩宠/套装；\n"
            "· 存档写入前会自动备份，出问题可以用「恢复备份」恢复。",
            icon="warning",
        ):
            return
        try:
            self.app.decrypted = apply_equipment_grace_edit(
                self.app.decrypted, view.slot_index, grace_id,
                grace_db=self.app.grace_db, item_db=self.item_db,
                pools=self.app.equipment_pools, known_ids=self.app.known_ids,
                layout=self.app.layout)
        except Exception as error:  # noqa: BLE001 - 通过对话框反馈
            messagebox.showerror("错误", str(error))
            return
        self.detail_var.set(
            f"记录 #{view.slot_index} 槽{int(availability.slot_index) + 1} 的"
            f"恩宠/套装改为 {name}（内存中，尚未写入存档）")
        self.app._status(f"{self.title}记录 #{view.slot_index} 的恩宠/套装改为 {name}")
        self.reload()

    def _chosen_effects(self) -> list[dict[str, int]]:
        effects: list[dict[str, int]] = []
        for index in range(EFFECT_COUNT):
            text = self.slot_combos[index].get().strip()
            entry = self._candidate_entries.get(text)
            if entry is None:
                continue
            edit: dict[str, int] = {"slot_index": index, "effect_id": entry.effect_id}
            value = self._slot_value(index)
            if value is not None:
                edit["value"] = value
            effects.append(edit)
        return effects

    def create_item(self) -> None:
        if self.app.decrypted is None:
            messagebox.showwarning("提示", "请先读取存档")
            return
        combo = self.create_kind_combo
        item = self.kind_choices.get(combo.get())
        if item is None:
            messagebox.showwarning("提示", "请先选择要新建的种类")
            return
        try:
            level = int(self.create_level_var.get().strip(), 10)
            plus = int(self.create_plus_var.get().strip() or "0", 10)
            rarity_text = self.create_rarity_var.get().strip()
            rarity = int(rarity_text, 10) if rarity_text else None
            effects = self._chosen_effects()
        except (ValueError, EditorError) as error:
            messagebox.showwarning("提示", str(error) or "等级 / +值 / 稀有度必须是整数")
            return
        try:
            plan = plan_create_equipment(
                self.app.decrypted, record_type=item.item_id, level=level, plus=plus,
                rarity=rarity, effects=effects, item_db=self.item_db,
                pools=self.app.equipment_pools, grace_db=self.app.grace_db,
                layout=self.app.layout,
            )
        except CreationError as error:
            self.create_status_var.set(str(error))
            messagebox.showerror("无法新建", str(error))
            return
        detail = [plan.describe()]
        if plan.cleared_slots:
            detail.append("模板带入但已清空的槽："
                          + "、".join(f"槽{index + 1}" for index in plan.cleared_slots))
        else:
            detail.append("模板带入的槽全部可用，没有清空任何槽")
        if not messagebox.askokcancel(
            "确认新建",
            f"新建一件 {item.label}（Lv{level} +{plan.plus_value}）放进空槽？\n\n"
            + "\n".join("· " + line for line in detail)
            + "\n\n· 这是实验性功能：造出来的装备还没有在游戏里核对过，"
              "请先备份、进游戏确认后再继续。\n"
              "· 写入前会自动备份；背包已满时会拒绝。",
            icon="warning",
        ):
            return
        try:
            self.app.decrypted = apply_equipment_creations(self.app.decrypted, [plan])
        except CreationError as error:
            self.create_status_var.set(str(error))
            messagebox.showerror("无法新建", str(error))
            return
        self.create_status_var.set("\n".join(detail))
        self.app._status(f"已新建 {plan.describe()}（尚未写入存档）")
        self.reload()
        if any(view.slot_index == plan.slot_index for view in self.views):
            self.tree.selection_set(str(plan.slot_index))
            self._on_selected()

    def set_error(self, message: str) -> None:
        """目录/词条表缺失时把页签标成只读（fail closed）。"""
        self.create_status_var.set(message)
        self.create_button.state(["disabled"])
        self.preview_button.state(["disabled"])
        self.apply_button.state(["disabled"])



#: 勾选【仅演练（不写入）】时按钮区上方的醒目提示（写盘流程三处共用一套措辞）。
DRY_RUN_HINT = "已勾选【仅演练（不写入）】：写入不会生效。要真正生效，请先取消勾选。"
#: 写入确认框顶部（勾选状态下）必须写清的一句话。
DRY_RUN_CONFIRM_NOTE = ("当前已勾选【仅演练（不写入）】，本次不会真正写入存档；"
                        "要真正生效，请先取消勾选。")
#: 仅演练执行完的提示（状态行与对话框统一这一个说法）。
DRY_RUN_RESULT = "仅演练：未写入任何文件。"
DRY_RUN_STATUS = "仅演练：未写入任何文件"
#: 恢复备份的演练结果。
RESTORE_DRY_RUN_RESULT = "恢复演练：未写入任何文件。"


class ScrollTab(ttk.Frame):
    """绘卷页签：独立容器中的绘卷列表 + 词条替换 + 喜爱词条 / 槽位预设。

    只支持绘卷词条替换（不重掷、不改种子/等级/品质）；空槽仍遵循「品质 +1 新开最高槽」
    规则。词条表来自 ``data/scroll_affixes.json``（PC 3.1.1.0 绘卷 scope 全量）。
    """

    def __init__(self, master, app: "AccessoryEditorApp") -> None:
        super().__init__(master, padding=(0, 0), style="CanvasBg.TFrame")
        self.app = app
        self.db = app.scroll_db
        self.by_label = {entry.label: entry for entry in self.db.all()}
        self.views = ()
        self.selected: int | None = None
        self._active_slot_index: int | None = None
        self._build()

    def _build(self) -> None:
        mid = ttk.Panedwindow(self, orient=tk.HORIZONTAL)
        mid.pack(fill=tk.BOTH, expand=True, padx=8, pady=(6, 4))
        left_shell, left = _card(mid, padx=10, pady=8)
        lhead = ttk.Frame(left)
        lhead.pack(fill=tk.X)
        ttk.Label(lhead, text="绘卷列表", style="CardTitle.TLabel").pack(side=tk.LEFT)
        ttk.Label(lhead, text="独立绘卷容器", style="Muted.TLabel").pack(side=tk.LEFT, padx=6)
        self.status_var = tk.StringVar(value="读取存档后在这里选择绘卷。")
        ttk.Label(left, textvariable=self.status_var, style="Muted.TLabel",
                  wraplength=320, justify=tk.LEFT).pack(anchor=tk.W, fill=tk.X, pady=(2, 4))
        tree_wrap = ttk.Frame(left)
        tree_wrap.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self.tree = ttk.Treeview(tree_wrap, columns=("level", "rarity", "type", "used"),
                                 show="tree headings", height=15)
        tree_bar = ttk.Scrollbar(tree_wrap, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=tree_bar.set)
        tree_bar.pack(side=tk.RIGHT, fill=tk.Y)
        configure_rarity_tags(self.tree)
        self.tree.heading("#0", text="绘卷")
        self.tree.heading("level", text="等级")
        self.tree.heading("rarity", text="品质")
        self.tree.heading("type", text="名称")
        self.tree.heading("used", text="词条")
        self.tree.column("#0", width=54, stretch=False, anchor=tk.W)
        self.tree.column("level", width=44, stretch=False, anchor=tk.CENTER)
        self.tree.column("rarity", width=64, stretch=False, anchor=tk.CENTER)
        self.tree.column("type", width=126, stretch=True, anchor=tk.W)
        self.tree.column("used", width=40, stretch=False, anchor=tk.CENTER)
        self.tree.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._on_selected())
        mid.add(left_shell, weight=1)

        right_scroll = ttk.Frame(mid)
        right = self.app._scrollable(right_scroll, width=900, register=False, expand_natural=True)
        right.configure(style="CanvasBg.TFrame")
        work_row = tk.Frame(right, bg=PALETTE["bg"])
        work_row.pack(fill=tk.X)
        for _col in range(5):
            work_row.columnconfigure(_col, weight=1, uniform="wcols")

        slots_shell, slots_body = _card(work_row, padx=10, pady=6)
        slots_shell.grid(row=0, column=0, columnspan=3, sticky="nsew", padx=(0, 5))
        shead = ttk.Frame(slots_body)
        shead.pack(fill=tk.X)
        ttk.Label(shead, text="绘卷词条槽", style="CardTitle.TLabel").pack(side=tk.LEFT)
        scroll_note = ("绘卷等级写 +0x06/+0x08（等级 0..200），品质写 +0x30/+0x31（品质 3..5）。"
                       "词条数值采用词条目录默认值；不提供重掷、种子、类型或推荐等级修改。"
                       "提升品质时绘卷名称也按品质同步对齐（品质3将军、品质4顿悟、品质5仁王，"
                       "例如「顿悟」升品质到5变为「仁王」；「战界」保持自身名称不变）。"
                       "绘卷原有的固定词条槽可以修改，但改后仍保留原固定标记。"
                       "绘卷只能携带恩宠/上位恩宠，不能给套装词条：若某张绘卷原有套装槽，"
                       "可把它换成恩宠、普通词条或清空，引擎会拒绝最终仍含套装的布局。"
                       "提升品质 +1 后新开的最高空槽才可写入普通词条。"
                       "原有恩宠词条可在槽内清空或改为绘卷普通池词条；"
                       "提升品质时，仍在场的恩宠/套装会自动移到新品质新增的最后可修改槽"
                       "（如品质4→5通常为第6槽），原槽变空；目标槽已有其他词条时拒绝且不覆盖。"
                       "特殊词条：多个名称不同的 x之深奥 可以并存，也可与最多一个「通往xx道的指引」"
                       "并存；但同一个深奥名称（如两个技之深奥）不能重复，指引也只能有一个。")
        self.app._note_button(shead, scroll_note)
        ttk.Label(slots_body, text="下拉替换词条；空槽按品质解锁规则可写",
                  style="Muted.TLabel").pack(anchor=tk.W, pady=(1, 4))
        self.detail_var = tk.StringVar(value="选择一条绘卷后显示当前词条。")
        self.slot_frame = ttk.Frame(slots_body)
        self.slot_frame.pack(fill=tk.X)
        self.combos: list[ttk.Combobox] = []
        self.slot_vars: list[tk.StringVar] = []
        for index in range(EFFECT_COUNT):
            box = _slot_box_parent(self.slot_frame, index)
            combo = ttk.Combobox(box, width=34, values=self._labels())
            combo.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 8))
            combo.bind("<<ComboboxSelected>>",
                       lambda _event, slot=index: setattr(self, "_active_slot_index", slot))
            combo.bind("<FocusIn>",
                       lambda _event, slot=index: setattr(self, "_active_slot_index", slot))
            self.combos.append(combo)
            var = tk.StringVar(value="")
            self.slot_vars.append(var)
            _one_line(box, var, width_px=210).pack(side=tk.LEFT, padx=(6, 0))
        self.slot_combos = self.combos

        inspector = tk.Frame(work_row, bg=PALETTE["bg"])
        inspector.grid(row=0, column=3, columnspan=2, sticky="nsew", padx=(5, 0))
        sum_shell, sum_body = _card(inspector, padx=10, pady=6)
        sum_shell.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(sum_body, textvariable=self.detail_var, foreground=PALETTE["accent"],
                  font=(FONT_UI, 10, "bold"), wraplength=320,
                  justify=tk.LEFT).pack(anchor=tk.W, fill=tk.X)

        meta_frame = ttk.LabelFrame(inspector, text="等级与品质（0..200 / 3..5）", padding=(10, 6))
        meta_frame.pack(fill=tk.X, pady=(0, 6))
        self.meta = ttk.Frame(meta_frame)
        self.meta.pack(fill=tk.X)
        ttk.Label(self.meta, text="等级:", style="Muted.TLabel").pack(side=tk.LEFT)
        self.level_var = tk.StringVar(value="")
        self.level_entry = ttk.Entry(self.meta, textvariable=self.level_var, width=7)
        self.level_entry.pack(side=tk.LEFT, padx=(4, 14))
        ttk.Label(self.meta, text="品质:", style="Muted.TLabel").pack(side=tk.LEFT)
        self.rarity_var = tk.StringVar(value="")
        self.rarity_choices = tuple(f"{r} {records.RARITY_NAMES[r]}" for r in (3, 4, 5))
        self.rarity_combo = ttk.Combobox(self.meta, state="readonly", width=12,
                                         textvariable=self.rarity_var,
                                         values=self.rarity_choices)
        self.rarity_combo.pack(side=tk.LEFT, padx=4, fill=tk.X, expand=True)
        ttk.Label(meta_frame, text="不改种子、类型、推荐等级与转移次数",
                  style="Muted.TLabel", wraplength=300).pack(anchor=tk.W, pady=(4, 0))
        self.rarity_var.trace_add("write", lambda *_args: self._apply_scroll_slot_states())

        act_shell, act_body = _card(inspector, padx=10, pady=8)
        act_shell.pack(fill=tk.X)
        action_row = ttk.Frame(act_body)
        action_row.pack(fill=tk.X)
        ttk.Button(action_row, text="应用绘卷修改到内存",
                   command=self.apply_manual).pack(fill=tk.X, pady=(0, 5))
        ttk.Button(action_row, text="写入存档（含绘卷修改）…", style="Accent.TButton",
                   command=self.apply_and_write).pack(fill=tk.X)
        if self.app.scroll_db_error:
            ttk.Label(act_body, text=f"绘卷词条库不可用：{self.app.scroll_db_error}",
                      foreground=PALETTE["warning"], wraplength=280).pack(anchor=tk.W, pady=(4, 0))

        self.library_dock = ttk.Frame(self.app.library_host, style="CanvasBg.TFrame",
                                      padding=(8, 3, 8, 3))
        self.fav_panel = FavoritePanel(
            self.library_dock, self.app, "绘卷", entries_cb=lambda: [(e.effect_id, e.label) for e in self.db.all()],
            current_cb=self._current_favorite, on_filter=self._on_favorite_filter)
        self.fav_panel.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 6))
        self.preset_panel = PresetPanel(
            self.library_dock, self.app, get_view=lambda: self._selected(),
            scope_for=lambda view: "scroll" if view is not None else None,
            apply_skip=self._preset_apply_skip,
            label_for=lambda eid: self.db.describe(eid), apply_callback=self._apply_preset,
            author_scopes=("scroll",),
            entries_for_scope=self._preset_entries_for_scope,
            favorite_only_cb=lambda: self.fav_panel.only_var.get())
        self.preset_panel.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(6, 0))
        mid.add(right_scroll, weight=3)
        self.app._bind_wheel_to_children(right, right.master)
        _paned_left_ratio(mid, ratio=0.28, min_left=340, max_left=430)

    def _labels(self) -> tuple[str, ...]:
        panel = getattr(self, "fav_panel", None)
        entries = self.db.all()
        if panel is not None and panel.only_var.get():
            allowed = set(self.app.userdata.favorite_ids("绘卷"))
            entries = [entry for entry in entries if entry.effect_id in allowed]
        return tuple(entry.label for entry in entries)

    def _selected(self):
        return next((view for view in self.views if view.slot_index == self.selected), None)

    def _current_favorite(self):
        active = getattr(self, "_active_slot_index", None)
        if active is not None and 0 <= active < len(self.combos):
            entry = self.by_label.get(self.combos[active].get())
            if entry is not None:
                return entry
        for combo in self.combos:
            entry = self.by_label.get(combo.get())
            if entry is not None:
                return entry
        return None

    def _on_favorite_filter(self) -> None:
        if self._selected() is not None:
            self._on_selected()
        self.preset_panel.refresh_editor_constraints()

    def _preset_entries_for_scope(self, scope: str) -> list[tuple[int, str]]:
        if scope != "scroll":
            return []
        entries = [(entry.effect_id, entry.label) for entry in self.db.all()
                   if not entry.is_fixed]
        fav = getattr(self, "fav_panel", None)
        if fav is not None and fav.only_var.get():
            allowed = set(self.app.userdata.favorite_ids("绘卷"))
            entries = [(effect_id, label) for effect_id, label in entries
                       if effect_id in allowed]
        return entries

    def _preset_save_skip(self, view) -> set[int]:
        skip: set[int] = set()
        for index, effect in enumerate(view.effects):
            if (effect.is_empty or self.db.lookup(effect.effect_id) is None
                    or grace_family_for_id(effect.effect_id, self.app.grace_db) == "套装"):
                skip.add(index)
        return skip

    def _preset_apply_skip(self, view) -> set[int]:
        # 绘卷只能有恩宠：套装槽与固定槽一样可在控件里被替换/清空，不按原槽跳过。
        return set()

    def populate(self, views, *, keep: bool = True) -> None:
        self.views = tuple(views)
        old = self.selected if keep else None
        self.tree.delete(*self.tree.get_children())
        for view in self.views:
            self.tree.insert("", tk.END, iid=str(view.slot_index), text=f"#{view.slot_index}",
                             values=(view.level, f"{view.rarity} {view.rarity_name}",
                                     scroll_engine.scroll_type_name(view.record_type),
                                     len(view.occupied_effects)),
                             tags=rarity_tag(view.rarity))
        count = len(self.views)
        self.status_var.set(f"已列出 {count} 张有效绘卷（空槽按原生规则不写入）。"
                            if count else "当前存档未找到有效绘卷记录。")
        known = {view.slot_index for view in self.views}
        if old is not None and old in known:
            self.selected = old
            self.tree.selection_set(str(old))
            self._on_selected()
        else:
            self.selected = None
            self.detail_var.set("选择一条绘卷后显示当前词条。")
            self.level_var.set(""); self.rarity_var.set("")
            for combo, var in zip(self.combos, self.slot_vars):
                combo.set(""); var.set(""); combo.state(["disabled"])
        self.preset_panel.refresh_choices()

    def _on_selected(self) -> None:
        selection = self.tree.selection()
        if not selection:
            return
        self.selected = int(selection[0])
        view = self._selected()
        if view is None:
            return
        self.detail_var.set(
            f"绘卷 #{view.slot_index} · 名称 {scroll_engine.scroll_type_name(view.record_type)}"
            f"（{view.record_type:#06x}） · Lv{view.level} · 品质 {view.rarity} {view.rarity_name} · "
            f"已占用 {len(view.occupied_effects)}/7 槽")
        self.level_var.set(str(view.level))
        self.rarity_var.set(f"{view.rarity} {view.rarity_name}")
        self._apply_scroll_slot_states(reset=True)
        self.preset_panel.refresh_choices(view)

    def _planned_scroll_rarity(self, view) -> int:
        try:
            value = int(self.rarity_var.get().strip().split()[0])
        except (ValueError, IndexError, AttributeError):
            return view.rarity
        return value if scroll_engine.SCROLL_RARITY_MIN <= value <= scroll_engine.SCROLL_RARITY_MAX else view.rarity

    def _apply_scroll_slot_states(self, *, reset: bool = False) -> None:
        """按“当前记录的品质，或即将提升后的品质”刷新槽位可写状态，不清掉非空槽已选项。"""
        view = self._selected()
        if view is None:
            return
        labels = (EMPTY_LABEL,) + self._labels()
        planned_rarity = self._planned_scroll_rarity(view)
        opened = opened_empty_slot_index(view, rarity_after=planned_rarity,
                                         profile=self.app.progression, big="绘卷",
                                         grace_db=self.app.grace_db)
        has_special = any(
            not effect.is_empty
            and grace_family_for_id(effect.effect_id, self.app.grace_db) in ("恩宠", "套装")
            for effect in view.effects)
        migrates = has_special and planned_rarity > view.rarity
        reserved_index = (_rarity_upgrade_reserved_slot(
            view, planned_rarity, self.app.grace_db) if migrates else None)
        for index, combo in enumerate(self.combos):
            effect = view.effects[index]
            var = self.slot_vars[index]
            combo.configure(values=labels)
            if effect.is_empty:
                combo.set(EMPTY_LABEL)
                if index == reserved_index:
                    combo.state(["disabled"])
                    var.set("提升品质后由恩宠/套装自动迁入")
                    continue
                can = index == opened
                combo.state(["!disabled"] if can else ["disabled"])
                var.set("新开可写槽" if can else "空槽锁定")
                if can and _is_vacated_grace_slot(view, index, self.app.grace_db):
                    var.set("原恩宠/套装迁出后的旧槽 · 可重新写入普通词条")
                continue
            grace_entry = self.app.grace_db.lookup(effect.effect_id)
            if grace_entry is not None:
                family = grace_family_of(grace_entry.category)
                shown = f"{effect.effect_id:#06x} {grace_entry.name}（{grace_entry.category}）"
                if family == "套装":
                    # 绘卷只能有恩宠、不能有套装：允许把已有套装槽换成恩宠/普通词条或清空，
                    # 但下拉绝不提供任何套装候选。
                    choices = ((EMPTY_LABEL,) + self.app.grace_db.labels()
                               + tuple(label for label in self._labels()
                                       if label not in self.app.grace_db.labels()))
                    combo.configure(values=choices)
                    if reset:
                        combo.set(shown)
                    combo.state(["!disabled"])
                    var.set("当前是套装 · 绘卷只能有恩宠，请换为恩宠/普通词条或清空")
                    continue
                if family == "恩宠":
                    # grace_db.labels() 只返回恩宠/上位恩宠，绝不包含套装。
                    choices = ((EMPTY_LABEL,) + self.app.grace_db.labels()
                               + tuple(label for label in self._labels()
                                       if label not in self.app.grace_db.labels()))
                    combo.configure(values=choices)
                    if reset:
                        combo.set(shown)
                    combo.state(["!disabled"])
                    var.set("恩宠 · 可清空、改普通词条或其他恩宠")
                    continue
            if view.slot_is_fixed(index, self.db):
                if reset:
                    entry = self.db.lookup(effect.effect_id)
                    label = entry.label if entry else f"{effect.effect_id:#010x}"
                    combo.set(label)
                combo.state(["!disabled"])
                var.set("原固定词条 · 可改（保留固定标记）")
                continue
            if reset:
                entry = self.db.lookup(effect.effect_id)
                combo.set(entry.label if entry else f"{effect.effect_id:#010x}（表外）")
            combo.state(["!disabled"])
            var.set(f"值={effect.value} 标记={effect.metadata:#010x}")
        try:
            planned_level = int(self.level_var.get().strip())
        except (ValueError, AttributeError):
            planned_level = view.level
        if planned_level != view.level or planned_rarity != view.rarity:
            planned_type = scroll_engine.scroll_type_name_after_rarity(
                view.record_type, view.rarity, planned_rarity)
            name_part = (
                f" · 名称 {scroll_engine.scroll_type_name(view.record_type)} → "
                f"{scroll_engine.scroll_type_name(planned_type)}" if planned_type != view.record_type else "")
            self.detail_var.set(
                f"绘卷 #{view.slot_index}{name_part} · Lv{view.level} → {planned_level} · "
                f"品质 {view.rarity} → {planned_rarity}（待应用） · "
                f"已占用 {len(view.occupied_effects)}/7 槽")

    def apply_manual(self) -> None:
        self._apply_scroll_changes(write_after=False)

    def apply_and_write(self) -> None:
        """先应用到内存，再走主窗口的统一确认/备份/加密写入流程落盘。"""
        self._apply_scroll_changes(write_after=True)

    def _apply_scroll_changes(self, *, write_after: bool) -> None:
        view = self._selected()
        if view is None:
            messagebox.showwarning("提示", "请先选择一条绘卷。")
            return
        header: dict[str, int] = {"record_index": view.slot_index}
        try:
            planned_level = int(self.level_var.get().strip())
        except (ValueError, AttributeError):
            messagebox.showwarning("绘卷修改未应用", "等级必须是整数（范围 0..200）。")
            return
        if planned_level != view.level:
            header["level"] = planned_level
        planned_rarity = self._planned_scroll_rarity(view)
        rarity_text = self.rarity_var.get().strip()
        if rarity_text and planned_rarity != view.rarity:
            header["rarity"] = planned_rarity
        if rarity_text and not scroll_engine.SCROLL_RARITY_MIN <= planned_rarity <= scroll_engine.SCROLL_RARITY_MAX:
            messagebox.showwarning("绘卷修改未应用", "绘卷品质只允许 3（特大名器）到 5（神宝）。")
            return
        edits = []
        for index, combo in enumerate(self.combos):
            if "disabled" in combo.state():
                continue
            text = combo.get().strip()
            current = view.effects[index]
            if text == EMPTY_LABEL:
                if not current.is_empty:
                    edits.append({"record_index": view.slot_index, "slot_index": index,
                                  "effect_id": EMPTY_EFFECT_ID})
                continue
            entry = self.by_label.get(text)
            if entry is None:
                grace_id = _grace_id_from_text(text)
                grace_entry = self.app.grace_db.lookup(grace_id) if grace_id is not None else None
                if (grace_entry is not None
                        and grace_family_of(grace_entry.category) == "恩宠"
                        and (current.is_empty or current.effect_id != grace_id)):
                    edits.append({"record_index": view.slot_index, "slot_index": index,
                                  "effect_id": grace_id, "value": grace_entry.value})
                continue
            if not current.is_empty and current.effect_id == entry.effect_id:
                continue
            edits.append({"record_index": view.slot_index, "slot_index": index,
                          "effect_id": entry.effect_id, "value": entry.value})
        has_header = len(header) > 1
        if not edits and not has_header:
            if write_after:
                self.app.write_save()
            else:
                messagebox.showwarning("提示", "当前没有检测到绘卷等级、品质或词条改动。")
            return
        try:
            target = view.slot_index
            work = self.app.decrypted
            raising = (has_header and "rarity" in header
                       and header["rarity"] > view.rarity)
            migrating = raising and any(
                grace_family_for_id(effect.effect_id, self.app.grace_db) in ("恩宠", "套装")
                for effect in view.effects if not effect.is_empty)
            if migrating:
                # 恩宠/套装会自动占住新增末槽：先落用户对原恩宠槽的清空/替换及普通槽改动；
                # 若原恩宠已被手动换掉，品质提升时自然没有恩宠可迁。不能先迁再往旧槽写，
                # 否则旧槽已是空槽而被“只有新增槽可写”闸门拒绝。
                if edits:
                    work = scroll_engine.apply_scroll_edits(
                        work, edits, scroll_db=self.db, grace_db=self.app.grace_db)
                if has_header:
                    work = scroll_engine.apply_scroll_header_edits(
                        work, [header], grace_db=self.app.grace_db)
            else:
                # 无恩宠/套装：先写头部，若品质4→5，新开的最高空槽可随同一批写普通词条。
                if has_header:
                    work = scroll_engine.apply_scroll_header_edits(
                        work, [header], grace_db=self.app.grace_db)
                if edits:
                    work = scroll_engine.apply_scroll_edits(
                        work, edits, scroll_db=self.db, grace_db=self.app.grace_db)
            checked = bytearray(work)
            patch_user_checksum(checked)
            work = bytes(checked)
            self.app.decrypted = work
            self.app.checksum_ok = save_checksum_is_valid(work)
            self.populate(scroll_engine.list_scrolls(work))
            self.tree.selection_set(str(target))
            self.selected = target
            self._on_selected()
            changed = []
            if "level" in header: changed.append(f"等级→{header['level']}")
            if "rarity" in header: changed.append(f"品质→{header['rarity']}")
            changed.extend(f"槽{e['slot_index'] + 1}" for e in edits)
            self.app._status(f"绘卷 #{target} 的修改（{'、'.join(changed)}）已应用到内存"
                             + ("；正在进入写入存档确认" if write_after else "，尚未写入存档"))
        except Exception as error:  # noqa: BLE001
            messagebox.showerror("绘卷修改未应用", str(error))
            return
        if write_after:
            self.app.write_save()

    def _apply_preset(self, view, scope: str, preset, edits) -> str:
        """只把预设填入绘卷的词条槽，不直接改内存/列表；由绘卷【应用修改】统一应用。"""
        prepared: list[dict[str, int]] = []
        skipped_locked: list[int] = []
        for edit in edits:
            index = edit["slot_index"]
            if (index >= len(self.combos)
                    or "disabled" in str(self.combos[index].state())):
                skipped_locked.append(index)
                continue
            entry = self.db.lookup(edit["effect_id"])
            if entry is None:
                raise EditorError(f"预设槽{edit['slot_index'] + 1} 的词条 {edit['effect_id']:#010x} "
                                  "不在绘卷词条表，已拒绝整份预设")
            prepared.append(dict(edit, record_index=view.slot_index, value=entry.value))
        if not prepared:
            raise EditorError("预设设置的槽位在当前绘卷上都不可写（固定、套装或未解锁的空槽），未套用")
        effective = [e for e in prepared
                     if not (view.effects[e["slot_index"]].effect_id == e["effect_id"]
                             and view.effects[e["slot_index"]].value == e["value"])]
        if not effective:
            message = (f"预设「{preset.name}」设置的绘卷 #{view.slot_index} 词条槽与当前已经相同，"
                       "无需填入；尚未修改内存。")
            self.app._status(message)
            return message
        scroll_engine.plan_scroll_edits(
            self.app.decrypted, effective, scroll_db=self.db, grace_db=self.app.grace_db)
        for edit in effective:
            index = edit["slot_index"]
            entry = self.db.lookup(edit["effect_id"])
            self.combos[index].set(entry.label)
            self.slot_vars[index].set("预设已填入 · 尚未应用")
            self._active_slot_index = index
        kept = sorted({e["slot_index"] + 1 for e in effective})
        skipped = sorted(i + 1 for i in self._preset_apply_skip(view))
        message = (f"已把预设「{preset.name}」填入绘卷 #{view.slot_index} 的词条槽 {kept}"
                   f"（仅填入控件，待应用；尚未修改内存）。套装等锁定槽 {skipped or '无'} 已跳过"
                   "（按原槽号对应，不前移）。请核对后点【应用修改】或【应用绘卷修改到内存】。")
        if skipped_locked:
            extra = sorted(set(skipped_locked) - set(self._preset_apply_skip(view)))
            if extra:
                message += f" 未解锁/不可写的空槽 {[i + 1 for i in extra]} 也已跳过。"
        self.app._status(message)
        return message


class AccessoryEditorApp(tk.Tk):
    """Main window: save selection, record list, affix slots, write actions."""

    def __init__(self, config: EditorConfig | None = None) -> None:
        super().__init__()
        self.config = config if config is not None else load_config()
        self.state_root = self.config.resolved_backup_root()
        self.userdata = UserDataStore.open(userdata_path(self.state_root))
        self._saved_language = load_language(self.state_root)
        set_language_code(self._saved_language)
        self._version_display = version_info().version
        self.title(f"{TITLE} · v{self._version_display}")
        # The editor column is tall (词条槽 + 等级 + +值 + 种类 + 新建), so the
        # default window is sized for it and every column scrolls as a fallback.
        self.geometry("1440x960")
        # 内容区由最外层大画布统一纵向滚动；不再把编辑列压进一个矮的内部
        # 滚动框。最小尺寸保留足够宽度容纳左右两列与底部并列工具面板。
        self.minsize(1120, 720)
        install_theme(self)

        # Keep references: a PhotoImage that no widget holds is garbage collected
        # and the image silently disappears.
        self._images: dict[str, tk.PhotoImage] = {}
        self._apply_window_icon()

        self.affix_db = AffixDb()
        # 恩宠/套装 name table: display only (see affixdb.GraceDb).  A missing or
        # stale file must not stop the editor from running, it only costs names.
        self.grace_db = GraceDb.best_effort()
        self.item_db = ItemDb.best_effort()
        # Label -> entry maps for the filter/词条 comboboxes and for resolving what
        # the user picked (需求 3/4): a combo label is the entry's stable label.
        self.ALL_FILTER = ALL_FILTER
        self.item_choices = {entry.label: entry for entry in self.item_db.all()}
        self.grace_choices = {entry.name: entry for entry in self.grace_db.all()}
        self.affix_by_label = {entry.label: entry for entry in self.affix_db.all()}
        # 魂核 use their own affix pool and item table; a missing file disables the
        # 魂核 tab instead of failing the app (fail closed: no data, no edits).
        self.soul_db_error = ""
        try:
            self.soul_db = AffixDb(load_soul_catalog())
        except AffixError as error:
            self.soul_db = AffixDb([])
            self.soul_db_error = str(error)
        self.soul_item_db = ItemDb.best_effort(default_soul_items_path())
        # 绘卷词条库（独立池；无此文件时绘卷页签只读并说明原因）。
        self.scroll_db_error = ""
        try:
            self.scroll_db = AffixDb.from_file(resource_root() / "data" / "scroll_affixes.json")
        except Exception as error:  # noqa: BLE001
            self.scroll_db = AffixDb([])
            self.scroll_db_error = str(error)
        # 武器 / 防具页签：物品种类表（物品总目录全类别）+ 三个词条池。
        # 缺文件时页签只读并说明原因，而不是让整个窗口起不来（fail closed）。
        self.equipment_item_db = equipmentdb.load_equipment_item_db()
        self.weapon_skill_db = load_skill_db()
        self.equipment_error = self.equipment_item_db.error
        self.equipment_pools: dict[str, object] = {}
        for pool_key in (equipmentdb.POOL_MELEE, equipmentdb.POOL_RANGED,
                         equipmentdb.POOL_ARMOR):
            try:
                self.equipment_pools[pool_key] = equipmentdb.load_pool(pool_key)
            except Exception as error:  # noqa: BLE001 - 缺表只影响对应页签
                self.equipment_error = self.equipment_error or str(error)
        self.equipment_tabs: list[EquipmentTab] = []
        self.soul_views: list[SoulCoreView] = []
        #: (canvas, inner frame) per scrollable editor column (饰品 / 魂核).
        self.scroll_columns: list[tuple[tk.Canvas, ttk.Frame]] = []
        self.selected_soul: int | None = None
        self.soul_layout = None
        self.soul_known_ids: frozenset[int] = frozenset()
        self.grace_availability = None
        self._backend_note = ""
        self.crypto = self._build_crypto()
        self.saves: list[SaveDescriptor] = []
        self.accessory_views: list[AccessoryView] = []
        self.other_views: list[AccessoryView] = []
        #: 当前读取存档的解锁档位；未读取任何存档时是旧版上限（默认保守）。
        self.progression = limits.LEGACY
        # The array the listing came from: edits must reuse exactly this one.
        self.layout: InventoryLayout | None = None
        self.decrypted: bytes | None = None
        #: 刚读取进来的原始字节：写入前据此判断哪些违规是这次新引入的。
        self.baseline: bytes | None = None
        self.selected_save: SaveDescriptor | None = None
        self.selected_accessory: int | None = None
        self.checksum_ok = False
        self.worker_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self._game_status_at = 0.0

        self._build_ui()
        # 品质一改（尚未点应用），就刷新“+1 新开的那个最高空槽”是否可写。
        self.rarity_var.trace_add("write", self._on_accessory_rarity_changed)
        self.soul_rarity_var.trace_add("write", self._on_soul_rarity_changed)
        # 统一【应用修改】之后，饰品 / 魂核的逐字段按钮不再显示；控件对象保留，
        # 因为既有的启用/禁用逻辑与部分测试仍在引用它们（这里只从布局里撤下）。
        for button in (getattr(self, "level_button", None),
                       getattr(self, "plus_button", None),
                       getattr(self, "rarity_button", None),
                       getattr(self, "grace_button", None),
                       getattr(self, "soul_level_button", None),
                       getattr(self, "soul_rarity_button", None)):
            if button is not None:
                button.pack_forget()
        self.after(80, self._poll_worker)
        self.after(200, self._poll_game_status)
        self._i18n_helper = _WidgetI18n(self)
        if ui_language() == "en":
            self._i18n_helper.apply(True)
        self._refresh_language_buttons()
        self.after_idle(self._fit_main_notebook)
        self.refresh_saves()

    def _build_crypto(self) -> SaveCrypto:
        """Use the configured backend, degrading to pure Python when missing."""
        backend = self.config.crypto_backend()
        if backend.note:
            self._backend_note = backend.note
        return SaveCrypto(backend.executable, prefer_python=backend.prefer_python)

    # -------------------------------------------------------------- branding

    def _apply_window_icon(self) -> None:
        """Set the taskbar/title-bar icon from ``assets/app.ico``.

        ``iconbitmap`` gives Windows the full multi-resolution icon (so the
        taskbar picks a crisp size); ``iconphoto`` is the fallback for Tk builds
        that cannot read an ``.ico``.
        """
        icon = paths.icon_path()
        try:
            if icon.is_file():
                self.iconbitmap(default=str(icon))
                return
        except Exception:  # noqa: BLE001 - cosmetic only
            pass
        logo = _load_image(paths.logo_path(32), self)
        if logo is not None:
            self._images["window"] = logo
            try:
                self.iconphoto(True, logo)
            except Exception:  # noqa: BLE001 - cosmetic only
                pass

    def _header_logo(self) -> None:
        """紧凑白色品牌栏：Logo + 标题/副标题 + 学习用途提示 + 语言切换。"""
        header = tk.Frame(self, bg=PALETTE["panel"])
        header.pack(fill=tk.X)
        row = ttk.Frame(header, padding=(10, 3, 10, 2))
        row.pack(fill=tk.X)

        logo = _load_image(paths.logo_path(32), self)
        if logo is not None:
            self._images["header"] = logo
            ttk.Label(row, image=logo).pack(side=tk.LEFT)
        else:
            ttk.Label(row, text="勾玉", font=("Yu Mincho", 18)).pack(side=tk.LEFT)

        lang_box = ttk.Frame(row)
        lang_box.pack(side=tk.RIGHT, padx=(8, 0))
        self.lang_zh_button = ttk.Button(lang_box, text="中文", width=5,
                                         style="Small.TButton",
                                         command=lambda: self.set_language("zh_CN"))
        self.lang_zh_button.pack(side=tk.LEFT, padx=2)
        self.lang_en_button = ttk.Button(lang_box, text="EN", width=5,
                                         style="Small.TButton",
                                         command=lambda: self.set_language("en"))
        self.lang_en_button.pack(side=tk.LEFT, padx=2)

        ttk.Label(row, text=DISCLAIMER.splitlines()[0], style="Muted.TLabel",
                  foreground=PALETTE["warning"], font=(FONT_UI, 9)).pack(side=tk.RIGHT, padx=(8, 10))

        text = ttk.Frame(row, padding=(10, 0, 0, 0))
        text.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Label(text, text=TITLE, font=(FONT_UI, 12, "bold"),
                  foreground=PALETTE["text"]).pack(side=tk.LEFT)
        ttk.Label(text, text=SUBTITLE, style="Muted.TLabel").pack(
            side=tk.LEFT, padx=(10, 0))
        self._header_frame = header

    def _refresh_language_buttons(self) -> None:
        try:
            active = "en" if ui_language() == "en" else "zh_CN"
            for lang, button in (("zh_CN", self.lang_zh_button), ("en", self.lang_en_button)):
                button.state(["disabled"] if lang == active else ["!disabled"])
                button.configure(style="AccentSmall.TButton" if lang == active else "Small.TButton")
        except Exception:  # noqa: BLE001
            pass

    def set_language(self, lang: str) -> None:
        """Switch the whole visible interface between 简体中文 and English in place."""
        lang = set_language_code(lang)
        self._i18n_helper.apply(lang == "en")
        self._saved_language = lang
        save_language(self.state_root, lang)
        self._refresh_language_buttons()

    # ------------------------------------------------------------------ UI

    def _note_button(self, parent: tk.Widget, note: str):
        """长篇规则说明收进按钮弹窗，给词条槽/等级/+值/武器技能留出可视高度。"""
        button = ttk.Button(parent, text="详细说明…", style="Small.TButton",
                            command=lambda: messagebox.showinfo(tr("详细说明", "Detailed Notes"), note))
        button.pack(side=tk.RIGHT)
        return button

    def _on_main_canvas_resize(self, _event=None) -> None:
        try:
            width = max(self.main_canvas.winfo_width(), 1)
            if width > 1:
                self.main_canvas.itemconfigure(self._main_window, width=width)
            self._sync_main_scroll()
        except Exception:  # noqa: BLE001
            pass

    def _sync_main_scroll(self) -> None:
        try:
            self.main_canvas.configure(scrollregion=(
                0, 0, max(self.main_canvas.winfo_width(), 1),
                max(self.notebook.winfo_height(), self.notebook.winfo_reqheight(), 1)))
        except Exception:  # noqa: BLE001
            pass

    def _on_main_tab_changed(self, _event=None) -> None:
        self._show_active_library_dock()
        self._fit_main_notebook(reset_scroll=True)
        # 新页签首次映射后内部自然列高才结算；下一次空闲再贴合一次。
        self.after_idle(self._fit_main_notebook)

    def _register_library_docks(self) -> None:
        self._library_docks = {
            "accessory": self.accessory_library_dock,
            "soul": self.soul_library_dock,
            "scroll": self.scroll_tab.library_dock,
        }
        for tab in self.equipment_tabs:
            self._library_docks[f"equipment:{tab.big}"] = tab.library_dock
        self._shown_library_dock = None
        self._show_active_library_dock()

    def _active_library_dock(self):
        try:
            current = str(self.notebook.select())
        except Exception:  # noqa: BLE001
            return None
        if current == str(self.accessory_tab):
            return self._library_docks.get("accessory")
        if current == str(self.soul_tab):
            return self._library_docks.get("soul")
        if current == str(self.scroll_tab):
            return self._library_docks.get("scroll")
        for tab in self.equipment_tabs:
            if current == str(tab):
                return self._library_docks.get(f"equipment:{tab.big}")
        return None

    def _show_active_library_dock(self) -> None:
        """仅当前物品编辑页显示本池喜爱/预设；仓库清理/图鉴页隐藏固定栏。"""
        docks = getattr(self, "_library_docks", None)
        if docks is None:
            return
        wanted = self._active_library_dock()
        previous = getattr(self, "_shown_library_dock", None)
        if wanted is previous:
            return
        for dock in set(docks.values()) | ({previous} if previous is not None else set()):
            try:
                dock.pack_forget()
            except Exception:  # noqa: BLE001
                pass
        if wanted is not None:
            if not self.library_host.winfo_manager():
                self.library_host.pack(side=tk.BOTTOM, fill=tk.X, padx=6, pady=(1, 2),
                                       before=self.main_vscroll)
            wanted.pack(fill=tk.BOTH, expand=True)
        else:
            self.library_host.pack_forget()
        self._shown_library_dock = wanted
        self.after_idle(self._on_main_canvas_resize)

    def _fit_main_notebook(self, *, reset_scroll: bool = False) -> None:
        """Let the selected page use its full natural height; outer canvas scrolls."""
        try:
            name = self.notebook.select()
            if not name:
                return
            page = self.nametowidget(name)
            self.notebook.configure(height=max(page.winfo_reqheight(), 1))
            if reset_scroll:
                self.main_canvas.yview_moveto(0)
            self._on_main_canvas_resize()
        except Exception:  # noqa: BLE001
            pass

    def _scroll_main(self, steps: int) -> None:
        try:
            self.main_canvas.yview_scroll(int(steps), "units")
        except Exception:  # noqa: BLE001
            pass

    def _on_main_mousewheel(self, event):
        widget = event.widget
        try:
            # 词条下拉自身已有“滚动外层但不改值”的控件绑定；列表/树在内部
            # 滚动自己的行，不抢外层页面。其余空白、标签、编辑行都可滚大框。
            if str(widget.bind("<MouseWheel>")):
                return None
            if widget.winfo_class() in ("Treeview", "Listbox", "Text", "TCombobox", "TSpinbox"):
                return None
        except Exception:  # noqa: BLE001
            pass
        delta = int(getattr(event, "delta", 0) or 0)
        if delta:
            self._scroll_main(-3 if delta > 0 else 3)
            return "break"
        return None

    def _scrollable(self, parent: tk.Widget, *, width: int,
                    register: bool = True, expand_natural: bool = False) -> ttk.Frame:
        """Natural-height inner frame inside ``parent``; returns its content frame.

        With ``expand_natural=True`` no inner scrollbar is packed and the canvas
        grows to the content's natural height (``yview == (0, 1)``); only the
        program-level outer ``main_canvas`` scrolls vertically. ``register=False``
        leaves ``scroll_columns`` untouched for self-contained tabs.
        """
        canvas = tk.Canvas(parent, highlightthickness=0, borderwidth=0, width=width,
                           bg=PALETTE["bg"])
        bar = ttk.Scrollbar(parent, orient=tk.VERTICAL, command=canvas.yview)
        canvas.configure(yscrollcommand=bar.set)
        if not expand_natural:
            bar.pack(side=tk.RIGHT, fill=tk.Y)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        inner = ttk.Frame(canvas, style="CanvasBg.TFrame")
        window = canvas.create_window((0, 0), window=inner, anchor="nw")

        def resize(_event=None) -> None:
            if expand_natural:
                natural = max(inner.winfo_reqheight(), 1)
                if int(float(canvas.cget("height"))) != natural:
                    canvas.configure(height=natural)
                    # 选中记录/状态文字换行可能改变右侧自然高度：只扩展大框
                    # 可滚动范围，不重置用户当前的滚动位置。
                    self.after_idle(self._fit_main_notebook)
            canvas.configure(scrollregion=canvas.bbox("all"))
            canvas.itemconfigure(window, width=canvas.winfo_width())

        def wheel(event) -> None:
            if expand_natural:
                self._scroll_main(-3 if event.delta > 0 else 3)
            else:
                canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

        inner.bind("<Configure>", resize)
        canvas.bind("<Configure>", resize)
        canvas.bind("<MouseWheel>", wheel)
        inner.bind("<MouseWheel>", wheel)
        if register:
            self.scroll_columns.append((canvas, inner))
        return inner

    def _bind_wheel_to_children(self, widget: tk.Widget, canvas: tk.Canvas) -> None:
        """右侧编辑区控件（含下拉）滚轮只滚最外层大画布，不改词条值。"""
        def wheel(event) -> None:
            self._scroll_main(-3 if event.delta > 0 else 3)

        for child in widget.winfo_children():
            child.bind("<MouseWheel>", wheel, add="+")
            self._bind_wheel_to_children(child, canvas)

    def _build_ui(self) -> None:
        self._header_logo()

        # 存档工具行并入顶部白色品牌栏，减少一条独立灰色横带
        top = ttk.Frame(self._header_frame, padding=(10, 0, 10, 4))
        top.pack(fill=tk.X, side=tk.BOTTOM)
        ttk.Label(top, text="存档:", style="Muted.TLabel").pack(side=tk.LEFT)
        self.save_combo = ttk.Combobox(top, state="readonly", width=52)
        self.save_combo.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 10))
        self.save_combo.bind("<<ComboboxSelected>>", lambda _event: self._on_save_selected())
        ttk.Button(top, text="恢复备份", style="Small.TButton",
                   command=self.restore_save).pack(side=tk.RIGHT, padx=(2, 0))
        ttk.Button(top, text="备份存档", style="Small.TButton",
                   command=self.backup_save).pack(side=tk.RIGHT, padx=2)
        ttk.Button(top, text="读取数据", style="AccentSmall.TButton",
                   command=self.load_accessories).pack(side=tk.RIGHT, padx=2)
        ttk.Button(top, text="刷新", style="Small.TButton",
                   command=self.refresh_saves).pack(side=tk.RIGHT, padx=2)
        tk.Frame(self, bg=PALETTE["line"], height=1).pack(side=tk.TOP, fill=tk.X)

        # 底部状态/控制条全部 pack 在 BOTTOM，短窗口不裁切按钮。
        self.version_var = tk.StringVar(value=self._version_short())
        self.write_requirement_var = tk.StringVar(value=WRITE_REQUIREMENT_SHORT)
        self.game_status_var = tk.StringVar(value=GAME_STATUS_UNKNOWN)

        # 最先 pack 的 BOTTOM 控件位于最下沿：视觉自上而下为
        # library_host -> controls -> dry_run_hint -> notice_host -> status_host。
        self.status_var = tk.StringVar(
            value=self._backend_note if self._backend_note else "就绪")
        self.table_var = tk.StringVar(value="")
        status_host = ttk.Frame(self, padding=(10, 1))
        status_host.pack(side=tk.BOTTOM, fill=tk.X)
        self.status_host = status_host
        self.status_label = ttk.Label(status_host, textvariable=self.status_var,
                                      foreground=PALETTE["accent"], font=(FONT_UI, 9),
                                      wraplength=760, justify=tk.LEFT)
        self.status_label.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.table_label = _one_line(status_host, self.table_var, width_px=470, anchor=tk.E)
        self.table_label.pack(side=tk.RIGHT)

        notice_host = ttk.Frame(self, padding=(10, 0))
        notice_host.pack(side=tk.BOTTOM, fill=tk.X)
        self.notice_host = notice_host
        self.write_requirement_label = ttk.Label(
            notice_host, textvariable=self.write_requirement_var,
            foreground=PALETTE["warning"], font=(FONT_UI, 9))
        self.write_requirement_label.pack(side=tk.LEFT)
        self.game_status_label = ttk.Label(notice_host, textvariable=self.game_status_var,
                                           foreground=PALETTE["muted"], font=(FONT_UI, 9))
        self.game_status_label.pack(side=tk.RIGHT)

        self.dry_run_var = tk.BooleanVar(value=self.config.default_dry_run)
        self.dry_run_hint_var = tk.StringVar(value="")
        self.dry_run_hint_label = ttk.Label(
            self, textvariable=self.dry_run_hint_var, foreground=PALETTE["warning"],
            font=(FONT_UI, 9), wraplength=1200, justify=tk.LEFT)
        self.dry_run_hint_label.pack(side=tk.BOTTOM, fill=tk.X, padx=10)
        self.dry_run_var.trace_add("write", lambda *_args: self._refresh_dry_run_hint())
        self._refresh_dry_run_hint()

        self.title_screen_var = tk.BooleanVar(value=False)
        self.title_screen_check = ttk.Checkbutton(
            self, variable=self.title_screen_var, takefocus=True,
            text="我确认：游戏正在运行，但停留在标题界面（尚未载入存档）→ 允许写入",
            command=self._on_title_screen_toggled,
        )

        controls = ttk.Frame(self, padding=(10, 3))
        controls.pack(side=tk.BOTTOM, fill=tk.X)
        self.controls = controls
        ttk.Checkbutton(controls, text="仅演练（不写入）",
                        variable=self.dry_run_var).pack(side=tk.LEFT, padx=(0, 6))
        self.verify_var = tk.BooleanVar(value=self.config.default_verify)
        ttk.Checkbutton(controls, text="写入校验",
                        variable=self.verify_var).pack(side=tk.LEFT, padx=(0, 8))
        self.apply_button = ttk.Button(controls, text="应用修改", style="Accent.TButton",
                                       command=self.apply_current_tab_edits)
        self.apply_button.pack(side=tk.LEFT, padx=2)
        self.write_button = ttk.Button(controls, text="写入存档", command=self.write_save)
        self.write_button.pack(side=tk.LEFT, padx=(4, 2))
        self.setplus_repair_button = ttk.Button(
            controls, text="一键补齐橙色套装+", style="AccentSmall.TButton",
            command=self.repair_missing_setplus)
        self.setplus_repair_button.pack(side=tk.LEFT, padx=(8, 2))
        self.scroll_name_repair_button = ttk.Button(
            controls, text="一键对齐绘卷名称", style="AccentSmall.TButton",
            command=self.repair_scroll_quality_names)
        self.scroll_name_repair_button.pack(side=tk.LEFT, padx=(4, 2))
        ttk.Button(controls, text="版本信息", style="Small.TButton",
                   command=self.show_version_info).pack(side=tk.RIGHT, padx=2)
        ttk.Label(controls, textvariable=self.version_var, style="Muted.TLabel",
                  width=34).pack(side=tk.RIGHT, padx=4)

        # 喜爱词条 / 槽位预设固定在滚动编辑区之外的下方；编辑内容由上方
        # 外层 Canvas 滚动，因此不需要先滚到底才能看到工具面板。
        self.library_host = ttk.Frame(self, style="CanvasBg.TFrame")
        self.library_host.pack(side=tk.BOTTOM, fill=tk.X, padx=6, pady=(1, 2))
        self.main_vscroll = ttk.Scrollbar(self, orient=tk.VERTICAL)
        self.main_vscroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.main_canvas = tk.Canvas(self, highlightthickness=0, borderwidth=0,
                                     bg=PALETTE["bg"], yscrollincrement=28,
                                     yscrollcommand=self.main_vscroll.set)
        self.main_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.main_vscroll.configure(command=self.main_canvas.yview)
        self.notebook = ttk.Notebook(self.main_canvas)
        self._main_window = self.main_canvas.create_window(
            (0, 0), window=self.notebook, anchor="nw")
        self.main_canvas.bind("<Configure>", self._on_main_canvas_resize)
        self.notebook.bind("<Configure>", lambda _event: self._sync_main_scroll())
        self.notebook.bind("<<NotebookTabChanged>>", self._on_main_tab_changed)
        self.bind_all("<MouseWheel>", self._on_main_mousewheel, add="+")
        self.accessory_tab = ttk.Frame(self.notebook, padding=(0, 0), style="CanvasBg.TFrame")
        self.soul_tab = ttk.Frame(self.notebook, padding=(0, 0), style="CanvasBg.TFrame")
        self.notebook.add(self.accessory_tab, text="饰品")
        self.notebook.add(self.soul_tab, text="魂核（魂之核）")
        for big, label in EQUIPMENT_TAB_KINDS:
            tab = EquipmentTab(self.notebook, self, big=big, title=label)
            if self.equipment_error or not self.equipment_item_db.is_loaded:
                tab.set_error(f"{label}页签只读：随包的物品/词条表不可用"
                              f"（{self.equipment_error or '未随包提供'}）")
            self.notebook.add(tab, text=label)
            self.equipment_tabs.append(tab)
        self.scroll_tab = ScrollTab(self.notebook, self)
        self.notebook.add(self.scroll_tab, text="绘卷")
        self.inventory_tab = InventoryTab(self.notebook, self)
        self.notebook.add(self.inventory_tab, text="仓库清理")
        self.codex_tab = CodexTab(self.notebook, self)
        self.notebook.add(self.codex_tab, text="图鉴")

        # ---------------- 饰品页：左记录卡 + 中七槽卡 + 右属性检查器 ----------------
        mid = ttk.Panedwindow(self.accessory_tab, orient=tk.HORIZONTAL)
        mid.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=8, pady=(6, 4))

        left_shell, left = _card(mid, padx=10, pady=8)
        ahead = ttk.Frame(left)
        ahead.pack(fill=tk.X)
        ttk.Label(ahead, text="饰品记录", style="CardTitle.TLabel").pack(side=tk.LEFT)
        ttk.Button(ahead, text="清除筛选", style="Small.TButton",
                   command=self.clear_filters).pack(side=tk.RIGHT)

        filter_grid = ttk.Frame(left)
        filter_grid.pack(fill=tk.X, pady=(6, 4))
        for col in (0, 1):
            filter_grid.columnconfigure(col, weight=1, uniform="aflt")
        # 保持原属性名与绑定；用 2 行网格防止下拉框挤爆横向宽度
        r0c0 = ttk.Frame(filter_grid); r0c0.grid(row=0, column=0, sticky="ew", padx=(0, 4), pady=2)
        r0c1 = ttk.Frame(filter_grid); r0c1.grid(row=0, column=1, sticky="ew", padx=(4, 0), pady=2)
        r1c0 = ttk.Frame(filter_grid); r1c0.grid(row=1, column=0, sticky="ew", padx=(0, 4), pady=2)
        ttk.Label(r0c0, text="筛选 种类:", style="Muted.TLabel").pack(side=tk.LEFT)
        self.kind_filter_var = tk.StringVar(value=self.ALL_FILTER)
        self.kind_filter_combo = ttk.Combobox(
            r0c0, state="readonly", width=8, textvariable=self.kind_filter_var,
            values=(self.ALL_FILTER,) + self.item_db.labels())
        self.kind_filter_combo.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(3, 0))
        ttk.Label(r0c1, text="恩宠/套装:", style="Muted.TLabel").pack(side=tk.LEFT)
        self.grace_filter_var = tk.StringVar(value=self.ALL_FILTER)
        self.grace_filter_combo = ttk.Combobox(
            r0c1, state="readonly", width=8, textvariable=self.grace_filter_var,
            values=(self.ALL_FILTER,) + tuple(entry.name for entry in self.grace_db.all()))
        self.grace_filter_combo.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(3, 0))
        ttk.Label(r1c0, text="武士/忍者:", style="Muted.TLabel").pack(side=tk.LEFT)
        self.school_filter_var = tk.StringVar(value=self.ALL_FILTER)
        self.school_filter_combo = ttk.Combobox(
            r1c0, state="readonly", width=8, textvariable=self.school_filter_var,
            values=(self.ALL_FILTER,) + self._school_filter_values())
        self.school_filter_combo.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(3, 0))
        self.school_filter_combo.bind("<<ComboboxSelected>>",
                                      lambda _event: self._refresh_accessory_tree())
        self.kind_filter_combo.bind("<<ComboboxSelected>>",
                                    lambda _event: self._refresh_accessory_tree())
        self.grace_filter_combo.bind("<<ComboboxSelected>>",
                                     lambda _event: self._refresh_accessory_tree())
        tree_wrap = ttk.Frame(left)
        tree_wrap.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self.tree = ttk.Treeview(
            tree_wrap, columns=("level", "plus", "rarity", "type"), show="tree headings",
            height=15,
        )
        tree_bar = ttk.Scrollbar(tree_wrap, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=tree_bar.set)
        tree_bar.pack(side=tk.RIGHT, fill=tk.Y)
        configure_rarity_tags(self.tree)
        self.tree.heading("#0", text="记录")
        self.tree.heading("level", text="等级")
        self.tree.heading("plus", text="+值")
        self.tree.heading("rarity", text="品质")
        self.tree.heading("type", text="种类（只读）")
        self.tree.column("#0", width=62, stretch=False, anchor=tk.W)
        self.tree.column("level", width=36, stretch=False, anchor=tk.CENTER)
        self.tree.column("plus", width=32, stretch=False, anchor=tk.CENTER)
        self.tree.column("rarity", width=56, stretch=False, anchor=tk.CENTER)
        self.tree.column("type", width=160, stretch=True, anchor=tk.W)
        self.tree.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda _event: self._on_accessory_selected())
        self.filter_status_var = tk.StringVar(
            value="筛选会级联：选了 种类 后，恩宠/套装 只列出该种类里出现过的；反之亦然")
        ttk.Label(left, textvariable=self.filter_status_var, style="Muted.TLabel",
                  wraplength=320, justify=tk.LEFT).pack(anchor=tk.W, fill=tk.X, pady=(4, 0))
        mid.add(left_shell, weight=1)

        right_scroll = ttk.Frame(mid)
        right = self._scrollable(right_scroll, width=900, expand_natural=True)
        work_row = tk.Frame(right, bg=PALETTE["bg"])
        work_row.pack(fill=tk.X)
        for _col in range(5):
            work_row.columnconfigure(_col, weight=1, uniform="wcols")

        slots_shell, slots_body = _card(work_row, padx=10, pady=6)
        slots_shell.grid(row=0, column=0, columnspan=3, sticky="nsew", padx=(0, 5))
        shead = ttk.Frame(slots_body)
        shead.pack(fill=tk.X)
        ttk.Label(shead, text="词条槽", style="CardTitle.TLabel").pack(side=tk.LEFT)

        note = ("说明：词条选择来自《仁王3词条装备库v2.21》饰品词条表，"
                  "非表内词条一律拒绝。选择词条会写入该词条的 ID 与标称数值；"
                  "标识(metadata) 位不会被改写，因为其在存档中的编码尚未核实。\n"
                  "同名固定词条（表里标着「(同名固定)」、存档标识第 9 字节带 0x40 位）"
                  "是该饰品固有的一部分，**禁止修改**——它随「种类」决定，"
                  "改种类时会自动同步。\n"
                  "每件饰品的最后一个词条通常是「恩宠」或「套装/专属套装」词条："
                  "恩宠（xxx的恩宠）可以用下面的【恩宠】栏改成另一个恩宠；"
                  "套装/专属套装（如 怨恨盖世）按规则不允许改动。\n"
                  "「种类」一栏由《仁王3词条装备库v2.21》物品总目录的饰品条目解析得到。"
                  f"等级可以改（上限 {limits.LEVEL_CAP}）；「+值」也可以改（字段 +0x0A，"
                  "已由游戏内实测确认：存档字节与物品卡显示的 +13/+18/+19 一致，"
                  f"合法范围 0..{MAX_RECORD_PLUS}，只写这一个字段）。")
        self._note_button(shead, note)
        ttk.Label(slots_body, text="下拉选择，或在任槽输入关键词只筛选本槽；小框改数值",
                  style="Muted.TLabel").pack(anchor=tk.W, pady=(1, 4))
        self.slot_frame = ttk.Frame(slots_body)
        self.slot_frame.pack(fill=tk.X)
        self.slot_combos: list[ttk.Combobox] = []
        self.slot_hint_labels: list[ttk.Label] = []
        self.slot_labels: list[tk.StringVar] = []
        self.slot_badge_vars: list[tk.StringVar] = []
        self.value_vars: list[tk.StringVar] = []
        self.value_entries: list[ttk.Entry] = []
        self._slot_detail_var = tk.StringVar(value="悬停或聚焦某一槽，可在此查看该槽完整状态提示。")
        for index in range(EFFECT_COUNT):
            box = _slot_box_parent(self.slot_frame, index)
            combo = ttk.Combobox(box, width=34, values=self.affix_db.labels())
            combo.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 8))
            combo.bind("<<ComboboxSelected>>",
                       lambda _event, slot=index: self._on_slot_picked(slot))
            combo.bind("<KeyRelease>",
                       lambda _event, slot=index: self._on_slot_typed(slot))
            combo.bind("<Return>",
                       lambda _event, slot=index: self._on_slot_return(slot))
            self.slot_combos.append(combo)
            self.slot_labels.append(tk.StringVar(value=""))
            badge_var = tk.StringVar(value="空槽")
            self.slot_badge_vars.append(badge_var)
            self.slot_labels[-1].trace_add(
                "write", lambda *_a, i=index, badge=badge_var: badge.set(
                    _slot_badge_text(self.slot_labels[i].get())))
            value_var = tk.StringVar(value="")
            entry = ttk.Entry(box, textvariable=value_var, width=7)
            entry.pack(side=tk.LEFT)
            self.value_vars.append(value_var)
            self.value_entries.append(entry)
            hint_label = _one_line(box, badge_var, width_px=120)
            hint_label.pack(side=tk.LEFT, padx=(8, 0))
            self.slot_hint_labels.append(hint_label)
            show_hint = lambda _e=None, i=index: self._slot_detail_var.set(
                f"槽{i + 1}：{self.slot_labels[i].get() or '可自由编辑的词条槽'}")
            for widget in (box, combo, hint_label):
                widget.bind("<Enter>", show_hint, add="+")
                widget.bind("<FocusIn>", show_hint, add="+")
        _one_line(slots_body, self._slot_detail_var, width_px=500).pack(fill=tk.X, pady=(2, 1))
        self.search_status_var = tk.StringVar(value=self._affix_search_hint())
        self.search_status_label = _one_line(slots_body, self.search_status_var,
                                            width_px=500, accent=True)
        self.search_status_label.pack(anchor=tk.W, fill=tk.X)
        self.search_status_label.bind(
            "<Enter>", lambda _e: self._slot_detail_var.set(self.search_status_var.get()), add="+")

        inspector = tk.Frame(work_row, bg=PALETTE["bg"])
        inspector.grid(row=0, column=3, columnspan=2, sticky="nsew", padx=(5, 0))
        sum_shell, sum_body = _card(inspector, padx=10, pady=6)
        sum_shell.pack(fill=tk.X, pady=(0, 6))
        self.item_var = tk.StringVar(
            value="选择一条饰品记录后，这里会显示它是什么饰品。")
        self.item_label = ttk.Label(sum_body, textvariable=self.item_var,
                                    foreground=PALETTE["accent"], font=(FONT_UI, 10, "bold"),
                                    wraplength=320, justify=tk.LEFT)
        self.item_label.pack(anchor=tk.W, fill=tk.X)

        stats_grid = tk.Frame(inspector, bg=PALETTE["bg"])
        stats_grid.pack(fill=tk.X, pady=(0, 6))
        for col in range(3):
            stats_grid.columnconfigure(col, weight=1, uniform="astat")

        self.level_frame = ttk.LabelFrame(stats_grid, text=f"等级（上限 {limits.LEVEL_CAP}）",
                                          padding=(5, 3))
        level_row = ttk.Frame(self.level_frame)
        level_row.pack(fill=tk.X)
        self.level_var = tk.StringVar(value="")
        self.level_entry = ttk.Entry(level_row, textvariable=self.level_var, width=6)
        self.level_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.level_button = ttk.Button(level_row, text="应用等级",
                                       command=self.apply_level_to_selection)
        self.level_button.pack(side=tk.LEFT, padx=2)
        self.level_status_var = tk.StringVar(
            value="选择一条饰品记录后，这里会显示它的等级是否可以修改。")
        self.level_status_label = ttk.Label(
            self.level_frame, text=f"上限 {limits.LEVEL_CAP}",
            style="Muted.TLabel", anchor=tk.W,
        )
        self.level_status_label.pack(fill=tk.X, pady=(2, 0))
        self._set_level_enabled(False)

        self.plus_frame = ttk.LabelFrame(
            stats_grid, text=f"+值（0..{MAX_RECORD_PLUS}）", padding=(5, 3))
        plus_row = ttk.Frame(self.plus_frame)
        plus_row.pack(fill=tk.X)
        self.plus_var = tk.StringVar(value="")
        self.plus_entry = ttk.Entry(plus_row, textvariable=self.plus_var, width=6)
        self.plus_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.plus_button = ttk.Button(plus_row, text="应用 +值",
                                      command=self.apply_plus_to_selection)
        self.plus_button.pack(side=tk.LEFT, padx=2)
        self.plus_status_var = tk.StringVar(
            value="选择一条饰品记录后，这里会显示它的 +值。")
        self.plus_status_label = ttk.Label(
            self.plus_frame, text=f"范围 0..{MAX_RECORD_PLUS}",
            style="Muted.TLabel", anchor=tk.W,
        )
        self.plus_status_label.pack(fill=tk.X, pady=(2, 0))
        self._set_plus_enabled(False)

        self.rarity_frame = ttk.LabelFrame(
            stats_grid, text=f"稀有度（0..{limits.rarity_cap('饰品')}）",
            padding=(5, 3))
        rarity_row = ttk.Frame(self.rarity_frame)
        rarity_row.pack(fill=tk.X)
        self.rarity_var = tk.StringVar(value="")
        self.rarity_entry = ttk.Entry(rarity_row, textvariable=self.rarity_var, width=6)
        self.rarity_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.rarity_button = ttk.Button(rarity_row, text="应用稀有度",
                                        command=self.apply_rarity_to_selection)
        self.rarity_button.pack(side=tk.LEFT, padx=2)
        self.rarity_status_var = tk.StringVar(
            value="选择一条饰品记录后，这里会显示它的稀有度。")
        self.rarity_status_label = ttk.Label(
            self.rarity_frame, text=f"品质 0..{limits.rarity_cap('饰品')}",
            style="Muted.TLabel", anchor=tk.W,
        )
        self.rarity_status_label.pack(fill=tk.X, pady=(2, 0))
        self._set_rarity_enabled(False)
        self.level_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 3))
        self.plus_frame.grid(row=0, column=1, sticky="nsew", padx=3)
        self.rarity_frame.grid(row=0, column=2, sticky="nsew", padx=(3, 0))

        self.kind_frame = ttk.LabelFrame(inspector, text="种类（同分类互换）", padding=(8, 5))
        self.kind_frame.pack(fill=tk.X)
        kind_row = ttk.Frame(self.kind_frame)
        kind_row.pack(fill=tk.X)
        self.kind_combo = ttk.Combobox(kind_row, state="readonly", width=24,
                                       values=self.item_db.labels())
        self.kind_combo.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))
        self.kind_button = ttk.Button(kind_row, text="应用种类", style="Small.TButton",
                                      command=self.apply_kind_to_selection)
        self.kind_button.pack(side=tk.LEFT, padx=2)
        self.kind_status_var = tk.StringVar(
            value="选择一条饰品记录后，这里会显示它能换成哪些同分类的种类。")
        self.kind_status_label = ttk.Label(
            self.kind_frame, textvariable=self.kind_status_var,
            style="Muted.TLabel", wraplength=300, justify=tk.LEFT,
        )
        self.kind_status_label.pack(anchor=tk.W, pady=(3, 0))
        self.kind_choices: dict[str, object] = {}
        self._set_kind_enabled(False)

        self.grace_frame = ttk.LabelFrame(right, text="恩宠（末位槽）", padding=(6, 4))
        grace_row = ttk.Frame(self.grace_frame)
        grace_row.pack(fill=tk.X)
        self.grace_combo = ttk.Combobox(grace_row, state="readonly", width=40,
                                        values=self.grace_db.labels())
        self.grace_combo.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=4)
        self.grace_button = ttk.Button(grace_row, text="应用恩宠",
                                       command=self.apply_grace_to_selection)
        self.grace_status_var = tk.StringVar(
            value="选择一条饰品记录后，这里会显示它的末位恩宠是否可改。")
        self.grace_status_label = ttk.Label(
            self.grace_frame, textvariable=self.grace_status_var,
            foreground="#666666", wraplength=520, justify=tk.LEFT,
        )
        self.grace_status_label.pack(anchor=tk.W, pady=(4, 0))
        self._set_grace_enabled(False)

        self.accessory_library_dock = ttk.Frame(self.library_host, style="CanvasBg.TFrame",
                                                padding=(8, 3, 8, 3))
        self.accessory_favorite_panel = FavoritePanel(
            self.accessory_library_dock, self, "饰品",
            entries_cb=lambda: [(e.effect_id, e.label) for e in self.affix_db.all()],
            current_cb=self._current_accessory_favorite, on_filter=self._on_accessory_favorite_filter)
        self.accessory_favorite_panel.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 6))
        self.accessory_preset_panel = PresetPanel(
            self.accessory_library_dock, self, get_view=self._selected_view,
            scope_for=lambda view: "accessory" if view is not None else None,
            apply_skip=self._accessory_preset_apply_skip,
            label_for=lambda eid: self.affix_db.describe(eid),
            apply_callback=self._apply_accessory_preset,
            author_scopes=("accessory",),
            entries_for_scope=self._accessory_preset_entries_for_scope,
            favorite_only_cb=lambda: self.accessory_favorite_panel.only_var.get())
        self.accessory_preset_panel.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(6, 0))
        mid.add(right_scroll, weight=3)
        _paned_left_ratio(mid, ratio=0.28, min_left=340, max_left=430)

        self.create_frame = ttk.LabelFrame(
            self.accessory_tab, text="无中生有（实验性：新建一件放进空槽）", padding=(10, 6))
        create_row = ttk.Frame(self.create_frame)
        create_row.pack(fill=tk.X)
        ttk.Label(create_row, text="种类:").pack(side=tk.LEFT)
        self.create_kind_combo = ttk.Combobox(create_row, state="readonly", width=30,
                                              values=self.item_db.labels())
        self.create_kind_combo.pack(side=tk.LEFT, padx=(4, 10), fill=tk.X, expand=True)
        ttk.Label(create_row, text="等级:").pack(side=tk.LEFT)
        self.create_level_var = tk.StringVar(value=str(MAX_ITEM_LEVEL))
        ttk.Entry(create_row, textvariable=self.create_level_var,
                  width=6).pack(side=tk.LEFT, padx=4)
        self.create_button = ttk.Button(create_row, text="新建到空槽", style="Small.TButton",
                                        command=self.create_item)
        self.create_button.pack(side=tk.LEFT, padx=4)
        self.create_status_var = tk.StringVar(
            value="用法：先选中一件同类饰品作为模板，再在右侧槽位里挑好词条，"
                  "然后在这里选种类并点「新建到空槽」。")
        ttk.Label(self.create_frame, textvariable=self.create_status_var,
                  style="Muted.TLabel", wraplength=1100,
                  justify=tk.LEFT).pack(anchor=tk.W, fill=tk.X, pady=(4, 0))

        ttk.Separator(self.accessory_tab, orient=tk.HORIZONTAL).pack(
            side=tk.TOP, fill=tk.X, padx=10, pady=(6, 0))
        self.create_frame.pack(side=tk.TOP, fill=tk.X, padx=10, pady=(6, 8))

        self._build_soul_tab()
        # Both editor columns exist now: let the wheel scroll whichever one the
        # pointer is over (the scrollbar works regardless).
        for canvas, inner in self.scroll_columns:
            self._bind_wheel_to_children(inner, canvas)
        self._register_library_docks()

    # ------------------------------------------------- 筛选 / 关键词 / 新建
    def clear_filters(self) -> None:
        """需求(3): drop every filter and show all accessories again."""
        self.kind_filter_var.set(self.ALL_FILTER)
        self.grace_filter_var.set(self.ALL_FILTER)
        self.school_filter_var.set(self.ALL_FILTER)
        self._refresh_accessory_tree()

    #: 「武士 / 忍者」在物品总目录里的类别是 武士饰品 / 忍者饰品。
    _SCHOOL_SUFFIX = "饰品"

    def _school_of(self, view: AccessoryView) -> str:
        """该记录属于武士还是忍者（取自物品总目录的类别）。"""
        entry = self.item_db.lookup(view.record_type)
        category = (getattr(entry, "category", "") or "") if entry is not None else ""
        return category.replace(self._SCHOOL_SUFFIX, "").strip()

    def _school_filter_values(self) -> tuple[str, ...]:
        """筛选下拉的取值：物品总目录里出现过的类别（武士 / 忍者 …）。"""
        values: list[str] = []
        for entry in self.item_db.all():
            label = (getattr(entry, "category", "") or "").replace(
                self._SCHOOL_SUFFIX, "").strip()
            if label and label not in values:
                values.append(label)
        return tuple(values)

    def _school_filter_passes(self, view: AccessoryView) -> bool:
        choice = self.school_filter_var.get()
        if choice in ("", self.ALL_FILTER):
            return True
        return self._school_of(view) == choice

    def _kind_filter_passes(self, view: AccessoryView) -> bool:
        choice = self.kind_filter_var.get()
        if choice in ("", self.ALL_FILTER):
            return True
        entry = self.item_choices.get(choice)
        return entry is not None and entry.item_id == view.record_type

    def _grace_filter_passes(self, view: AccessoryView) -> bool:
        choice = self.grace_filter_var.get()
        if choice in ("", self.ALL_FILTER):
            return True
        entry = self.grace_choices.get(choice)
        if entry is None:
            return False
        return any(effect.effect_id == entry.effect_id
                   for effect in view.occupied_effects)

    def _grace_slot_indexes(self, view) -> frozenset[int]:
        """Slots that really hold an 恩宠/套装 affix (id known to 词条总目录).

        :meth:`AccessoryView.grace_slots` can only say "a trailing slot outside the
        affix table", which also covers an unknown-but-ordinary affix such as 0x30fe.
        Those must stay editable in their own slot — the 恩宠/套装 table is what makes
        a slot a grace slot, so it is what decides here.
        """
        return frozenset(
            index for index in view.grace_slots(self.affix_db)
            if index < len(view.effects)
            and self.grace_db.describe(view.effects[index].effect_id)
        )

    def _cascade_filter_values(self) -> None:
        """需求(3): each filter offers only what the *other two* still allow.

        With 种类 = 八尺琼勾玉[武士] picked, the 恩宠/套装 list shrinks to the graces
        those records actually carry and 武士/忍者 shrinks to what is left (and every
        other pair behaves the same way), so a combination that cannot exist is not
        offered in the first place.  A current choice that is no longer
        offered is kept in the list and left selected, so an empty result is explained
        by the filter the user set instead of being silently reset.
        """
        if not hasattr(self, "kind_filter_combo") or not self.accessory_views:
            return
        kind_pool = [view for view in self.accessory_views
                     if self._grace_filter_passes(view)
                     and self._school_filter_passes(view)]
        grace_pool = [view for view in self.accessory_views
                      if self._kind_filter_passes(view)
                      and self._school_filter_passes(view)]
        school_pool = [view for view in self.accessory_views
                       if self._kind_filter_passes(view)
                       and self._grace_filter_passes(view)]
        kinds = {view.record_type for view in kind_pool}
        graces = {effect.effect_id for view in grace_pool
                  for effect in view.occupied_effects}
        kind_values = [self.ALL_FILTER] + [
            label for label, entry in self.item_choices.items() if entry.item_id in kinds]
        grace_values = [self.ALL_FILTER] + [
            name for name, entry in self.grace_choices.items()
            if entry.effect_id in graces]
        schools = {self._school_of(view) for view in school_pool}
        school_values = [self.ALL_FILTER] + [
            label for label in self._school_filter_values() if label in schools]
        choice = self.kind_filter_var.get()
        if choice and choice != self.ALL_FILTER and choice not in kind_values:
            kind_values.append(f"{choice}（当前无记录）")
        self.kind_filter_combo.configure(values=kind_values)
        choice = self.grace_filter_var.get()
        if choice and choice != self.ALL_FILTER and choice not in grace_values:
            grace_values.append(f"{choice}（当前无记录）")
        self.grace_filter_combo.configure(values=grace_values)
        choice = self.school_filter_var.get()
        if choice and choice != self.ALL_FILTER and choice not in school_values:
            school_values.append(f"{choice}（当前无记录）")
        self.school_filter_combo.configure(values=school_values)

    def _refresh_accessory_tree(self) -> None:
        """Re-fill the tree from ``self.accessory_views`` honouring the filters."""
        self.tree.delete(*self.tree.get_children())
        shown = [view for view in self.accessory_views
                 if self._kind_filter_passes(view) and self._grace_filter_passes(view)
                 and self._school_filter_passes(view)]
        self._cascade_filter_values()
        for view in shown:
            # 种类 = the item this record is, named from 物品总目录 when available
            # (display only).  Falls back to the raw id plus the catalog evidence.
            # The narrow browser column shows the complete item name only.
            # Catalog-hit evidence stays available in the selected summary.
            label = self._kind_text(view)
            self.tree.insert(
                "", "end", iid=str(view.slot_index),
                text=f"#{view.slot_index}",
                # Tk normalises a numeric-looking cell ("+5" comes back as "5"), so
                # the meaning rides on the column header and the cell is a plain number.
                values=(view.level, str(view.plus_value),
                        rarity_label(view.rarity, view.rarity_name), label),
                tags=rarity_tag(view.rarity),
            )
        total = len(self.accessory_views)
        if self.kind_filter_var.get() in ("", self.ALL_FILTER) and \
                self.grace_filter_var.get() in ("", self.ALL_FILTER):
            self.filter_status_var.set(f"共 {total} 件饰品（未筛选）")
        else:
            self.filter_status_var.set(f"筛选后 {len(shown)} / {total} 件饰品")

    def _kind_text(self, view: AccessoryView) -> str:
        """``八尺琼勾玉[武士]`` when the item table knows the id, else the id."""
        named = self.item_db.describe(view.record_type)
        return named or f"{view.kind_name} {view.record_type:#06x}"

    def _slot_choice(self, index: int):
        """The catalog entry behind one slot combo (``None`` for 空/未选)."""
        text = self._resolve_slot_text(index)
        if not text or text == EMPTY_LABEL:
            return None
        entry = self.affix_by_label.get(text)
        if entry is None:
            # Fixed slots show a suffixed label; they are never editable anyway.
            raise EditorError(f"槽{index + 1} 的词条不在当前词条库内，请重新选择")
        return entry

    def _fill_value_boxes(self, view, affix_db: AffixDb,
                          boxes: list[tk.StringVar]) -> None:
        """Put each slot's current 数值 in its box and say what the span is.

        需求(2): the box is pre-filled with what the save holds, and the slot label
        shows the legal span from the workbook, so an out-of-range value is visible
        before it is written (the engine refuses it anyway).
        """
        for index, effect in enumerate(view.effects):
            if index >= len(boxes):
                break
            if effect.is_empty:
                boxes[index].set("")
                continue
            boxes[index].set(str(effect.value))
            entry = affix_db.lookup(effect.effect_id)
            if entry is not None and not view.slot_is_fixed(index, affix_db):
                self.slot_labels[index].set(
                    f"数值={effect.value} 标识={effect.metadata:#010x} "
                    f"（可改区间 {entry.describe_value_range()}）")
        # 记录自带的槽位可能少于控件数（武器恒 5 槽、防具 4..6 槽）：尾部必须清空，
        # 否则会留下上一条记录的数值 —— 切记录时看起来就是"数值框没跟着换"。
        for index in range(len(view.effects), len(boxes)):
            boxes[index].set("")

    def _selected_accessory(self) -> AccessoryView | None:
        if self.selected_accessory is None:
            return None
        return next((view for view in self.accessory_views
                     if view.slot_index == self.selected_accessory), None)

    # ------------------------------------------------ 饰品的喜爱词条 / 预设
    def _accessory_favorite_entries(self) -> list[tuple[int, str]]:
        return [(entry.effect_id, entry.label) for entry in self.affix_db.all()]

    def _accessory_label_entries(self, keyword: str = ""):
        only = getattr(self, "accessory_favorite_panel", None)
        entries = self.affix_db.search(keyword) if keyword else self.affix_db.all()
        if only is not None and only.only_var.get():
            allowed = set(self.userdata.favorite_ids("饰品"))
            entries = [entry for entry in entries if entry.effect_id in allowed]
        return tuple(entries)

    def _current_accessory_favorite(self):
        active = getattr(self, "_active_accessory_slot", None)
        if active is not None and 0 <= active < len(self.slot_combos):
            entry = self.affix_by_label.get(self.slot_combos[active].get())
            if entry is not None:
                return entry
        for combo in self.slot_combos:
            entry = self.affix_by_label.get(combo.get())
            if entry is not None:
                return entry
        return None

    def _on_accessory_favorite_filter(self) -> None:
        if self.selected_accessory is not None and self._selected_view() is not None:
            self._on_accessory_selected()
        self.accessory_preset_panel.refresh_editor_constraints()

    def _accessory_preset_entries_for_scope(self, scope: str) -> list[tuple[int, str]]:
        if scope != "accessory":
            return []
        entries = [(entry.effect_id, entry.label) for entry in self.affix_db.all()
                   if not entry.is_fixed]
        only = getattr(self, "accessory_favorite_panel", None)
        if only is not None and only.only_var.get():
            allowed = set(self.userdata.favorite_ids("饰品"))
            entries = [(effect_id, label) for effect_id, label in entries
                       if effect_id in allowed]
        return entries

    def _accessory_preset_save_skip(self, view) -> set[int]:
        skip = set(view.fixed_slots(self.affix_db, grace_db=self.grace_db))
        skip |= {index for index, effect in enumerate(view.effects)
                 if is_set_slot(effect.effect_id, self.grace_db)}
        for index, effect in enumerate(view.effects):
            if effect.is_empty or self.affix_db.lookup(effect.effect_id) is None:
                skip.add(index)
        return skip

    def _accessory_preset_apply_skip(self, view) -> set[int]:
        return set(view.fixed_slots(self.affix_db, grace_db=self.grace_db)) | {
            index for index, effect in enumerate(view.effects)
            if is_set_slot(effect.effect_id, self.grace_db)}

    def _apply_accessory_preset(self, view, scope: str, preset, edits) -> str:
        """只把预设填入饰品的词条槽，不直接改内存；由【应用修改】统一应用。"""
        prepared: list[dict[str, int]] = []
        skipped_locked: list[int] = []
        for edit in edits:
            index = edit["slot_index"]
            if (index >= len(self.slot_combos)
                    or "disabled" in str(self.slot_combos[index].state())):
                skipped_locked.append(index)
                continue
            entry = self.affix_db.lookup(edit["effect_id"])
            if entry is None:
                raise EditorError(f"预设槽{edit['slot_index'] + 1} 的词条 {edit['effect_id']:#010x} "
                                  "不在饰品词条表，已拒绝整份预设")
            prepared.append(dict(edit, record_index=view.slot_index, value=entry.value))
        if not prepared:
            raise EditorError("预设设置的槽位在当前饰品上都不可写（固定或未解锁的空槽），未套用")
        known_ids = accessory_catalog_ids(self.affix_db)
        rarity_after = self._planned_accessory_rarity(view)
        plan_edits(
            self.decrypted, prepared, grace_db=self.grace_db, affix_db=self.affix_db,
            known_ids=known_ids, layout=self.layout, rarity_after=rarity_after)
        target = view.slot_index
        for edit in prepared:
            index = edit["slot_index"]
            entry = self.affix_db.lookup(edit["effect_id"])
            self.slot_combos[index].set(entry.label)
            self._on_slot_picked(index)
        kept = sorted({e["slot_index"] + 1 for e in prepared})
        skipped = sorted(i + 1 for i in self._accessory_preset_apply_skip(view))
        message = (f"已把预设「{preset.name}」填入饰品 #{target} 的词条槽 {kept}"
                   f"（仅填入控件，待应用；尚未修改内存）。目标固定/锁定槽 {skipped or '无'} 已跳过"
                   "（按原槽号对应，不前移）。请核对后点【应用修改】。")
        if skipped_locked:
            extra = sorted(set(skipped_locked) - set(self._accessory_preset_apply_skip(view)))
            if extra:
                message += f" 未解锁/不可写的空槽 {[i + 1 for i in extra]} 也已跳过。"
        self._status(message)
        return message

    def _affix_search_hint(self) -> str:
        return (f"可选 {len(self._accessory_label_entries())} 条饰品词条；"
                "输入关键词只缩小该槽的下拉列表。")

    def _filter_slot(self, index: int, keyword: str) -> int:
        """Point **one** slot's dropdown at the matches; return how many there are.

        This is deliberately per slot: the old 搜索词条 rewrote every slot's
        ``values`` in one go, and a ``readonly`` ttk.Combobox silently blanks its
        display when the current value leaves ``values`` — which is exactly how an
        already-chosen affix (or a 固定 slot's suffixed label) vanished from the
        boxes until the record was re-selected.
        """
        combo = self.slot_combos[index]
        keyword = keyword.strip()
        if not keyword:
            entries = self._accessory_label_entries()
            combo.configure(values=(EMPTY_LABEL,) + tuple(entry.label for entry in entries))
            return len(entries)
        matches = self._accessory_label_entries(keyword)
        combo.configure(values=(EMPTY_LABEL,)
                        + tuple(entry.label for entry in matches))
        return len(matches)

    def _on_slot_typed(self, index: int) -> None:
        """Live, slot-local keyword filter: 需求(4) without touching other slots."""
        self._active_accessory_slot = index
        typed = self.slot_combos[index].get()
        if typed in self.affix_by_label or typed == EMPTY_LABEL:
            return  # an exact pick from the list: leave the list alone
        count = self._filter_slot(index, typed)
        if not typed.strip():
            self.search_status_var.set(self._affix_search_hint())
        elif count:
            self.search_status_var.set(
                f"槽{index + 1}: 「{typed.strip()}」匹配 {count} 条，"
                "展开该槽的下拉列表选择（其它槽不受影响）")
        else:
            self.search_status_var.set(
                f"槽{index + 1}: 「{typed.strip()}」没有匹配到任何词条 —— "
                "换个更短的关键词，或直接写词条 id（如 0x0b32）")

    def _on_slot_return(self, index: int) -> None:
        """Enter takes the match when the typed keyword is unambiguous."""
        self._active_accessory_slot = index
        typed = self.slot_combos[index].get().strip()
        if not typed or typed == EMPTY_LABEL or typed in self.affix_by_label:
            return
        matches = self._accessory_label_entries(typed)
        if len(matches) == 1:
            self.slot_combos[index].set(matches[0].label)
            self._on_slot_picked(index)
            self.slot_combos[index].configure(values=tuple(e.label for e in self._accessory_label_entries()))
            self.search_status_var.set(
                f"槽{index + 1}: 已选中 {matches[0].label}")
        elif matches:
            self._filter_slot(index, typed)
            self.search_status_var.set(
                f"槽{index + 1}: 「{typed}」匹配 {len(matches)} 条，"
                "请从该槽的下拉列表里选一条")
        else:
            self._filter_slot(index, typed)
            self.search_status_var.set(
                f"槽{index + 1}: 「{typed}」没有匹配到任何词条")

    def _reset_affix_lists(self) -> None:
        """Every slot gets the full catalog back (called when a record is picked)."""
        labels = (EMPTY_LABEL,) + tuple(entry.label for entry in self._accessory_label_entries())
        for combo in self.slot_combos:
            combo.configure(values=labels)
        self.search_status_var.set(self._affix_search_hint())

    @staticmethod
    def _entry_from_id_text(text: str, db):
        """Resolve a typed id like the CLI does: ``0x646b``, ``646b`` or ``25707``."""
        for base in (16, 10):
            try:
                value = int(text, base)
            except ValueError:
                continue
            entry = db.lookup(value)
            if entry is not None:
                return entry
        return None

    def _resolve_slot_text(self, index: int) -> str:
        """The slot's text, resolved to a shipped label when it is unambiguous."""
        if "disabled" in self.slot_combos[index].state():
            return ""  # a disabled box only ever shows a 固定 slot: nothing to edit
        typed = self.slot_combos[index].get().strip()
        if not typed or typed == EMPTY_LABEL or typed in self.affix_by_label:
            return typed
        if is_grace_slot_replaceable(_grace_id_from_text(typed), self.grace_db):
            return typed  # 恩宠槽里的另一个恩宠由 apply_grace_to_selection 处理
        matches = self._accessory_label_entries(typed)
        if len(matches) == 1:
            self.slot_combos[index].set(matches[0].label)
            return matches[0].label
        by_id = self._entry_from_id_text(typed, self.affix_db)
        if by_id is not None:
            self.slot_combos[index].set(by_id.label)
            return by_id.label
        raise EditorError(
            f"槽{index + 1} 的文本不是词条表里的词条：{typed!r}"
            f"（关键词匹配 {len(matches)} 条，请从该槽下拉列表里选一条）")

    def _slot_value(self, index: int):
        """The 数值 the user typed for one slot, or ``None`` to use the catalog's."""
        text = self.value_vars[index].get().strip()
        if not text:
            return None
        try:
            return int(text, 10)
        except ValueError as error:
            raise EditorError(
                f"槽{index + 1} 的数值必须是整数，实际 {text!r}") from error

    def create_item(self) -> None:
        """需求(5): create a new item from the slots' current choices."""
        if self.decrypted is None:
            messagebox.showwarning("提示", "请先读取存档")
            return
        chosen = self.create_kind_combo.get()
        item = self.item_choices.get(chosen)
        if item is None:
            messagebox.showwarning("提示", "请先选择要新建的种类")
            return
        try:
            level = int(self.create_level_var.get().strip(), 10)
        except ValueError:
            messagebox.showwarning("提示", "等级必须是整数")
            return
        effects = []
        try:
            for index in range(EFFECT_COUNT):
                entry = self._slot_choice(index)
                if entry is None:
                    continue
                edit: dict[str, int] = {"slot_index": index,
                                        "effect_id": entry.effect_id}
                value = self._slot_value(index)
                if value is not None:
                    edit["value"] = value
                effects.append(edit)
        except EditorError as error:
            messagebox.showwarning("提示", str(error))
            return
        template = self._selected_accessory()
        if template is None or template.record_type != item.item_id:
            messagebox.showwarning(
                "提示",
                f"新建 {item.label} 前，请先在左侧选中一件**同种类**的饰品作为模板：\n"
                "新物品的固定词条与逐件字段必须从同种类的真实样本复制，"
                "本工具不会凭空猜这些字节。")
            return
        if not messagebox.askokcancel(
            "确认新建",
            f"用模板 #{template.slot_index} 新建一件 {item.label}（Lv{level}）"
            "放进第一个空槽？\n\n"
            "· 固定词条按模板带入，不能在这里改动；\n"
            "· 普通词条按你在右侧选好的内容写入，数值必须在词条区间内；\n"
            "· 背包已满时会拒绝；写入前会自动备份。",
            icon="warning",
        ):
            return
        try:
            report = find_free_slots(self.decrypted, layout=self.layout)
            plan = plan_creation(
                self.decrypted, record_type=item.item_id, level=level,
                effects=effects, affix_db=self.affix_db, item_db=self.item_db,
                known_ids=self.known_ids, layout=self.layout,
            )
            self.decrypted = apply_creations(self.decrypted, [plan])
        except EditorError as error:
            self.create_status_var.set(str(error))
            messagebox.showerror("无法新建", str(error))
            return
        self.create_status_var.set(
            f"{plan.describe(self.item_db)}（新建前空位 {report.free_count} 个）")
        self._status(f"已新建 {plan.describe(self.item_db)}（尚未写入存档）")
        self._refresh_after_edit(plan.slot_index)

    def _build_soul_tab(self) -> None:
        """魂核页签：左记录卡 + 中七槽卡 + 右等级/品质/种类检查器（右侧无内部滚动条）。"""
        mid = ttk.Panedwindow(self.soul_tab, orient=tk.HORIZONTAL)
        mid.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=8, pady=(6, 4))

        left_shell, left = _card(mid, padx=10, pady=8)
        shead_l = ttk.Frame(left)
        shead_l.pack(fill=tk.X)
        ttk.Label(shead_l, text="魂核记录", style="CardTitle.TLabel").pack(side=tk.LEFT)
        ttk.Button(shead_l, text="清除筛选", style="Small.TButton",
                   command=self.clear_soul_filter).pack(side=tk.RIGHT)
        soul_filter = ttk.Frame(left)
        soul_filter.pack(fill=tk.X, pady=(6, 4))
        ttk.Label(soul_filter, text="筛选 种类:", style="Muted.TLabel").pack(side=tk.LEFT)
        self.soul_kind_filter_var = tk.StringVar(value=ALL_FILTER)
        self.soul_kind_filter_combo = ttk.Combobox(
            soul_filter, state="readonly", width=16, textvariable=self.soul_kind_filter_var,
            values=(ALL_FILTER,) + self.soul_item_db.labels())
        self.soul_kind_filter_combo.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 0))
        self.soul_kind_filter_combo.bind("<<ComboboxSelected>>",
                                         lambda _event: self._refresh_soul_tree())
        self.soul_filter_status_var = tk.StringVar(value="")
        ttk.Label(left, textvariable=self.soul_filter_status_var, style="Muted.TLabel",
                  wraplength=320, justify=tk.LEFT).pack(anchor=tk.W, fill=tk.X, pady=(2, 0))
        tree_wrap = ttk.Frame(left)
        tree_wrap.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self.soul_tree = ttk.Treeview(
            tree_wrap, columns=("level", "rarity", "type"), show="tree headings",
            height=15,
        )
        tree_bar = ttk.Scrollbar(tree_wrap, orient=tk.VERTICAL, command=self.soul_tree.yview)
        self.soul_tree.configure(yscrollcommand=tree_bar.set)
        tree_bar.pack(side=tk.RIGHT, fill=tk.Y)
        configure_rarity_tags(self.soul_tree)
        self.soul_tree.heading("#0", text="记录")
        self.soul_tree.heading("level", text="等级")
        self.soul_tree.heading("rarity", text="品质")
        self.soul_tree.heading("type", text="种类")
        self.soul_tree.column("#0", width=70, stretch=False, anchor=tk.CENTER)
        self.soul_tree.column("level", width=44, stretch=False, anchor=tk.CENTER)
        self.soul_tree.column("rarity", width=64, stretch=False, anchor=tk.CENTER)
        self.soul_tree.column("type", width=150, stretch=True, anchor=tk.W)
        self.soul_tree.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self.soul_tree.bind("<<TreeviewSelect>>",
                            lambda _event: self._on_soul_selected())
        mid.add(left_shell, weight=1)

        right_scroll = ttk.Frame(mid)
        right = self._scrollable(right_scroll, width=900, expand_natural=True)
        work_row = tk.Frame(right, bg=PALETTE["bg"])
        work_row.pack(fill=tk.X)
        for _col in range(5):
            work_row.columnconfigure(_col, weight=1, uniform="wcols")

        slots_shell, slots_body = _card(work_row, padx=10, pady=6)
        slots_shell.grid(row=0, column=0, columnspan=3, sticky="nsew", padx=(0, 5))
        shead = ttk.Frame(slots_body)
        shead.pack(fill=tk.X)
        ttk.Label(shead, text="魂核词条槽", style="CardTitle.TLabel").pack(side=tk.LEFT)
        soul_note = ("魂核词条来自魂核专用词条表；同名固定词条不可修改，改种类时按新种类的真实样本自动同步。"
                     "魂核没有恩宠/套装词条；空槽遵循「品质 +1 新开最高槽才可写」规则。"
                     "输入关键词只缩小当前槽的下拉列表。")
        self._note_button(shead, soul_note)
        ttk.Label(slots_body, text="下拉选择，或在任槽输入关键词只筛选本槽；小框改数值",
                  style="Muted.TLabel").pack(anchor=tk.W, pady=(1, 4))
        self.soul_slot_frame = ttk.Frame(slots_body)
        self.soul_slot_frame.pack(fill=tk.X)
        self.soul_slot_combos: list[ttk.Combobox] = []
        self.soul_slot_labels: list[tk.StringVar] = []
        self.soul_slot_badge_vars: list[tk.StringVar] = []
        self.soul_value_vars: list[tk.StringVar] = []
        self.soul_value_entries: list[ttk.Entry] = []
        self.soul_choices = {entry.label: entry for entry in self.soul_db.all()}
        self.soul_item_choices = {entry.label: entry
                                  for entry in self.soul_item_db.all()}
        for index in range(EFFECT_COUNT):
            box = _slot_box_parent(self.soul_slot_frame, index)
            combo = ttk.Combobox(box, width=34, values=self.soul_db.labels())
            combo.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 8))
            combo.bind("<<ComboboxSelected>>",
                       lambda _event, slot=index: self._on_soul_slot_picked(slot))
            combo.bind("<KeyRelease>",
                       lambda _event, slot=index: self._on_soul_slot_typed(slot))
            combo.bind("<Return>",
                       lambda _event, slot=index: self._on_soul_slot_return(slot))
            self.soul_slot_combos.append(combo)
            self.soul_slot_labels.append(tk.StringVar(value=""))
            soul_badge = tk.StringVar(value="空槽")
            self.soul_slot_badge_vars.append(soul_badge)
            self.soul_slot_labels[-1].trace_add(
                "write", lambda *_a, i=index, badge=soul_badge: badge.set(
                    _slot_badge_text(self.soul_slot_labels[i].get())))
            value_var = tk.StringVar(value="")
            soul_entry = ttk.Entry(box, textvariable=value_var, width=7)
            soul_entry.pack(side=tk.LEFT)
            self.soul_value_entries.append(soul_entry)
            self.soul_value_vars.append(value_var)
            hint_label = _one_line(box, soul_badge, width_px=120)
            hint_label.pack(side=tk.LEFT, padx=(8, 0))
        self.soul_search_status_var = tk.StringVar(value=self._soul_search_hint())
        self.soul_search_status_label = _one_line(
            slots_body, self.soul_search_status_var, width_px=500, accent=True)
        self.soul_search_status_label.pack(anchor=tk.W, fill=tk.X, pady=(4, 0))

        inspector = tk.Frame(work_row, bg=PALETTE["bg"])
        inspector.grid(row=0, column=3, columnspan=2, sticky="nsew", padx=(5, 0))

        stats_grid = tk.Frame(inspector, bg=PALETTE["bg"])
        stats_grid.pack(fill=tk.X, pady=(0, 6))
        for col in range(2):
            stats_grid.columnconfigure(col, weight=1, uniform="sstat")
        self.soul_level_frame = ttk.LabelFrame(stats_grid, text=f"魂核等级（上限 {limits.LEVEL_CAP}）",
                                               padding=(6, 4))
        level_row = ttk.Frame(self.soul_level_frame)
        level_row.pack(fill=tk.X)
        self.soul_level_var = tk.StringVar(value="")
        self.soul_level_entry = ttk.Entry(level_row, textvariable=self.soul_level_var,
                                          width=7)
        self.soul_level_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.soul_level_button = ttk.Button(level_row, text="应用魂核等级",
                                            command=self.apply_soul_level_to_selection)
        self.soul_level_button.pack(side=tk.LEFT, padx=2)
        self.soul_level_status_var = tk.StringVar(
            value="选择一条魂核记录后，这里会显示它的等级是否可以修改。")
        self.soul_level_caption_label = ttk.Label(self.soul_level_frame, text=f"上限 {limits.LEVEL_CAP}",
                                                style="Muted.TLabel", anchor=tk.W)
        self.soul_level_caption_label.pack(fill=tk.X, pady=(3, 0))

        self.soul_rarity_frame = ttk.LabelFrame(
            stats_grid, text=f"魂核稀有度（0..{limits.rarity_cap('魂核')}）", padding=(6, 4))
        rarity_row = ttk.Frame(self.soul_rarity_frame)
        rarity_row.pack(fill=tk.X)
        self.soul_rarity_var = tk.StringVar(value="")
        self.soul_rarity_entry = ttk.Entry(rarity_row, textvariable=self.soul_rarity_var,
                                           width=7)
        self.soul_rarity_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.soul_rarity_button = ttk.Button(rarity_row, text="应用魂核稀有度",
                                             command=self.apply_soul_rarity_to_selection)
        self.soul_rarity_button.pack(side=tk.LEFT, padx=2)
        self.soul_rarity_status_var = tk.StringVar(
            value="选择一条魂核记录后，这里会显示它的稀有度。")
        self.soul_rarity_caption_label = ttk.Label(self.soul_rarity_frame, text=f"品质 0..{limits.rarity_cap('魂核')}",
                                                 style="Muted.TLabel", anchor=tk.W)
        self.soul_rarity_caption_label.pack(fill=tk.X, pady=(3, 0))
        self.soul_level_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 4))
        self.soul_rarity_frame.grid(row=0, column=1, sticky="nsew", padx=(4, 0))
        self._set_soul_rarity_enabled(False)

        kind_frame = ttk.LabelFrame(inspector, text="魂核种类（同分类互换）", padding=(8, 5))
        self.soul_kind_frame = kind_frame
        kind_frame.pack(fill=tk.X, pady=(0, 6))
        kind_row = ttk.Frame(kind_frame)
        kind_row.pack(fill=tk.X)
        self.soul_kind_combo = ttk.Combobox(kind_row, state="readonly", width=24,
                                            values=self.soul_item_db.labels())
        self.soul_kind_combo.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))
        self.soul_kind_button = ttk.Button(kind_row, text="应用魂核种类", style="Small.TButton",
                                           command=self.apply_soul_kind_to_selection)
        self.soul_kind_button.pack(side=tk.LEFT, padx=2)
        self.soul_kind_status_var = tk.StringVar(
            value="选择一条魂核记录后，这里会显示它能换成哪些同类魂核。")
        ttk.Label(kind_frame, textvariable=self.soul_kind_status_var,
                  style="Muted.TLabel", wraplength=300,
                  justify=tk.LEFT).pack(anchor=tk.W, pady=(3, 0))
        self.soul_kind_choices: dict[str, object] = {}
        self.soul_by_label = {entry.label: entry for entry in self.soul_db.all()}

        act_shell, act_body = _card(inspector, padx=10, pady=6)
        act_shell.pack(fill=tk.X)
        ttk.Button(act_body, text="应用魂核词条", style="Accent.TButton",
                   command=self.apply_soul_edits_to_selection).pack(fill=tk.X)

        self.soul_library_dock = ttk.Frame(self.library_host, style="CanvasBg.TFrame",
                                           padding=(8, 3, 8, 3))
        self.soul_favorite_panel = FavoritePanel(
            self.soul_library_dock, self, "魂核",
            entries_cb=lambda: [(e.effect_id, e.label) for e in self.soul_db.all()],
            current_cb=self._current_soul_favorite, on_filter=self._on_soul_favorite_filter)
        self.soul_favorite_panel.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 6))
        self.soul_preset_panel = PresetPanel(
            self.soul_library_dock, self, get_view=self._selected_soul,
            scope_for=lambda view: "soul" if view is not None else None,
            apply_skip=self._soul_preset_apply_skip,
            label_for=lambda eid: self.soul_db.describe(eid),
            apply_callback=self._apply_soul_preset,
            author_scopes=("soul",),
            entries_for_scope=self._soul_preset_entries_for_scope,
            favorite_only_cb=lambda: self.soul_favorite_panel.only_var.get())
        self.soul_preset_panel.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(6, 0))

        mid.add(right_scroll, weight=3)
        _paned_left_ratio(mid, ratio=0.28, min_left=340, max_left=430)
        soul_create = ttk.LabelFrame(
            self.soul_tab, text="无中生有（实验性：新建一个魂核放进空槽）", padding=(10, 6))
        soul_create_row = ttk.Frame(soul_create)
        soul_create_row.pack(fill=tk.X)
        ttk.Label(soul_create_row, text="种类:").pack(side=tk.LEFT)
        self.create_soul_combo = ttk.Combobox(
            soul_create_row, state="readonly", width=28,
            values=self.soul_item_db.labels())
        self.create_soul_combo.pack(side=tk.LEFT, padx=(4, 10), fill=tk.X, expand=True)
        ttk.Label(soul_create_row, text="等级:").pack(side=tk.LEFT)
        self.create_soul_level_var = tk.StringVar(value=str(MAX_ITEM_LEVEL))
        ttk.Entry(soul_create_row, textvariable=self.create_soul_level_var,
                  width=6).pack(side=tk.LEFT, padx=4)
        ttk.Button(soul_create_row, text="新建到空槽", style="Small.TButton",
                   command=self.create_soul_core).pack(side=tk.LEFT, padx=4)
        self.create_soul_status_var = tk.StringVar(
            value="用法：先选中一个同类魂核作为模板，再挑好右侧词条，然后在这里新建。")
        ttk.Label(soul_create, textvariable=self.create_soul_status_var,
                  style="Muted.TLabel", wraplength=1100,
                  justify=tk.LEFT).pack(anchor=tk.W, fill=tk.X, pady=(4, 0))
        ttk.Separator(self.soul_tab, orient=tk.HORIZONTAL).pack(
            side=tk.TOP, fill=tk.X, padx=10, pady=(6, 0))
        soul_create.pack(side=tk.TOP, fill=tk.X, padx=10, pady=(6, 8))
        self._set_soul_controls(False)
        if self.soul_db_error:
            self.soul_kind_status_var.set(
                f"魂核词条库不可用：{self.soul_db_error}（本页只读）")

    def _apply_soul_slot_states(self) -> None:
        """数值框按「是不是固定词条槽」逐个决定：固定的不能填（词条与数值都不能改）。"""
        view = self._selected_soul()
        for index, entry in enumerate(self.soul_value_entries):
            fixed = view is not None and view.slot_is_fixed(index, self.soul_db)
            entry.state(["disabled"] if fixed else ["!disabled"])

    def _set_soul_controls(self, enabled: bool) -> None:
        state = ["!disabled"] if enabled else ["disabled"]
        if enabled:
            # 不能无脑启用：固定词条槽的数值框必须保持禁用，否则用户能填却改不了。
            self._apply_soul_slot_states()
        else:
            for entry in self.soul_value_entries:
                entry.state(state)
            # 没选记录：稀有度框清空并置灰，**不留上一条的值**。
            self.soul_rarity_var.set("")
            self.soul_rarity_status_var.set(
                "选择一条魂核记录后，这里会显示它的稀有度。")
            self._set_soul_rarity_enabled(False)
        self.soul_level_entry.state(state)
        self.soul_level_button.state(state)
        self.soul_kind_combo.state(["!disabled", "readonly"] if enabled
                                   else ["disabled"])
        self.soul_kind_button.state(state)
        self.create_button.state(state)
        self.create_soul_combo.state(["!disabled", "readonly"] if enabled
                                     else ["disabled"])

    def _populate_soul_cores(self) -> None:
        """Fill the 魂核 tree from the same loaded save bytes."""
        self.soul_tree.delete(*self.soul_tree.get_children())
        self.soul_views = []
        if self.decrypted is None or not len(self.soul_db) or \
                not self.soul_item_db.is_loaded:
            for index in range(EFFECT_COUNT):
                self.soul_slot_combos[index].set("")
                self.soul_slot_labels[index].set("")
                self.soul_value_vars[index].set("")
                self.soul_value_entries[index].state(["disabled"])
            return
        known_ids = soul_catalog_ids(self.soul_db)
        try:
            layout = inspect_layout(self.decrypted, known_ids=known_ids)
        except RecordError:
            return
        self.soul_layout = layout
        self.soul_known_ids = known_ids
        views = list_soul_cores(self.decrypted, soul_db=self.soul_db,
                                 soul_item_db=self.soul_item_db, layout=layout,
                                 known_ids=known_ids)
        self.soul_views = list(views)
        self._refresh_soul_tree()

    def _refresh_soul_tree(self) -> None:
        """需求(3): the 魂核 tree honours its 种类 filter."""
        self.soul_tree.delete(*self.soul_tree.get_children())
        choice = self.soul_kind_filter_var.get()
        chosen = self.soul_item_choices.get(choice)
        shown = [view for view in self.soul_views
                 if not view.unidentified
                 and (chosen is None or view.record_type == chosen.item_id)]
        for view in shown:
            self.soul_tree.insert(
                "", tk.END, iid=str(view.slot_index), text=f"#{view.slot_index}",
                values=(f"Lv{view.level}",
                        rarity_label(view.rarity, view.rarity_name),
                        view.describe_item(self.soul_item_db)),
                tags=rarity_tag(view.rarity),
            )
        total = sum(1 for view in self.soul_views if not view.unidentified)
        if chosen is None:
            self.soul_filter_status_var.set(f"共 {total} 个魂核（未筛选）")
        else:
            self.soul_filter_status_var.set(f"筛选后 {len(shown)} / {total} 个魂核")

    def clear_soul_filter(self) -> None:
        self.soul_kind_filter_var.set(ALL_FILTER)
        self._refresh_soul_tree()

    # ------------------------------------------------ 魂核的喜爱词条 / 预设
    def _soul_label_entries(self, keyword: str = ""):
        only = getattr(self, "soul_favorite_panel", None)
        entries = self.soul_db.search(keyword) if keyword else self.soul_db.all()
        if only is not None and only.only_var.get():
            allowed = set(self.userdata.favorite_ids("魂核"))
            entries = [entry for entry in entries if entry.effect_id in allowed]
        return tuple(entries)

    def _current_soul_favorite(self):
        active = getattr(self, "_active_soul_slot", None)
        if active is not None and 0 <= active < len(self.soul_slot_combos):
            entry = self.soul_by_label.get(self.soul_slot_combos[active].get())
            if entry is not None:
                return entry
        for combo in self.soul_slot_combos:
            entry = self.soul_by_label.get(combo.get())
            if entry is not None:
                return entry
        return None

    def _on_soul_favorite_filter(self) -> None:
        if self.selected_soul is not None and self._selected_soul() is not None:
            self._on_soul_selected()
        self.soul_preset_panel.refresh_editor_constraints()

    def _soul_preset_entries_for_scope(self, scope: str) -> list[tuple[int, str]]:
        if scope != "soul":
            return []
        entries = [(entry.effect_id, entry.label) for entry in self.soul_db.all()
                   if not entry.is_fixed]
        only = getattr(self, "soul_favorite_panel", None)
        if only is not None and only.only_var.get():
            allowed = set(self.userdata.favorite_ids("魂核"))
            entries = [(effect_id, label) for effect_id, label in entries
                       if effect_id in allowed]
        return entries

    def _soul_preset_save_skip(self, view) -> set[int]:
        skip = set(view.fixed_slots(self.soul_db))
        for index, effect in enumerate(view.effects):
            if effect.is_empty or self.soul_db.lookup(effect.effect_id) is None:
                skip.add(index)
        return skip

    def _soul_preset_apply_skip(self, view) -> set[int]:
        return set(view.fixed_slots(self.soul_db))

    def _apply_soul_preset(self, view, scope: str, preset, edits) -> str:
        """只把预设填入魂核的词条槽，不直接改内存；由【应用修改】统一应用。"""
        prepared: list[dict[str, int]] = []
        skipped_locked: list[int] = []
        for edit in edits:
            index = edit["slot_index"]
            if (index >= len(self.soul_slot_combos)
                    or "disabled" in str(self.soul_slot_combos[index].state())):
                skipped_locked.append(index)
                continue
            entry = self.soul_db.lookup(edit["effect_id"])
            if entry is None:
                raise EditorError(f"预设槽{edit['slot_index'] + 1} 的词条 {edit['effect_id']:#010x} "
                                  "不在魂核词条表，已拒绝整份预设")
            prepared.append(dict(edit, record_index=view.slot_index, value=entry.value))
        if not prepared:
            raise EditorError("预设设置的槽位在当前魂核上都不可写（固定或未解锁的空槽），未套用")
        target = view.slot_index
        plan_soul_edits(
            self.decrypted, prepared, soul_db=self.soul_db, soul_item_db=self.soul_item_db,
            known_ids=self.soul_known_ids, layout=self.soul_layout,
            rarity_after=self._planned_soul_rarity(view))
        for edit in prepared:
            index = edit["slot_index"]
            entry = self.soul_db.lookup(edit["effect_id"])
            self.soul_slot_combos[index].set(entry.label)
            self._on_soul_slot_picked(index)
        kept = sorted({e["slot_index"] + 1 for e in prepared})
        skipped = sorted(i + 1 for i in self._soul_preset_apply_skip(view))
        message = (f"已把预设「{preset.name}」填入魂核 #{target} 的词条槽 {kept}"
                   f"（仅填入控件，待应用；尚未修改内存）。目标固定槽 {skipped or '无'} 已跳过"
                   "（按原槽号对应，不前移）。请核对后点【应用修改】。")
        if skipped_locked:
            extra = sorted(set(skipped_locked) - set(self._soul_preset_apply_skip(view)))
            if extra:
                message += f" 未解锁/不可写的空槽 {[i + 1 for i in extra]} 也已跳过。"
        self._status(message)
        return message

    def _soul_search_hint(self) -> str:
        return (f"可选 {len(self._soul_label_entries())} 条魂核词条；"
                "输入关键词只缩小该槽的下拉列表。")

    def _filter_soul_slot(self, index: int, keyword: str) -> int:
        """Per-slot filter for 魂核 (same reasoning as :meth:`_filter_slot`)."""
        combo = self.soul_slot_combos[index]
        keyword = keyword.strip()
        if not keyword:
            entries = self._soul_label_entries()
            combo.configure(values=(EMPTY_LABEL,) + tuple(entry.label for entry in entries))
            return len(entries)
        matches = self._soul_label_entries(keyword)
        combo.configure(values=(EMPTY_LABEL,)
                        + tuple(entry.label for entry in matches))
        return len(matches)

    def _on_soul_slot_typed(self, index: int) -> None:
        self._active_soul_slot = index
        typed = self.soul_slot_combos[index].get()
        if typed in self.soul_by_label or typed == EMPTY_LABEL:
            return
        count = self._filter_soul_slot(index, typed)
        if not typed.strip():
            self.soul_search_status_var.set(self._soul_search_hint())
        elif count:
            self.soul_search_status_var.set(
                f"槽{index + 1}: 「{typed.strip()}」匹配 {count} 条魂核词条，"
                "展开该槽的下拉列表选择（其它槽不受影响）")
        else:
            self.soul_search_status_var.set(
                f"槽{index + 1}: 「{typed.strip()}」没有匹配到任何魂核词条 —— "
                "换个更短的关键词，或直接写词条 id")

    def _on_soul_slot_return(self, index: int) -> None:
        typed = self.soul_slot_combos[index].get().strip()
        if not typed or typed == EMPTY_LABEL or typed in self.soul_by_label:
            return
        matches = self._soul_label_entries(typed)
        if len(matches) == 1:
            self.soul_slot_combos[index].set(matches[0].label)
            self._on_soul_slot_picked(index)
            self.soul_slot_combos[index].configure(
                values=tuple(entry.label for entry in self._soul_label_entries()))
            self.soul_search_status_var.set(
                f"槽{index + 1}: 已选中 {matches[0].label}")
        elif matches:
            self._filter_soul_slot(index, typed)
            self.soul_search_status_var.set(
                f"槽{index + 1}: 「{typed}」匹配 {len(matches)} 条，"
                "请从该槽的下拉列表里选一条")
        else:
            self._filter_soul_slot(index, typed)
            self.soul_search_status_var.set(
                f"槽{index + 1}: 「{typed}」没有匹配到任何魂核词条")

    def _reset_soul_lists(self) -> None:
        labels = (EMPTY_LABEL,) + tuple(entry.label for entry in self._soul_label_entries())
        for combo in self.soul_slot_combos:
            combo.configure(values=labels)
        self.soul_search_status_var.set(self._soul_search_hint())

    def _resolve_soul_slot_text(self, index: int) -> str:
        if "disabled" in self.soul_slot_combos[index].state():
            return ""
        typed = self.soul_slot_combos[index].get().strip()
        if not typed or typed == EMPTY_LABEL or typed in self.soul_by_label:
            return typed
        matches = self._soul_label_entries(typed)
        if len(matches) == 1:
            self.soul_slot_combos[index].set(matches[0].label)
            return matches[0].label
        by_id = self._entry_from_id_text(typed, self.soul_db)
        if by_id is not None:
            self.soul_slot_combos[index].set(by_id.label)
            return by_id.label
        raise EditorError(
            f"槽{index + 1} 的文本不是魂核词条库里的词条：{typed!r}"
            f"（关键词匹配 {len(matches)} 条，请从该槽下拉列表里选一条）")

    def _soul_slot_choice(self, index: int):
        text = self._resolve_soul_slot_text(index)
        if not text or text == EMPTY_LABEL:
            return None
        entry = self.soul_by_label.get(text)
        if entry is None:
            raise EditorError(f"槽{index + 1} 的词条不在魂核词条库内，请重新选择")
        return entry

    def create_soul_core(self) -> None:
        """需求(5) for 魂核: create a new core from the current selections."""
        if self.decrypted is None:
            messagebox.showwarning("提示", "请先读取存档")
            return
        chosen = self.soul_item_choices.get(self.create_soul_combo.get())
        if chosen is None:
            messagebox.showwarning("提示", "请先选择要新建的魂核种类")
            return
        try:
            level = int(self.create_soul_level_var.get().strip(), 10)
        except ValueError:
            messagebox.showwarning("提示", "等级必须是整数")
            return
        view = self._selected_soul()
        if view is None or view.record_type != chosen.item_id:
            messagebox.showwarning(
                "提示",
                f"新建 {chosen.label} 前，请先在左侧选中一个**同种类**魂核作为模板："
                "固定词条与逐件字段必须从真实样本复制。")
            return
        effects = []
        try:
            for index in range(EFFECT_COUNT):
                entry = self._soul_slot_choice(index)
                if entry is None:
                    continue
                edit: dict[str, int] = {"slot_index": index,
                                        "effect_id": entry.effect_id}
                text = self.soul_value_vars[index].get().strip()
                if text:
                    edit["value"] = int(text, 10)
                effects.append(edit)
        except (EditorError, ValueError) as error:
            messagebox.showwarning("提示", f"魂核词条/数值有误：{error}")
            return
        if not messagebox.askokcancel(
            "确认新建魂核",
            f"用模板 #{view.slot_index} 新建一个 {chosen.label}（Lv{level}）"
            "放进第一个空槽？\n\n"
            "· 固定词条按模板带入，不能在这里改动；\n"
            "· 数值必须在魂核词条区间内；背包已满时会拒绝；写入前会自动备份。",
            icon="warning",
        ):
            return
        try:
            report = find_free_slots(self.decrypted, layout=self.soul_layout)
            plan = plan_creation(
                self.decrypted, record_type=chosen.item_id, level=level,
                effects=effects, affix_db=self.soul_db,
                item_db=self.soul_item_db, known_ids=self.soul_known_ids,
                layout=self.soul_layout, soul=True,
            )
            self.decrypted = apply_creations(self.decrypted, [plan])
        except EditorError as error:
            self.create_soul_status_var.set(str(error))
            messagebox.showerror("无法新建", str(error))
            return
        self.create_soul_status_var.set(
            f"{plan.describe(self.soul_item_db)}（新建前空位 {report.free_count} 个）")
        self._status(f"已新建 {plan.describe(self.soul_item_db)}（尚未写入存档）")
        self._refresh_after_edit(plan.slot_index)

    def _selected_soul(self) -> SoulCoreView | None:
        if self.selected_soul is None:
            return None
        for view in self.soul_views:
            if view.slot_index == self.selected_soul:
                return view
        return None

    def _on_soul_selected(self) -> None:
        selection = self.soul_tree.selection()
        if not selection:
            return
        self.selected_soul = int(selection[0])
        view = self._selected_soul()
        if view is None:
            return
        self._reset_soul_lists()
        self._fill_value_boxes(view, self.soul_db, self.soul_value_vars)
        for index, effect in enumerate(view.effects):
            self.soul_value_entries[index].state(["!disabled"])
            if effect.is_empty:
                # 空槽位在当前周目不可修改（见 limits.EMPTY_SLOT_EDITABLE）。
                self.soul_slot_combos[index].set(EMPTY_LABEL)
                apply_empty_slot_state(self.soul_slot_combos[index],
                                       self.soul_slot_labels[index],
                                       self.soul_value_entries[index],
                                       self.soul_value_vars[index])
                continue
            entry = self.soul_db.lookup(effect.effect_id)
            label = entry.label if entry else f"{effect.effect_id:#06x} (非表内词条)"
            if view.slot_is_fixed(index, self.soul_db):
                self.soul_slot_combos[index].set(f"{label}（固定，不可修改）")
                self.soul_slot_combos[index].state(["disabled"])
                self.soul_value_vars[index].set(str(effect.value))
                self.soul_value_entries[index].state(["disabled"])
                self.soul_slot_labels[index].set(
                    f"数值={effect.value} 标识={effect.metadata:#010x}"
                    " ← 固定词条，词条与数值都不能改")
                continue
            self.soul_slot_combos[index].set(label)
            self.soul_slot_labels[index].set(
                f"数值={effect.value} 标识={effect.metadata:#010x}")
            self.soul_slot_combos[index].state(["!disabled"])
            # 数值框能不能改跟着槽里这条词条走（唯一取值 → 只显示）。
            self.soul_value_entries[index].state(
                ["!disabled"] if affix_value_editable(entry) else ["disabled"])
        self.soul_level_var.set(str(view.level))
        self.soul_level_status_var.set(
            f"当前 Lv{view.level}（范围 1..{limits.level_cap(None, self.progression)}）。"
            "只改等级字段，词条数值不随等级变化；请谨慎修改并进游戏确认。"
        )
        self._refresh_soul_rarity_state(view)
        allowed = view.level_mirror == view.level
        self.soul_level_entry.state(["!disabled"] if allowed else ["disabled"])
        self.soul_level_button.state(["!disabled"] if allowed else ["disabled"])
        samples = collect_kind_samples(self.decrypted, affix_db=self.soul_db,
                                        known_ids=self.soul_known_ids,
                                        layout=self.soul_layout)
        choices = []
        for entry in self.soul_item_db.all():
            if entry.item_id == view.record_type:
                continue
            sample = samples.get(entry.item_id)
            if sample is None or sample.ambiguous:
                continue
            choices.append(entry)
        self.soul_kind_choices = {entry.label: entry for entry in choices}
        self.soul_kind_combo.configure(values=tuple(self.soul_kind_choices))
        self.soul_kind_combo.set("")
        self.soul_kind_status_var.set(
            f"当前 {view.describe_item(self.soul_item_db)}；"
            f"存档里可换的同类魂核 {len(choices)} 个（只列出已有实例、"
            "固定词条唯一可复制的种类）。")
        self._set_soul_controls(True)
        self.soul_kind_combo.state(["!disabled", "readonly"] if choices
                                   else ["disabled"])
        self.soul_kind_button.state(["!disabled"] if choices else ["disabled"])
        self._refresh_opened_soul_slots(view)
        self.soul_preset_panel.refresh_choices(view)

    def _planned_soul_rarity(self, view: SoulCoreView) -> int | None:
        try:
            value = int(self.soul_rarity_var.get().strip(), 10)
        except (TypeError, ValueError):
            return None
        return value if value != view.rarity else None

    def _on_soul_rarity_changed(self, *_args) -> None:
        if self.selected_soul is None:
            return
        view = self._selected_soul()
        if view is not None:
            self._refresh_opened_soul_slots(view)

    def _refresh_opened_soul_slots(self, view: SoulCoreView) -> None:
        """魂核提升品质 +1 后只开放新开的最高空槽（R4 即下标 4）。"""
        opened = opened_empty_slot_index(
            view, rarity_after=self._planned_soul_rarity(view),
            profile=self.progression, big="魂核")
        for index, effect in enumerate(view.effects):
            if effect.is_empty and index < len(self.soul_slot_combos):
                apply_empty_slot_state(
                    self.soul_slot_combos[index], self.soul_slot_labels[index],
                    self.soul_value_entries[index], self.soul_value_vars[index],
                    allow_empty=index == opened)

    def _soul_edit_for(self, index: int, view: SoulCoreView) -> dict[str, int] | None:
        """Build the pending 魂核 edit for one slot (``None`` when unchanged)."""
        try:
            text = self._resolve_soul_slot_text(index)
        except EditorError as error:
            raise UiEditError(str(error)) from error
        current = view.effects[index]
        if text == EMPTY_LABEL:
            if current.is_empty:
                return None
            return {"slot_index": index, "effect_id": EMPTY_EFFECT_ID,
                    "value": 0, "metadata": 0}
        entry = self.soul_choices.get(text)
        if entry is None:
            return None
        wanted = entry.value
        text_value = self.soul_value_vars[index].get().strip()
        if text_value:
            try:
                wanted = int(text_value, 10)
            except ValueError as error:
                raise EditorError(
                    f"槽{index + 1} 的数值必须是整数，实际 {text_value!r}") from error
        if entry.effect_id == current.effect_id and wanted == current.value:
            return None
        return {"slot_index": index, "effect_id": entry.effect_id,
                "value": wanted, "metadata": current.metadata}

    def apply_soul_edits_to_selection(self) -> None:
        if self.decrypted is None:
            messagebox.showwarning("提示", MSG_NEED_DATA)
            return
        view = self._selected_soul()
        if view is None:
            messagebox.showwarning("提示", MSG_NEED_SELECTION)
            return
        edits = []
        for index in range(EFFECT_COUNT):
            if view.slot_is_fixed(index, self.soul_db):
                continue  # 固定词条: see _current_edits
            try:
                edit = self._soul_edit_for(index, view)
            except Exception as error:  # noqa: BLE001 - surfaced through the GUI
                messagebox.showwarning("提示", str(error))
                return
            if edit is not None:
                edits.append(dict(edit, record_index=view.slot_index))
        if not edits:
            messagebox.showwarning("提示", "当前没有检测到改动")
            return
        target = view.slot_index
        rarity_after = self._planned_soul_rarity(view)
        try:
            self.decrypted = apply_soul_edits(
                self.decrypted, tuple(edits), soul_db=self.soul_db,
                soul_item_db=self.soul_item_db, known_ids=self.soul_known_ids,
                layout=self.soul_layout, rarity_after=rarity_after)
        except Exception as error:  # noqa: BLE001 - surfaced through the GUI
            messagebox.showerror("错误", str(error))
            return
        self._refresh_after_edit(target)

    def apply_soul_level_to_selection(self) -> None:
        if self.decrypted is None:
            messagebox.showwarning("提示", MSG_NEED_DATA)
            return
        view = self._selected_soul()
        if view is None:
            messagebox.showwarning("提示", MSG_NEED_SELECTION)
            return
        try:
            level = int(self.soul_level_var.get().strip(), 10)
        except ValueError:
            messagebox.showwarning("提示", f"等级必须是整数：{self.soul_level_var.get()!r}")
            return
        target = view.slot_index
        if not messagebox.askokcancel(
            "确认修改魂核等级",
            f"把魂核记录 #{target} 的等级改成 {level}？\n\n"
            "· 只写入等级字段（+0x06/+0x08），词条数值不会被改写；\n"
            "· 请谨慎修改：改完请进游戏确认显示与属性是否正常；\n"
            "· 存档写入前会自动备份。",
            icon="warning",
        ):
            return
        try:
            plan = plan_level_edit(self.decrypted, target, level,
                                    affix_db=self.soul_db,
                                    known_ids=self.soul_known_ids,
                                    layout=self.soul_layout)
            self.decrypted = apply_level_edits(self.decrypted, [plan])
        except Exception as error:  # noqa: BLE001 - surfaced through the GUI
            messagebox.showerror("错误", str(error))
            return
        self._refresh_after_edit(target)

    # -- 魂核稀有度 ---------------------------------------------------------
    def _set_soul_rarity_enabled(self, enabled: bool) -> None:
        state = ["!disabled"] if enabled else ["disabled"]
        self.soul_rarity_entry.state(state)
        self.soul_rarity_button.state(state)

    def _refresh_soul_rarity_state(self, view: SoulCoreView) -> None:
        """Enable the 稀有度 row for the selected 魂核 and show its value/range.

        每次选中一条魂核都会调到这里，值和范围都重设 —— 上一条的值不会残留。
        """
        cap = self.rarity_cap_for_record(view.record_type)
        color = rarity_color_of(view.rarity)
        colored = f"（{color}）" if color else ""
        if cap is None:
            self.soul_rarity_var.set("")
            self.soul_rarity_status_var.set(
                f"不可改：魂核记录 #{view.slot_index} 的种类 {view.record_type:#06x} "
                "不在物品总目录（data/equipment_items.json）里，无法确定稀有度上限。")
            self._set_soul_rarity_enabled(False)
            return
        self.soul_rarity_var.set(str(view.rarity))
        self.soul_rarity_status_var.set(
            f"当前 {view.rarity}{colored}（{view.rarity_name}）。范围 0..{cap}"
            f"（魂核上限）；颜色对照 {RARITY_COLOR_HINT}；"
            f"{limits.describe_origin(self.progression)}")
        self._set_soul_rarity_enabled(True)

    def apply_soul_rarity_to_selection(self) -> None:
        """Change the selected 魂核's 稀有度 (memory only; 写入存档 commits)."""
        if self.decrypted is None:
            messagebox.showwarning("提示", MSG_NEED_DATA)
            return
        view = self._selected_soul()
        if view is None:
            messagebox.showwarning("提示", MSG_NEED_SELECTION)
            return
        text = self.soul_rarity_var.get().strip()
        try:
            rarity = int(text, 10)
        except ValueError:
            messagebox.showwarning("提示", f"稀有度必须是整数：{text!r}")
            return
        target = view.slot_index
        cap = self.rarity_cap_for_record(view.record_type)
        cap_text = "（这条记录的种类不在物品总目录里，引擎会拒绝）" if cap is None \
            else f"0..{cap}"
        if not messagebox.askokcancel(
            "确认修改魂核稀有度",
            f"把魂核记录 #{target} 的稀有度改成 {rarity}？\n\n"
            "· 只写入品质字段（+0x30 的低 4 位；写成 0 时才顺带清 +0x31 的低 4 位），"
            "词条、等级、标识都不动；\n"
            f"· 合法范围 {cap_text}（魂核上限比其它大类低）；\n"
            f"· 颜色对照 {RARITY_COLOR_HINT}；橙色（5）是否可达以当前存档上限为准；\n"
            "· 存档写入前会自动备份。",
            icon="warning",
        ):
            return
        try:
            plan = plan_rarity_edit(self.decrypted, target, rarity,
                                    affix_db=self.soul_db,
                                    known_ids=self.soul_known_ids,
                                    layout=self.soul_layout)
            self.decrypted = apply_rarity_edits(self.decrypted, [plan])
        except Exception as error:  # noqa: BLE001 - surfaced through the GUI
            messagebox.showerror("错误", str(error))
            return
        self._refresh_after_edit(target)

    def apply_soul_kind_to_selection(self) -> None:
        if self.decrypted is None:
            messagebox.showwarning("提示", MSG_NEED_DATA)
            return
        view = self._selected_soul()
        if view is None:
            messagebox.showwarning("提示", MSG_NEED_SELECTION)
            return
        chosen = self.soul_kind_choices.get(self.soul_kind_combo.get())
        if chosen is None:
            messagebox.showwarning("提示", "请先选择要换成的魂核种类")
            return
        target = view.slot_index
        if not messagebox.askokcancel(
            "确认改魂核种类",
            f"把魂核记录 #{target} 换成 {chosen.label}？\n\n"
            "· 只允许同分类（魂核 ↔ 魂核）互换；\n"
            "· 该魂核的固定词条会从本存档里同种类的真实样本复制；\n"
            "· 普通词条保持原样；改完请进游戏确认；写入前会自动备份。",
            icon="warning",
        ):
            return
        try:
            plan = plan_kind_swap(self.decrypted, target, chosen.item_id,
                                  affix_db=self.soul_db,
                                  item_db=self.soul_item_db,
                                  known_ids=self.soul_known_ids,
                                  layout=self.soul_layout)
            self.decrypted = apply_kind_swaps(self.decrypted, [plan])
        except Exception as error:  # noqa: BLE001 - surfaced through the GUI
            messagebox.showerror("错误", str(error))
            return
        self._refresh_after_edit(target)

    def _refresh_after_edit(self, target: int) -> None:
        """Reload both tabs from the patched memory image, keeping the selection."""
        known_ids = accessory_catalog_ids(self.affix_db)
        layout = inspect_layout(self.decrypted, known_ids=known_ids)
        self._populate_accessories(
            (self.decrypted,
             list_accessories(self.decrypted, layout=layout, known_ids=known_ids),
             self.checksum_ok, layout),
            keep_selection=True,
        )
        self._populate_soul_cores()
        if self.soul_tree.exists(str(target)):
            self.soul_tree.selection_set(str(target))
            self.selected_soul = target
            self._on_soul_selected()
        self._status(f"记录 #{target} 的修改已应用到内存数据（尚未写入存档）")

    # ------------------------------------------------------------- version

    @staticmethod
    def _version_short() -> str:
        """The footer's one-line identity; the 版本信息 dialog has the details."""
        info = version_info()
        built = info.built_at if info.built_at != UNKNOWN else "源码运行"
        if built != "源码运行":
            # 控制行空间有限：只显示到分钟；完整 ISO 时间/时区仍在“版本信息”弹窗。
            built = built.replace("T", " ")[:16]
        return (f"v{info.version} · commit {info.commit}{info.dirty_suffix}"
                f" · 构建 {built} · Python {info.python_version}")

    @staticmethod
    def _version_text() -> str:
        """Four required facts: commit tail, program folder, build time, language.

        ``来源`` is the folder the running copy sits in — never the build machine's
        path (that one is only recorded in ``BUILD-INFO.txt``).
        """
        info = version_info()
        built = info.built_at if info.built_at != UNKNOWN else "未构建（源码运行）"
        return (
            f"版本 v{info.version} · commit {info.commit}{info.dirty_suffix}\n"
            f"来源 {paths.application_root()}\n"
            f"加密组件 {info.crypto_exe}\n"
            f"构建时间 {built} · 语言 {info.language}"
        )

    def show_version_info(self) -> None:
        info = version_info()
        details = [version_banner(info), ""]
        if info.commit_full not in ("", UNKNOWN):
            details.append(f"完整 commit: {info.commit_full}")
        details.append(f"分支       : {info.branch}")
        if info.crypto_exe_sha256 not in ("", UNKNOWN):
            details.append(f"组件 SHA-256: {info.crypto_exe_sha256}")
        details.append(f"信息来源   : {info.source}")
        details.append("")
        details.append(f"程序目录   : {resource_root()}")
        details.append(f"配置文件   : {self.config.source or paths.default_config_path()}")
        details.append(f"备份目录   : {self.state_root}")
        if self._backend_note:
            details.append(f"加密后端   : {self._backend_note}")
        report = last_report()
        if report is not None:
            details.append(f"随附文件   : {report.summary()}")
        messagebox.showinfo("版本信息", "\n".join(details))

    # ------------------------------------------------------------- helpers

    def _status_read_summary(self, suffix: str = "") -> None:
        """读取后的总结：数量来自**真实列举结果**，并指向正确的页签。

        以前这里写「另有 N 条武器/防具/绘卷记录未列出，见上方的【魂核】页签」——
        武器/防具早已有自己的页签，指到魂核页签是错的，所以按实际统计重写。
        """
        counts: list[str] = []
        accessories = len(self.accessory_views)
        if accessories:
            counts.append(f"{accessories} 件饰品")
        for tab in getattr(self, "equipment_tabs", []):
            listed = len(getattr(tab, "views", ()) or ())
            if listed:
                counts.append(f"{listed} 条{tab.big}")
        souls = len([view for view in self.soul_views if not view.unidentified])
        if souls:
            counts.append(f"{souls} 个魂核")
        scrolls = len(getattr(getattr(self, "scroll_tab", None), "views", ()) or ())
        if scrolls:
            counts.append(f"绘卷 {scrolls} 张")
        head = "已读取 " + ("、".join(counts) if counts else "没有可列出的记录")
        hints = ["武器/防具见上方【武器】【防具】页签"]
        if accessories:
            hints.append("饰品见【饰品】页签")
        if souls:
            hints.append("魂核见【魂核（魂之核）】页签")
        if scrolls:
            hints.append("绘卷见【绘卷】页签")
        self._status(f"{head}{suffix} · " + "；".join(hints))

    def _status(self, text: str) -> None:
        self.status_var.set(text)

    def _poll_game_status(self) -> None:
        """Refresh the game-process line, off the UI thread and rate-limited.

        The check spawns ``tasklist``, so it must not run on the UI thread, and it
        must not touch the status line (that one reports the user's own actions).
        """
        now = time.monotonic()
        if now - self._game_status_at >= GAME_STATUS_INTERVAL_MS / 1000:
            self._game_status_at = now
            self._run_background(self._check_game_status)
        self.after(GAME_STATUS_INTERVAL_MS, self._poll_game_status)

    def _check_game_status(self) -> tuple[str, tuple[str, ...]]:
        return "game_status", tuple(running_game_processes())

    def _show_game_status(self, running: object) -> None:
        names = tuple(str(name) for name in running) if running else ()
        if names:
            self.game_status_var.set(GAME_STATUS_RUNNING.format(names="、".join(names)))
            self.game_status_label.configure(foreground="#b03030")
            if not self.title_screen_check.winfo_manager():
                self.title_screen_check.pack(side=tk.BOTTOM, fill=tk.X, padx=8,
                                             before=self.controls)
        else:
            self.game_status_var.set(GAME_STATUS_CLOSED)
            self.game_status_label.configure(foreground="#1a7f37")
            if self.title_screen_check.winfo_manager():
                self.title_screen_check.pack_forget()

    def _run_background(self, function, *args) -> None:
        """Run ``function`` off the UI thread and deliver its result to the queue."""
        def runner() -> None:
            try:
                self.worker_queue.put(("ok", function(*args)))
            except Exception as error:  # noqa: BLE001 - surfaced through the GUI
                self.worker_queue.put(("error", error))

        threading.Thread(target=runner, daemon=True).start()

    def _run_worker(self, function, *args) -> None:
        self._run_background(function, *args)
        self._status("处理中…")

    def _poll_worker(self) -> None:
        try:
            while True:
                kind, payload = self.worker_queue.get_nowait()
                if kind == "ok":
                    self._on_worker_ok(payload)
                else:
                    self._on_worker_error(payload)
        except queue.Empty:
            pass
        self.after(80, self._poll_worker)

    def _on_worker_ok(self, payload: object) -> None:
        if not isinstance(payload, tuple) or not payload:
            return
        tag, value = payload[0], payload[1] if len(payload) > 1 else None
        if tag == "saves":
            self._populate_saves(value)
        elif tag == "accessories":
            self._populate_accessories(value)
        elif tag == "accessories_failed":
            self._report_no_layout(value)
        elif tag == "written" and isinstance(value, dict):
            # 写入成功：基线推进到刚写出去的内容。
            self.baseline = self.decrypted
            # The acknowledgement is spent: the next write must confirm again.
            self.title_screen_var.set(False)
            self._status(f"已写入，SHA-256 {value.get('new_sha256', '')}")
            messagebox.showinfo("完成", "修改已写入存档。\n请在游戏中重新加载存档查看效果。")
        elif tag == "dry_run" and isinstance(value, dict):
            self._status(DRY_RUN_STATUS)
            messagebox.showinfo(
                "仅演练（未写入）",
                DRY_RUN_RESULT + "\n\n"
                f"校验和 {value.get('checksum_before')} -> {value.get('checksum_after')}",
            )
        elif tag == "backup" and isinstance(value, str):
            self._status(f"备份完成：{value}")
            messagebox.showinfo("备份完成", f"已备份到：\n{value}")
        elif tag == "restored" and isinstance(value, dict):
            self._status(f"已恢复备份，SHA-256 {value.get('new_sha256', '')}")
            matches = value.get("matches_original_save")
            note = ""
            if matches is True:
                note = "\n\n校验：与备份时记录的原文件 SHA-256 完全一致。"
            elif matches is False:
                note = ("\n\n注意：与备份时记录的原文件 SHA-256 不一致"
                        "（可能仅存档尾 8 字节不同）。")
            messagebox.showinfo(
                "恢复完成",
                f"已用备份覆盖存档：\n{value.get('restored_from')}\n\n"
                f"恢复前的存档已另存到：\n{value.get('safety_backup_dir')}"
                + note + "\n\n请在游戏中加载该存档确认。",
            )
            self._invalidate_loaded_save()
            self.title_screen_var.set(False)
        elif tag == "restore_dry_run" and isinstance(value, dict):
            self._status("恢复演练：未写入任何文件")
            messagebox.showinfo(
                "恢复演练（未写入）",
                RESTORE_DRY_RUN_RESULT + "\n\n"
                f"将恢复自：{value.get('restored_from')}",
            )
        elif tag == "game_status":
            self._show_game_status(value)

    def _invalidate_loaded_save(self) -> None:
        """The file changed underneath us: force a re-read before any write."""
        self.decrypted = None
        self.progression = limits.LEGACY
        self.accessory_views = []
        self.other_views = []
        for tab in getattr(self, "equipment_tabs", []):
            tab.populate(())
        self.layout = None
        self.known_ids = frozenset()
        self.selected_accessory = None
        self.checksum_ok = False
        self.tree.delete(*self.tree.get_children())
        for combo in self.slot_combos:
            combo.set("")
        for label in self.slot_labels:
            label.set("")

    def _on_worker_error(self, error: Exception) -> None:
        self._status("操作失败")
        messagebox.showerror("错误", str(error))

    # ------------------------------------------------------------- actions

    # ------------------------------------------------ 稀有度上限（界面显示）
    def rarity_cap_for_record(self, record_type: int) -> int | None:
        """这条记录所属大类的稀有度上限；**查不到返回 ``None``**（表外 id）。

        与引擎同一口径（:func:`editor.plan_rarity_edit`）：大类来自**统一物品总目录**
        ``data/equipment_items.json``，上限来自 ``limits.RARITY_CAP_BY_BIG``。
        ``None`` = 表外 id，界面据此置灰并说明原因 —— 引擎也会拒绝它，绝不猜数字。
        """
        item = self.equipment_item_db.lookup(record_type)
        if item is None or not item.big:
            return None
        return limits.rarity_cap(item.big, self.progression)

    def _refresh_progression_widgets(self) -> None:
        """把已读取存档的上限写进各页签的标题与默认新建等级。"""
        profile = self.progression
        level_cap = limits.level_cap(None, profile)
        for owner, big in ((self, "饰品"),):
            for name, text in (
                ("level_frame", f"等级（上限 {level_cap}）"),
                ("plus_frame", f"+值（0..{limits.plus_cap(big, profile)}）"),
                ("rarity_frame", f"稀有度（0..{limits.rarity_cap(big, profile)}）"),
                ("soul_level_frame", f"魂核等级（上限 {level_cap}）"),
                ("soul_rarity_frame", f"魂核稀有度（0..{limits.rarity_cap('魂核', profile)}）"),
            ):
                widget = getattr(owner, name, None)
                if widget is not None:
                    widget.configure(text=text)
        for name in ("create_level_var", "create_soul_level_var"):
            var = getattr(self, name, None)
            if var is not None:
                var.set(str(level_cap))
        for tab in getattr(self, "equipment_tabs", []):
            tab.apply_progression(profile)

    def refresh_saves(self) -> None:
        self._run_worker(self._load_saves)

    def _load_saves(self) -> tuple[str, tuple[SaveDescriptor, ...]]:
        """Scan the configured save root (an instance method: it reads config)."""
        return "saves", discover_saves(self.config.resolved_save_root())

    def _populate_saves(self, saves: object) -> None:
        self.saves = list(saves) if saves else []
        self.save_combo["values"] = [save.display for save in self.saves]
        if self.saves:
            self.save_combo.current(0)
            self.selected_save = self.saves[0]
            self._status(f"发现 {len(self.saves)} 个存档")
            self.table_var.set("")
        else:
            self.selected_save = None
            self._status("未发现存档")
            self.table_var.set(f"查找位置 {self._search_root_hint()}")

    def _search_root_hint(self) -> Path:
        """Where the scan looked, so an empty list is actionable."""
        configured = self.config.resolved_save_root()
        return Path(configured) if configured else save_root_directory()

    def _on_save_selected(self) -> None:
        index = self.save_combo.current()
        if 0 <= index < len(self.saves):
            self.selected_save = self.saves[index]
            self._status(f"已选择 {self.saves[index].display}")

    def load_accessories(self) -> None:
        """Read the save once for **both** tabs (饰品 + 魂核).

        The button is labelled 读取数据 for exactly that reason: one read fills the
        饰品 page and the 魂核（魂之核） page from the same decrypted bytes.
        """
        if self.selected_save is None:
            messagebox.showwarning("提示", "请先选择存档")
            return
        self._run_worker(self._load_accessories_worker, self.selected_save)

    def _load_accessories_worker(self, save: SaveDescriptor) -> tuple[str, tuple]:
        data = open_save(save, self.crypto)
        checksum_ok = save_checksum_is_valid(data)
        known_ids = accessory_catalog_ids(self.affix_db)
        try:
            layout = inspect_layout(data, known_ids=known_ids)
        except RecordError as error:
            # No array at all: report the diagnosis instead of a silent empty
            # table, so the user can send it back and the layout can be fixed.
            return "accessories_failed", (data, checksum_ok, str(error),
                                          layout_diagnosis(data))
        views = list_accessories(data, layout=layout, known_ids=known_ids)
        return "accessories", (data, views, checksum_ok, layout)

    def _populate_accessories(self, payload: object, *, keep_selection: bool = False) -> None:
        data, views, checksum_ok, layout = payload
        self.decrypted = data
        self.baseline = data
        self.checksum_ok = bool(checksum_ok)
        self.layout = layout
        self.progression = progression_for_save(data, layout=layout)
        self._refresh_progression_widgets()
        # The catalog evidence and the located array the records were *listed* with:
        # every later edit reuses these two, so a record index can never resolve to
        # a different item than the one the user selected.
        self.known_ids = accessory_catalog_ids(self.affix_db)
        self._populate_soul_cores()
        self._populate_equipment_tabs()
        self.scroll_tab.populate(scroll_engine.list_scrolls(data))
        self.inventory_tab.refresh(data)
        # Only records whose affixes really are 饰品词条 are editable accessories;
        # weapons/armour/绘卷 share the same array and are reported separately.
        # ``is_accessory is None`` means no catalog evidence was supplied, so the
        # record is kept (that is the legacy behaviour) instead of being dropped.
        self.accessory_views = [view for view in views if view.is_accessory is not False]
        self.other_views = [view for view in views if view.is_accessory is False]
        # Clearing a record's last 饰品词条 would otherwise make it drop out of the
        # list while the user is still editing it, so the record being edited is
        # always kept visible.
        if keep_selection and self.selected_accessory is not None:
            listed = {view.slot_index for view in self.accessory_views}
            retained = next((view for view in views
                             if view.slot_index == self.selected_accessory
                             and view.slot_index not in listed), None)
            if retained is not None:
                self.accessory_views.append(retained)
        self.tree.delete(*self.tree.get_children())
        self._refresh_accessory_tree()
        known = {view.slot_index for view in self.accessory_views}
        if not keep_selection or self.selected_accessory not in known:
            self.selected_accessory = None
        for index in range(EFFECT_COUNT):
            self.slot_combos[index].set("")
            self.slot_labels[index].set("")
        suffix = "" if self.checksum_ok else "（校验和不一致，请谨慎）"
        if not self.accessory_views:
            # 没有饰品记录也要把武器/防具的条数报出来（它们有自己的页签）。
            self._status_read_summary(suffix)
            self.table_var.set(layout.describe())
            messagebox.showinfo(
                "未找到饰品记录",
                "已在存档中找到记录表，但其中没有含饰品词条（词条 id 命中饰品词条库）"
                "的记录。\n\n"
                + layout.describe()
                + f"\n\n记录表内共 {len(views)} 条物品记录，均未命中饰品词条库，"
                  "可能都是武器/防具/绘卷。\n\n"
                  "提示：读取存档文件即可，游戏无需运行。\n"
                  "可在命令行运行 scan 命令查看完整诊断并反馈给作者。",
            )
            return
        self._status_read_summary(suffix)
        self.table_var.set(layout.describe())

    def _populate_equipment_tabs(self) -> None:
        """用已经解密在内存里的字节填满 武器 / 防具 两个页签。

        记录只解析一次（``list_equipment``），再按大类分给两个页签；任何一个页签
        出问题都不会影响别的页签，也不会影响饰品 / 魂核的既有流程。
        """
        if not self.equipment_tabs or self.decrypted is None:
            return
        try:
            views = list_equipment(self.decrypted, layout=self.layout,
                                   item_db=self.equipment_item_db)
        except Exception as error:  # noqa: BLE001 - 逐页签报告，不抛出
            for tab in self.equipment_tabs:
                tab.populate(())
                tab.set_note(f"未能列出{tab.big}记录：{error}")
            return
        for tab in self.equipment_tabs:
            try:
                tab.populate([view for view in views if view.big == tab.big])
            except Exception as error:  # noqa: BLE001 - 同上
                tab.populate(())
                tab.set_note(f"未能列出{tab.big}记录：{error}")

    def refresh_all_from_memory(self) -> None:
        """仓库离线清理改完内存后，让所有列表与上限重新读取同一份字节。"""
        if self.decrypted is None:
            return
        data = self.decrypted
        self.checksum_ok = save_checksum_is_valid(data)
        known = accessory_catalog_ids(self.affix_db)
        try:
            layout = inspect_layout(data, known_ids=known)
        except Exception as error:  # noqa: BLE001
            self._status(f"清理后的存档无法重新定位记录表：{error}")
            return
        self._populate_accessories(
            (data, list_accessories(data, layout=layout, known_ids=known),
             self.checksum_ok, layout), keep_selection=False)

    def _report_no_layout(self, payload: object) -> None:
        """Show why nothing could be read, with the raw diagnosis."""
        _data, checksum_ok, message, diagnosis = payload
        self.accessory_views = []
        self.other_views = []
        for tab in getattr(self, "equipment_tabs", []):
            tab.populate(())
        self.layout = None
        self.known_ids = frozenset()
        self.selected_accessory = None
        self.tree.delete(*self.tree.get_children())
        for index in range(EFFECT_COUNT):
            self.slot_combos[index].set("")
            self.slot_labels[index].set("")
        suffix = "" if checksum_ok else "（校验和不一致，请谨慎）"
        self._status(f"未能定位物品记录表{suffix}")
        self.table_var.set("\n".join(describe_diagnosis(diagnosis)))
        messagebox.showwarning(
            "未能定位物品记录表",
            f"{message}\n\n"
            + "\n".join(describe_diagnosis(diagnosis))
            + "\n\n提示：读取存档文件即可，游戏无需运行。\n"
              "请把以上诊断（或用 scan --json 的输出）反馈给作者。",
        )

    def _selected_view(self) -> AccessoryView | None:
        return next(
            (item for item in self.accessory_views
             if item.slot_index == self.selected_accessory),
            None,
        )

    def _on_accessory_selected(self) -> None:
        selection = self.tree.selection()
        if not selection:
            return
        self.selected_accessory = int(selection[0])
        view = self._selected_view()
        if view is None:
            return
        self._reset_affix_lists()
        grace = self._grace_slot_indexes(view)
        self._fill_value_boxes(view, self.affix_db, self.value_vars)
        for index, effect in enumerate(view.effects):
            self.value_entries[index].state(["!disabled"])
            _apply_set_plus_style(
                self.slot_combos[index],
                self.slot_hint_labels[index] if index < len(self.slot_hint_labels) else None, False)
            if effect.is_empty:
                # 空槽位在当前周目不可修改（见 limits.EMPTY_SLOT_EDITABLE）：
                # 下拉与数值框都置灰，并在标签上写明理由。
                self.slot_combos[index].set(EMPTY_LABEL)
                apply_empty_slot_state(self.slot_combos[index],
                                       self.slot_labels[index],
                                       self.value_entries[index],
                                       self.value_vars[index])
                continue
            entry = self.affix_db.lookup(effect.effect_id)
            if view.slot_is_fixed(index, self.affix_db, grace_db=self.grace_db):
                # 同名固定词条: shown, but neither the affix nor its 数值 is
                # editable — it is part of what the item is (and follows 种类
                # automatically when 种类 changes).  The 数值 box keeps showing the
                # save's own value, greyed out and disabled, so it is obvious that
                # there is nothing to type here.
                label = (entry.label if entry
                         else f"{effect.effect_id:#06x} (非表内词条)")
                self.slot_combos[index].set(f"{label}（固定，不可修改）")
                self.slot_combos[index].state(["disabled"])
                self.value_vars[index].set(str(effect.value))
                self.value_entries[index].state(["disabled"])
                self.slot_labels[index].set(
                    f"数值={effect.value} 标识={effect.metadata:#010x}"
                    " ← 固定词条，词条与数值都不能改")
                continue
            if index in grace:
                # 恩宠 / 套装组合 effect: named from the workbook's 词条总目录 when
                # the table is present, otherwise reported honestly as out-of-table.
                # The name comes from 词条总目录, not from the affix catalog, so this
                # box is *not* an affix picker: it is shown disabled (and skipped when
                # edits are collected) and the 恩宠 combo below is the way to change
                # it.  Leaving it enabled is what made 应用修改 complain that the text
                # was "not in the affix table".
                named = self.grace_db.describe(effect.effect_id)
                grace_entry = self.grace_db.lookup(effect.effect_id)
                kind = grace_entry.category if grace_entry is not None else ""
                if grace_family_of(kind) == "套装":
                    is_plus = bool(getattr(view, "set_bonus_plus", False))
                    named = describe_grace_with_plus(
                        self.grace_db, effect.effect_id, set_plus=is_plus)
                    # 与武器 / 防具页签同一口径：套装槽锁死，理由说清楚。
                    label = (f"{effect.effect_id:#06x} {named}（不可替换）"
                             if named else
                             f"{effect.effect_id:#06x} 套装词条（表外，不可替换）")
                    self.slot_combos[index].set(label)
                    self.slot_combos[index].state(["disabled"])
                    if is_plus:
                        self.slot_labels[index].set(
                            f"数值={effect.value} 标识={effect.metadata:#010x}"
                            f" ← 套装+（{kind or '套装'}）：已启用套装+（品质5橙色），名称带+、词条橙色；不可手改")
                        _apply_set_plus_style(
                            self.slot_combos[index],
                            self.slot_hint_labels[index] if index < len(self.slot_hint_labels) else None,
                            True)
                    else:
                        self.slot_labels[index].set(
                            f"数值={effect.value} 标识={effect.metadata:#010x}"
                            f" ← {kind or '套装'}：套装与物品种类强绑定，"
                            "任何替换都会被拒绝")
                    self.value_vars[index].set(str(effect.value))
                    self.value_entries[index].state(["disabled"])
                    continue
                # 原有恩宠：可清空、改成合法饰品普通词条，或换成另一个恩宠。
                normal_labels = tuple(entry.label for entry in self._accessory_label_entries())
                self.slot_combos[index].configure(
                    values=(EMPTY_LABEL,) + self.grace_db.labels() + normal_labels)
                self.slot_combos[index].set(
                    f"{effect.effect_id:#06x} {grace_entry.name}（{kind}）"
                    if grace_entry is not None and kind
                    else (f"{effect.effect_id:#06x} {named}" if named
                          else f"{effect.effect_id:#06x} 恩宠/套装词条（表外）"))
                self.slot_combos[index].state(["!disabled"])
                self.slot_labels[index].set(
                    f"数值={effect.value} 标识={effect.metadata:#010x}"
                    f" ← {kind or '恩宠/套装'}：可换成另一个恩宠、清空为(空)"
                    "或改为本池合法的普通词条（套装不可手改）")
                self.value_vars[index].set(str(effect.value))
                self.value_entries[index].state(["disabled"])
                continue
            else:
                label = entry.label if entry else f"{effect.effect_id:#06x} (非表内词条)"
                detail = f"数值={effect.value} 标识={effect.metadata:#010x}"
                self.slot_combos[index].state(["!disabled"])
                # 数值框能不能改跟着槽里这条词条走（唯一取值 → 只显示）。
                self.value_entries[index].state(
                    ["!disabled"] if affix_value_editable(entry) else ["disabled"])
            self.slot_combos[index].set(label)
            self.slot_labels[index].set(detail)
        self.item_var.set(
            f"记录 #{view.slot_index}：{view.describe_item(self.item_db)}"
            f"  Lv{view.level} {view.rarity_name}"
            + (f" · 词条命中 {view.catalog_hits}"
               if getattr(view, "catalog_hits", None) is not None else "")
        )
        self.level_var.set(str(view.level))
        self._refresh_grace_state(view)
        self._refresh_level_state(view)
        self._refresh_plus_state(view)
        self._refresh_rarity_state(view)
        self._refresh_kind_state(view)
        self._refresh_opened_accessory_slots(view)
        self.accessory_preset_panel.refresh_choices(view)

    def _planned_accessory_rarity(self, view: AccessoryView) -> int | None:
        try:
            value = int(self.rarity_var.get().strip(), 10)
        except (TypeError, ValueError):
            return None
        return value if value != view.rarity else None

    def _on_accessory_rarity_changed(self, *_args) -> None:
        if self.selected_accessory is None:
            return
        view = self._selected_view()
        if view is not None:
            self._refresh_opened_accessory_slots(view)

    def _refresh_opened_accessory_slots(self, view: AccessoryView) -> None:
        """提升品质 +1 时只开放新开的最高空槽；其余空槽保持置灰。"""
        planned = self._planned_accessory_rarity(view)
        opened = opened_empty_slot_index(
            view, rarity_after=planned,
            profile=self.progression, big="饰品", grace_db=self.grace_db)
        reserved = _rarity_upgrade_moves_special(view, planned, self.grace_db)
        reserved_index = _rarity_upgrade_reserved_slot(view, planned, self.grace_db)
        for index, effect in enumerate(view.effects):
            if effect.is_empty and index < len(self.slot_combos):
                can_write = index == opened and not reserved
                apply_empty_slot_state(
                    self.slot_combos[index], self.slot_labels[index],
                    self.value_entries[index], self.value_vars[index],
                    allow_empty=can_write)
                if reserved_index is not None and index == reserved_index:
                    self.slot_labels[index].set(
                        "提升品质后由原恩宠/套装自动迁入 · 此新增槽不可手写")
                elif can_write and _is_vacated_grace_slot(view, index, self.grace_db):
                    self.slot_labels[index].set(
                        "原恩宠/套装已迁到末槽，这里是迁出后的旧槽：可重新写入普通词条或数值")

    def _set_grace_enabled(self, enabled: bool) -> None:
        state = ["!disabled"] if enabled else ["disabled"]
        self.grace_combo.state(["!disabled"] if enabled else ["disabled"])
        self.grace_button.state(state)

    def _refresh_grace_state(self, view: AccessoryView) -> None:
        """Show whether this accessory's 恩宠 may be replaced, and why not."""
        availability = grace_edit_availability(view, grace_db=self.grace_db,
                                              affix_db=self.affix_db)
        self.grace_availability = availability
        if availability.allowed:
            self.grace_status_var.set(
                f"当前末位槽 [{availability.slot_index}]："
                f"{availability.describe_current()}。可以选择其他恩宠后点【应用恩宠】。"
            )
            self.grace_status_label.configure(foreground="#1a7f37")
            self._set_grace_enabled(True)
            for index, label in enumerate(self.grace_db.labels()):
                if availability.current_id is not None and \
                        label.startswith(f"{availability.current_id:#06x} "):
                    self.grace_combo.current(index)
                    break
        else:
            self.grace_status_var.set(f"不可改：{availability.reason}")
            self.grace_status_label.configure(foreground="#b03030")
            self.grace_combo.set("")
            self._set_grace_enabled(False)

    def _grace_slot_index(self, view: AccessoryView | None) -> int | None:
        """选中饰品里恩宠/套装词条所在的槽（名表里认得出才算）。"""
        if view is None:
            return None
        for index, effect in enumerate(view.effects):
            if effect.is_empty or index >= len(self.slot_combos):
                continue
            if self.grace_db.lookup(effect.effect_id) is not None:
                return index
        return None

    def _grace_slot_text(self) -> str:
        """恩宠槽当前在下拉里显示的文本（恩宠已并入词条槽）。"""
        index = self._grace_slot_index(self._selected_view())
        if index is None:
            return ""
        return self.slot_combos[index].get().strip()

    def apply_grace_to_selection(self) -> None:
        """Replace the selected accessory's 恩宠 (memory only; 写入存档 commits)."""
        if not self._require_accessory_selection():
            return
        text = self._grace_slot_text()
        if not text:
            messagebox.showwarning("提示", "请先选择要改成的恩宠")
            return
        try:
            grace_id = resolve_grace_id(self.grace_db, text.split(" ", 1)[0])
        except GraceEditError as error:
            messagebox.showwarning("提示", str(error))
            return
        target = self.selected_accessory
        known_ids = accessory_catalog_ids(self.affix_db)
        try:
            self.decrypted = apply_grace_edit(
                self.decrypted, target, grace_id, affix_db=self.affix_db,
                grace_db=self.grace_db, known_ids=known_ids, layout=self.layout,
            )
        except GraceEditError as error:
            # A refused 恩宠 change is a user-input problem, not a crash.
            messagebox.showwarning("恩宠未修改", str(error))
            return
        except Exception as error:  # noqa: BLE001 - surfaced through the GUI
            messagebox.showerror("恩宠未修改", str(error))
            return
        layout = inspect_layout(self.decrypted, known_ids=known_ids)
        self._populate_accessories(
            (self.decrypted,
             list_accessories(self.decrypted, layout=layout, known_ids=known_ids),
             self.checksum_ok, layout),
            keep_selection=True,
        )
        self.tree.selection_set(str(target))
        self.selected_accessory = target
        self._on_accessory_selected()
        self._status(f"记录 #{target} 的恩宠已改为 {self.grace_db.describe(grace_id)}"
                     "（尚未写入存档）")

    def _on_slot_picked(self, index: int) -> None:
        self._active_accessory_slot = index
        _apply_set_plus_style(
            self.slot_combos[index],
            self.slot_hint_labels[index] if index < len(self.slot_hint_labels) else None, False)
        text = self.slot_combos[index].get()
        # Picking another affix refreshes the 数值 box to *that* affix's own value:
        # the previous affix's number is meaningless for the new one (and would be
        # refused by the span gate anyway).  The user can then adjust it in range.
        entry = self.affix_by_label.get(text)
        if entry is None:
            self.value_vars[index].set("")
            self.slot_labels[index].set(
                "" if text == EMPTY_LABEL else f"{text} —— 不是表内词条，不会被写入")
        else:
            self.value_vars[index].set(str(entry.value))
            self.value_entries[index].state(
                ["!disabled"] if affix_value_editable(entry) else ["disabled"])
            self.slot_labels[index].set(
                f"词条 {entry.effect_id:#06x}，合法数值 "
                f"{entry.describe_value_range()}")

    def _on_soul_slot_picked(self, index: int) -> None:
        self._active_soul_slot = index
        text = self.soul_slot_combos[index].get()
        entry = self.soul_by_label.get(text)
        self.soul_value_vars[index].set("" if entry is None else str(entry.value))
        self.soul_value_entries[index].state(
            ["!disabled"] if affix_value_editable(entry) else ["disabled"])
        self.soul_slot_labels[index].set(
            "" if entry is None and text == EMPTY_LABEL else
            (f"词条 {entry.effect_id:#06x}，合法数值 {entry.describe_value_range()}"
             if entry else f"{text} —— 不是表内词条，不会被写入"))

    def _pending_edit(self, index: int, current: EffectSlot) -> dict[str, int] | None:
        """Turn one slot widget into an edit, or ``None`` when nothing changed.

        Picking a legal affix writes the affix's 词条代码 into the slot: its
        effect id plus the catalog's nominal value (both live at the same
        relative offsets in the code and in the slot).  ``metadata`` is left
        untouched on purpose -- the slot-level encoding of the 固定/星 flag bits
        is not confirmed against a real save, so the GUI never guesses at it
        (the CLI can still set it explicitly with ``--edit slot:id:value:meta``).
        """
        try:
            text = self._resolve_slot_text(index)
        except EditorError as error:
            raise UiEditError(str(error)) from error
        if not text:
            return None
        if text == EMPTY_LABEL:
            if current.is_empty:
                return None
            return {"slot_index": index, "effect_id": EMPTY_EFFECT_ID}
        try:
            effect_id = int(text.split(" ", 1)[0], 16)
        except ValueError as error:
            raise UiEditError(f"无法解析词条选择：{text!r}") from error
        if effect_id == current.effect_id:
            # Same affix: the 数值 box (需求 4/2) may still ask for another value
            # inside the affix's own span.
            typed = self._slot_value(index)
            if typed is None or typed == current.value:
                return None
            return {"slot_index": index, "effect_id": effect_id, "value": typed}
        entry = self.affix_db.lookup(effect_id)
        if entry is None:
            raise UiEditError(f"词条 {effect_id:#06x} 不在合法的饰品词条表中")
        typed = self._slot_value(index)
        if typed is not None and typed == current.value \
                and not entry.allows_value(typed):
            # The box was pre-filled with the *old* affix's value and the affix
            # changed (programmatic combo changes do not fire <<ComboboxSelected>>):
            # that stale number means nothing for the new affix, so use the new
            # affix's own value instead of failing on the old one.  A number the
            # user typed that is out of range still fails in the engine.
            typed = None
        return {
            "slot_index": index,
            "effect_id": effect_id,
            "value": entry.value if typed is None else typed,
        }

    def _current_edits(self) -> tuple[dict[str, int], ...]:
        """Collect the changed slots for the selected accessory record."""
        if self.selected_accessory is None:
            return ()
        view = self._selected_view()
        if view is None:
            return ()
        edits: list[dict[str, int]] = []
        skipped: list[str] = []
        for index in range(EFFECT_COUNT):
            if (view.slot_is_fixed(index, self.affix_db, grace_db=self.grace_db)
                    or is_set_slot(view.effects[index].effect_id, self.grace_db)):
                # 固定词条与套装不可手改；恩宠槽现在走普通收集器，可清空/换普通词条，
                # 选成另一个恩宠时由 apply_grace_to_selection 专用路径处理。
                continue
            try:
                edit = self._pending_edit(index, view.effects[index])
            except UiEditError as error:
                # 一格的表外词条只影响它自己（与武器/防具页签同一口径）。
                skipped.append(f"槽{index + 1}（{error}）")
                continue
            if edit is not None:
                edits.append(dict(edit, record_index=self.selected_accessory))
        if skipped:
            messagebox.showwarning(
                "提示",
                "这些槽保持原样、没有收集改动：" + "；".join(skipped)
                + "。其它槽的改动照常应用。")
        return tuple(edits)

    def _current_tab(self) -> tk.Widget | None:
        """当前选中的 notebook 页签控件（取不到就返回 None）。"""
        try:
            return self.notebook.nametowidget(self.notebook.select())
        except (tk.TclError, KeyError):
            return None

    # ------------------------------------------- 统一【应用修改】（饰品 / 魂核页签）
    @staticmethod
    def _widget_values(widgets) -> list[str]:
        return [widget.get() for widget in widgets]

    def _selection_snapshot(self) -> dict:
        """用户此刻在各控件里填的内容（批量应用时每步之前复原）。"""
        return {
            "slots": self._widget_values(self.slot_combos),
            "values": self._widget_values(getattr(self, "value_vars", ())),
            "soul_slots": self._widget_values(getattr(self, "soul_slot_combos", ())),
            "soul_values": self._widget_values(getattr(self, "soul_value_vars", ())),
            "level": self.level_var.get(),
            "plus": self.plus_var.get(),
            "rarity": self.rarity_var.get(),
            "grace": self.grace_combo.get(),
            "soul_level": self.soul_level_var.get(),
            "soul_rarity": self.soul_rarity_var.get(),
        }

    def _selection_restore(self, snapshot: dict) -> None:
        for widget, value in zip(self.slot_combos, snapshot["slots"]):
            widget.set(value)
        for widget, value in zip(getattr(self, "value_vars", ()), snapshot["values"]):
            widget.set(value)
        for widget, value in zip(getattr(self, "soul_slot_combos", ()),
                                 snapshot["soul_slots"]):
            widget.set(value)
        for widget, value in zip(getattr(self, "soul_value_vars", ()),
                                 snapshot["soul_values"]):
            widget.set(value)
        self.level_var.set(snapshot["level"])
        self.plus_var.set(snapshot["plus"])
        self.rarity_var.set(snapshot["rarity"])
        self.grace_combo.set(snapshot["grace"])
        self.soul_level_var.set(snapshot["soul_level"])
        self.soul_rarity_var.set(snapshot["soul_rarity"])

    @staticmethod
    def _as_int(text: str) -> int | None:
        try:
            return int(text.strip(), 10)
        except (TypeError, ValueError, AttributeError):
            return None

    def _accessory_pending(self) -> tuple[list[str], list]:
        """饰品：本次要应用的改动（只列真正改过的字段；词条槽由收集器自己判定）。"""
        view = next((item for item in self.accessory_views
                     if item.slot_index == self.selected_accessory), None)
        if view is None:
            return [], []
        parts: list[str] = ["词条槽的改动（只写真正改过的槽，逐槽见预览）"]
        calls: list = [self.apply_edits_to_selection]
        level = self._as_int(self.level_var.get())
        if level is not None and level != view.level:
            parts.append(f"等级 {view.level} → {level}")
            calls.append(self.apply_level_to_selection)
        plus = self._as_int(self.plus_var.get())
        if plus is not None and plus != view.plus_value:
            parts.append(f"+值 {view.plus_value} → {plus}")
            calls.append(self.apply_plus_to_selection)
        rarity = self._as_int(self.rarity_var.get())
        if rarity is not None and rarity != view.rarity:
            parts.append(f"稀有度 {view.rarity} → {rarity}")
            calls.append(self.apply_rarity_to_selection)
        # 恩宠已并入词条槽：比较那一槽的下拉文本（隐藏的 grace_combo 不再参与）。
        grace_index = self._grace_slot_index(view)
        if grace_index is not None:
            chosen_id = _grace_id_from_text(self.slot_combos[grace_index].get())
            current_id = view.effects[grace_index].effect_id
            if (chosen_id is not None and chosen_id != current_id
                    and self.grace_db.lookup(chosen_id) is not None):
                parts.append(f"恩宠/套装 {self.grace_db.describe(current_id)} → "
                             f"{self.grace_db.describe(chosen_id)}")
                calls.append(self.apply_grace_to_selection)
        return parts, calls

    def _soul_pending(self) -> tuple[list[str], list]:
        """魂核：本次要应用的改动（魂核没有 +值 与恩宠槽）。"""
        view = next((item for item in self.soul_views
                     if item.slot_index == self.selected_soul), None)
        if view is None:
            return [], []
        parts: list[str] = ["词条槽的改动（只写真正改过的槽，逐槽见预览）"]
        calls: list = [self.apply_soul_edits_to_selection]
        level = self._as_int(self.soul_level_var.get())
        if level is not None and level != view.level:
            parts.append(f"等级 {view.level} → {level}")
            calls.append(self.apply_soul_level_to_selection)
        rarity = self._as_int(self.soul_rarity_var.get())
        if rarity is not None and rarity != view.rarity:
            parts.append(f"稀有度 {view.rarity} → {rarity}")
            calls.append(self.apply_soul_rarity_to_selection)
        return parts, calls

    def _apply_pending(self, pending, title: str, target, require) -> None:
        """统一【应用修改】：一次确认、一次应用；每步调用前复原用户输入
        （每个字段自己的处理器结束都会刷新控件）。"""
        if not require():
            return
        parts, calls = pending()
        if not calls:
            messagebox.showwarning("提示", "当前没有检测到改动")
            return
        if not messagebox.askokcancel(
            "确认应用修改",
            "将应用以下改动（内存中，尚未写入存档）：\n\n· "
            + "\n· ".join(parts)
            + "\n\n· 只改这些字段，其余字节不动；点【写入存档】前会自动备份。",
            icon="warning",
        ):
            return
        # 原子化：bytes 不可变，先记住原始数据；任何一项被拒就整体回滚，
        # 绝不留下"部分成功 + 假成功提示"的状态。
        original = self.decrypted
        snapshot = self._selection_snapshot()
        try:
            with _quiet_dialogs(abort_on_error=True):
                for call in calls:
                    self._selection_restore(snapshot)
                    call()
        except ApplyRefused as refusal:
            self.decrypted = original
            self._selection_restore(snapshot)
            self._status(f"{title}记录 #{target}：有改动被拒绝，本次未应用任何修改 —— {refusal}")
            if self.layout is not None:
                self._populate_equipment_tabs()
                self._populate_accessories(
                    (self.decrypted,
                     list_accessories(self.decrypted, layout=self.layout,
                                      known_ids=self.known_ids),
                     self.checksum_ok, self.layout),
                    keep_selection=True,
                )
                self._populate_soul_cores()
            messagebox.showerror(
                "修改被拒绝（本次未应用）",
                f"{title}记录 #{target} 的这批改动里有一项不符合合法规则，"
                f"因此本次没有应用任何修改（内存保持原样）：\n\n{refusal}")
            return
        self._status(f"{title}记录 #{target} 的改动已应用到内存数据（尚未写入存档）")

    def apply_all_selection(self) -> None:
        """饰品页签的统一【应用修改】：词条 + 等级 + +值 + 稀有度 + 恩宠。"""
        self._apply_pending(self._accessory_pending, "饰品", self.selected_accessory,
                            self._require_accessory_selection)

    def apply_all_soul(self) -> None:
        """魂核页签的统一【应用修改】：词条 + 等级 + 稀有度。"""
        self._apply_pending(self._soul_pending, "魂核", self.selected_soul,
                            self._require_soul_selection)

    def _require_soul_selection(self) -> bool:
        if self.decrypted is None:
            messagebox.showwarning("提示", MSG_NEED_DATA)
            return False
        if self.selected_soul is None:
            messagebox.showwarning("提示", MSG_NEED_SELECTION)
            return False
        return True

    def apply_current_tab_edits(self) -> None:
        """底部【应用修改】：按**当前页签**分派到该页签自己的处理器。

        以前这里固定调用饰品页签的 :meth:`apply_edits_to_selection`，于是在武器 /
        防具页签里点它会得到「请先读取数据并选择一条记录」——页签明明已经读取了
        数据也选了记录，因为饰品那份选中项当然是空的。
        """
        tab = self._current_tab()
        for equipment_tab in self.equipment_tabs:
            if tab is equipment_tab:
                equipment_tab.apply_all()
                return
        if tab is self.accessory_tab:
            self.apply_all_selection()
            return
        if tab is self.soul_tab:
            self.apply_all_soul()
            return
        if tab is getattr(self, "scroll_tab", None):
            self.scroll_tab.apply_manual()
            return
        messagebox.showwarning(
            "提示", "请用当前页签自己的【应用修改】按钮应用这一页的改动。")

    def repair_missing_setplus(self) -> None:
        """一键给全存档品质5、带套装词条但缺 `+` 号标记的装备补上套装+（不动恩宠）。

        只写入内存副本并刷新各页签显示；落盘仍由底部【写入存档】统一确认/备份完成。
        """
        if self.decrypted is None or not len(self.decrypted):
            messagebox.showwarning("提示", MSG_NEED_DATA)
            return
        try:
            plans = editor.plan_setplus_repairs(
                self.decrypted, grace_db=self.grace_db,
                item_db=self.equipment_item_db, layout=self.layout)
        except Exception as error:  # noqa: BLE001
            messagebox.showerror("一键补齐橙色套装+", str(error))
            return
        if not plans:
            self._status("一键补齐橙色套装+：当前没有需要修复的装备（恩宠不计入）")
            messagebox.showinfo(
                "一键补齐橙色套装+",
                "当前存档里没有需要修复的装备：\n"
                "品质 5（橙色）且带套装词条、却没有 + 号标记的武器/防具/饰品为 0 件。\n\n"
                "（只带恩宠词条的装备不属于修复范围，也不会被改动。）")
            return
        by_big: dict[str, int] = {}
        for p in plans:
            by_big[p.big] = by_big.get(p.big, 0) + 1
        summary = "、".join(f"{k} {v} 件" for k, v in sorted(by_big.items()))
        preview_lines = [p.describe() for p in plans[:12]]
        if len(plans) > 12:
            preview_lines.append(f"…… 其余 {len(plans) - 12} 件从略")
        preview_text = "\n".join(preview_lines)
        if not messagebox.askokcancel(
            "确认一键补齐橙色套装+",
            f"找到 {len(plans)} 件需要修复的装备（{summary}），将全部补上套装+ 标记：\n\n"
            f"{preview_text}\n\n"
            "规则说明：\n"
            "· 只给「品质 5（橙色）且槽里带套装词条、但还没有 + 号」的装备写入原生套装+ 位"
            "（record+0x18 位19，掩码 0x80000），其它标记位原样保留；\n"
            "· 只认套装词条（武士套装/忍者套装/通用套装），只带恩宠的装备一律不动，"
            "也不会把任何恩宠词条改成套装；\n"
            "· 已有 + 号标记的装备自动跳过；装备上的词条 ID、数值、槽位标识与物品模板均不改；\n"
            "· 修复先写入内存副本并刷新界面（套装显示名称+ 与橙色），尚未落盘；"
            "确认无误后再点底部【写入存档】（会自动备份）。",
            icon="warning",
        ):
            return
        try:
            new_data = editor.apply_setplus_repairs(self.decrypted, plans)
        except Exception as error:  # noqa: BLE001
            messagebox.showerror("一键补齐橙色套装+", str(error))
            return
        self.decrypted = new_data
        self.checksum_ok = editor.save_checksum_is_valid(new_data)
        for equipment_tab in self.equipment_tabs:
            equipment_tab.reload()
        views = editor.list_accessories(
            new_data, layout=self.layout, known_ids=self.known_ids)
        self.accessory_views = [v for v in views if v.is_accessory is not False]
        self.other_views = [v for v in views if v.is_accessory is False]
        self._refresh_accessory_tree()
        if self.selected_accessory is not None and self.selected_accessory in {
            v.slot_index for v in self.accessory_views
        }:
            self.tree.selection_set(str(self.selected_accessory))
            self._on_accessory_selected()
        if hasattr(self, "inventory_tab"):
            self.inventory_tab.refresh(new_data)
        self._status(
            f"已一键补齐 {len(plans)} 件橙色套装装备的套装+ 标记（{summary}），"
            "恩宠装备未改动；已刷新界面，尚未写入存档（请点【写入存档】落盘）")

    def repair_scroll_quality_names(self) -> None:
        """一键把绘卷的名称模板按当前稀有度对齐（R3将军 / R4顿悟 / R5仁王，战界不动）。

        用于修复之前版本升过品质、但名称没跟着变的绘卷。只写内存副本并刷新绘卷页签，
        落盘仍由底部【写入存档】统一确认/备份完成。
        """
        if self.decrypted is None or not len(self.decrypted):
            messagebox.showwarning("提示", MSG_NEED_DATA)
            return
        try:
            plans = scroll_engine.plan_scroll_name_repairs(self.decrypted)
        except Exception as error:  # noqa: BLE001
            messagebox.showerror("一键对齐绘卷名称", str(error))
            return
        if not plans:
            self._status("一键对齐绘卷名称：当前所有普通绘卷名称已与品质对应（无需修复）")
            messagebox.showinfo(
                "一键对齐绘卷名称",
                "当前绘卷列表里没有名称与品质不对应的普通绘卷：\n"
                "· 品质 3 对应「百境百怪绘卷·将军」\n"
                "· 品质 4 对应「百境百怪绘卷·顿悟」\n"
                "· 品质 5 对应「百境百怪绘卷·仁王」\n"
                "（战界模板绘卷保持自身名称，不参与改名。）")
            return
        preview_text = "\n".join(p.describe() for p in plans[:15])
        if len(plans) > 15:
            preview_text += f"\n…… 其余 {len(plans) - 15} 张从略"
        if not messagebox.askokcancel(
            "确认一键对齐绘卷名称",
            f"找到 {len(plans)} 张品质名称与当前稀有度不对应的普通绘卷：\n\n"
            f"{preview_text}\n\n"
            "对齐规则（品质 ↔ 名称）：\n"
            "· 品质 3（特大名器）→ 百境百怪绘卷·将军（模板 0x516D）\n"
            "· 品质 4（神器）→ 百境百怪绘卷·顿悟（模板 0xE604）\n"
            "· 品质 5（神宝）→ 百境百怪绘卷·仁王（模板 0xDD82）\n\n"
            "安全说明：\n"
            "· 只改绘卷记录的 +0x00 两字节模板 ID（游戏内名称由它决定）；"
            "+0x02、品质、等级、种子与所有词条槽全部保持不变；\n"
            "· 名称与品质已经对应的绘卷自动跳过；「战界」（灾厄模板 0xD523）保持自身名称不变；\n"
            "· 修复先写入内存副本并刷新绘卷列表，尚未落盘；确认无误后再点底部【写入存档】"
            "（会自动备份）。",
            icon="warning",
        ):
            return
        try:
            new_data = scroll_engine.apply_scroll_name_repairs(self.decrypted, plans)
        except Exception as error:  # noqa: BLE001
            messagebox.showerror("一键对齐绘卷名称", str(error))
            return
        self.decrypted = new_data
        self.checksum_ok = editor.save_checksum_is_valid(new_data)
        self.scroll_tab.populate(scroll_engine.list_scrolls(new_data))
        if hasattr(self, "inventory_tab"):
            self.inventory_tab.refresh(new_data)
        self._status(
            f"已一键对齐 {len(plans)} 张绘卷的品质名称（其余已对应的未动），"
            "已刷新绘卷列表，尚未写入存档（请点【写入存档】落盘）")

    def _require_accessory_selection(self) -> bool:
        """饰品页签的选中记录是否就绪；不然给出准确提示（两句分开）。"""
        if self.decrypted is None:
            messagebox.showwarning("提示", MSG_NEED_DATA)
            return False
        if self.selected_accessory is None:
            messagebox.showwarning("提示", MSG_NEED_SELECTION)
            return False
        return True

    def apply_edits_to_selection(self) -> None:
        if not self._require_accessory_selection():
            return
        target = self.selected_accessory
        edits = self._current_edits()
        if not edits:
            messagebox.showwarning("提示", "当前没有检测到改动")
            return
        known_ids = accessory_catalog_ids(self.affix_db)
        view = self._selected_view()
        rarity_after = self._planned_accessory_rarity(view) if view is not None else None
        try:
            # Same catalog evidence and same located array as the listing, so a
            # record index cannot resolve to a different item while editing.
            self.decrypted = apply_edits(self.decrypted, edits, grace_db=self.grace_db,
                                         affix_db=self.affix_db,
                                         known_ids=known_ids,
                                         layout=self.layout,
                                         rarity_after=rarity_after)
        except Exception as error:  # noqa: BLE001 - surfaced through the GUI
            messagebox.showerror("错误", str(error))
            return
        # Refresh the tree from the patched memory image so the display matches
        # exactly what a write would persist.  The on-disk checksum is stale by
        # definition until commit, so keep the checksum verdict from load time.
        layout = inspect_layout(self.decrypted, known_ids=known_ids)
        self._populate_accessories(
            (self.decrypted,
             list_accessories(self.decrypted, layout=layout, known_ids=known_ids),
             self.checksum_ok, layout),
            keep_selection=True,
        )
        # Restore the selection explicitly: <<TreeviewSelect>> is not guaranteed
        # to fire synchronously, and the slot widgets must mirror the new state.
        self.tree.selection_set(str(target))
        self.selected_accessory = target
        self._on_accessory_selected()
        self._status(f"记录 #{target} 的修改已应用到内存数据（尚未写入存档）")

    # -- 等级 ---------------------------------------------------------------
    def _set_level_enabled(self, enabled: bool) -> None:
        self.level_entry.state(["!disabled"] if enabled else ["disabled"])
        self.level_button.state(["!disabled"] if enabled else ["disabled"])

    # -- +值 ----------------------------------------------------------------
    def _set_plus_enabled(self, enabled: bool) -> None:
        self.plus_entry.state(["!disabled"] if enabled else ["disabled"])
        self.plus_button.state(["!disabled"] if enabled else ["disabled"])

    def _refresh_plus_state(self, view: AccessoryView) -> None:
        """Enable the +值 row for the selected record and show its current value."""
        self.plus_var.set(str(view.plus_value))
        self.plus_status_var.set(
            f"当前 +{view.plus_value}（字段 +0x0A，只写这两个字节；"
            f"合法范围 0..{limits.plus_cap('饰品', self.progression)}，"
            "随存档解锁的周目上限提高，极限 +120）。"
            "该字段已由游戏内实测确认：物品卡显示的 +13/+18/+19 与存档字节一致。"
        )
        self.plus_status_label.configure(foreground="#1a7f37")
        self._set_plus_enabled(True)

    def _refresh_level_state(self, view: AccessoryView) -> None:
        """Enable the 等级 row only for a record whose level fields agree."""
        if view.level_mirror != view.level:
            self.level_status_var.set(
                f"不可改：记录 #{view.slot_index} 的等级字段不一致"
                f"（+0x06={view.level}，+0x08={view.level_mirror}），已拒绝改写"
            )
            self.level_status_label.configure(foreground="#b03030")
            self._set_level_enabled(False)
            return
        self.level_status_var.set(
            f"当前 Lv{view.level}（合法范围 1..{limits.level_cap(None, self.progression)}；"
            f"未解锁 DLC2 的旧档为 180，解锁后为 200）。"
            "只改等级本身：存档里同种饰品的词条数值不随等级变化（已实测），"
            "但游戏是否会在读取后按等级重算显示数值无法由存档证明，"
            "所以请谨慎修改，改完进游戏确认。"
        )
        self.level_status_label.configure(foreground="#1a7f37")
        self._set_level_enabled(True)

    # -- 种类 ---------------------------------------------------------------
    def _set_kind_enabled(self, enabled: bool) -> None:
        self.kind_combo.state(["!disabled", "readonly"] if enabled
                              else ["disabled"])
        self.kind_button.state(["!disabled"] if enabled else ["disabled"])

    def _refresh_kind_state(self, view: AccessoryView) -> None:
        """List only the same-中类 kinds this save can actually supply a sample of."""
        if not self.item_db.is_loaded:
            self.kind_status_var.set(
                "不可改：未加载物品种类表（data/accessory_items.json），"
                "无法证明同分类。")
            self.kind_status_label.configure(foreground="#b03030")
            self.kind_combo.set("")
            self._set_kind_enabled(False)
            return
        current = self.item_db.category_of(view.record_type)
        if current is None:
            self.kind_status_var.set(
                f"不可改：当前种类 {view.record_type:#06x} 不在物品种类表内，"
                "无法证明与目标同分类。")
            self.kind_status_label.configure(foreground="#b03030")
            self.kind_combo.set("")
            self._set_kind_enabled(False)
            return
        samples = collect_kind_samples(self.decrypted, affix_db=self.affix_db,
                                        known_ids=self.known_ids,
                                        layout=self.layout)
        choices = []
        for entry in self.item_db.all():
            if entry.category != current or entry.item_id == view.record_type:
                continue
            sample = samples.get(entry.item_id)
            if sample is None or sample.ambiguous:
                continue
            choices.append(entry)
        self.kind_choices = {entry.label: entry for entry in choices}
        self.kind_combo.configure(values=tuple(self.kind_choices))
        self.kind_combo.set("")
        self.kind_status_var.set(
            f"当前 {view.describe_item(self.item_db)}（{current}）；"
            f"存档里可换的同类种类 {len(choices)} 个（只列出本存档已有实例、"
            "且固定词条唯一可复制的种类）。互换会改写种类字段，"
            "并把固定词条按新种类的真实样本同步；普通词条与末位恩宠槽保持不变。"
        )
        self.kind_status_label.configure(foreground="#1a7f37")
        self._set_kind_enabled(bool(choices))

    def apply_kind_to_selection(self) -> None:
        """Swap the selected record's 种类 (memory only; 写入存档 commits)."""
        if not self._require_accessory_selection():
            return
        chosen = self.kind_choices.get(self.kind_combo.get())
        if chosen is None:
            messagebox.showwarning("提示", "请先选择要换成的种类")
            return
        target = self.selected_accessory
        if not messagebox.askokcancel(
            "确认改种类",
            f"把记录 #{target} 换成 {chosen.label}？\n\n"
            "· 只允许同分类（武士饰品↔武士饰品、忍者饰品↔忍者饰品）互换；\n"
            "· 该种类的固定词条会从本存档里同种类的真实样本复制，不是编造的；\n"
            "· 普通词条与末位恩宠/套装槽保持原样；\n"
            "· 改完请进游戏确认；存档写入前会自动备份。",
            icon="warning",
        ):
            return
        try:
            plan = plan_kind_swap(self.decrypted, target, chosen.item_id,
                                  affix_db=self.affix_db, item_db=self.item_db,
                                  known_ids=self.known_ids, layout=self.layout)
            self.decrypted = apply_kind_swaps(self.decrypted, [plan])
        except Exception as error:  # noqa: BLE001 - surfaced through the GUI
            messagebox.showerror("错误", str(error))
            return
        layout = inspect_layout(self.decrypted, known_ids=self.known_ids)
        self._populate_accessories(
            (self.decrypted,
             list_accessories(self.decrypted, layout=layout,
                              known_ids=self.known_ids),
             self.checksum_ok, layout),
            keep_selection=True,
        )
        self.tree.selection_set(str(target))
        self.selected_accessory = target
        self._on_accessory_selected()
        self._status(f"记录 #{target} 的种类已换成 {chosen.name}（尚未写入存档）")

    def apply_level_to_selection(self) -> None:
        """Change the selected record's 等级 (memory only; 写入存档 commits)."""
        if not self._require_accessory_selection():
            return
        text = self.level_var.get().strip()
        try:
            level = int(text, 10)
        except ValueError:
            messagebox.showwarning("提示", f"等级必须是整数：{text!r}")
            return
        target = self.selected_accessory
        if not messagebox.askokcancel(
            "确认修改等级",
            f"把记录 #{target} 的等级改成 {level}？\n\n"
            "· 只写入等级字段（+0x06/+0x08），词条数值不会被改写；\n"
            "· 请谨慎修改：改完请进游戏确认显示与属性是否正常；\n"
            "· 存档写入前会自动备份，出问题可以用「回滚」恢复。",
            icon="warning",
        ):
            return
        known_ids = accessory_catalog_ids(self.affix_db)
        try:
            plan = plan_level_edit(self.decrypted, target, level,
                                   affix_db=self.affix_db, known_ids=known_ids,
                                   layout=self.layout)
            self.decrypted = apply_level_edits(self.decrypted, [plan])
        except Exception as error:  # noqa: BLE001 - surfaced through the GUI
            messagebox.showerror("错误", str(error))
            return
        layout = inspect_layout(self.decrypted, known_ids=known_ids)
        self._populate_accessories(
            (self.decrypted,
             list_accessories(self.decrypted, layout=layout, known_ids=known_ids),
             self.checksum_ok, layout),
            keep_selection=True,
        )
        self.tree.selection_set(str(target))
        self.selected_accessory = target
        self._on_accessory_selected()
        self._status(f"记录 #{target} 的等级已改为 {level}（尚未写入存档）")

    # -- 稀 有 度 -----------------------------------------------------------
    def _set_rarity_enabled(self, enabled: bool) -> None:
        self.rarity_entry.state(["!disabled"] if enabled else ["disabled"])
        self.rarity_button.state(["!disabled"] if enabled else ["disabled"])

    def _refresh_rarity_state(self, view: AccessoryView) -> None:
        """Enable the 稀有度 row for the selected record and show its current value.

        切记录时**这里重设值与范围**（`_on_accessory_selected` 每次都会调），
        所以上一条记录的值不会残留。
        """
        cap = self.rarity_cap_for_record(view.record_type)
        color = rarity_color_of(view.rarity)
        colored = f"（{color}）" if color else ""
        if cap is None:
            self.rarity_var.set("")
            self.rarity_frame.configure(
                text=f"稀有度（{view.record_type:#06x} 表外）")
            self.rarity_status_var.set(
                f"不可改：记录 #{view.slot_index} 的种类 {view.record_type:#06x} "
                "不在物品总目录（data/equipment_items.json）里，无法确定稀有度上限。")
            self.rarity_status_label.configure(foreground="#b03030")
            self._set_rarity_enabled(False)
            return
        self.rarity_var.set(str(view.rarity))
        self.rarity_frame.configure(text=f"稀有度（0..{cap}）")
        self.rarity_status_var.set(
            f"当前 {view.rarity}{colored}（{view.rarity_name}）。范围 0..{cap}"
            f"（按大类「饰品」）；颜色对照 {RARITY_COLOR_HINT}；"
            f"{limits.describe_origin(self.progression)}")
        self.rarity_status_label.configure(foreground="#1a7f37")
        self._set_rarity_enabled(True)

    def apply_rarity_to_selection(self) -> None:
        """Change the selected record's 稀有度 (memory only; 写入存档 commits)."""
        if not self._require_accessory_selection():
            return
        text = self.rarity_var.get().strip()
        try:
            rarity = int(text, 10)
        except ValueError:
            messagebox.showwarning("提示", f"稀有度必须是整数：{text!r}")
            return
        target = self.selected_accessory
        view = self._selected_view()
        cap = self.rarity_cap_for_record(view.record_type) if view else None
        cap_text = "（这条记录的种类不在物品总目录里，引擎会拒绝）" if cap is None \
            else f"0..{cap}"
        raises_with_special = rarity > view.rarity and self._grace_slot_index(view) is not None
        fixed_set_id = int(getattr(view, "fixed_set_id", 0) or 0)
        if not fixed_set_id:
            item = self.equipment_item_db.lookup(view.record_type) if self.equipment_item_db is not None else None
            fixed_set_id = int(getattr(item, "fixed_set_id", 0) or 0) if item is not None else 0
        set_plus_rule = (
            "· 固定套装物品升品质到 5：写入原生套装+ 位（record+0x18 位19），套装词条显示为名称+、橙色；\n"
            if rarity == 5 and rarity > view.rarity and fixed_set_id else "")
        slot_rule = (
            "· 提升品质会触发自动迁移：原恩宠/套装词条整槽（含标识）移到新品质新增的"
            "最后可修改槽（品质4→5 通常为第6槽），原槽变空；不会覆盖已有词条；\n"
            if raises_with_special else
            "· 只写入品质字段（+0x30 的低 4 位；写成 0 时才顺带清 +0x31 的低 4 位），"
            "词条、等级、+值、标识都不动；\n"
        )
        if not messagebox.askokcancel(
            "确认修改稀有度",
            f"把记录 #{target} 的稀有度改成 {rarity}？\n\n"
            + slot_rule +
            set_plus_rule +
            f"· 合法范围 {cap_text}（按大类取，上限表见 limits.py）；\n"
            f"· 颜色对照 {RARITY_COLOR_HINT}；橙色（5）是否可达以当前存档上限为准；\n"
            "· 存档写入前会自动备份，出问题可以用「回滚」恢复。",
            icon="warning",
        ):
            return
        known_ids = accessory_catalog_ids(self.affix_db)
        try:
            plan = plan_rarity_edit(self.decrypted, target, rarity,
                                    affix_db=self.affix_db, known_ids=known_ids,
                                    layout=self.layout)
            self.decrypted = apply_rarity_edits(
                self.decrypted, [plan], grace_db=self.grace_db)
        except Exception as error:  # noqa: BLE001 - surfaced through the GUI
            messagebox.showerror("错误", str(error))
            return
        layout = inspect_layout(self.decrypted, known_ids=known_ids)
        self._populate_accessories(
            (self.decrypted,
             list_accessories(self.decrypted, layout=layout, known_ids=known_ids),
             self.checksum_ok, layout),
            keep_selection=True,
        )
        self.tree.selection_set(str(target))
        self.selected_accessory = target
        self._on_accessory_selected()
        self._status(f"记录 #{target} 的稀有度已改为 {rarity}（尚未写入存档）")

    def apply_plus_to_selection(self) -> None:
        """Change the selected record's +值 (memory only; 写入存档 commits)."""
        if not self._require_accessory_selection():
            return
        text = self.plus_var.get().strip()
        try:
            value = int(text, 10)
        except ValueError:
            messagebox.showwarning("提示", f"+值必须是整数：{text!r}")
            return
        target = self.selected_accessory
        if not messagebox.askokcancel(
            "确认修改 +值",
            f"把记录 #{target} 的 +值改成 {value}？\n\n"
            "· 只写入 +值 字段（+0x0A）与校验和，词条、等级、标识都不动；\n"
            f"· 合法范围 0..{limits.plus_cap('饰品', self.progression)}（随存档解锁上限变化）；\n"
            "· 该字段已在游戏内确认就是物品卡上的 +值，改完请进游戏复核；\n"
            "· 存档写入前会自动备份，出问题可以用「回滚」恢复。",
            icon="warning",
        ):
            return
        known_ids = accessory_catalog_ids(self.affix_db)
        try:
            plan = plan_plus_edit(self.decrypted, target, value,
                                  affix_db=self.affix_db, known_ids=known_ids,
                                  layout=self.layout)
            self.decrypted = apply_plus_edits(self.decrypted, [plan])
        except Exception as error:  # noqa: BLE001 - surfaced through the GUI
            messagebox.showerror("错误", str(error))
            return
        layout = inspect_layout(self.decrypted, known_ids=known_ids)
        self._populate_accessories(
            (self.decrypted,
             list_accessories(self.decrypted, layout=layout, known_ids=known_ids),
             self.checksum_ok, layout),
            keep_selection=True,
        )
        self.tree.selection_set(str(target))
        self.selected_accessory = target
        self._on_accessory_selected()
        self._status(f"记录 #{target} 的 +值已改为 {value}（尚未写入存档）")

    # -- 写入门禁：游戏运行中必须确认“停在标题界面” ------------------------
    def _on_title_screen_toggled(self) -> None:
        """Reflect the acknowledgement in the status line as soon as it changes."""
        if self.title_screen_var.get():
            self._status("已确认游戏停在标题界面——现在允许写入存档"
                         "（每次写入后该确认会自动取消）。")
        else:
            self._status("已取消“停在标题界面”的确认；游戏运行中写入会被拒绝。")

    def _title_screen_confirmed(self) -> bool:
        """True when the game is not running, or the operator ticked the box.

        The game only holds a save in memory after it has been loaded, so writing
        from the title screen cannot be overwritten by it.  Without the tick, a
        running game means refusal — there is no silent override.
        """
        return not running_game_processes() or bool(self.title_screen_var.get())

    def _refuse_running_game(self, what: str) -> bool:
        """Return True when the write must stop, after telling the user why."""
        running = running_game_processes()
        if self._title_screen_confirmed():
            return False
        messagebox.showwarning(
            "游戏正在运行",
            "检测到 " + "、".join(running) + " 正在运行。\n\n"
            f"{what}只能在下面两种情况下进行：\n"
            "  1. 完全退出游戏；或\n"
            "  2. 游戏停在【标题界面】（尚未载入存档），并在窗口底部勾选\n"
            "     「我确认：游戏正在运行，但停留在标题界面」这个确认框。\n\n"
            "在游戏内的存档中写入会被游戏下次保存覆盖，所以这里直接拒绝。",
        )
        self._status(f"已拒绝{what}：游戏正在运行且未勾选“停在标题界面”的确认。")
        return True

    def backup_save(self) -> None:
        if self.selected_save is None:
            messagebox.showwarning("提示", "请先选择存档")
            return
        save = self.selected_save
        crypto = self.crypto

        def worker() -> tuple[str, str]:
            return "backup", str(create_backup(save.path, state_root=self.state_root,
                                               crypto=crypto))

        self._run_worker(worker)

    # ------------------------------------------------------------- restore

    def restore_save(self) -> None:
        """Pick a plaintext backup and put it back into the save file."""
        if self.selected_save is None:
            messagebox.showwarning("提示", "请先选择存档")
            return
        save = self.selected_save
        try:
            entries = list_backups(save.path, self.state_root)
        except (SaveError, ValueError) as error:
            messagebox.showinfo(
                "无法定位备份目录",
                f"该存档路径无法对应到备份目录：\n{save.path}\n\n{error}",
            )
            return
        if not entries:
            messagebox.showinfo(
                "没有可用备份",
                "该存档还没有备份。\n\n"
                f"备份目录：\n{self._backup_directory_hint(save.path)}\n\n"
                "写入存档前会自动备份，也可以用「备份存档」先手动备份一份。",
            )
            return
        chosen = self._choose_backup_dialog(entries)
        if chosen is None:
            return
        self._restore_selected_backup(save, chosen)

    def _backup_directory_hint(self, save_path: Path) -> str:
        """The backup directory for a save, or an explanation when unknowable.

        The path shape (``<state root>/account-<id>/slot-<NN>``) needs the Steam
        account id from the save path, which a hand-copied file elsewhere on disk
        does not carry.
        """
        try:
            return str(backup_directory_for(save_path, self.state_root))
        except (SaveError, ValueError):
            return ("（无法从该路径识别账号/栏位；可在 config/editor.json 中"
                    "用 backup_root 指定备份目录）")

    def _choose_backup_dialog(self, entries: tuple[BackupEntry, ...]) -> BackupEntry | None:
        """Modal list of backups (newest first); returns the picked entry."""
        dialog = tk.Toplevel(self)
        dialog.title("选择要恢复的备份")
        dialog.transient(self)
        dialog.geometry("720x360")
        ttk.Label(
            dialog,
            text=("选择一个备份恢复。备份是解密后的明文，恢复时会重新加密写回存档；\n"
                  "恢复前会自动把当前存档另存一份，因此恢复本身也可以撤销。"),
            justify=tk.LEFT,
        ).pack(anchor=tk.W, padx=10, pady=(10, 4))

        frame = ttk.Frame(dialog)
        frame.pack(fill=tk.BOTH, expand=True, padx=10)
        listbox = tk.Listbox(frame, height=10, activestyle="dotbox")
        scrollbar = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=listbox.yview)
        listbox.configure(yscrollcommand=scrollbar.set)
        listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        for index, entry in enumerate(entries, start=1):
            note = "" if entry.integrity_ok else "  ⚠ 校验不符"
            listbox.insert(tk.END, f"{index:>3}. {entry.when}   "
                                   f"{entry.plain_size / 1024 / 1024:.1f} MB{note}")
        listbox.selection_set(0)
        listbox.see(0)

        ttk.Label(dialog, text=f"备份目录：{entries[0].plain_path.parent}",
                  foreground="#666666", wraplength=680,
                  justify=tk.LEFT).pack(anchor=tk.W, padx=10, pady=(4, 0))
        chosen: list[BackupEntry] = []

        def accept() -> None:
            selection = listbox.curselection()
            if not selection:
                return
            chosen.append(entries[selection[0]])
            dialog.destroy()

        buttons = ttk.Frame(dialog, padding=(10, 8))
        buttons.pack(fill=tk.X)
        ttk.Button(buttons, text="恢复此备份", command=accept).pack(side=tk.RIGHT)
        ttk.Button(buttons, text="取消", command=dialog.destroy).pack(side=tk.RIGHT, padx=6)
        listbox.bind("<Double-Button-1>", lambda _event: accept())
        dialog.protocol("WM_DELETE_WINDOW", dialog.destroy)

        dialog.grab_set()
        self.wait_window(dialog)
        return chosen[0] if chosen else None

    def _restore_selected_backup(self, save: SaveDescriptor, entry: BackupEntry) -> None:
        if self._refuse_running_game("恢复备份"):
            return
        running = running_game_processes()
        warning = ""
        if entry.slot_index is not None and entry.slot_index != save.slot_index:
            warning += (f"\n\n⚠ 该备份来自栏位 {entry.slot_index:02d}，"
                        f"当前存档是栏位 {save.slot_index:02d}——请确认内容无误。")
        if running:
            warning += ("\n\n检测到 " + "、".join(running) + " 正在运行，"
                        "你已确认它停在【标题界面】；"
                        "若其实已载入过存档，请先完全退出游戏，"
                        "否则恢复的内容会被游戏下次保存覆盖。")
        if not messagebox.askyesno(
            "确认恢复",
            f"将用以下备份覆盖当前存档：\n{entry.plain_path}\n"
            f"备份时间：{entry.when}\n\n"
            + SAVE_WRITE_REQUIREMENT + "\n\n"
            "（当前存档会先自动备份一份，可再恢复回来。）\n\n"
            + DISCLAIMER + warning + "\n\n确认继续吗？",
        ):
            return

        dry_run = bool(self.dry_run_var.get())
        verify = bool(self.verify_var.get())
        crypto = self.crypto

        def worker() -> tuple[str, dict]:
            result = restore_backup(
                save, entry, crypto=crypto, state_root=self.state_root,
                dry_run=dry_run, verify=verify, allow_game_running=True,
            )
            return ("restore_dry_run" if result.get("dry_run") else "restored"), result

        self._run_worker(worker)

    def _refresh_dry_run_hint(self) -> None:
        """勾选【仅演练（不写入）】时显示醒目提示，取消勾选就清空。"""
        self.dry_run_hint_var.set(DRY_RUN_HINT if self.dry_run_var.get() else "")

    def write_save(self) -> None:
        if self.decrypted is None or self.selected_save is None:
            messagebox.showwarning("提示", "请先读取数据")
            return
        # 写入前的最后一道闸门：只拦**这次新引入**的违规（预先存在的不拦）。
        violations = new_record_violations(
            self.decrypted, self.baseline,
            affix_db=self.affix_db, soul_db=self.soul_db,
            pools=self.equipment_pools, grace_db=self.grace_db,
            item_db=self.equipment_item_db, layout=self.layout,
        )
        if violations:
            listed = "\n· ".join(violations[:8])
            more = f"\n（另有 {len(violations) - 8} 条同类问题）" if len(violations) > 8 else ""
            messagebox.showerror(
                "拒绝写入：存在新引入的违规",
                "内存里的数据有不符合合法规则的地方，因此本次没有写入任何文件：\n\n· "
                + listed + more
                + "\n\n请按提示改回合法状态（或重新【读取数据】放弃本次改动）后再写入。",
            )
            self._status("拒绝写入：存在新引入的违规，未写入任何文件")
            return
        if self._refuse_running_game("写入存档"):
            return
        running = running_game_processes()
        warning = ""
        if running:
            warning = (
                "\n\n你已确认游戏停在【标题界面】。\n"
                "如果你其实已经载入过存档（哪怕现在回到标题），请先完全退出游戏，"
                "否则写进去的修改会被游戏下次保存覆盖。"
            )
        dry_run = bool(self.dry_run_var.get())
        if not messagebox.askyesno(
            "确认写入",
            (DRY_RUN_CONFIRM_NOTE + "\n\n" if dry_run else "")
            + "即将把修改写入存档（会自动备份原存档）。\n\n"
            + SAVE_WRITE_REQUIREMENT + "\n\n"
            + DISCLAIMER + warning + "\n\n确认继续吗？",
        ):
            return

        verify = bool(self.verify_var.get())
        save = self.selected_save
        data = self.decrypted
        crypto = self.crypto

        def worker() -> tuple[str, dict]:
            result = commit_save(
                save, data, crypto=crypto, state_root=self.state_root,
                dry_run=dry_run, verify=verify, allow_game_running=True,
            )
            return ("dry_run" if result.get("dry_run") else "written"), result

        self._run_worker(worker)


def _hide_own_console() -> None:
    """Hide the console a double-clicked frozen build starts with.

    A console-subsystem executable gets a console window whether or not it was
    started from a terminal.  The window is hidden only when this process is the
    sole owner of that console, so running ``Nioh3EquipmentAffixEditor.exe`` from an
    existing shell never hides the user's own terminal.  Best effort by design:
    a failure here must not stop the GUI from opening.
    """
    if not paths.is_frozen() or os.name != "nt":
        return
    try:
        import ctypes  # noqa: PLC0415 - Windows-only, imported on demand

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        process_ids = (ctypes.c_ulong * 4)()
        attached = kernel32.GetConsoleProcessList(process_ids, 4)
        if attached <= 1:
            window = kernel32.GetConsoleWindow()
            if window:
                ctypes.WinDLL("user32", use_last_error=True).ShowWindow(window, 0)
    except Exception:  # noqa: BLE001 - cosmetic only
        return


def main(config: EditorConfig | None = None) -> int:
    if config is None:
        try:
            config = load_config()
        except ConfigError as error:
            messagebox.showerror("配置文件错误", str(error))
            return 2
    _hide_own_console()
    app = AccessoryEditorApp(config)
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
