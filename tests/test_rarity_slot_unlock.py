"""提升品质 +1 才开放随之新开的那一个最高空槽。

用户口径（2026-12-26）：仍然不允许随便往空槽写词条；只有把该记录的品质提升 +1 后，
因阶段槽位数 +1 而新开的那个最高空槽可以写入（且只多这一个，第 7 槽继续锁）。
原生槽位表（R0..R5）：2/3/3/4/5/6；R0 满 2 槽不可写，R0→R1 才开下标 2。

覆盖饰品 / 魂核（R3→R4）与武器 / 防具（R4→R5）；引擎写入回读 + GUI 空槽启用。
"""

from __future__ import annotations

import unittest
from unittest import mock

from nioh3_equipment_affix_editor import editor, equipmentdb, records, ui
from nioh3_equipment_affix_editor.affixdb import AffixDb, ItemDb, load_soul_catalog, load_soul_item_catalog
from tests import support
from tests.test_ui import TK_AVAILABLE, TK_ERROR, UiTestCase

PLAIN = 0x40
ITEM_DB = equipmentdb.load_equipment_item_db()
WEAPON = next(x for x in ITEM_DB.all() if x.big == "武器" and x.small == "刀")
ARMOR = next(x for x in ITEM_DB.all() if x.big == "防具" and x.small == "身体")
ACCESSORY = next(x for x in ITEM_DB.all() if x.big == "饰品" and x.category == "武士饰品")
SOUL = next(x for x in ITEM_DB.all() if x.big == "魂核")


def _distinct_entries(db: AffixDb, count: int, allowed=lambda entry: True):
    picked, categories = [], set()
    for entry in sorted(db.all(), key=lambda e: e.effect_id):
        if entry.is_fixed or entry.is_star or entry.category in categories:
            continue
        if not allowed(entry):
            continue
        picked.append(entry)
        categories.add(entry.category)
        if len(picked) == count:
            return picked
    raise AssertionError(f"need {count} distinct-category entries, got {len(picked)}")


def _rec(item_id: int, entries, *, rarity: int) -> bytes:
    effects = tuple((entry.effect_id, entry.value, PLAIN) for entry in entries)
    return support.build_record(record_type=item_id, rarity=rarity, level=170,
                                effects=effects)


class StageSlotRuleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.acc_db = AffixDb()
        cls.soul_db = AffixDb(load_soul_catalog())
        cls.soul_item_db = ItemDb(load_soul_item_catalog())
        cls.armor_pool = equipmentdb.load_pool(equipmentdb.POOL_ARMOR)
        cls.acc_four = _distinct_entries(cls.acc_db, 5)
        cls.soul_four = _distinct_entries(cls.soul_db, 5)
        cls.armor_five = _distinct_entries(
            cls.armor_pool.db, 6,
            lambda e: editor.equipment_affix_allowed(cls.armor_pool, ARMOR, e.effect_id))

    def test_stage_table_is_the_native_one(self) -> None:
        self.assertEqual(editor.STAGE_SLOT_COUNTS, (2, 3, 3, 4, 5, 6))

    def test_armor_r4_to_r5_opens_exactly_the_sixth_slot(self) -> None:
        entries = self.armor_five
        target = entries[5]
        data = support.build_plain_save(records_by_slot={
            3: _rec(WEAPON.item_id, [], rarity=5),
            4: _rec(ARMOR.item_id, entries[:5], rarity=4),
        })
        layout = records.locate_layout(data)
        target_edit = {"record_index": 4, "slot_index": 5,
                       "effect_id": target.effect_id, "value": target.value}
        with self.assertRaises(editor.EditorError) as caught:
            editor.plan_equipment_edits(
                data, [target_edit], item_db=ITEM_DB, pools={"armor": self.armor_pool},
                layout=layout)
        self.assertIn("空槽位", str(caught.exception))
        planned = editor.plan_equipment_edits(
            data, [target_edit], item_db=ITEM_DB, pools={"armor": self.armor_pool},
            layout=layout, rarity_after={4: 5})
        self.assertEqual(planned[0].after[5].effect_id, target.effect_id)
        written = editor.apply_equipment_edits(
            data, [target_edit], item_db=ITEM_DB, pools={"armor": self.armor_pool},
            layout=layout, rarity_after={4: 5})
        rarity_plan = editor.plan_rarity_edit(written, 4, 5, affix_db=self.acc_db,
                                               item_db=ITEM_DB)
        final = editor.apply_rarity_edits(written, [rarity_plan])
        rec = records.read_item_record(final, 4)
        self.assertEqual((rec.rarity, rec.effects[5].effect_id), (5, target.effect_id))
        # 第七槽（下标6）即使同批提升品质也仍锁死。
        extra = self._unused_armor_affix(entries)
        with self.assertRaises(editor.EditorError):
            editor.plan_equipment_edits(
                data, [{"record_index": 4, "slot_index": 6,
                        "effect_id": extra.effect_id, "value": extra.value}],
                item_db=ITEM_DB, pools={"armor": self.armor_pool},
                layout=layout, rarity_after={4: 5})

    @staticmethod
    def _unused_armor_affix(used):
        pool = equipmentdb.load_pool(equipmentdb.POOL_ARMOR)
        used_ids = {e.effect_id for e in used}
        cats = {e.category for e in used}
        return next(e for e in pool.db.all()
                    if e.effect_id not in used_ids and not e.is_fixed
                    and not e.is_star and e.category not in cats
                    and editor.equipment_affix_allowed(pool, ARMOR, e.effect_id))

    def test_legacy_save_cannot_buy_the_orange_slot_with_a_planned_rarity(self) -> None:
        entries = self.armor_five
        target = entries[5]
        data = support.build_plain_save(records_by_slot={
            4: _rec(ARMOR.item_id, entries[:5], rarity=4)})
        with self.assertRaises(editor.EditorError):
            editor.plan_equipment_edits(
                data, [{"record_index": 4, "slot_index": 5,
                        "effect_id": target.effect_id, "value": target.value}],
                item_db=ITEM_DB, pools={"armor": self.armor_pool},
                layout=records.locate_layout(data), rarity_after={4: 5})

    def _accessory_target(self, used):
        used_ids = {e.effect_id for e in used}
        cats = {e.category for e in used}
        return next(e for e in self.acc_db.all()
                    if e.effect_id not in used_ids and not e.is_fixed and not e.is_star
                    and e.category not in cats)

    def test_accessory_r5_with_sixth_slot_empty_and_prefix_full_is_writable(self) -> None:
        entries = self.acc_four[:5]
        target = self._accessory_target(entries)
        data = support.build_plain_save(records_by_slot={
            4: _rec(ACCESSORY.item_id, entries, rarity=5)})
        edit = {"record_index": 4, "slot_index": 5,
                "effect_id": target.effect_id, "value": target.value}
        plan = editor.plan_edits(data, [edit], affix_db=self.acc_db)
        self.assertEqual(plan[0].after[5].effect_id, target.effect_id)
        out = editor.apply_edits(data, [edit], affix_db=self.acc_db)
        rec = records.read_item_record(out, 4)
        self.assertEqual(rec.effects[5].effect_id, target.effect_id)
        self.assertTrue(rec.effects[6].is_empty)

    def test_fresh_r4_accessory_cannot_write_empty_slot_without_upgrade(self) -> None:
        # 只填了 0..2：第4槽（下标3）本身还空着，不能把更高的下标4当“升级新开槽”。
        entries = self.acc_four[:3]
        target = self._accessory_target(entries)
        data = support.build_plain_save(records_by_slot={
            4: _rec(ACCESSORY.item_id, entries, rarity=4)})
        edit = {"record_index": 4, "slot_index": 4,
                "effect_id": target.effect_id, "value": target.value}
        with self.assertRaises(editor.EditorError):
            editor.plan_edits(data, [edit], affix_db=self.acc_db)
        with self.assertRaises(editor.EditorError):
            editor.plan_edits(data, [edit], affix_db=self.acc_db, rarity_after=5)

    def test_r0_full_two_slots_to_r1_opens_third_slot(self) -> None:
        entries = self.acc_four[:2]
        target = self._accessory_target(entries)
        data = support.build_plain_save(records_by_slot={
            4: _rec(ACCESSORY.item_id, entries, rarity=0)})
        edit = {"record_index": 4, "slot_index": 2,
                "effect_id": target.effect_id, "value": target.value}
        view = editor.list_accessories(data)[0]
        self.assertIsNone(editor.opened_empty_slot_index(
            view, profile=editor.progression_for_save(data), big="饰品"))
        with self.assertRaises(editor.EditorError):
            editor.plan_edits(data, [edit], affix_db=self.acc_db)
        plan = editor.plan_edits(data, [edit], affix_db=self.acc_db, rarity_after=1)
        self.assertEqual(plan[0].after[2].effect_id, target.effect_id)
        written = editor.apply_edits(data, [edit], affix_db=self.acc_db, rarity_after=1)
        rarity_plan = editor.plan_rarity_edit(written, 4, 1, affix_db=self.acc_db)
        final = editor.apply_rarity_edits(written, [rarity_plan])
        rec = records.read_item_record(final, 4)
        self.assertEqual((rec.rarity, rec.effects[2].effect_id), (1, target.effect_id))

    def test_soul_r3_to_r4_opens_fifth_slot_only(self) -> None:
        entries = self.soul_four[:4]
        target = self.soul_four[4]
        data = support.build_plain_save(records_by_slot={
            3: _rec(WEAPON.item_id, [], rarity=5),
            4: _rec(SOUL.item_id, entries, rarity=3),
        })
        layout = records.locate_layout(data)
        edit = {"record_index": 4, "slot_index": 4,
                "effect_id": target.effect_id, "value": target.value}
        kwargs = dict(soul_db=self.soul_db, soul_item_db=self.soul_item_db, layout=layout)
        with self.assertRaises(editor.EditorError):
            editor.plan_soul_edits(data, [edit], **kwargs)
        plan = editor.plan_soul_edits(data, [edit], rarity_after={4: 4}, **kwargs)
        self.assertEqual(plan[0].after[4].effect_id, target.effect_id)
        extra = self._soul_target(entries + [target])
        with self.assertRaises(editor.EditorError):
            editor.plan_soul_edits(
                data, [{"record_index": 4, "slot_index": 5,
                        "effect_id": extra.effect_id, "value": extra.value}],
                rarity_after={4: 4}, **kwargs)
        written = editor.apply_soul_edits(data, [edit], rarity_after={4: 4}, **kwargs)
        rp = editor.plan_rarity_edit(written, 4, 4, affix_db=self.soul_db,
                                      item_db=ITEM_DB, layout=layout)
        final = editor.apply_rarity_edits(written, [rp])
        rec = records.read_item_record(final, 4)
        self.assertEqual((rec.rarity, rec.effects[4].effect_id), (4, target.effect_id))

    def _soul_target(self, used):
        used_ids = {e.effect_id for e in used}
        cats = {e.category for e in used}
        return next(e for e in self.soul_db.all()
                    if e.effect_id not in used_ids and not e.is_fixed and not e.is_star
                    and e.category not in cats and e.category != "其他")

    def test_r5_with_sixth_empty_is_persisted_upgrade_evidence(self) -> None:
        entries = self.acc_four[:5]
        target = self._accessory_target(entries)
        data = support.build_plain_save(records_by_slot={
            4: _rec(ACCESSORY.item_id, entries, rarity=5)})
        profile = editor.progression_for_save(data)
        self.assertTrue(profile.dlc2_unlocked)
        view = editor.list_accessories(data)[0]
        self.assertEqual(editor.opened_empty_slot_index(view, profile=profile, big="饰品"), 5)
        out = editor.apply_edits(data, [{"record_index": 4, "slot_index": 5,
                                         "effect_id": target.effect_id,
                                         "value": target.value}], affix_db=self.acc_db)
        rec = records.read_item_record(out, 4)
        self.assertEqual(rec.effects[5].effect_id, target.effect_id)
        self.assertTrue(rec.effects[6].is_empty)
        seventh = self._accessory_target(entries + [target])
        with self.assertRaises(editor.EditorError):
            editor.plan_edits(out, [{"record_index": 4, "slot_index": 6,
                                     "effect_id": seventh.effect_id,
                                     "value": seventh.value}], affix_db=self.acc_db)

    def test_sparse_unfinished_prefix_does_not_unlock_arbitrary_holes(self) -> None:
        entries = self.acc_four[:4]
        target = self._accessory_target(entries)
        data = support.build_plain_save(records_by_slot={
            4: _rec(ACCESSORY.item_id, entries, rarity=5)})
        self.assertIsNone(editor.opened_empty_slot_index(
            editor.list_accessories(data)[0], profile=editor.progression_for_save(data),
            big="饰品"))
        with self.assertRaises(editor.EditorError):
            editor.plan_edits(data, [{"record_index": 4, "slot_index": 5,
                                     "effect_id": target.effect_id,
                                     "value": target.value}], affix_db=self.acc_db)

    def test_delta_two_does_not_open_a_slot(self) -> None:
        entries = self.armor_five
        target = entries[5]
        data = support.build_plain_save(records_by_slot={
            3: _rec(WEAPON.item_id, [], rarity=5),
            4: _rec(ARMOR.item_id, entries[:5], rarity=3),
        })
        with self.assertRaises(editor.EditorError):
            editor.plan_equipment_edits(
                data, [{"record_index": 4, "slot_index": 5,
                        "effect_id": target.effect_id, "value": target.value}],
                item_db=ITEM_DB, pools={"armor": self.armor_pool},
                layout=records.locate_layout(data), rarity_after={4: 5})


