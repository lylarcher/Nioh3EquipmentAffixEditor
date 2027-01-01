"""简体中文 / English runtime localization for the Tkinter GUI.

The UI logic keeps its stable Chinese state values.  At the presentation layer the
widget tree is re-labelled in place (static texts, labels backed by StringVars via
shadow variables, notebook tabs and Treeview headings), so switching language
never changes what a filter/action means or writes to a save.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

SUPPORTED = ("zh_CN", "en")
_current = "zh_CN"


def language() -> str:
    return _current


def set_language_code(lang: str) -> str:
    global _current
    _current = lang if lang in SUPPORTED else "zh_CN"
    return _current


def tr(zh: str, en: str | None = None) -> str:
    if _current != "en":
        return zh
    if en is not None:
        return en
    return EN.get(zh, zh)


EN: dict[str, str] = {
    # Branding / top toolbar
    "勾玉": "Magatama",
    "仁王3 装备词条修改器（仅供测试学习用）": "Nioh 3 Equipment Affix Editor (for testing & learning only)",
    "武器 / 防具 / 饰品 / 魂核 / 绘卷 · 词条与属性工作台": "Weapons · Armor · Accessories · Soul Cores · Scrolls — Affix & Stat Workbench",
    "存档:": "Save:", "刷新": "Refresh", "读取数据": "Load Save", "备份存档": "Back Up Save", "恢复备份": "Restore Backup",
    "仅演练（不写入）": "Dry run (do not write)", "写入校验": "Verify on write", "版本信息": "Version Info", "处理中…": "Working…",
    "应用修改": "Apply Changes", "写入存档": "Write Save", "预览改动": "Preview Changes",
    "一键补齐橙色套装+": "Fix Missing Orange Set+",
    "一键对齐绘卷名称": "Align Scroll Quality Names",
    "写入存档前请先退出游戏，或退回到游戏标题界面；在游戏内写入会被游戏下次保存覆盖。": "Exit the game or return to its title screen before writing. Otherwise the next in-game save may overwrite your changes.",
    "已勾选【仅演练（不写入）】：写入不会生效。要真正生效，请先取消勾选。": "Dry run is enabled: writes will not take effect. Clear the dry-run checkbox first.",
    "详细说明…": "Detailed Notes…",
    "我确认：游戏正在运行，但停留在标题界面（尚未载入存档）→ 允许写入": "The game is running but is on the title screen (save not loaded) — allow writing",
    "游戏状态：检查中…": "Game status: checking…",
    "仅供测试学习用，不要用于联机影响游戏平衡。": "For testing and learning only. Do not disrupt online game balance.",
    "仁王3 为单机/纯 PVE 联机游戏，本工具不会影响其他玩家。": "Nioh 3 is primarily single-player / PvE co-op; this tool does not affect other players.",
    "刷新存档列表": "Refresh saves",
    # Tabs
    "饰品": "Accessories", "魂核（魂之核）": "Soul Cores", "武器": "Weapons", "防具": "Armor", "绘卷": "Picture Scrolls",
    "仓库清理": "Warehouse Cleanup", "图鉴": "Codex",
    # Shared favorite / preset / preset dialog
    "★ 喜爱词条 · 武器（本池独立，不与其他池共享）": "★ Favorite Affixes · Weapons (independent pool)",
    "★ 喜爱词条 · 防具（本池独立，不与其他池共享）": "★ Favorite Affixes · Armor (independent pool)",
    "★ 喜爱词条 · 饰品（本池独立，不与其他池共享）": "★ Favorite Affixes · Accessories (independent pool)",
    "★ 喜爱词条 · 魂核（本池独立，不与其他池共享）": "★ Favorite Affixes · Soul Cores (independent pool)",
    "★ 喜爱词条 · 绘卷（本池独立，不与其他池共享）": "★ Favorite Affixes · Picture Scrolls (independent pool)",
    "只从本池喜爱词条里选": "Only this pool's favorites", "收藏/取消当前槽词条": "Favorite / unfavorite current slot",
    "移除选中": "Remove Selected", "清空本池": "Clear Pool", "本池词条:": "Pool affixes:", "★ 收藏 / 取消所选": "★ Favorite / Unfavorite Selected",
    "槽位预设（直接按词条池编辑；空槽套用时保留目标原词条）": "Slot Presets (author from affix pools; blank slots keep the target's affix)",
    "预设范围:": "Preset scope:", "＋ 新建预设…": "＋ New Preset…", "编辑所选…": "Edit Selected…", "已有预设:": "Saved presets:",
    "套用到当前物品": "Apply to Current Item", "删除所选预设": "Delete Selected Preset",
    "无需先选物品：点【＋ 新建预设…】直接按词条池搭七槽。只存本机；未设置的槽套用时不会清空目标。": "No item selection needed: click ＋ New Preset… to build seven slots from affix pools. Stored locally; blank slots never clear the target.",
    "预设范围": "Preset scope", "成品范围": "Scope", "按词条池编排预设": "Build a Preset from Affix Pools",
    "不需要先选物品；每槽留空则套用时保留目标槽原词条": "No item selection needed; a blank slot preserves the target's existing entry",
    "在槽里输入关键词可收窄本池下拉；请从带 [0x编号] 的候选里选择。留空槽不会清空目标物品的对应槽。": "Type a keyword to narrow the pool; choose a candidate with its [0x…] id. Blank slots never clear the target.",
    "清空此槽": "Clear Slot", "保存预设到本机": "Save Preset Locally", "取消": "Cancel", "预设名称:": "Preset name:",
    "（未设置：套用时保留目标物品此槽）": "(Not set: keep the target item's existing affix when applied)",
    # Inventory cleanup
    "仓库与快速清理": "Warehouse & Quick Cleanup",
    "背包 · 仓库 · 绘卷   |   离线清理只腾出槽位，不结算游戏内奖励": "Backpack · Storehouse · Scrolls   |   Offline cleanup frees slots without in-game rewards",
    "筛选": "Filters", "全部位置": "All locations", "全部大类": "All categories", "全部品质": "All rarities", "背包": "Backpack", "仓库": "Storehouse",
    "搜索 / 刷新": "Search / Refresh", "重置筛选": "Reset Filters", "显示已保护": "Show protected", "位置": "Location", "大类": "Category",
    "名称": "Name", "等级": "Level", "品质": "Rarity", "保护状态": "Protection", "★": "★", "清理动作": "Cleanup Actions",
    "先选物品；按钮只把记录恢复为游戏空槽（内存），再点底部【写入存档】。\n不结算分解/炼魂材料、奉献精华或常世残思；锁定/喜好/穿戴中的物品拒绝操作。": "Select items first. Actions only restore records to native empty slots in memory; then click Write Save. Rewards (forge materials, Amrita, Mitama) are NOT granted. Protected items are refused.",
    "分解 · 武器 / 防具": "Dismantle · Weapons / Armor", "炼魂 · 武器 / 防具": "Soul Forge · Weapons / Armor",
    "奉献 · 武器/防具/饰品/魂核/绘卷": "Offer · Weapons/Armor/Accessories/Soul Cores/Scrolls", "供养魂核 · 魂核专用（常世残思）": "Offer Soul Core · Soul Cores only (Tokoyo Remnants)",
    "直接删除 · 五类通用": "Delete · All five classes", "快速清理：选中同名重复的次级件": "Quick Cleanup: Select inferior duplicates",
    "取消全部选择": "Clear Selection", "提示：同品质/加值/等级/★数时保留先出现的那件；受保护件永不被快速选中。": "Ties keep the first item; protected items are never auto-selected.",
    "尚未读取": "Not loaded", "尚未读取": "Not loaded", "选择一条或多条物品查看详情。": "Select one or more items to view details.",
    "读取存档后显示背包 / 仓库 / 绘卷清单": "Load a save to list backpack, storehouse and scrolls.",
    "读取存档后在这里选择绘卷。": "Load a save, then select a picture scroll here.",
    # Equipment / accessory / soul tabs
    "武器记录（选择后编辑右侧词条槽）": "Weapon records (select one to edit its affix slots)", "防具记录（选择后编辑右侧词条槽）": "Armor records (select one to edit its affix slots)",
    "魂核记录（选择后编辑右侧词条槽）": "Soul Core records (select one to edit its affix slots)", "魂核（魂核没有恩宠/套装词条；同名固定词条不可修改，改种类时按新种类的真实样本自动同步）": "Soul Cores (no Grace/Set affixes; fixed affixes cannot be changed and follow the new type automatically)",
    "记录": "Record", "类型": "Type", "+值": "+ Value", "恩宠/套装": "Grace / Set", "恩宠 / 套装（可替换）": "Grace / Set (replaceable)", "恩宠（末位槽）": "Grace (last slot)",
    "种类": "Kind", "种类（只读）": "Kind (read-only)", "种类（同分类互换）": "Kind (same-category swap)", "魂核种类（同分类互换）": "Soul Core Kind (same-category swap)",
    "值:": "Value:", "数值:": "Value:", "数值 / 说明": "Value / Details", "种子 / 标识": "Seed / Metadata", "绘制信息": "Scroll Details",
    "等级:": "Level:", "+值:": "+ Value:", "稀有度:": "Rarity:", "改成:": "Change to:", "类型:": "Type:", "池 / 归属": "Pool / Source",
    "应用等级": "Apply Level", "应用 +值": "Apply + Value", "应用稀有度": "Apply Rarity", "应用恩宠/套装": "Apply Grace / Set", "应用恩宠": "Apply Grace", "应用种类": "Apply Kind",
    "应用魂核种类": "Apply Soul Core Kind", "应用魂核稀有度": "Apply Soul Core Rarity", "应用魂核等级": "Apply Soul Core Level", "应用魂核词条": "Apply Soul Core Affixes",
    "应用绘卷词条修改（仅内存）": "Apply Scroll Affixes (memory only)", "新建到空槽": "Create in Empty Slot", "清除筛选": "Clear Filters", "忍者/武士:": "Shinobi/Samurai:", "武士/忍者:": "Samurai/Shinobi:",
    "筛选 种类:": "Filter by kind:", "筛选会级联：四个轴互相收窄，选了任意一个，其余三个只列出还有记录的取值": "Filters cascade across type, kind, grace/set and school.",
    "筛选会级联：选了 种类 后，恩宠/套装 只列出该种类里出现过的；反之亦然": "Filters cascade: grace/set options follow the chosen kind and vice versa.",
    "清除本页筛选": "Clear tab filters", "等级（上限 180）": "Level (max 180)", "等级（当前档位上限）": "Level (current progression cap)",
    "稀有度（0..4，字段 +0x30）": "Rarity (0..4, field +0x30)", "稀有度（上限随进度）": "Rarity (cap follows progression)",
    "魂核稀有度（0..3，字段 +0x30）": "Soul Core Rarity (0..3, +0x30)", "魂核等级（上限 180）": "Soul Core Level (max 180)",
    "词条槽（下拉选择；也可在某一槽里输入关键词，只缩小该槽的下拉列表）": "Affix slots (choose from the list; typing narrows only that slot)",
    "魂核词条槽（下拉选择；也可在某一槽里输入关键词，只缩小该槽的下拉列表）": "Soul Core affix slots (typing narrows only that slot)",
    "绘卷列表（独立绘卷容器，只读定位）": "Picture scroll list (independent read-only container)",
    "绘卷词条槽（下拉替换；数值采用词条目录默认值；不提供重掷/种子/等级修改）": "Scroll affix slots (drop-down replacement with catalog defaults; no reroll/seed/level editing)",
    "选择一条绘卷后显示当前词条。": "Select a picture scroll to view its affixes.",
    "无中生有（实验性：新建一件放进空槽）": "Create from Scratch (experimental: add an item to an empty slot)", "无中生有（实验性：新建一个魂核放进空槽）": "Create from Scratch (experimental: add a soul core to an empty slot)",
    "无中生有（实验性：需要进游戏实测确认）": "Create from Scratch (experimental; requires in-game verification)",
    "选择一条武器记录后，这里会显示它是什么装备。": "Select a weapon record to see its item details.", "选择一条防具记录后，这里会显示它是什么装备。": "Select an armor record to see its item details.",
    "选择一条武器记录后，这里会显示它的等级。": "Select a weapon record to see its level.", "选择一条防具记录后，这里会显示它的等级。": "Select an armor record to see its level.",
    "选择一条武器记录后，这里会显示它的 +值。": "Select a weapon record to see its + value.", "选择一条防具记录后，这里会显示它的 +值。": "Select an armor record to see its + value.",
    "选择一条武器记录后，这里会显示它的稀有度。": "Select a weapon record to see its rarity.", "选择一条防具记录后，这里会显示它的稀有度。": "Select an armor record to see its rarity.",
    "选择一条武器记录后，这里会显示它带的恩宠/套装词条。": "Select a weapon record to see its Grace/Set affix.", "选择一条防具记录后，这里会显示它带的恩宠/套装词条。": "Select an armor record to see its Grace/Set affix.",
    "选择一条饰品记录后，这里会显示它是什么饰品。": "Select an accessory record to see its item details.", "选择一条饰品记录后，这里会显示它的等级是否可以修改。": "Select an accessory to see whether its level is editable.",
    "选择一条饰品记录后，这里会显示它的 +值。": "Select an accessory record to see its + value.", "选择一条饰品记录后，这里会显示它的稀有度。": "Select an accessory record to see its rarity.",
    "选择一条饰品记录后，这里会显示它的末位恩宠是否可改。": "Select an accessory to see whether its final Grace can be changed.", "选择一条饰品记录后，这里会显示它能换成哪些同分类的种类。": "Select an accessory to see which same-category kinds it can become.",
    "选择一条魂核记录后，这里会显示它的稀有度。": "Select a soul core to see its rarity.", "选择一条魂核记录后，这里会显示它的等级是否可以修改。": "Select a soul core to see whether its level is editable.",
    "选择一条魂核记录后，这里会显示它能换成哪些同类魂核。": "Select a soul core to see which same-kind cores it can become.",
    "词条、等级、+值、稀有度、恩宠一次应用（只写真正改过的项）": "Apply affixes, level, + value, rarity and Grace together (only actual changes are written)",
    # Codex
    "离线图鉴": "Offline Codex", "词条 · 恩宠/套装 · 装备种类   |   完全本地，无需联网": "Affixes · Graces/Sets · Equipment kinds   |   100% local, no network needed",
    "搜索": "Search", "查找": "Find", "清空": "Clear", "类型": "Type", "池 / 归属": "Pool / Group", "本地条目": "Local entries",
    # v1.7.3 three-column workbench
    "武器记录": "Weapon Records", "防具记录": "Armor Records", "饰品记录": "Accessory Records",
    "魂核记录": "Soul Core Records", "绘卷列表": "Picture Scrolls", "独立绘卷容器": "Dedicated container",
    "词条槽": "Affix Slots", "魂核词条槽": "Soul Core Slots", "绘卷词条槽": "Scroll Affix Slots",
    "下拉选择，或在任槽输入关键词只筛选本槽；小框改数值": "Pick from dropdown or type to filter this slot only; small box sets value",
    "下拉替换词条；空槽按品质解锁规则可写": "Replace via dropdown; empty slots unlock by rarity rule",
    "悬停或聚焦某一槽，可在此查看该槽完整状态提示。": "Hover or focus a slot to see its full status note here.",
    "悬停数值框查看当前值与上限说明；改动统一应用。": "Hover a field to see current value and cap; changes apply together.",
    "词条、等级、+值、稀有度一次应用（只写真正改过的项）": "Applies affixes, level, +value and rarity together (only changes written)",
    "等级与品质（0..200 / 3..5）": "Level & Rarity (0..200 / 3..5)",
    "不改种子、类型、推荐等级与转移次数": "Seed, type, recommended level and transfers stay unchanged",
    "武器技能（强化武技 / 地狱武技）": "Weapon Skills (Enhanced / Hell)",
    "强化武技:": "Enhanced art:", "地狱武技:": "Hell art:",
    "应用强化武技": "Apply Enhanced", "转为地狱武器": "Convert to Hell", "转为普通武器": "Convert to Normal",
    "修改地狱武技": "Change Hell Art", "恩宠/套装:": "Grace/Set:",
    "范围": "Range",
}


def translate(text: str) -> str:
    if _current != "en" or not isinstance(text, str) or not text:
        return text
    exact = EN.get(text)
    if exact is not None:
        return exact
    # Dynamic list counts and progress labels: translate the stable wrapper words
    # while preserving numbers and data/game names.
    patterns = (
        (r"^本地条目 (\d+)$", r"Local entries: \1"),
        (r"^匹配 (\d+) 条，显示前 (\d+) 条，请输入关键词缩小范围$", r"Matches: \1 (showing first \2; refine your keyword)"),
        (r"^匹配 (\d+) 条$", r"Matches: \1"),
        (r"^显示 (\d+) / 共 (\d+) 条 · 已选 (\d+) 条$", r"Showing \1 / \2 · selected \3"),
        (r"^背包 (\d+) · 仓库 (\d+) · 绘卷 (\d+)$", r"Backpack \1 · Storehouse \2 · Scrolls \3"),
        (r"^本池收藏 (\d+) 条(.*)$", r"Pool favorites: \1\2"),
        (r"^共 (\d+) 件饰品（未筛选）$", r"\1 accessories (unfiltered)"),
        (r"^筛选后 (\d+) / (\d+) 件饰品$", r"Filtered \1 / \2 accessories"),
        (r"^共 (\d+) 个魂核（未筛选）$", r"\1 soul cores (unfiltered)"),
        (r"^筛选后 (\d+) / (\d+) 个魂核$", r"Filtered \1 / \2 soul cores"),
        (r"^槽(\d+)$", r"Slot \1"),
        (r"^槽(\d+)：(.*)$", r"Slot \1: \2"),
        (r"^\+值（0\.\.(\d+)）$", r"+ Value (0..\1)"),
        (r"^稀有度（0\.\.(\d+)）$", r"Rarity (0..\1)"),
        (r"^魂核稀有度（0\.\.(\d+)）$", r"Soul Core Rarity (0..\1)"),
        (r"^上限 (\d+)$", r"Max \1"),
        (r"^范围 0\.\.(\d+)$", r"Range 0..\1"),
        (r"^品质 0\.\.(\d+)$", r"Rarity 0..\1"),
    )
    for pattern, replacement in patterns:
        if re.match(pattern, text):
            return re.sub(pattern, replacement, text)
    return text


class _WidgetI18n:
    """Installed on an app: switch labels between original Chinese and English."""

    def __init__(self, root) -> None:
        self.root = root
        self.static: list[tuple[object, str, str]] = []
        self.headings: list[tuple[object, str, str]] = []
        self.tabs: list[tuple[object, str, str]] = []
        self.proxies: dict[tuple[str, str], object] = {}
        self.english = False

    def _walk(self, widget):
        yield widget
        for child in widget.winfo_children():
            yield from self._walk(child)

    def _bind_proxy(self, widget, name: str) -> None:
        key = (str(widget), name)
        proxy = self.proxies.get(key)
        if proxy is None:
            # One shadow StringVar per widget+source variable; traces keep dynamic
            # status updates visible while the stable source stays Chinese.
            import tkinter as tk
            proxy = tk.StringVar(master=widget, value="")
            self.proxies[key] = proxy
            def sync(*_args, w=widget, source=name, shadow=proxy):
                if self.english:
                    try:
                        shadow.set(translate(str(w.getvar(source))))
                    except Exception:
                        pass
            command = self.root.register(sync)
            widget.tk.call("trace", "add", "variable", name, "write", command)
        proxy.set(translate(str(widget.getvar(name))))
        widget.configure(textvariable=proxy)

    def _localize_widget(self, widget, on: bool) -> None:
        try:
            cls = widget.winfo_class()
        except Exception:
            return
        TEXT_CLASSES = {"TLabel", "Label", "TButton", "Button", "TCheckbutton", "Checkbutton", "TRadiobutton", "Radiobutton", "TLabelframe", "Labelframe"}
        if cls in TEXT_CLASSES:
            try:
                tv = str(widget.cget("textvariable"))
            except Exception:
                tv = ""
            if tv:
                if on:
                    if not hasattr(widget, "_i18n_source"):
                        widget._i18n_source = tv
                    self._bind_proxy(widget, widget._i18n_source)
                else:
                    try: widget.configure(textvariable=getattr(widget, "_i18n_source", tv))
                    except Exception: pass
            else:
                try: text = str(widget.cget("text"))
                except Exception: return
                key = ("text", str(widget))
                if on:
                    if not any(k == key for k, _a, _b in self.static):
                        self.static.append((key, widget, text))
                    mapped = translate(text)
                    if mapped != text:
                        try: widget.configure(text=mapped)
                        except Exception: pass
                else:
                    for k, w, original in self.static:
                        if k == key:
                            try: w.configure(text=original)
                            except Exception: pass
                            break
        if cls == "TNotebook":
            for tab in widget.tabs():
                try: original = str(widget.tab(tab, "text"))
                except Exception: continue
                key = ("tab", str(widget), tab)
                if on:
                    if not any(k == key for k, _a, _b in self.tabs):
                        self.tabs.append((key, widget, original))
                    mapped = translate(original)
                    try: widget.tab(tab, text=mapped)
                    except Exception: pass
                else:
                    for k, w, text in self.tabs:
                        if k == key:
                            try: w.tab(tab, text=text)
                            except Exception: pass
                            break
        if cls == "Treeview":
            cols = ("#0",) + tuple(str(c) for c in widget.cget("columns"))
            for col in cols:
                try: original = str(widget.heading(col, "text"))
                except Exception: continue
                if not original: continue
                key = ("heading", str(widget), col)
                if on:
                    if not any(k == key for k, _a, _b in self.headings):
                        self.headings.append((key, widget, original))
                    mapped = translate(original)
                    try: widget.heading(col, text=mapped)
                    except Exception: pass
                else:
                    for k, w, text in self.headings:
                        if k == key:
                            try: w.heading(col, text=text)
                            except Exception: pass
                            break

    def apply(self, on: bool) -> None:
        self.english = on
        for widget in list(self._walk(self.root)):
            self._localize_widget(widget, on)
        try:
            self.root.title((TITLE_EN if on else TITLE_ZH) + f" · v{self.root._version_display}")
        except Exception:
            pass

TITLE_EN = "Nioh 3 Equipment Affix Editor (for testing & learning only)"
TITLE_ZH = "仁王3 装备词条修改器（仅供测试学习用）"


def load_language(state_root: Path) -> str:
    try:
        data = json.loads((state_root / "ui-prefs.json").read_text(encoding="utf-8"))
        value = data.get("language", "zh_CN")
        return value if value in SUPPORTED else "zh_CN"
    except Exception:
        return "zh_CN"


def save_language(state_root: Path, lang: str) -> None:
    path = state_root / "ui-prefs.json"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps({"language": lang}, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(path)
    except Exception:
        pass
