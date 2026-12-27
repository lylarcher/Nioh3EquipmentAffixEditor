"""v1.7.9: favorite-only filters preset choices; applying a preset only stages slots."""
from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

from nioh3_equipment_affix_editor import editor, equipmentdb, records, scrolls, ui
from nioh3_equipment_affix_editor.affixdb import AffixDb
from nioh3_equipment_affix_editor.userdata import (
    PRESET_SCOPE_LABELS, UserDataStore,
)
from tests import support
from tests.test_ui import TK_AVAILABLE, TK_ERROR, UiTestCase

ITEM_DB = equipmentdb.load_equipment_item_db()
ARMOR_PARTS = frozenset(("头部", "身体", "手臂", "腿部", "足部"))


def _close_editor(panel) -> None:
    editor_window = panel.editor_window
    if editor_window is not None and editor_window.winfo_exists():
        editor_window.destroy()
    panel.editor_window = None


@unittest.skipUnless(TK_AVAILABLE, f"Tk unavailable ({TK_ERROR})")
class PresetFavoriteFilterTests(UiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.app.userdata = UserDataStore.open(Path(self.root) / "user-library.json")

    def _favorite(self, category: str, *entries) -> None:
        for entry in entries:
            if not self.app.userdata.is_favorite(category, entry.effect_id):
                self.app.userdata.toggle_favorite(category, entry.effect_id)

    def test_armor_preset_favorites_are_the_intersection_with_part_candidates(self) -> None:
        pool = equipmentdb.load_pool(equipmentdb.POOL_ARMOR)
        nonfixed = [entry for entry in pool.db.all() if not entry.is_fixed]
        def parts(entry):
            return ARMOR_PARTS & set(pool.tags_of(entry.effect_id))
        head_only = next(e for e in nonfixed if parts(e) == {"头部"})
        body_only = next(e for e in nonfixed if parts(e) == {"身体"})
        head_arm = next(e for e in nonfixed if {"头部", "手臂"} <= parts(e)
                        and "腿部" not in parts(e) and "足部" not in parts(e))
        unfavorited_head = next(e for e in nonfixed if "头部" in parts(e)
                                and e.effect_id not in {head_only.effect_id, head_arm.effect_id})
        self.assertNotIn(body_only.effect_id,
                         {e.effect_id for e in nonfixed if "头部" in parts(e)})
        self._favorite("防具", head_only, body_only, head_arm)
        armor = next(tab for tab in self.app.equipment_tabs if tab.big == "防具")
        full_head = {eid for eid, _ in armor._preset_entries_for_scope("armor_head")}
        self.assertIn(head_only.effect_id, full_head)
        self.assertIn(head_arm.effect_id, full_head)
        self.assertNotIn(body_only.effect_id, full_head)
        # Only unchecked: full part candidates, not restricted to favorites.
        self.assertEqual({eid for eid, _ in armor._preset_entries_for_scope("armor_head")},
                         full_head)
        panel = armor.preset_panel
        panel.scope_var.set(PRESET_SCOPE_LABELS["armor_head"])
        panel.open_new()
        dialog = panel.editor_window
        self.assertEqual({e[1] for e in dialog._choosing}, full_head)
        dialog.slot_vars[0].set(f"{unfavorited_head.label}  [{unfavorited_head.effect_id:#06x}]")
        armor.fav_panel.only_var.set(True)
        armor.fav_panel._filter_changed()
        expected_head = {head_only.effect_id, head_arm.effect_id}
        # Open dialog refreshes live: only favorites AND legal for the part.
        self.assertEqual({e[1] for e in dialog._choosing}, expected_head)
        self.assertNotIn(body_only.effect_id, {e[1] for e in dialog._choosing})
        self.assertNotIn(unfavorited_head.effect_id, {e[1] for e in dialog._choosing})
        self.assertEqual(dialog.slot_vars[0].get(), "",
                         "勾选只从本池喜爱后，已填入但不在收藏交集中的槽应清空")
        self.assertIn("槽 1 已清空", dialog.hint_var.get())
        self.assertEqual({eid for eid, _ in armor._preset_entries_for_scope("armor_head")},
                         expected_head)
        self.assertEqual({eid for eid, _ in armor._preset_entries_for_scope("armor_body")},
                         {body_only.effect_id})
        self.assertEqual({eid for eid, _ in armor._preset_entries_for_scope("armor_arms")},
                         {head_arm.effect_id})
        self.assertEqual(armor._preset_entries_for_scope("armor_legs"), [])
        self.assertEqual(armor._preset_entries_for_scope("armor_feet"), [])
        # Switching scope inside the open dialog uses the same intersection.
        dialog.scope_var.set(PRESET_SCOPE_LABELS["armor_body"])
        dialog._on_scope_changed()
        self.assertEqual({e[1] for e in dialog._choosing},
                         {body_only.effect_id})
        self.assertIn("只从本池喜爱词条里选", dialog.hint_var.get())
        # A favorite outside the part's legal set (body_only) cannot be saved as head.
        dialog.scope_var.set(PRESET_SCOPE_LABELS["armor_head"])
        dialog._on_scope_changed()
        dialog.name_var.set("收藏但非头部")
        dialog.slot_vars[0].set(f"{body_only.label}  [{body_only.effect_id:#06x}]")
        with mock.patch.object(ui.messagebox, "showwarning") as warned:
            dialog._save()
        self.assertTrue(warned.called)
        self.assertIsNone(self.app.userdata.find_preset("armor_head", "收藏但非头部"))
        # A favorite that is also legal for the head can be saved.
        dialog.name_var.set("收藏且合法头部")
        dialog.slot_vars[0].set(f"{head_only.label}  [{head_only.effect_id:#06x}]")
        dialog._save()
        saved = self.app.userdata.find_preset("armor_head", "收藏且合法头部")
        self.assertIsNotNone(saved)
        self.assertEqual([(s.slot_index, s.effect_id) for s in saved.slots],
                         [(0, head_only.effect_id)])
        panel.editor_window = None
        # Switching favorite-only off restores the full legal part pool and refreshes UI.
        panel.scope_var.set(PRESET_SCOPE_LABELS["armor_head"])
        panel.open_new()
        dialog = panel.editor_window
        self.assertEqual({e[1] for e in dialog._choosing}, expected_head)
        armor.fav_panel.only_var.set(False)
        armor.fav_panel._filter_changed()
        self.assertEqual({e[1] for e in dialog._choosing}, full_head)
        self.assertNotIn("只从本池喜爱词条里选", dialog.hint_var.get())
        _close_editor(panel)

    def test_weapon_preset_favorites_follow_combined_pool_subset_of_weapon_favorites(self) -> None:
        melee = equipmentdb.load_pool(equipmentdb.POOL_MELEE)
        ranged = equipmentdb.load_pool(equipmentdb.POOL_RANGED)
        melee_entry = next(e for e in melee.db.all() if not e.is_fixed and not e.is_star)
        ranged_entry = next(e for e in ranged.db.all() if not e.is_fixed and not e.is_star
                            and e.effect_id != melee_entry.effect_id)
        armor_entry = next(e for e in equipmentdb.load_pool(equipmentdb.POOL_ARMOR).db.all()
                           if not e.is_fixed)
        self._favorite("武器", melee_entry, ranged_entry)
        self._favorite("防具", armor_entry)
        weapon = next(tab for tab in self.app.equipment_tabs if tab.big == "武器")
        full = {eid for eid, _ in weapon._preset_entries_for_scope("weapon")}
        self.assertTrue({melee_entry.effect_id, ranged_entry.effect_id} <= full)
        self.assertNotIn(armor_entry.effect_id, full)
        panel = weapon.preset_panel
        panel.open_new()
        dialog = panel.editor_window
        self.assertEqual({e[1] for e in dialog._choosing}, full)
        weapon.fav_panel.only_var.set(True)
        weapon.fav_panel._filter_changed()
        expected = {melee_entry.effect_id, ranged_entry.effect_id}
        self.assertEqual({eid for eid, _ in weapon._preset_entries_for_scope("weapon")}, expected)
        self.assertEqual({e[1] for e in dialog._choosing}, expected)
        self.assertIn("只从本池喜爱词条里选", dialog.hint_var.get())
        # Other pools' favorites never leak in.
        self.assertNotIn(armor_entry.effect_id, {e[1] for e in dialog._choosing})
        weapon.fav_panel.only_var.set(False)
        weapon.fav_panel._filter_changed()
        self.assertEqual({e[1] for e in dialog._choosing}, full)
        self.assertNotIn("只从本池喜爱词条里选", dialog.hint_var.get())
        _close_editor(panel)

    def _check_pool_favorite_filter(self, category, panel, entries_provider, pool_entries):
        favorite = pool_entries[0]
        unfavorited = pool_entries[1]
        self.app.userdata.toggle_favorite(category, favorite.effect_id)
        panel.open_new()
        dialog = panel.editor_window
        full_ids = {eid for eid, _ in entries_provider()}
        self.assertIn(favorite.effect_id, full_ids)
        self.assertIn(unfavorited.effect_id, full_ids)
        self.assertEqual({e[1] for e in dialog._choosing}, full_ids)
        favorite_panels = [self.app.accessory_favorite_panel,
                           self.app.soul_favorite_panel,
                           self.app.scroll_tab.fav_panel,
                           *(tab.fav_panel for tab in self.app.equipment_tabs)]
        fav = next(item for item in favorite_panels if item.category == category)
        fav.only_var.set(True)
        fav._filter_changed()
        expected = {favorite.effect_id}
        self.assertEqual({eid for eid, _ in entries_provider()}, expected)
        self.assertEqual({e[1] for e in dialog._choosing}, expected)
        self.assertIn("只从本池喜爱词条里选", dialog.hint_var.get())
        fav.only_var.set(False)
        fav._filter_changed()
        self.assertEqual({e[1] for e in dialog._choosing}, full_ids)
        _close_editor(panel)

    def test_accessory_preset_favorites_are_limited_to_this_pool(self) -> None:
        entries = [e for e in self.app.affix_db.all() if not e.is_fixed]
        self._check_pool_favorite_filter(
            "饰品", self.app.accessory_preset_panel,
            lambda: self.app._accessory_preset_entries_for_scope("accessory"), entries)

    def test_scroll_preset_favorites_are_limited_to_this_pool(self) -> None:
        entries = [e for e in self.app.scroll_db.all() if not e.is_fixed]
        self._check_pool_favorite_filter(
            "绘卷", self.app.scroll_tab.preset_panel,
            lambda: self.app.scroll_tab._preset_entries_for_scope("scroll"), entries)

    def test_soul_preset_favorites_are_limited_to_this_pool(self) -> None:
        entries = [e for e in self.app.soul_db.all() if not e.is_fixed]
        self._check_pool_favorite_filter(
            "魂核", self.app.soul_preset_panel,
            lambda: self.app._soul_preset_entries_for_scope("soul"), entries)

    def test_favorite_picker_input_uses_all_space_keywords(self) -> None:
        panel = self.app.accessory_favorite_panel
        choices = panel._pick_choices()

        def shown(q: str) -> tuple[str, ...]:
            panel.pick_var.set(q)
            panel._on_pick_typed()
            return tuple(panel.pick_combo.cget("values"))

        def ids(values) -> set[int]:
            return {panel._pick_by_text[text][0] for text in values}

        def canonical(q: str) -> set[int]:
            return {eid for text, eid, _label in choices
                    if all(token in text.lower() for token in q.split())}

        star = ids(shown("星"))
        recovery = ids(shown("恢复"))
        both_text = shown("星 恢复")
        both = ids(both_text)
        self.assertTrue(both)
        self.assertEqual(both, canonical("星 恢复"))
        self.assertEqual(both, star & recovery, "空格分词必须是逐词 AND，不是任一命中")
        self.assertLess(len(both), len(star))
        self.assertLess(len(both), len(recovery))
        self.assertEqual(set(shown("恢复 星")), set(both_text), "关键词顺序不影响结果")
        self.assertEqual(set(shown("星\u3000恢复")), set(both_text), "全角空格也应分词")
        self.assertEqual(shown("星 绝不可能存在的词"), ())
        # 输入“编号 + 名称词”同样按 AND 匹配，并且唯一时可直接点收藏按钮。
        entry = next(e for e in self.app.affix_db.all() if "恢复" in e.name)
        query = f"{entry.effect_id:#x} 恢复"
        unique_text = shown(query)
        self.assertEqual(len(unique_text), 1)
        self.assertEqual(panel._pick_by_text[unique_text[0]][0], entry.effect_id)
        self.assertFalse(self.app.userdata.is_favorite("饰品", entry.effect_id))
        panel.pick_var.set(query)
        panel.toggle_picked()
        self.assertTrue(self.app.userdata.is_favorite("饰品", entry.effect_id))

    def test_preset_slot_input_uses_all_space_keywords_and_resolves(self) -> None:
        panel = self.app.accessory_preset_panel
        panel.open_new()
        dialog = panel.editor_window
        combo = dialog.slot_combos[0]

        def shown(q: str) -> tuple[str, ...]:
            dialog.slot_vars[0].set(q)
            dialog._filter_slot(0)
            return tuple(combo.cget("values"))

        star = set(shown("星"))
        recovery = set(shown("恢复"))
        both = shown("星 恢复")
        self.assertTrue(both)
        expected = {text for text, _eid, _label in dialog._choosing
                    if "星" in text and "恢复" in text}
        self.assertEqual(set(both), expected)
        self.assertEqual(set(both), star & recovery)
        self.assertLess(len(both), len(star))
        self.assertLess(len(both), len(recovery))
        self.assertEqual(set(shown("恢复 星")), set(both))
        self.assertEqual(set(shown("星\u3000恢复")), set(both), "全角空格也应分词")
        self.assertEqual(shown("星 绝不可能存在的词"), ())
        self.assertIn("逐词 AND", dialog.hint_var.get())
        # 点击保存时，输入“编号 + 名称词”的唯一 AND 匹配可直接解析为该词条。
        chosen = next((text, eid, label) for text, eid, label in dialog._choosing
                      if "恢复" in text)
        query = f"{chosen[1]:#x} 恢复"
        self.assertEqual(shown(query), (chosen[0],))
        dialog._normalize_slot(0)
        self.assertEqual(dialog.slot_vars[0].get(), chosen[0], "唯一多关键词查询离焦后应回填规范候选项")
        dialog.slot_vars[0].set("星 恢复")
        dialog._normalize_slot(0)
        self.assertEqual(dialog.slot_vars[0].get(), "星 恢复", "多命中的查询不应被擅自替换")
        dialog.name_var.set("多关键词唯一解析")
        dialog.slot_vars[0].set(query)
        dialog._save()
        saved = self.app.userdata.find_preset("accessory", "多关键词唯一解析")
        self.assertIsNotNone(saved)
        self.assertEqual([(slot.slot_index, slot.effect_id) for slot in saved.slots],
                         [(0, chosen[1])])
        panel.editor_window = None


@unittest.skipUnless(TK_AVAILABLE, f"Tk unavailable ({TK_ERROR})")
class PresetStageOnlyTests(UiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.app.userdata = UserDataStore.open(Path(self.root) / "user-library.json")

    def test_weapon_preset_staging_does_not_change_memory_until_apply(self) -> None:
        # Armor preset staging is covered in test_user_library; also verify weapon flow.
        melee = equipmentdb.load_pool(equipmentdb.POOL_MELEE)
        katana = next(item for item in ITEM_DB.all()
                      if item.big == "武器" and item.small == "刀")
        chosen, cats = [], set()
        for entry in sorted(melee.db.all(), key=lambda e: e.effect_id):
            if (entry.is_fixed or entry.is_star or entry.category in cats
                    or not editor.equipment_affix_allowed(melee, katana, entry.effect_id)):
                continue
            chosen.append(entry); cats.add(entry.category)
            if len(chosen) == 6:
                break
        self.assertEqual(len(chosen), 6)
        effects = tuple((e.effect_id, e.value, 0x40) for e in chosen[:5])
        data = support.build_plain_save(records_by_slot={
            3: support.build_record(record_type=katana.item_id, rarity=4, level=170,
                                    effects=effects)})
        self.app.userdata.save_preset("weapon", "武器待应用", {1: chosen[5].effect_id})
        layout = records.locate_layout(data)
        known = editor.accessory_catalog_ids(self.app.affix_db)
        self.app._populate_accessories(
            (data, editor.list_accessories(data, layout=layout, known_ids=known), True, layout))
        weapon = next(tab for tab in self.app.equipment_tabs if tab.big == "武器")
        weapon.tree.selection_set("3"); weapon._on_selected()
        panel = weapon.preset_panel
        self.assertEqual(panel._scope, "weapon")
        self.assertEqual(panel.choice_var.get(), "武器待应用")
        # 旧预设即使不含收藏，仍可在勾选喜爱优先时套用到槽位（收藏只限制编辑器候选）。
        weapon.fav_panel.only_var.set(True)
        weapon.fav_panel._filter_changed()
        self.assertEqual(weapon._candidates, (ui.EMPTY_LABEL,))
        panel.apply_chosen()
        self.assertIs(self.app.decrypted, data)
        self.assertIn("待应用", panel.status_var.get())
        self.assertIn("尚未修改内存", panel.status_var.get())
        self.assertEqual(weapon.slot_combos[1].get(), chosen[5].label)
        self.assertEqual(weapon.value_vars[1].get(), str(chosen[5].value))
        self.assertEqual(weapon.slot_combos[0].get(), chosen[0].label)
        pending = weapon.current_edits()
        self.assertEqual([(e["slot_index"], e["effect_id"]) for e in pending],
                         [(1, chosen[5].effect_id)])
        with mock.patch.object(ui.messagebox, "askokcancel", return_value=True), \
                mock.patch.object(ui.messagebox, "showerror") as failed:
            weapon.apply_all()
        self.assertFalse(failed.called, failed.call_args if failed.called else "")
        after = next(view for view in weapon.views if view.slot_index == 3)
        self.assertEqual(after.effects[1].effect_id, chosen[5].effect_id)
        self.assertEqual(after.effects[0].effect_id, chosen[0].effect_id)

    def test_accessory_preset_only_fills_widgets_and_apply_commits(self) -> None:
        entry_list, cats = [], set()
        for entry in self.app.affix_db.all():
            if entry.is_fixed or entry.is_star or entry.category in cats:
                continue
            if self.app.grace_db.lookup(entry.effect_id) is not None:
                continue
            entry_list.append(entry); cats.add(entry.category)
            if len(entry_list) == 8:
                break
        self.assertGreaterEqual(len(entry_list), 8)
        original, first_new, second_new = entry_list[:5], entry_list[5], entry_list[6]
        accessory = next(item for item in ITEM_DB.all()
                         if item.big == "饰品" and item.item_id not in records.SCROLL_TYPES)
        record = support.build_record(
            record_type=accessory.item_id, rarity=4, level=160,
            effects=tuple((e.effect_id, e.value, 0x40) for e in original))
        data = support.build_plain_save(records_by_slot={3: record})
        self.app.userdata.save_preset(
            "accessory", "饰品待应用", {1: first_new.effect_id, 3: second_new.effect_id})
        known = editor.accessory_catalog_ids(self.app.affix_db)
        layout = records.locate_layout(data, known_ids=known)
        self.app._populate_accessories(
            (data, editor.list_accessories(data, layout=layout, known_ids=known), True, layout))
        self.app.tree.selection_set("3"); self.app._on_accessory_selected()
        panel = self.app.accessory_preset_panel
        self.assertEqual(panel._scope, "accessory")
        self.assertEqual(panel.choice_var.get(), "饰品待应用")
        panel.apply_chosen()
        self.assertIs(self.app.decrypted, data, "饰品套用预设后不得直接改内存")
        self.assertIn("待应用", panel.status_var.get())
        self.assertIn("尚未修改内存", panel.status_var.get())
        self.assertEqual(self.app.slot_combos[1].get(), first_new.label)
        self.assertEqual(self.app.slot_combos[3].get(), second_new.label)
        self.assertEqual(self.app.value_vars[1].get(), str(first_new.value))
        self.assertEqual(self.app.value_vars[3].get(), str(second_new.value))
        self.assertEqual(self.app.slot_combos[0].get(), original[0].label)
        self.assertEqual(self.app.slot_combos[2].get(), original[2].label)
        self.assertEqual(self.app.slot_combos[4].get(), original[4].label)
        pending = self.app._current_edits()
        self.assertEqual([(e["slot_index"], e["effect_id"]) for e in pending],
                         [(1, first_new.effect_id), (3, second_new.effect_id)])
        expected = editor.apply_edits(
            data, tuple(dict(edit, record_index=3,
                             value=(first_new.value if edit["slot_index"] == 1 else second_new.value))
                        for edit in pending),
            grace_db=self.app.grace_db, affix_db=self.app.affix_db,
            known_ids=known, layout=layout, rarity_after=None)
        with mock.patch.object(ui.messagebox, "askokcancel", return_value=True), \
                mock.patch.object(ui.messagebox, "showerror") as failed:
            self.app.apply_all_selection()
        self.assertFalse(failed.called, failed.call_args if failed.called else "")
        self.assertEqual(self.app.decrypted, expected)
        view = self.app.accessory_views[0]
        self.assertEqual(view.effects[1].effect_id, first_new.effect_id)
        self.assertEqual(view.effects[3].effect_id, second_new.effect_id)
        for index in (0, 2, 4):
            self.assertEqual(view.effects[index].effect_id, original[index].effect_id)

    def test_scroll_preset_only_fills_widgets_and_apply_commits(self) -> None:
        from tests.test_user_library import ScrollEngineTests
        ScrollEngineTests.setUpClass()
        engine = ScrollEngineTests()
        data = engine._save()
        target = engine.entries[4]  # fifth distinct category, absent from first four
        self.app.userdata.save_preset("scroll", "绘卷待应用", {1: target.effect_id})
        known = editor.accessory_catalog_ids(self.app.affix_db)
        layout = records.locate_layout(data, known_ids=known)
        self.app._populate_accessories(
            (data, editor.list_accessories(data, layout=layout, known_ids=known), True, layout))
        tab = self.app.scroll_tab
        tab.tree.selection_set("0"); tab._on_selected()
        original = list(tab.views[0].effects)
        panel = tab.preset_panel
        self.assertEqual(panel._scope, "scroll")
        self.assertEqual(panel.choice_var.get(), "绘卷待应用")
        panel.apply_chosen()
        self.assertIs(self.app.decrypted, data, "绘卷套用预设后不得直接改内存")
        self.assertIn("待应用", panel.status_var.get())
        self.assertIn("尚未修改内存", panel.status_var.get())
        self.assertEqual(tab.combos[1].get(), target.label)
        self.assertEqual(tab.slot_vars[1].get(), "预设已填入 · 尚未应用")
        self.assertEqual(tab.combos[0].get(), engine.entries[0].label)
        self.assertEqual(tab.views[0].effects[1].effect_id, original[1].effect_id,
                         "仅填入控件；视图仍是原内存")
        self.app.notebook.select(tab)
        with mock.patch.object(ui.messagebox, "showerror") as failed:
            self.app.apply_current_tab_edits()
        self.assertFalse(failed.called, failed.call_args if failed.called else "")
        self.assertIsNot(self.app.decrypted, data)
        view = scrolls.list_scrolls(self.app.decrypted)[0]
        self.assertEqual(view.effects[1].effect_id, target.effect_id)
        self.assertEqual(view.effects[0].effect_id, original[0].effect_id)
        self.assertEqual(view.effects[2].effect_id, original[2].effect_id)
        self.assertEqual(view.effects[3].effect_id, original[3].effect_id)
        self.assertTrue(view.effects[4].is_empty)

    def test_soul_preset_only_fills_widgets_and_apply_commits(self) -> None:
        soul_item = next(item for item in ITEM_DB.all() if item.big == "魂核")
        selected, cats = [], set()
        for entry in self.app.soul_db.all():
            if entry.is_fixed or entry.is_star or entry.category in cats:
                continue
            selected.append(entry); cats.add(entry.category)
            if len(selected) == 3:
                break
        self.assertGreaterEqual(len(selected), 3)
        first, old, new = selected
        rec = support.build_record(
            record_type=soul_item.item_id, rarity=2, level=150,
            effects=((first.effect_id, first.value, 0x40), (old.effect_id, old.value, 0x40)))
        data = support.build_plain_save(records_by_slot={3: rec})
        self.app.userdata.save_preset("soul", "魂核待应用", {1: new.effect_id})
        layout = records.locate_layout(data)
        self.app._populate_accessories(
            (data, editor.list_accessories(data, layout=layout), True, layout))
        self.assertIn("3", self.app.soul_tree.get_children())
        self.app.soul_tree.selection_set("3"); self.app._on_soul_selected()
        panel = self.app.soul_preset_panel
        self.assertEqual(panel._scope, "soul")
        self.assertEqual(panel.choice_var.get(), "魂核待应用")
        panel.apply_chosen()
        self.assertIs(self.app.decrypted, data, "魂核套用预设后不得直接改内存")
        self.assertIn("待应用", panel.status_var.get())
        self.assertIn("尚未修改内存", panel.status_var.get())
        self.assertEqual(self.app.soul_slot_combos[1].get(), new.label)
        self.assertEqual(self.app.soul_value_vars[1].get(), str(new.value))
        self.assertEqual(self.app.soul_slot_combos[0].get(), first.label)
        self.assertEqual(self.app.soul_views[0].effects[1].effect_id, old.effect_id,
                         "仅填入控件；视图仍是原内存")
        with mock.patch.object(ui.messagebox, "askokcancel", return_value=True), \
                mock.patch.object(ui.messagebox, "showerror") as failed:
            self.app.apply_all_soul()
        self.assertFalse(failed.called, failed.call_args if failed.called else "")
        self.assertIsNot(self.app.decrypted, data)
        view = self.app.soul_views[0]
        self.assertEqual(view.effects[1].effect_id, new.effect_id)
        self.assertEqual(view.effects[0].effect_id, first.effect_id)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
