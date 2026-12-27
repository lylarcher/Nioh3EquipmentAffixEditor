"""简体中文 / English actual GUI switch, persistence and English docs hygiene."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from nioh3_equipment_affix_editor import i18n
from tests.test_ui import TK_AVAILABLE, TK_ERROR, UiTestCase


class TranslationTableTests(unittest.TestCase):
    def tearDown(self) -> None:
        i18n.set_language_code("zh_CN")

    def test_ui_vocabulary_is_english_and_identity_in_chinese(self) -> None:
        self.assertEqual(i18n.tr("写入存档"), "写入存档")
        i18n.set_language_code("en")
        self.assertEqual(i18n.tr("写入存档"), "Write Save")
        for zh, expected in (("武器", "Weapons"), ("防具", "Armor"), ("饰品", "Accessories"),
                             ("魂核（魂之核）", "Soul Cores"), ("绘卷", "Picture Scrolls"),
                             ("仓库清理", "Warehouse Cleanup"), ("图鉴", "Codex"),
                             ("分解 · 武器 / 防具", "Dismantle · Weapons / Armor"),
                             ("炼魂 · 武器 / 防具", "Soul Forge · Weapons / Armor"),
                             ("套用到当前物品", "Apply to Current Item"), ("新建到空槽", "Create in Empty Slot")):
            self.assertEqual(i18n.tr(zh), expected)
            self.assertNotRegex(i18n.tr(zh), r"[\u4e00-\u9fff]")

    def test_dynamic_counts_are_translated_without_touching_internal_values(self) -> None:
        i18n.set_language_code("en")
        self.assertEqual(i18n.translate("本地条目 3850"), "Local entries: 3850")
        self.assertEqual(i18n.translate("匹配 12 条，显示前 800 条，请输入关键词缩小范围"), "Matches: 12 (showing first 800; refine your keyword)")
        self.assertEqual(i18n.translate("筛选后 7 / 9 件饰品"), "Filtered 7 / 9 accessories")

    def test_english_documentation_contains_no_chinese_characters(self) -> None:
        root = Path(__file__).resolve().parents[1]
        for name in ("README.md", "CHANGELOG.en.md"):
            text = (root / name).read_text(encoding="utf-8")
            self.assertFalse(re.search(r"[\u4e00-\u9fff]", text), name)
            self.assertIn("English", text)
        self.assertIn("[Chinese](README.zh-CN.md)", (root / "README.md").read_text(encoding="utf-8").splitlines()[0])
        self.assertIn("[English](CHANGELOG.en.md)", (root / "CHANGELOG.md").read_text(encoding="utf-8"))


@unittest.skipUnless(TK_AVAILABLE, f"Tk unavailable ({TK_ERROR})")
class LanguageSwitchUiTests(UiTestCase):
    def setUp(self) -> None:
        super().setUp()
        i18n.set_language_code("zh_CN")
        self.app.state_root = Path(self.root)
        self.addCleanup(i18n.set_language_code, "zh_CN")

    def test_click_chinese_en_buttons_relabels_and_restores_without_restart(self) -> None:
        tabs_zh = [self.app.notebook.tab(t, "text") for t in self.app.notebook.tabs()]
        self.app.lang_en_button.invoke(); self.app.update_idletasks()
        tabs_en = [self.app.notebook.tab(t, "text") for t in self.app.notebook.tabs()]
        self.assertEqual(tabs_en, ["Accessories", "Soul Cores", "Weapons", "Armor", "Picture Scrolls", "Warehouse Cleanup", "Codex"])
        self.assertEqual(self.app.accessory_favorite_panel.cget("text"), "★ Favorite Affixes · Accessories (independent pool)")
        self.assertTrue(self.app.title().startswith("Nioh 3 Equipment Affix Editor"))
        self.assertEqual(self.app.inventory_tab.tree.heading("name", "text"), "Name")
        self.assertEqual(self.app.inventory_tab.tree.heading("status", "text"), "Protection")
        self.assertIn("disabled", self.app.lang_en_button.state())
        self.assertEqual(json.loads((Path(self.root) / "ui-prefs.json").read_text(encoding="utf-8"))["language"], "en")
        fav = self.app.accessory_favorite_panel
        fav.status_var.set("本池收藏 3 条 · 可在上方本池词条里搜索并收藏")
        self.app.update_idletasks()
        self.assertEqual(fav.status_var.get(), "本池收藏 3 条 · 可在上方本池词条里搜索并收藏")
        label = next(w for w in fav.winfo_children() if hasattr(w, "_i18n_source") and w._i18n_source == str(fav.status_var))
        shown = label.getvar(str(label.cget("textvariable")))
        self.assertTrue(shown.startswith("Pool favorites: 3"))
        self.assertEqual(i18n.load_language(Path(self.root)), "en")
        self.app.lang_zh_button.invoke(); self.app.update_idletasks()
        self.assertEqual([self.app.notebook.tab(t, "text") for t in self.app.notebook.tabs()], tabs_zh)
        self.assertTrue(self.app.title().startswith("仁王3 装备词条修改器"))
        self.assertEqual(json.loads((Path(self.root) / "ui-prefs.json").read_text(encoding="utf-8"))["language"], "zh_CN")

    def test_preset_dialog_opened_in_english_is_translated_without_selection(self) -> None:
        self.app.lang_en_button.invoke(); self.app.update_idletasks()
        panel = self.app.accessory_preset_panel
        panel.open_new(); self.app.update_idletasks()
        dialog = panel.editor_window
        self.assertTrue(dialog.title().startswith("New Preset"))
        labels = []
        def walk(w):
            try:
                if w.winfo_class() in ("TLabel", "Label"):
                    labels.append(str(w.cget("text")))
            except Exception: pass
            for c in w.winfo_children(): walk(c)
        walk(dialog)
        self.assertIn("Build a Preset from Affix Pools", labels)
        self.assertIn("Save Preset Locally", [w.cget("text") for w in self._all(dialog) if w.winfo_class() == "TButton"])
        self.assertTrue(dialog._choosing, "No item selection is needed to see the affix pool")
        dialog.destroy(); panel.editor_window = None

    def _all(self, widget):
        yield widget
        for child in widget.winfo_children(): yield from self._all(child)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
