"""UI layout regression: natural-height editors inside one outer scroll canvas."""

from __future__ import annotations

import unittest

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

    def test_right_editors_have_no_internal_vertical_scroll_and_outer_canvas_does(self) -> None:
        pairs = [(tab, tab.slot_combos[0].master.master.master.master) for tab in self.app.equipment_tabs]
        pairs += [(self.app.accessory_tab, self.app.scroll_columns[0][1]),
                  (self.app.soul_tab, self.app.scroll_columns[1][1]),
                  (self.app.scroll_tab, self.app.scroll_tab.combos[0].master.master.master)]
        for tab, inner in pairs:
            with self.subTest(tab=str(tab)):
                self.app.notebook.select(tab); self._settle()
                widget = inner
                while widget is not None and widget.winfo_class() != "Canvas":
                    widget = widget.master
                self.assertIsNotNone(widget, "右侧编辑列仍应是 Canvas 自然高度容器")
                self.assertEqual(widget.yview(), (0.0, 1.0), "右侧列自身不应再有纵向滚动")
                self.assertGreaterEqual(widget.winfo_height(), inner.winfo_reqheight())
                outer = self.app.main_canvas
                self.assertEqual(outer.winfo_width(), self.app.notebook.winfo_width(), "内容不得横向溢出")
                self.assertLess(outer.yview()[1], 1.0, "外层大画布必须承担纵向滚动")

    def test_weapon_slots_lower_controls_and_fixed_library_dock(self) -> None:
        tab = self.app.equipment_tabs[0]
        self.app.notebook.select(tab); self._settle()
        right = tab.slot_combos[0].master.master.master.master
        slot_frame = tab.slot_combos[0].master.master.master
        outer = self.app.main_canvas
        dock = tab.library_dock
        self.assertTrue(self.app.library_host.winfo_ismapped())
        self.assertIs(dock.master, self.app.library_host)
        self.assertTrue(dock.winfo_ismapped())
        self.assertFalse(str(dock).startswith(str(outer)), "喜爱/预设不得在滚动大框/页签内部")
        dock_root = dock.winfo_rooty()
        outer.yview_moveto(0.0); self._settle()
        top = outer.winfo_rooty(); bottom = top + outer.winfo_height()
        self.assertGreaterEqual(tab.slot_combos[0].winfo_rooty(), top)
        self.assertLessEqual(tab.slot_combos[0].winfo_rooty() + tab.slot_combos[0].winfo_height(), bottom + 2)
        self.assertGreaterEqual(slot_frame.winfo_height(), 490)
        region_h = int(str(outer.cget("scrollregion")).split()[-1])
        last = tab.slot_combos[6]
        off = last.winfo_rooty() - outer.winfo_rooty()
        outer.yview_moveto(max(0.0, (off - outer.winfo_height() + 70) / max(region_h, 1))); self._settle()
        top = outer.winfo_rooty(); bottom = top + outer.winfo_height()
        self.assertGreaterEqual(last.winfo_rooty(), top)
        self.assertLessEqual(last.winfo_rooty() + last.winfo_height(), bottom + 2)
        self.assertEqual(dock.winfo_rooty(), dock_root)
        self.assertTrue(dock.winfo_ismapped())
        rf_top = right.winfo_rooty()
        for widget in (tab.level_frame, tab.plus_frame, tab.skill_frame):
            self.assertGreaterEqual(widget.winfo_height(), 80)
            self.assertLessEqual(widget.winfo_rooty() + widget.winfo_height(), rf_top + right.winfo_height())
        self.assertGreaterEqual(tab.skill_frame.winfo_height(), 150)
        outer.yview_moveto(0.0); self._settle()
        target_offset = tab.skill_frame.winfo_rooty() - outer.winfo_rooty()
        outer.yview_moveto(max(0.0, (target_offset - 80) / max(region_h, 1))); self._settle()
        top = outer.winfo_rooty(); bottom = top + outer.winfo_height()
        self.assertGreaterEqual(tab.skill_frame.winfo_rooty(), top)
        self.assertLessEqual(tab.skill_frame.winfo_rooty() + tab.skill_frame.winfo_height(), bottom + 2)
        self.assertEqual(dock.winfo_rooty(), dock_root)
        self.assertTrue(dock.winfo_ismapped())
        self.assertTrue(any(w.winfo_class() == "TButton" and w.cget("text") == "详细说明…" for w in right.winfo_children()))
        self.app.notebook.select(self.app.inventory_tab); self._settle()
        self.assertFalse(self.app.library_host.winfo_manager())
        self.assertGreater(outer.winfo_height(), 500)
        self.app.notebook.select(tab); self._settle()
        self.assertTrue(self.app.library_host.winfo_ismapped())
        self.assertTrue(dock.winfo_ismapped())


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
