"""Regression: mouse wheel must never change a slot/preset Combobox value."""

from __future__ import annotations

import unittest

from tests.test_ui import TK_AVAILABLE, TK_ERROR, UiTestCase


@unittest.skipUnless(TK_AVAILABLE, f"Tk unavailable ({TK_ERROR})")
class MouseWheelTests(UiTestCase):
    def test_tcombobox_class_binding_breaks_wheel_events(self) -> None:
        binding = str(self.app.bind_class("TCombobox", "<MouseWheel>"))
        self.assertIn("break", binding)
        self.assertIn("<lambda>", binding)

    def test_right_side_slot_scrolls_editor_without_changing_value(self) -> None:
        self.app.deiconify()
        tab = self.app.equipment_tabs[1]
        self.app.notebook.select(tab)
        self.app.update()
        combo = tab.slot_combos[0]
        right = combo.master.master.master.master
        canvas = right.master
        self.assertTrue(str(combo.bind("<MouseWheel>")), "槽位下拉应把滚轮转交给编辑器滚动")
        combo.set("示例词条")
        before = canvas.yview()
        combo.event_generate("<MouseWheel>", delta=-120)
        self.app.update()
        self.assertEqual(combo.get(), "示例词条", "滚轮不得改动词条槽选中的词条")
        self.assertGreater(canvas.yview()[0], before[0], "滚轮仍应正常滚动右侧编辑器")
        combo.event_generate("<MouseWheel>", delta=120)
        self.app.update()
        self.assertEqual(combo.get(), "示例词条")
        self.assertLessEqual(canvas.yview()[0], before[0])

    def test_preset_dialog_slot_does_not_change_after_wheel(self) -> None:
        self.app.deiconify()
        panel = self.app.accessory_preset_panel
        panel.open_new()
        self.app.update()
        dialog = panel.editor_window
        self.assertIsNotNone(dialog)
        combo = dialog.slot_combos[0]
        values = tuple(combo.cget("values"))
        self.assertGreaterEqual(len(values), 2)
        first = values[0]
        dialog.slot_vars[0].set(first)
        combo.set(first)
        for delta in (-120, 120, -240, 240):
            combo.event_generate("<MouseWheel>", delta=delta)
            self.app.update()
            self.assertEqual(combo.get(), first, "预设弹窗槽位滚轮不得切换词条")
            self.assertEqual(dialog.slot_vars[0].get(), first)
        dialog.destroy(); panel.editor_window = None


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
