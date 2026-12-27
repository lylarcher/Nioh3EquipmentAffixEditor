"""现代化仓库清理页签与离线图鉴页签（仅 tkinter/ttk，标准库）。"""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from . import equipmentdb, inventory, records
from .theme import FONT_MONO, FONT_UI, PALETTE

P = PALETTE
_LOCATION_ALL = "全部位置"
_BIG_ALL = "全部大类"
_RARITY_ALL = "全部品质"


class InventoryTab(ttk.Frame):
    """背包 / 仓库 / 绘卷的离线清单、筛选、快速选重复件与清理动作（先改内存）。"""

    def __init__(self, master, app) -> None:
        super().__init__(master, padding=(0, 0))
        self.app = app
        self.views: tuple[inventory.InventoryView, ...] = ()
        self._shown: tuple[inventory.InventoryView, ...] = ()
        self._by_row: dict[str, inventory.InventoryView] = {}
        self.status_var = tk.StringVar(value="读取存档后显示背包 / 仓库 / 绘卷清单")
        self._count_var = tk.StringVar(value="尚未读取")
        self._detail_var = tk.StringVar(value="选择一条或多条物品查看详情。")
        self._build()

    def _build(self) -> None:
        # Hero header
        hero = tk.Frame(self, bg=P["panel"], highlightbackground=P["line"], highlightthickness=1)
        hero.pack(fill=tk.X, padx=12, pady=(10, 8))
        tk.Label(hero, text="仓库与快速清理", bg=P["panel"], fg=P["text"],
                 font=(FONT_UI, 18, "bold")).pack(side=tk.LEFT, padx=(18, 12), pady=12)
        tk.Label(hero, text="背包 · 仓库 · 绘卷   |   离线清理只腾出槽位，不结算游戏内奖励", bg=P["panel"],
                 fg=P["muted"], font=(FONT_UI, 10)).pack(side=tk.LEFT, pady=12)
        tk.Label(hero, textvariable=self._count_var, bg=P["accent_soft"], fg=P["accent"],
                 font=(FONT_UI, 10, "bold"), padx=10, pady=4).pack(side=tk.RIGHT, padx=16)

        # Filter toolbar as a card
        bar = tk.Frame(self, bg=P["panel"], highlightbackground=P["line"], highlightthickness=1)
        bar.pack(fill=tk.X, padx=12, pady=(0, 8))
        tk.Label(bar, text="筛选", bg=P["panel"], fg=P["accent"], font=(FONT_UI, 10, "bold")).pack(side=tk.LEFT, padx=(14, 8), pady=10)
        self.location_var = tk.StringVar(value=_LOCATION_ALL)
        self.big_var = tk.StringVar(value=_BIG_ALL)
        self.rarity_var = tk.StringVar(value=_RARITY_ALL)
        self.keyword_var = tk.StringVar(value="")
        ttk.Combobox(bar, state="readonly", width=10, textvariable=self.location_var,
                     values=(_LOCATION_ALL, "背包", "仓库", "绘卷")).pack(side=tk.LEFT, padx=4)
        ttk.Combobox(bar, state="readonly", width=10, textvariable=self.big_var,
                     values=(_BIG_ALL, "武器", "防具", "饰品", "魂核", "绘卷")).pack(side=tk.LEFT, padx=4)
        ttk.Combobox(bar, state="readonly", width=9, textvariable=self.rarity_var,
                     values=(_RARITY_ALL, "0", "1", "2", "3", "4", "5")).pack(side=tk.LEFT, padx=4)
        entry = ttk.Entry(bar, width=26, textvariable=self.keyword_var)
        entry.pack(side=tk.LEFT, padx=6)
        entry.bind("<Return>", lambda _e: self.refresh_view())
        ttk.Button(bar, text="搜索 / 刷新", command=self.refresh_view).pack(side=tk.LEFT, padx=3)
        ttk.Button(bar, text="重置筛选", command=self.reset_filters).pack(side=tk.LEFT, padx=3)
        self.show_protected_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(bar, text="显示已保护", variable=self.show_protected_var,
                        command=self.refresh_view).pack(side=tk.LEFT, padx=8)
        for var in (self.location_var, self.big_var, self.rarity_var):
            var.trace_add("write", lambda *_a: self.refresh_view())

        # Main split
        mid = ttk.Panedwindow(self, orient=tk.HORIZONTAL)
        mid.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 6))
        table_card = tk.Frame(mid, bg=P["panel"], highlightbackground=P["line"], highlightthickness=1)
        columns = ("location", "big", "name", "level", "plus", "rarity", "stars", "status")
        self.tree = ttk.Treeview(table_card, columns=columns, show="headings", selectmode="extended", height=20)
        headings = {"location": "位置", "big": "大类", "name": "名称", "level": "等级", "plus": "+值",
                    "rarity": "品质", "stars": "★", "status": "保护状态"}
        widths = {"location": 58, "big": 58, "name": 250, "level": 56, "plus": 50, "rarity": 96, "stars": 36, "status": 140}
        for col in columns:
            self.tree.heading(col, text=headings[col])
            self.tree.column(col, width=widths[col], anchor=tk.W if col in ("name", "status") else tk.CENTER,
                             stretch=(col == "name"))
        for rarity, color in enumerate(P["rarity"]):
            self.tree.tag_configure(f"r{rarity}", foreground=color)
        self.tree.tag_configure("protected", background="#FAFAFC")
        ysb = ttk.Scrollbar(table_card, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=ysb.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        ysb.pack(side=tk.RIGHT, fill=tk.Y)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._on_select())
        mid.add(table_card, weight=4)

        side = tk.Frame(mid, bg=P["panel"], highlightbackground=P["line"], highlightthickness=1)
        tk.Label(side, text="清理动作", bg=P["panel"], fg=P["text"], font=(FONT_UI, 13, "bold")).pack(anchor=tk.W, padx=16, pady=(14, 2))
        tk.Label(side, text="先选物品；按钮只把记录恢复为游戏空槽（内存），再点底部【写入存档】。\n不结算分解/炼魂材料、奉献精华或常世残思；锁定/喜好/穿戴中的物品拒绝操作。",
                 bg=P["panel"], fg=P["muted"], font=(FONT_UI, 9), justify=tk.LEFT, wraplength=310).pack(anchor=tk.W, padx=16, pady=(0, 8))
        actions = (
            ("dismantle", "分解 · 武器 / 防具", "TButton"),
            ("soul_forge", "炼魂 · 武器 / 防具", "TButton"),
            ("offer", "奉献 · 武器/防具/饰品/魂核/绘卷", "TButton"),
            ("soul_offer", "供养魂核 · 魂核专用（常世残思）", "TButton"),
            ("delete", "直接删除 · 五类通用", "Danger.TButton"),
        )
        for action, label, style in actions:
            ttk.Button(side, text=label, style=style,
                       command=lambda a=action: self.apply_action(a)).pack(fill=tk.X, padx=16, pady=3)
        ttk.Separator(side).pack(fill=tk.X, padx=16, pady=8)
        ttk.Button(side, text="快速清理：选中同名重复的次级件", command=self.select_duplicates).pack(fill=tk.X, padx=16, pady=3)
        ttk.Button(side, text="取消全部选择", command=lambda: self.tree.selection_set(())).pack(fill=tk.X, padx=16, pady=3)
        tk.Label(side, text="提示：同品质/加值/等级/★数时保留先出现的那件；受保护件永不被快速选中。",
                 bg=P["panel"], fg=P["subtle_text"], font=(FONT_UI, 9), wraplength=310, justify=tk.LEFT).pack(anchor=tk.W, padx=16, pady=(4, 8))
        tk.Label(side, textvariable=self._detail_var, bg=P["panel"], fg=P["text"], font=(FONT_UI, 9),
                 wraplength=310, justify=tk.LEFT).pack(anchor=tk.W, padx=16, pady=(4, 10))
        mid.add(side, weight=1)

        foot = tk.Frame(self, bg=P["bg"])
        foot.pack(fill=tk.X, padx=12, pady=(0, 8))
        tk.Label(foot, textvariable=self.status_var, bg=P["bg"], fg=P["accent"], font=(FONT_UI, 10)).pack(side=tk.LEFT)

    def reset_filters(self) -> None:
        self.location_var.set(_LOCATION_ALL); self.big_var.set(_BIG_ALL)
        self.rarity_var.set(_RARITY_ALL); self.keyword_var.set(""); self.show_protected_var.set(True)

    def refresh(self, decrypted: bytes | None = None) -> None:
        data = self.app.decrypted if decrypted is None else decrypted
        if data is None:
            self.views = (); self.refresh_view(); return
        try:
            self.views = inventory.list_inventory(data)
        except Exception as error:  # noqa: BLE001
            self.views = (); self.status_var.set(f"清单不可用：{error}")
        # 清理后不能沿用旧行号：否则原第 N 行会自动“选中”刚顶替上来的另一件。
        self.tree.selection_set(())
        self.refresh_view()

    def refresh_view(self) -> None:
        rarity_filter = self.rarity_var.get()
        keyword = self.keyword_var.get().strip().lower()
        selected = set(self.tree.selection())
        self.tree.delete(*self.tree.get_children())
        self._by_row.clear()
        shown = []
        for view in self.views:
            if self.location_var.get() != _LOCATION_ALL and view.location != self.location_var.get(): continue
            if self.big_var.get() != _BIG_ALL and view.big != self.big_var.get(): continue
            if rarity_filter != _RARITY_ALL and view.rarity != int(rarity_filter): continue
            if not self.show_protected_var.get() and view.protected: continue
            if keyword and keyword not in f"{view.name} {view.big} {view.small} {view.rarity_name}".lower(): continue
            shown.append(view)
        self._shown = tuple(shown)
        for idx, view in enumerate(shown):
            iid = str(idx); self._by_row[iid] = view
            tags = [f"r{view.rarity}"] + (["protected"] if view.protected else [])
            self.tree.insert("", tk.END, iid=iid, values=(view.location, view.big, view.name, view.level,
                             f"+{view.plus}" if view.plus else "", f"{view.rarity} {view.rarity_name}",
                             view.star_count or "", view.reason or "可清理"), tags=tuple(tags))
        keep = [iid for iid in selected if iid in self._by_row]
        if keep: self.tree.selection_set(tuple(keep))
        counts = {}
        for v in self.views: counts[v.location] = counts.get(v.location, 0) + 1
        self._count_var.set(f"背包 {counts.get('背包',0)} · 仓库 {counts.get('仓库',0)} · 绘卷 {counts.get('绘卷',0)}")
        self.status_var.set(f"显示 {len(shown)} / 共 {len(self.views)} 条 · 已选 {len(self.tree.selection())} 条")
        self._on_select()

    def _on_select(self) -> None:
        picked = [self._by_row[i] for i in self.tree.selection() if i in self._by_row]
        if not picked:
            self._detail_var.set("选择一条或多条物品查看详情。"); return
        v = picked[0]
        detail = f"已选 {len(picked)} 条。\n{v.location} #{v.slot_index} · {v.name}\n{v.big}/{v.small} · Lv{v.level} · +{v.plus} · {v.rarity} {v.rarity_name} · ★{v.star_count}\n状态：{v.reason or '未保护，可离线清理'}"
        self._detail_var.set(detail)
        self.status_var.set(f"显示 {len(self._shown)} / 共 {len(self.views)} 条 · 已选 {len(picked)} 条")

    def selected_views(self) -> list[inventory.InventoryView]:
        return [self._by_row[i] for i in self.tree.selection() if i in self._by_row]

    def select_duplicates(self) -> None:
        candidates = inventory.suggest_duplicate_cleanup(self.views)
        keys = {v.key for v in candidates}
        # 候选来自整份清单：先恢复“全部”视图，避免当前筛选把待清理项藏起来。
        self.reset_filters()
        self.refresh_view()
        ids = tuple(iid for iid, v in self._by_row.items() if v.key in keys)
        self.tree.selection_set(ids)
        self._on_select()
        self.status_var.set(f"快速清理：已从全部清单里选中 {len(ids)} 条非保护的次级重复件，请复核后再选动作")

    def apply_action(self, action: str) -> None:
        picked = self.selected_views()
        if not picked:
            messagebox.showwarning("未选择物品", "请先在列表里选择要清理的物品（可按住 Ctrl / Shift 多选）。")
            return
        label = inventory.ACTION_LABELS[action]
        allowed = inventory.ALLOWED_ACTIONS[action]
        bad = [v.name for v in picked if v.big not in allowed]
        if bad:
            messagebox.showwarning("动作不适用", f"「{label}」只适用于：{'、'.join(sorted(allowed))}。\n不适用：{'、'.join(bad[:6])}")
            return
        if not messagebox.askokcancel("确认离线清理",
                f"将对选中的 {len(picked)} 条执行【{label}】？\n\n"
                "· 只修改当前内存副本，点【写入存档】后才会落盘并自动备份；\n"
                "· 仅把物品记录恢复为游戏空槽 / 清空绘卷类型字，腾出位置；\n"
                "· 不结算游戏内奖励：分解材料、炼魂材料、奉献精华/道具、供养常世残思都不会增加；\n"
                "· 锁定、喜好、穿戴中、阴阳箱中的物品会被整批拒绝。\n\n"
                f"前几项：{'、'.join(v.name for v in picked[:5])}", icon="warning"):
            return
        try:
            out, removed, checksum = inventory.apply_cleanup(self.app.decrypted, picked, action=action)
        except Exception as error:  # noqa: BLE001
            messagebox.showerror("清理被拒绝", str(error)); return
        self.app.decrypted = out
        self.app.refresh_all_from_memory()
        self.refresh(out)
        self.status_var.set(f"已离线清理 {removed} 条（{label}），未结算游戏内奖励；仅内存，点【写入存档】落盘")
        self.app._status(f"仓库清理：{label} {removed} 条已从内存移除，尚未写入存档")


