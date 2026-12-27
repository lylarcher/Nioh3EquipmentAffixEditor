"""UI layout regression: workbench columns in one outer scroll canvas + fixed dock."""

from __future__ import annotations

import unittest

from nioh3_equipment_affix_editor import ui
from tests.test_ui import TK_AVAILABLE, TK_ERROR, UiTestCase


@unittest.skipUnless(TK_AVAILABLE, f"Tk unavailable ({TK_ERROR})")
class OuterScrollLayoutTests(UiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.app.deiconify()
        self._settle()

    def _settle(self) -> None:
        for _ in range(4):
            self.app.update_idletasks(); self.app.update()

    def test_slot_badges_distinguish_editable_value_from_fixed_affix(self) -> None:
        badge = ui._slot_badge_text
        self.assertEqual(badge("数值=63 标识=0x00004364（可改区间 1..63）· 可改"), "可改")
        self.assertEqual(badge("数值=63 标识=0x00004364 ← 固定词条，词条与数值都不能改"), "固定 · 不可改")
        self.assertEqual(badge("数值=6 标识=0x00004364（固定值 6）· 可改 · 固定值，数值不可改（词条可换）"), "数值只读")
        self.assertEqual(badge("数值=14 标识=0x00001000（固定值 14）· ★ 词条（可改）· 固定值，数值不可改（词条可换）"), "★ 可改")
        self.assertEqual(badge("数值=5 标识=0x00004364 ← 套装：套装与物品种类强绑定，任何替换都会被拒绝"), "套装 · 锁定")
        self.assertEqual(badge("数值=5 ← 恩宠：在这一槽里换成另一个恩宠"), "恩宠 · 可换")
        # v1.7.6 screenshot regression: blessing explanation ends with a set disclaimer;
        # that must not misclassify the actual trailing blessing as a locked set.
        self.assertEqual(badge(
            "数值=0 ← 恩宠：在这一槽里换成另一个恩宠、清空为(空)，"
            "或改为本装备可用的普通词条（套装不可手改）"), "恩宠 · 可换")
        self.assertEqual(badge(
            "数值=0 标识=0x00020c00 ← 恩宠：可换成另一个恩宠、清空为(空)"
            "或改为本池合法的普通词条（套装不可手改）"), "恩宠 · 可换")
        self.assertEqual(badge(
            "数值=0 标识=0x00024c00 ← 套装：任何替换都会被拒绝"), "套装 · 锁定")
        self.assertEqual(badge("数值=5 ← 这条不在本装备的词条表里；换掉它才能改这一槽"), "表外词条")
        self.assertEqual(badge(""), "空槽")

    @staticmethod
    def _ancestor(widget, cls_name: str):
        cur = widget
        while cur is not None:
            if cur.winfo_class() == cls_name:
                return cur
            cur = cur.master
        return None

    @staticmethod
    def _walk(widget):
        yield widget
        for child in widget.winfo_children():
            yield from OuterScrollLayoutTests._walk(child)

    def _editor_inner(self, tab_key: str):
        """Locate the natural-height inner Frame of the right editor column."""
        if tab_key == "accessory":
            combo = self.app.slot_combos[0]
        elif tab_key == "soul":
            combo = self.app.soul_slot_combos[0]
        else:
            tab = {"weapon": self.app.equipment_tabs[0], "armor": self.app.equipment_tabs[1],
                   "scroll": self.app.scroll_tab}[tab_key]
            combo = (tab.combos if tab_key == "scroll" else tab.slot_combos)[0]
        canvas = self._ancestor(combo, "Canvas")
        self.assertIsNotNone(canvas, "右侧编辑列仍应位于自然高度 Canvas 容器内")
        # The inner frame directly owned by the natural-height canvas window
        for child in canvas.winfo_children():
            if child.winfo_class() == "TFrame":
                return canvas, child
        return canvas, None

    def test_right_editors_have_no_internal_vertical_scroll_and_outer_canvas_does(self) -> None:
        outer = self.app.main_canvas
        cases = ["accessory", "soul", "weapon", "armor", "scroll"]
        pages = {
            "accessory": self.app.accessory_tab, "soul": self.app.soul_tab,
            "weapon": self.app.equipment_tabs[0], "armor": self.app.equipment_tabs[1],
            "scroll": self.app.scroll_tab,
        }
        for key in cases:
            page = pages[key]
            with self.subTest(tab=key):
                self.app.notebook.select(page); self._settle()
                self.app.main_canvas.yview_moveto(0.0); self._settle()
                canvas, inner = self._editor_inner(key)
                self.assertEqual(canvas.yview(), (0.0, 1.0), "右侧编辑列自身不应再有纵向滚动")
                self.assertGreaterEqual(canvas.winfo_height(), inner.winfo_reqheight())
                self.assertEqual(outer.winfo_width(), self.app.notebook.winfo_width(),
                                 "内容不得横向溢出外层画布")
                # Outer canvas is the unified vertical page scroller whenever natural page
                # content exceeds the viewport; short pages (e.g. Scrolls) may fit entirely.
                region_h = float(str(outer.cget("scrollregion")).split()[-1])
                if region_h > outer.winfo_height() + 2:
                    self.assertLess(outer.yview()[1], 1.0, "超高内容必须由外层大画布承担纵向滚动")
                    outer.yview_moveto(0.4); self._settle()
                    self.assertGreater(outer.yview()[0], 0.0)

    def test_weapon_slots_lower_controls_and_fixed_library_dock(self) -> None:
        tab = self.app.equipment_tabs[0]
        self.app.notebook.select(tab); self._settle()
        outer = self.app.main_canvas
        dock = tab.library_dock
        self.assertTrue(self.app.library_host.winfo_ismapped())
        self.assertIs(dock.master, self.app.library_host)
        self.assertTrue(dock.winfo_ismapped())
        self.assertFalse(str(dock).startswith(str(outer)), "喜爱/预设不得在滚动大框/页签内部")
        dock_root = dock.winfo_rooty()
        outer.yview_moveto(0.0); self._settle()
        top = outer.winfo_rooty(); bottom = top + outer.winfo_height()

        self.assertGreaterEqual(tab.slot_frame.winfo_height(), 220, "7个单行词条槽应完整布局")
        # Default window initial viewport shows all 7 complete slot rows without scrolling.
        for combo in tab.slot_combos:
            box = combo.master
            self.assertGreaterEqual(box.winfo_rooty(), top)
            self.assertLessEqual(box.winfo_rooty() + box.winfo_height(), bottom + 2)
        # Record browser shows a series of complete records in the same initial viewport.
        # Pure layout fixture: populate rows directly without touching any save file.
        for row_index in range(20):
            tree = tab.tree
            tree.insert("", "end", iid=f"fixture-{row_index}", text=f"记录 #{row_index}",
                        values=("小类", "—", 150, 3, "神器"))
        self._settle()
        visible_rows = 0
        tree = tab.tree
        eff_h = min(tree.winfo_height(), bottom - tree.winfo_rooty())
        for iid in tree.get_children():
            bb = tree.bbox(iid)
            if bb and bb[1] >= 0 and bb[1] + bb[3] <= eff_h:
                visible_rows += 1
        self.assertGreaterEqual(visible_rows, 5, "初始视口内应有一系列完整可见的记录行")

        # Level / +value / rarity and weapon skill dropdowns are immediately reachable.
        for widget in (tab.level_entry, tab.plus_entry, tab.rarity_entry,
                       tab.enhanced_combo, tab.hell_combo):
            self.assertGreaterEqual(widget.winfo_rooty(), top)
            self.assertLessEqual(widget.winfo_rooty() + widget.winfo_height(), bottom + 2,
                                f"{widget} 应在默认窗口初始视口内可直接看到/使用")
        for widget in (tab.level_frame, tab.plus_frame, tab.skill_frame):
            self.assertGreater(widget.winfo_height(), 40)
        self.assertGreaterEqual(tab.skill_frame.winfo_height(), 130)
        for combo in (tab.enhanced_combo, tab.hell_combo):
            self.assertGreaterEqual(combo.winfo_height(), 20)
        for button in (tab.enhanced_button, tab.to_hell_button, tab.to_normal_button):
            self.assertTrue(button.winfo_ismapped())
            self.assertLessEqual(button.winfo_rooty() + button.winfo_height(),
                                 tab.skill_frame.winfo_rooty() + tab.skill_frame.winfo_height() + 1)

        # Scrolling the outer canvas never moves the fixed library dock.
        outer.yview_moveto(0.35); self._settle()
        self.assertEqual(dock.winfo_rooty(), dock_root)
        self.assertTrue(dock.winfo_ismapped())
        self.assertTrue(any(w.winfo_class() == "TButton" and w.cget("text") == "详细说明…"
                            for w in self._walk(tab)), "详细说明按钮仍存在")

        self.app.notebook.select(self.app.inventory_tab); self._settle()
        self.assertFalse(self.app.library_host.winfo_manager())
        self.assertGreater(outer.winfo_height(), 500)
        self.app.notebook.select(self.app.codex_tab); self._settle()
        self.assertFalse(self.app.library_host.winfo_manager())
        self.app.notebook.select(tab); self._settle()
        self.assertTrue(self.app.library_host.winfo_ismapped())
        self.assertTrue(dock.winfo_ismapped())
        self.assertEqual(dock.winfo_rooty(), dock_root)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
