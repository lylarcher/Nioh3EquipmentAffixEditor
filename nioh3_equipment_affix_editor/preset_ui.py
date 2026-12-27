"""槽位预设面板：直接按词条池编排七槽，不依赖存档里选中的模板物品。"""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from .theme import FONT_UI, PALETTE
from .userdata import PRESET_SCOPE_LABELS, preset_edits_for_target
from .i18n import tr
from .affixdb import keyword_tokens, text_matches_all_keywords

EMPTY_SLOT_TEXT = "（未设置：套用时保留目标物品此槽）"
EFFECT_COUNT = 7
_ANY = object()


class PresetEditorDialog(tk.Toplevel):
    """七槽词条池编辑器。每槽可为空；保存后写入本机 user-library.json。"""

    def __init__(self, panel: "PresetPanel", *, preset=None, scope: str) -> None:
        super().__init__(panel.winfo_toplevel())
        self.panel = panel
        self.app = panel.app
        self.preset = preset
        self.original_name = preset.name if preset is not None else None
        self.original_scope = scope
        self.title(tr("编辑预设" if preset is not None else "新建预设", "Edit Preset" if preset is not None else "New Preset") + f" · {PRESET_SCOPE_LABELS.get(scope, scope)}")
        self.configure(bg=PALETTE["bg"])
        self.resizable(True, True)
        try:
            self.transient(panel.winfo_toplevel())
            self.geometry("840x560")
            self.minsize(720, 500)
        except Exception:  # noqa: BLE001
            pass
        self.scope_var = tk.StringVar(value=PRESET_SCOPE_LABELS.get(scope, scope))
        self.name_var = tk.StringVar(value=preset.name if preset is not None else "")
        self.slot_vars = [tk.StringVar(value="") for _ in range(EFFECT_COUNT)]
        self.slot_combos: list[ttk.Combobox] = []
        self._choosing: list[tuple[str, int, str]] = []
        self._by_display: dict[str, tuple[int, str]] = {}
        self._build(scope, preset)

    def _build(self, scope: str, preset) -> None:
        p = PALETTE
        header = tk.Frame(self, bg=p["panel"], highlightbackground=p["line"], highlightthickness=1)
        header.pack(fill=tk.X, padx=16, pady=(16, 10))
        tk.Label(header, text="按词条池编排预设", bg=p["panel"], fg=p["text"],
                 font=(FONT_UI, 16, "bold")).pack(side=tk.LEFT, padx=16, pady=12)
        tk.Label(header, text="不需要先选物品；每槽留空则套用时保留目标槽原词条",
                 bg=p["panel"], fg=p["muted"], font=(FONT_UI, 10)).pack(side=tk.LEFT, pady=12)
        form = tk.Frame(self, bg=p["panel"], highlightbackground=p["line"], highlightthickness=1)
        form.pack(fill=tk.BOTH, expand=True, padx=16, pady=(0, 10))
        row0 = ttk.Frame(form)
        row0.pack(fill=tk.X, padx=18, pady=(16, 6))
        ttk.Label(row0, text="预设范围:").pack(side=tk.LEFT)
        labels = [PRESET_SCOPE_LABELS.get(s, s) for s in self.panel._author_scopes]
        self.scope_combo = ttk.Combobox(row0, state="readonly", width=16, textvariable=self.scope_var, values=labels)
        self.scope_combo.pack(side=tk.LEFT, padx=(6, 20))
        ttk.Label(row0, text="预设名称:").pack(side=tk.LEFT)
        self.name_entry = ttk.Entry(row0, textvariable=self.name_var, width=28)
        self.name_entry.pack(side=tk.LEFT, padx=6)
        if preset is not None:
            self.scope_combo.state(["disabled"])
        else:
            self.scope_combo.bind("<<ComboboxSelected>>", lambda _event: self._on_scope_changed())
        ttk.Label(form, text="在槽里输入关键词可收窄本池下拉；请从带 [0x编号] 的候选里选择。留空槽不会清空目标物品的对应槽。",
                  foreground=p["muted"], background=p["panel"]).pack(anchor=tk.W, padx=20, pady=(0, 6))
        self.rows_frame = ttk.Frame(form)
        self.rows_frame.pack(fill=tk.BOTH, expand=True, padx=18, pady=(0, 8))
        for index in range(EFFECT_COUNT):
            row = ttk.Frame(self.rows_frame)
            row.pack(fill=tk.X, pady=4)
            ttk.Label(row, text=f"槽{index + 1}:", width=6).pack(side=tk.LEFT)
            combo = ttk.Combobox(row, textvariable=self.slot_vars[index], width=68, values=())
            combo.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 6))
            combo.bind("<KeyRelease>", lambda _e, i=index: self._filter_slot(i))
            combo.bind("<FocusOut>", lambda _e, i=index: self._normalize_slot(i))
            ttk.Button(row, text="清空此槽", command=lambda i=index: self._clear_slot(i)).pack(side=tk.LEFT)
            self.slot_combos.append(combo)
        self.hint_var = tk.StringVar(value="")
        ttk.Label(form, textvariable=self.hint_var, foreground=p["accent"], background=p["panel"],
                  font=(FONT_UI, 10)).pack(anchor=tk.W, padx=20, pady=(0, 10))
        bottom = ttk.Frame(self)
        bottom.pack(fill=tk.X, padx=16, pady=(0, 16))
        ttk.Button(bottom, text="取消", command=self.destroy).pack(side=tk.RIGHT, padx=(8, 0))
        ttk.Button(bottom, text="保存预设到本机", style="Accent.TButton", command=self._save).pack(side=tk.RIGHT)
        self._load_scope_choices(scope)
        if preset is not None:
            for slot in preset.slots:
                if 0 <= slot.slot_index < EFFECT_COUNT:
                    self.slot_vars[slot.slot_index].set(self._display_for(slot.effect_id))
        self.bind("<Escape>", lambda _event: self.destroy())
        try:
            self.after_idle(self.name_entry.focus_set)
        except Exception:  # noqa: BLE001
            pass
        helper = getattr(self.app, "_i18n_helper", None)
        if helper is not None and helper.english:
            for widget in helper._walk(self):
                helper._localize_widget(widget, True)

    def _scope_key(self) -> str:
        text = self.scope_var.get()
        for key in self.panel._author_scopes:
            if PRESET_SCOPE_LABELS.get(key, key) == text:
                return key
        return self.panel._author_scopes[0]

    def _entries(self, scope: str) -> list[tuple[int, str]]:
        try:
            entries = self.panel._entries_for_scope(scope)
        except Exception:  # noqa: BLE001
            entries = []
        out, seen = [], set()
        for effect_id, label in entries:
            if effect_id in seen:
                continue
            seen.add(effect_id)
            out.append((effect_id, label))
        return out

    def _favorites_only(self) -> bool:
        try:
            return bool(self.panel._favorite_only_cb())
        except Exception:  # noqa: BLE001
            return False

    def _constraint_hint(self, scope: str, *, count: int) -> str:
        label = PRESET_SCOPE_LABELS.get(scope, scope)
        if self._favorites_only():
            if scope.startswith("armor_"):
                return (f"当前范围「{label}」：已勾选只从本池喜爱词条里选——只列出"
                        f"该部位能够出现、且已在本池收藏的非固定词条（{count} 条）。")
            return (f"当前范围「{label}」：已勾选只从本池喜爱词条里选——只列出"
                    f"本池已收藏且可写入预设的非固定词条（{count} 条）。")
        if scope.startswith("armor_"):
            return (f"当前范围「{label}」：只列出该防具部位能够出现的非固定词条"
                    "（按装备种类标签过滤）。")
        return f"当前范围「{label}」：候选为该范围可写入预设的非固定词条（{count} 条）。"

    def _load_scope_choices(self, scope: str) -> None:
        choices = []
        for effect_id, label in self._entries(scope):
            display = f"{label}  [{effect_id:#06x}]"
            choices.append((display, effect_id, label))
        self._choosing = choices
        self._by_display = {text: (effect_id, label) for text, effect_id, label in choices}
        values = tuple(text for text, _eid, _label in choices)
        for combo in self.slot_combos:
            combo.configure(values=values)
        self.hint_var.set(self._constraint_hint(scope, count=len(choices)))

    def refresh_from_constraints(self) -> None:
        """喜爱池/「只从本池喜爱里选」改变时更新候选，不丢失仍合法的已选槽。"""
        scope = self._scope_key() if self.preset is None else self.original_scope
        previous = [var.get() for var in self.slot_vars]
        self._load_scope_choices(scope)
        cleared: list[int] = []
        for index, text in enumerate(previous):
            if text and text not in self._by_display:
                self.slot_vars[index].set("")
                cleared.append(index + 1)
        if cleared:
            self.hint_var.set(
                self._constraint_hint(scope, count=len(self._choosing)).rstrip("。")
                + f"。不再符合当前候选范围的槽 {'、'.join(map(str, cleared))} 已清空。")

    def _display_for(self, effect_id: int) -> str:
        for text, eid, _label in self._choosing:
            if eid == effect_id:
                return text
        return f"{effect_id:#010x}（不在当前预设候选范围：不属于该范围或未在已收藏筛选中）"

    def _on_scope_changed(self) -> None:
        scope = self._scope_key()
        for var in self.slot_vars:
            var.set("")
        self._load_scope_choices(scope)
        self.title(f"新建预设 · {PRESET_SCOPE_LABELS.get(scope, scope)}")
        if self._favorites_only():
            self.hint_var.set(
                self.hint_var.get() + "原已选槽位已清空，请重新从当前收藏候选中选择。")
        elif scope.startswith("armor_"):
            self.hint_var.set(
                f"已切换到 {PRESET_SCOPE_LABELS.get(scope, scope)} 词条池"
                "（原已选槽位已清空，请重新选择；防具预设按部位限定候选）")
        else:
            self.hint_var.set(
                f"已切换到 {PRESET_SCOPE_LABELS.get(scope, scope)} 词条池"
                "（原已选槽位已清空，请重新选择）")

    def _clear_slot(self, index: int) -> None:
        self.slot_vars[index].set("")
        self.hint_var.set(f"槽{index + 1} 已留空：套用预设时保留目标物品此槽的原词条")

    def _filter_slot(self, index: int) -> None:
        if self.slot_vars[index].get() == EMPTY_SLOT_TEXT:
            return
        typed = self.slot_vars[index].get().strip()
        all_texts = tuple(text for text, _eid, _label in self._choosing)
        if not keyword_tokens(typed) or typed.lower() in (text.lower() for text in all_texts):
            return
        matches = tuple(text for text, _eid, _label in self._choosing
                        if text_matches_all_keywords(text, typed))
        self.slot_combos[index].configure(values=matches[:100] if matches else ())
        self.hint_var.set(f"槽{index + 1}：空格分词逐词 AND，关键词匹配 {len(matches)} 条" +
                          ("，请从下拉选择" if len(matches) > 1 else ""))

    def _normalize_slot(self, index: int) -> None:
        """Leave focus: replace a uniquely resolved query with its canonical label.

        Ambiguous/no-match text is left untouched for the user to refine; since
        the resolve helper shares the multi-keyword AND filter, tabbing out
        after typing a unique space-separated query cleanly resolves the slot.
        """
        text = self.slot_vars[index].get().strip()
        if not text or text == EMPTY_SLOT_TEXT:
            return
        try:
            found = self._resolve(text)
        except ValueError:
            return
        if found is not None:
            self.slot_vars[index].set(self._display_for(found[0]))

    def _resolve(self, text: str) -> tuple[int, str] | None:
        typed = text.strip()
        if not typed or typed == EMPTY_SLOT_TEXT:
            return None
        exact = self._by_display.get(typed)
        if exact is not None:
            return exact
        matches = [(eid, label) for display, eid, label in self._choosing
                   if text_matches_all_keywords(display, typed)]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise ValueError(f"「{typed}」匹配 {len(matches)} 条，请从下拉列表选择带 [0x编号] 的具体词条")
        raise ValueError(f"「{typed}」不在本范围词条池里")

    def _save(self) -> None:
        scope = self._scope_key() if self.preset is None else self.original_scope
        name = self.name_var.get().strip()
        if not name:
            messagebox.showwarning("预设未保存", "请先给预设起个名字。", parent=self)
            self.name_entry.focus_set()
            return
        slots: dict[int, int] = {}
        try:
            for index, var in enumerate(self.slot_vars):
                found = self._resolve(var.get())
                if found is not None:
                    slots[index] = found[0]
        except ValueError as error:
            messagebox.showwarning("预设未保存", str(error), parent=self)
            return
        if not slots:
            messagebox.showwarning("预设未保存", "七个槽全部为空，没有可保存的词条。请至少为一个槽选择词条。", parent=self)
            return
        old_scope, old_name = self.original_scope, self.original_name
        try:
            self.app.userdata.save_preset(scope, name, slots)
            if self.preset is not None and (old_name != name or old_scope != scope):
                self.app.userdata.delete_preset(old_scope, old_name or "")
        except Exception as error:  # noqa: BLE001
            messagebox.showerror("预设未保存", str(error), parent=self)
            return
        self.panel._on_editor_saved(scope, name, slots)
        self.destroy()