@unittest.skipUnless(TK_AVAILABLE, f"Tk unavailable ({TK_ERROR})")
class RarityOpensSlotUiTests(UiTestCase):
    """真实 GUI 路径：只改稀有度输入框（尚未点应用）就只放开新开的那一个最高空槽。"""

    def _load_app(self, data: bytes) -> None:
        layout = records.locate_layout(data)
        known = ui.accessory_catalog_ids(self.app.affix_db)
        self.app._populate_accessories(
            (data, ui.list_accessories(data, layout=layout, known_ids=known), True, layout))

    def test_armor_rarity_plus_one_enables_only_the_sixth_slot(self) -> None:
        pool = equipmentdb.load_pool(equipmentdb.POOL_ARMOR)
        entries = _distinct_entries(
            pool.db, 6,
            lambda e: editor.equipment_affix_allowed(pool, ARMOR, e.effect_id))
        data = support.build_plain_save(records_by_slot={
            3: _rec(WEAPON.item_id, [], rarity=5),
            4: _rec(ARMOR.item_id, entries[:5], rarity=4),
        })
        self._load_app(data)
        tab = next(t for t in self.app.equipment_tabs if t.big == "防具")
        self.assertEqual(tab.views[0].slot_index, 4)
        tab.tree.selection_set("4")
        tab._on_selected()
        for index in range(5, ui.EFFECT_COUNT):
            self.assertIn("disabled", tab.slot_combos[index].state())
        tab.rarity_var.set("5")
        self.assertNotIn("disabled", tab.slot_combos[5].state())
        self.assertNotIn("disabled", tab.value_entries[5].state())
        self.assertIn("新开的空槽", tab.slot_labels[5].get())
        self.assertIn("disabled", tab.slot_combos[6].state())
        tab.rarity_var.set("4")
        self.assertIn("disabled", tab.slot_combos[5].state())

    def test_unified_apply_writes_new_slot_and_raises_rarity_together(self) -> None:
        pool = equipmentdb.load_pool(equipmentdb.POOL_ARMOR)
        entries = _distinct_entries(
            pool.db, 6,
            lambda e: editor.equipment_affix_allowed(pool, ARMOR, e.effect_id))
        target = entries[5]
        data = support.build_plain_save(records_by_slot={
            3: _rec(WEAPON.item_id, [], rarity=5),
            4: _rec(ARMOR.item_id, entries[:5], rarity=4),
        })
        self._load_app(data)
        tab = next(t for t in self.app.equipment_tabs if t.big == "防具")
        tab.tree.selection_set("4")
        tab._on_selected()
        tab.rarity_var.set("5")
        self.assertIn(target.label, tuple(tab.slot_combos[5].cget("values")))
        tab.slot_combos[5].set(target.label)
        with mock.patch.object(ui.messagebox, "askokcancel", return_value=True):
            tab.apply_all()
        rec = records.read_item_record(self.app.decrypted, 4)
        self.assertEqual((rec.rarity, rec.effects[5].effect_id), (5, target.effect_id))

    def test_soul_rarity_plus_one_enables_only_fifth_slot(self) -> None:
        entries = _distinct_entries(self.app.soul_db, 4)
        data = support.build_plain_save(records_by_slot={
            3: _rec(WEAPON.item_id, [], rarity=5),
            4: _rec(SOUL.item_id, entries, rarity=3),
        })
        self._load_app(data)
        self.app.soul_tree.selection_set("4")
        self.app._on_soul_selected()
        for index in (4, 5, 6):
            self.assertIn("disabled", self.app.soul_slot_combos[index].state())
        self.app.soul_rarity_var.set("4")
        self.assertNotIn("disabled", self.app.soul_slot_combos[4].state())
        self.assertIn("disabled", self.app.soul_slot_combos[5].state())
        self.assertIn("disabled", self.app.soul_slot_combos[6].state())
        self.app.soul_rarity_var.set("3")
        self.assertIn("disabled", self.app.soul_slot_combos[4].state())

    def test_accessory_persisted_r5_can_fill_empty_sixth_slot(self) -> None:
        entries = _distinct_entries(self.app.affix_db, 5)
        data = support.build_plain_save(records_by_slot={
            4: _rec(ACCESSORY.item_id, entries, rarity=5)})
        self._load_app(data)
        self.app.tree.selection_set("4")
        self.app._on_accessory_selected()
        self.assertNotIn("disabled", self.app.slot_combos[5].state())
        self.assertIn("disabled", self.app.slot_combos[6].state())

    def test_accessory_unified_apply_fills_persisted_r5_sixth_slot(self) -> None:
        entries = _distinct_entries(self.app.affix_db, 6)
        data = support.build_plain_save(records_by_slot={
            4: _rec(ACCESSORY.item_id, entries[:5], rarity=5)})
        self._load_app(data)
        self.app.tree.selection_set("4")
        self.app._on_accessory_selected()
        target = entries[5]
        self.assertIn(target.label, tuple(self.app.slot_combos[5].cget("values")))
        self.app.slot_combos[5].set(target.label)
        with mock.patch.object(ui.messagebox, "askokcancel", return_value=True):
            self.app.apply_all_selection()
        rec = records.read_item_record(self.app.decrypted, 4)
        self.assertEqual(rec.effects[5].effect_id, target.effect_id)
        self.assertTrue(rec.effects[6].is_empty)

    def test_soul_unified_apply_writes_fifth_slot_and_raises_rarity(self) -> None:
        entries = _distinct_entries(self.app.soul_db, 5)
        target = entries[4]
        data = support.build_plain_save(records_by_slot={
            3: _rec(WEAPON.item_id, [], rarity=5),
            4: _rec(SOUL.item_id, entries[:4], rarity=3),
        })
        self._load_app(data)
        self.app.soul_tree.selection_set("4")
        self.app._on_soul_selected()
        self.app.soul_rarity_var.set("4")
        self.assertIn(target.label, tuple(self.app.soul_slot_combos[4].cget("values")))
        self.app.soul_slot_combos[4].set(target.label)
        with mock.patch.object(ui.messagebox, "askokcancel", return_value=True):
            self.app.apply_all_soul()
        rec = records.read_item_record(self.app.decrypted, 4)
        self.assertEqual((rec.rarity, rec.effects[4].effect_id), (4, target.effect_id))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