class CodexTab(ttk.Frame):
    """离线图鉴：全部词条池 + 恩宠/套装 + 物品种类，本地即时搜索。"""

    def __init__(self, master, app) -> None:
        super().__init__(master, padding=(0, 0))
        self.app = app
        self._rows: list[tuple[str, str, str, str, str]] = []
        self._build()
        self._load_local()

    def _build(self) -> None:
        hero = tk.Frame(self, bg=P["panel"], highlightbackground=P["line"], highlightthickness=1)
        hero.pack(fill=tk.X, padx=12, pady=(10, 8))
        tk.Label(hero, text="离线图鉴", bg=P["panel"], fg=P["text"], font=(FONT_UI, 18, "bold")).pack(side=tk.LEFT, padx=(18, 12), pady=12)
        tk.Label(hero, text="词条 · 恩宠/套装 · 装备种类   |   完全本地，无需联网", bg=P["panel"], fg=P["muted"]).pack(side=tk.LEFT)
        self.count_var = tk.StringVar(value="")
        tk.Label(hero, textvariable=self.count_var, bg=P["accent_soft"], fg=P["accent"], font=(FONT_UI, 10, "bold"), padx=10, pady=4).pack(side=tk.RIGHT, padx=16)
        bar = tk.Frame(self, bg=P["panel"], highlightbackground=P["line"], highlightthickness=1)
        bar.pack(fill=tk.X, padx=12, pady=(0, 8))
        tk.Label(bar, text="搜索", bg=P["panel"], fg=P["accent"], font=(FONT_UI, 10, "bold")).pack(side=tk.LEFT, padx=(14, 8), pady=10)
        self.query_var = tk.StringVar(value="")
        entry = ttk.Entry(bar, width=48, textvariable=self.query_var); entry.pack(side=tk.LEFT, padx=4)
        entry.bind("<Return>", lambda _e: self.search())
        ttk.Button(bar, text="查找", command=self.search).pack(side=tk.LEFT, padx=4)
        ttk.Button(bar, text="清空", command=lambda: (self.query_var.set(""), self.search())).pack(side=tk.LEFT, padx=4)
        self.hint_var = tk.StringVar(value="输入名称、id（如 0x4fa3）、类别或池名；留空列出全部。")
        tk.Label(bar, textvariable=self.hint_var, bg=P["panel"], fg=P["subtle_text"]).pack(side=tk.LEFT, padx=10)
        card = tk.Frame(self, bg=P["panel"], highlightbackground=P["line"], highlightthickness=1)
        card.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 10))
        cols = ("kind", "pool", "id", "name", "detail")
        self.tree = ttk.Treeview(card, columns=cols, show="headings", height=22)
        hs = {"kind": ("类型", 84), "pool": ("池 / 归属", 110), "id": ("ID", 92), "name": ("名称", 360), "detail": ("数值 / 说明", 190)}
        for c in cols:
            self.tree.heading(c, text=hs[c][0]); self.tree.column(c, width=hs[c][1], anchor=tk.W if c in ("name", "detail") else tk.CENTER, stretch=c in ("name", "detail"))
        ysb = ttk.Scrollbar(card, orient=tk.VERTICAL, command=self.tree.yview); self.tree.configure(yscrollcommand=ysb.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True); ysb.pack(side=tk.RIGHT, fill=tk.Y)

    def _load_local(self) -> None:
        rows = []
        pools = (("武器·近战", equipmentdb.load_pool(equipmentdb.POOL_MELEE)),
                 ("武器·远程", equipmentdb.load_pool(equipmentdb.POOL_RANGED)),
                 ("防具", equipmentdb.load_pool(equipmentdb.POOL_ARMOR)))
        for pool_name, pool in pools:
            for e in pool.db.all():
                rows.append(("词条", pool_name, f"{e.effect_id:#06x}", e.label, f"{e.category} · {e.describe_value_range()}"))
        try:
            from .affixdb import AffixDb
            from .paths import resource_root
            for pool_name, filename in (("饰品", "accessory_affixes.json"), ("魂核", "soul_affixes.json"), ("绘卷", "scroll_affixes.json")):
                for e in AffixDb.from_file(resource_root() / "data" / filename).all():
                    rows.append(("词条", pool_name, f"{e.effect_id:#06x}", e.label, f"{e.category} · {e.describe_value_range()}"))
        except Exception:  # noqa: BLE001
            pass
        for e in self.app.grace_db.all():
            rows.append(("恩宠/套装", e.category, f"{e.effect_id:#06x}", e.name, "可替换恩宠" if e.category in ("恩宠", "上位恩宠") else "只读套装/名称"))
        for item in self.app.equipment_item_db.all():
            if item.big in ("武器", "防具", "饰品", "魂核", "绘卷"):
                rows.append(("物品", item.big, f"{item.item_id:#06x}", item.name, f"{item.category} / {item.small}"))
        # 去重同类型同池同 id（同 id 不同池保留，因为池归属是信息）。
        seen = set(); unique = []
        for row in rows:
            key = row[:4]
            if key not in seen: seen.add(key); unique.append(row)
        self._rows = unique
        self.search()

    def search(self) -> None:
        raw = self.query_var.get().strip().lower(); compact = raw.replace(" ", "")
        matches = []
        for row in self._rows:
            hay = " ".join(row).lower()
            if not raw or raw in hay or (compact and compact in hay.replace(" ", "")):
                matches.append(row)
        limit = 800
        self.tree.delete(*self.tree.get_children())
        for row in matches[:limit]:
            self.tree.insert("", tk.END, values=row)
        self.count_var.set(f"本地条目 {len(self._rows)}")
        self.hint_var.set(f"匹配 {len(matches)} 条" + (f"，显示前 {limit} 条，请输入关键词缩小范围" if len(matches) > limit else ""))