class PresetPanel(ttk.LabelFrame):
    """底部紧凑预设栏：新建/编辑弹窗直接选池；套用仍只改目标已有可编辑槽。"""

    def __init__(self, parent, app, *, get_view, scope_for, apply_skip,
                 label_for, apply_callback, author_scopes, entries_for_scope,
                 favorite_only_cb=None):
        super().__init__(parent, text="槽位预设（直接按词条池编辑；空槽套用时保留目标原词条）", padding=(8, 2))
        self.app = app
        self._get_view = get_view
        self._scope_for = scope_for
        self._apply_skip = apply_skip
        self._label_for = label_for
        self._apply_callback = apply_callback
        self._author_scopes = tuple(author_scopes)
        self._entries_for_scope = entries_for_scope
        #: 当前页“只从本池喜爱词条里选”开关；预设编辑器候选与常规槽使用同一开关。
        self._favorite_only_cb = favorite_only_cb if favorite_only_cb is not None else (lambda: False)
        self._scope: str | None = None
        self.editor_window: PresetEditorDialog | None = None
        p = PALETTE
        row = ttk.Frame(self)
        row.pack(fill=tk.X, side=tk.TOP)
        ttk.Label(row, text="预设范围:", font=(FONT_UI, 9)).pack(side=tk.LEFT)
        self.scope_var = tk.StringVar(value=PRESET_SCOPE_LABELS.get(self._author_scopes[0], self._author_scopes[0]))
        labels = tuple(PRESET_SCOPE_LABELS.get(s, s) for s in self._author_scopes)
        self.author_combo = ttk.Combobox(row, state="readonly", width=14, textvariable=self.scope_var, values=labels)
        self.author_combo.pack(side=tk.LEFT, padx=(4, 8))
        self.author_combo.bind("<<ComboboxSelected>>", lambda _event: self.refresh_choices())
        ttk.Button(row, text="＋ 新建预设…", style="AccentSmall.TButton", command=self.open_new).pack(side=tk.LEFT, padx=2)
        ttk.Button(row, text="编辑所选…", style="Small.TButton", command=self.open_selected).pack(side=tk.LEFT, padx=2)
        row2 = ttk.Frame(self)
        row2.pack(fill=tk.X, side=tk.TOP, pady=(2, 0))
        ttk.Label(row2, text="已有预设:", font=(FONT_UI, 9)).pack(side=tk.LEFT)
        self.choice_var = tk.StringVar(value="")
        self.choice = ttk.Combobox(row2, state="readonly", width=18, textvariable=self.choice_var, values=())
        self.choice.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=4)
        ttk.Button(row2, text="套用到当前物品", style="Small.TButton", command=self.apply_chosen).pack(side=tk.LEFT, padx=2)
        ttk.Button(row2, text="删除所选预设", style="Small.TButton", command=self.delete_chosen).pack(side=tk.LEFT, padx=2)
        self.status_var = tk.StringVar(value="无需先选物品：点【＋ 新建预设…】直接按词条池搭七槽。只存本机；未设置的槽套用时不会清空目标。")
        ttk.Label(self, textvariable=self.status_var, style="Muted.TLabel",
                  anchor=tk.W, width=68).pack(side=tk.TOP, fill=tk.X, pady=(1, 0))
        self.refresh_choices()

    def _author_scope_key(self) -> str:
        text = self.scope_var.get()
        for key in self._author_scopes:
            if PRESET_SCOPE_LABELS.get(key, key) == text:
                return key
        return self._author_scopes[0]

    def _set_author_scope(self, scope: str | None) -> None:
        if scope in self._author_scopes:
            self.scope_var.set(PRESET_SCOPE_LABELS.get(scope, scope))

    def refresh_choices(self, view=_ANY, *, select: str | None = None) -> None:
        """按作者范围列已有预设；明确传入目标记录时，范围跟随该物品部位。"""
        if view is not _ANY and view is not None:
            target = self._scope_for(view)
            self._set_author_scope(target)
            self._scope = target
        else:
            self._scope = self._author_scope_key()
        scope = self._author_scope_key()
        names = [p.name for p in self.app.userdata.presets_for(scope)]
        self.choice.configure(values=tuple(names))
        keep = select if select is not None else self.choice_var.get()
        self.choice_var.set(keep if keep in names else (names[0] if names else ""))

    def open_new(self) -> None:
        if self.editor_window is not None and self.editor_window.winfo_exists():
            self.editor_window.lift(); self.editor_window.focus_set(); return
        self.editor_window = PresetEditorDialog(self, scope=self._author_scope_key())

    def open_selected(self) -> None:
        if self.editor_window is not None and self.editor_window.winfo_exists():
            self.editor_window.lift(); self.editor_window.focus_set(); return
        scope = self._author_scope_key()
        self._scope = scope
        name = self.choice_var.get().strip()
        preset = self.app.userdata.find_preset(scope, name) if name else None
        if preset is None:
            messagebox.showwarning("编辑预设", "请先在「已有预设」里选择要编辑的预设；要新建请点【＋ 新建预设…】。")
            return
        self.editor_window = PresetEditorDialog(self, preset=preset, scope=scope)

    def refresh_editor_constraints(self) -> None:
        """喜爱词条或“只从本池喜爱词条里选”变化时，刷新已打开的预设编辑器。"""
        editor = self.editor_window
        if editor is None:
            return
        try:
            if editor.winfo_exists():
                editor.refresh_from_constraints()
        except (AttributeError, tk.TclError):
            pass

    def _on_editor_saved(self, scope: str, name: str, slots: dict[int, int]) -> None:
        self._set_author_scope(scope)
        self._scope = scope
        self.refresh_choices(select=name)
        labels = []
        for index in sorted(slots):
            label = self._label_for(slots[index])
            labels.append(f"槽{index + 1}={label}")
        self.status_var.set(f"已保存预设「{name}」到 {PRESET_SCOPE_LABELS.get(scope, scope)}：" + "、".join(labels)
                            + "。其余槽未设置，套用时保留目标物品原词条。只存本机，未写存档。")

    def apply_chosen(self) -> None:
        view = self._get_view()
        target_scope = self._scope_for(view) if view is not None else None
        scope = self._author_scope_key()
        name = self.choice_var.get().strip()
        preset = self.app.userdata.find_preset(scope, name) if name else None
        if view is None or target_scope is None or preset is None:
            messagebox.showwarning("提示", "请先选中要修改的物品，并在「已有预设」里选择一个与它范围匹配的预设。")
            return
        if target_scope != scope:
            messagebox.showwarning("提示", f"当前物品属于 {PRESET_SCOPE_LABELS.get(target_scope, target_scope)}，"
                                   f"而选中的预设属于 {PRESET_SCOPE_LABELS.get(scope, scope)}。请先在上方切换预设范围。")
            return
        edits = preset_edits_for_target(
            preset, target_effect_ids=tuple(e.effect_id for e in view.effects),
            fixed_slots=frozenset(self._apply_skip(view)))
        if not edits:
            messagebox.showwarning("提示", "这个预设设置的槽位在目标物品上全是固定词条或不存在，没有可套用的槽。")
            return
        try:
            message = self._apply_callback(view, target_scope, preset, edits)
        except Exception as error:  # noqa: BLE001
            messagebox.showerror("预设未套用", str(error))
            return
        configured = {slot.slot_index for slot in preset.slots}
        kept_untouched = [i + 1 for i in range(len(view.effects)) if i not in configured]
        self.status_var.set((message or f"已套用预设「{preset.name}」到内存（尚未写入存档）")
                            + f"；预设未设置的槽 {kept_untouched or '无'} 保留目标原词条（包括空槽）")
        self.refresh_choices(select=preset.name)

    def delete_chosen(self) -> None:
        name = self.choice_var.get().strip()
        scope = self._author_scope_key()
        if not name:
            return
        if not messagebox.askokcancel("删除预设", f"确定删除 {PRESET_SCOPE_LABELS.get(scope, scope)} 的预设「{name}」？"):
            return
        self.app.userdata.delete_preset(scope, name)
        self.refresh_choices()
        self.status_var.set(f"已删除预设「{name}」")
