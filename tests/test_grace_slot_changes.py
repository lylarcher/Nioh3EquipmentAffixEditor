"""v1.7.5: original grace slots are editable; raising rarity moves grace/set.

User rules:
* An original 恩宠 slot may be made empty or replaced by another legal affix;
  套装 is never editable by hand (neither clear nor replacement).
* Raising rarity automatically moves a grace/set affix to the newly available
  last editable slot of the new rarity (R4 -> R5 is normally the 6th slot,
  zero-based index 5) and clears its old slot completely.
"""
from __future__ import annotations

import struct
import unittest
from pathlib import Path
from unittest import mock

from nioh3_equipment_affix_editor import editor, equipmentdb, limits, records, scrolls, ui
from nioh3_equipment_affix_editor.affixdb import AffixDb, GraceDb
from nioh3_equipment_affix_editor.editor import (
    EditorError, apply_edits, apply_equipment_edits, apply_rarity_edits,
    plan_edits, plan_equipment_edits, plan_rarity_edit,
)
from tests import support
from tests.test_ui import TK_AVAILABLE, TK_ERROR, UiTestCase

LEGACY = support.legacy_layout()
ITEM_DB = equipmentdb.load_equipment_item_db()
GRACE_DB = GraceDb.best_effort()
ACC_DB = AffixDb()
MELEE = equipmentdb.load_pool(equipmentdb.POOL_MELEE)
PLAIN = 0x40
GRACE_META = 0x00020C00
SET_META = 0x00024C00

KATANA = next(e for e in ITEM_DB.all() if e.big == "武器" and e.small == "刀")
ARMOR = next(e for e in ITEM_DB.all() if e.big == "防具" and e.small == "身体")
ACCESSORY = next(e for e in ITEM_DB.all() if e.big == "饰品" and e.item_id not in records.SCROLL_TYPES)


def _family_entry(family: str, *, generic_set: bool = False):
    for entry in sorted(GRACE_DB.all(), key=lambda e: e.effect_id):
        if family == "恩宠" and entry.category == "恩宠":
            return entry
        if family == "套装" and entry.category == ("套装" if generic_set else "武士套装"):
            return entry
    raise AssertionError(family)


BLESSING = _family_entry("恩宠")
BLESSING2 = next(e for e in sorted(GRACE_DB.all(), key=lambda e: e.effect_id)
                 if e.category == "恩宠" and e.effect_id != BLESSING.effect_id)
SET_ENTRY = _family_entry("套装")
GENERIC_SET = _family_entry("套装", generic_set=True)
PROFILE = limits.Progression(True, None, "test-dlc2")


def _melee_entries():
    chosen, cats = [], set()
    for entry in sorted(MELEE.db.all(), key=lambda e: e.effect_id):
        if (entry.is_fixed or entry.is_star or entry.category in cats
                or entry.category == "其他"
                or not editor.equipment_affix_allowed(MELEE, KATANA, entry.effect_id)):
            continue
        chosen.append(entry)
        cats.add(entry.category)
        if len(chosen) == 5:
            return chosen
    raise AssertionError("not enough distinct melee affixes")


MELEE_ENTRIES = _melee_entries()
EXTRA_MELEE = next(
    e for e in sorted(MELEE.db.all(), key=lambda e: e.effect_id)
    if not e.is_fixed and not e.is_star
    and e.category not in {x.category for x in MELEE_ENTRIES}
    and editor.equipment_affix_allowed(MELEE, KATANA, e.effect_id)
    and e.effect_id not in {x.effect_id for x in MELEE_ENTRIES})


def _equipment_record(item, rarity, effects):
    return support.build_record(record_type=item.item_id, rarity=rarity, level=170,
                                effects=tuple(effects))


def _equipment_save(item, rarity, effects):
    return support.build_plain_save(records_by_slot={
        0: _equipment_record(item, rarity, effects)})


def _item_effects(special, metadata, *, occupied_before=4):
    fillers = [(e.effect_id, e.value, PLAIN) for e in MELEE_ENTRIES[:occupied_before]]
    return fillers + [(special.effect_id, special.value, metadata)]


DATA_DIR = Path(__file__).resolve().parents[1] / "data"


def _scroll_db():
    return AffixDb.from_file(DATA_DIR / "scroll_affixes.json")


class EquipmentManualGraceTests(unittest.TestCase):
    def _planned_apply(self, data, slot, effect_id, value=None, *, grace_db=GRACE_DB):
        edit = {"record_index": 0, "slot_index": slot, "effect_id": effect_id}
        if value is not None:
            edit["value"] = value
        out = apply_equipment_edits(data, [edit], grace_db=grace_db, layout=LEGACY)
        return out

    def test_original_blessing_can_be_replaced_by_a_normal_legal_affix(self):
        for item, fillers in ((KATANA, MELEE_ENTRIES[:4]), (ARMOR, None)):
            with self.subTest(big=item.big):
                if fillers is None:
                    # Armor needs its own pool/tags. Reuse the first four legal armor affixes.
                    pool = equipmentdb.load_pool(equipmentdb.POOL_ARMOR)
                    fillers = []
                    cats = set()
                    for entry in sorted(pool.db.all(), key=lambda e: e.effect_id):
                        if (entry.is_fixed or entry.is_star or entry.category in cats
                                or entry.category == "其他"
                                or not editor.equipment_affix_allowed(pool, item, entry.effect_id)):
                            continue
                        fillers.append(entry); cats.add(entry.category)
                        if len(fillers) == 5:
                            break
                replacement = fillers[4] if len(fillers) > 4 else fillers[0]
                effects = [(e.effect_id, e.value, PLAIN) for e in fillers[:4]]
                # 原恩宠带 0x40 族/固定标记：改普通词条后不能让它误当固定。
                effects.append((BLESSING.effect_id, BLESSING.value, GRACE_META | 0x4000))
                data = _equipment_save(item, 4, effects)
                out = self._planned_apply(
                    data, 4, replacement.effect_id, replacement.value)
                after = records.read_item_record(out, 0).effects
                self.assertEqual(after[4].effect_id, replacement.effect_id)
                self.assertEqual(after[4].value, replacement.value)
                self.assertEqual(editor.grace_family_for_id(after[4].effect_id, GRACE_DB), "")
                self.assertFalse(after[4].metadata & 0x4000)
                self.assertEqual(after[4].metadata & 0x1F00,
                                 editor.affix_metadata(0, replacement) & 0x1F00)
                self.assertEqual(len([e for e in after if e.is_empty]), 2)

    def test_original_blessing_can_be_cleared_to_a_really_empty_slot(self):
        effects = _item_effects(BLESSING, GRACE_META)
        data = _equipment_save(KATANA, 4, effects)
        out = self._planned_apply(data, 4, records.EMPTY_EFFECT_ID)
        cleared = records.read_item_record(out, 0).effects[4]
        self.assertTrue(cleared.is_empty)
        self.assertEqual(cleared.to_tuple(), (0, records.EMPTY_EFFECT_ID, 0, 0, 0, 0))
        self.assertEqual(records.read_item_record(out, 0).effects[3].effect_id,
                         MELEE_ENTRIES[3].effect_id)
        self.assertEqual(records.record_rarity(records.read_item_record(out, 0).record), 4)

    def test_set_slot_rejects_manual_clear_and_replacement(self):
        for special in (SET_ENTRY, GENERIC_SET):
            effects = _item_effects(special, SET_META)
            data = _equipment_save(KATANA, 4, effects)
            for target in (records.EMPTY_EFFECT_ID, MELEE_ENTRIES[3].effect_id, BLESSING.effect_id):
                with self.subTest(category=special.category, target=hex(target)):
                    with self.assertRaises(EditorError) as caught:
                        plan_equipment_edits(
                            data, [{"record_index": 0, "slot_index": 4,
                                    "effect_id": target}],
                            grace_db=GRACE_DB, layout=LEGACY)
                    self.assertIn("套装词条不能手动", str(caught.exception))
                    self.assertIn("自动迁", str(caught.exception))


class AccessoryManualGraceTests(unittest.TestCase):
    def _view_save(self, effects):
        rec = support.build_record(record_type=ACCESSORY.item_id, rarity=4,
                                   level=160, effects=tuple(effects))
        return support.build_plain_save(records_by_slot={0: rec})

    def _apply(self, data, edit):
        return apply_edits(data, [dict(edit, record_index=0)], affix_db=ACC_DB,
                           grace_db=GRACE_DB, layout=LEGACY)

    def _normal(self, index=0):
        return [e for e in ACC_DB.all() if not e.is_fixed and not e.is_star
                and e.effect_id not in (BLESSING.effect_id, SET_ENTRY.effect_id,
                                        GENERIC_SET.effect_id)][index]

    def test_accessory_original_blessing_can_be_cleared_or_replaced(self):
        base = self._view_save([(BLESSING.effect_id, BLESSING.value, GRACE_META | 0x4000)])
        cleared = self._apply(base, {"slot_index": 0, "effect_id": records.EMPTY_EFFECT_ID})
        slot0 = records.read_item_record(cleared, 0).effects[0]
        self.assertTrue(slot0.is_empty)
        self.assertEqual(slot0.to_tuple(), (0, records.EMPTY_EFFECT_ID, 0, 0, 0, 0))
        target = self._normal()
        replaced = self._apply(base, {"slot_index": 0, "effect_id": target.effect_id,
                                      "value": target.value})
        after0 = records.read_item_record(replaced, 0).effects[0]
        self.assertEqual(after0.effect_id, target.effect_id)
        self.assertEqual(after0.value, target.value)
        self.assertFalse(after0.metadata & 0x4000, "原恩宠的 0x40 族标记不能留给普通词条")

    def test_accessory_set_slot_is_locked_for_people(self):
        for special in (SET_ENTRY, GENERIC_SET):
            data = self._view_save([(special.effect_id, special.value, SET_META)])
            for target in (records.EMPTY_EFFECT_ID, self._normal().effect_id,
                           BLESSING.effect_id):
                with self.subTest(category=special.category, target=hex(target)):
                    with self.assertRaises(EditorError) as caught:
                        plan_edits(data, [{"record_index": 0, "slot_index": 0,
                                           "effect_id": target}],
                                   affix_db=ACC_DB, grace_db=GRACE_DB, layout=LEGACY)
                    self.assertIn("套装词条不能手动", str(caught.exception))


class RarityMigrationTests(unittest.TestCase):
    def _assert_moved(self, before_record, after_record, source, destination):
        before = records.read_effect_slots(before_record)
        after = records.read_effect_slots(after_record)
        self.assertTrue(after[source].is_empty)
        self.assertEqual(after[source].to_tuple(), (0, records.EMPTY_EFFECT_ID, 0, 0, 0, 0))
        self.assertEqual(after[destination].to_tuple(), before[source].to_tuple())
        for i in range(destination):
            if i != source:
                self.assertEqual(after[i].to_tuple(), before[i].to_tuple())
        self.assertTrue(all(e.is_empty for e in after[destination + 1:]))

    def test_weapon_and_armor_r4_to_r5_relocate_blessing_and_both_set_kinds(self):
        for item in (KATANA, ARMOR):
            for special, meta in ((BLESSING, GRACE_META), (SET_ENTRY, SET_META),
                                  (GENERIC_SET, SET_META)):
                with self.subTest(big=item.big, category=special.category):
                    effects = [(e.effect_id, getattr(e, "value", 10), PLAIN)
                               for e in MELEE_ENTRIES[:4]]
                    effects.append((special.effect_id, 17, meta))
                    effects[0] = (effects[0][0], 11, effects[0][2])
                    data = _equipment_save(item, 4, effects)
                    before_rec = records.read_item_record(data, 0).record
                    plan = plan_rarity_edit(
                        data, 0, 5, affix_db=ACC_DB, layout=LEGACY,
                        progression_profile=PROFILE)
                    out = apply_rarity_edits(data, [plan], grace_db=GRACE_DB)
                    after_rec = records.read_item_record(out, 0)
                    self.assertEqual(after_rec.rarity, 5)
                    self._assert_moved(before_rec, after_rec.record, 4, 5)
                    self.assertEqual(after_rec.effects[5].effect_id, special.effect_id)
                    self.assertEqual(after_rec.effects[5].value, 17)
                    self.assertEqual(after_rec.effects[5].metadata, meta)

    def test_accessory_r4_to_r5_relocates_to_sixth_slot(self):
        effects = [(0x1234 + i, 10 + i, PLAIN) for i in range(4)]
        effects.append((SET_ENTRY.effect_id, SET_ENTRY.value, SET_META))
        data = support.build_plain_save(records_by_slot={
            0: support.build_record(record_type=ACCESSORY.item_id, rarity=4, level=160,
                                    effects=tuple(effects))})
        before_rec = records.read_item_record(data, 0).record
        plan = plan_rarity_edit(
            data, 0, 5, affix_db=ACC_DB, layout=LEGACY, progression_profile=PROFILE)
        out = apply_rarity_edits(data, [plan], grace_db=GRACE_DB)
        after_rec = records.read_item_record(out, 0)
        self.assertEqual(after_rec.rarity, 5)
        self._assert_moved(before_rec, after_rec.record, 4, 5)
        self.assertEqual(after_rec.effects[5].effect_id, SET_ENTRY.effect_id)

    def test_vacated_old_slot_is_editable_again_after_upgrade(self):
        # Weapon: R4 [4 normals, blessing@4] -> R5 [4 normals, EMPTY@4, blessing@5].
        effects = [(e.effect_id, e.value, PLAIN) for e in MELEE_ENTRIES[:4]]
        effects.append((BLESSING.effect_id, 9, GRACE_META))
        data = _equipment_save(KATANA, 4, effects)
        plan = plan_rarity_edit(data, 0, 5, affix_db=ACC_DB, layout=LEGACY,
                                progression_profile=PROFILE)
        raised = apply_rarity_edits(data, [plan], grace_db=GRACE_DB)
        v = records.read_item_record(raised, 0)
        self.assertTrue(v.effects[4].is_empty)
        self.assertEqual(v.effects[5].effect_id, BLESSING.effect_id)
        filled = apply_equipment_edits(
            raised, [{"record_index": 0, "slot_index": 4,
                      "effect_id": EXTRA_MELEE.effect_id, "value": EXTRA_MELEE.value}],
            grace_db=GRACE_DB, layout=LEGACY)
        after = records.read_item_record(filled, 0)
        self.assertEqual(after.effects[4].effect_id, EXTRA_MELEE.effect_id)
        self.assertEqual(after.effects[5].effect_id, BLESSING.effect_id)
        self.assertEqual(after.rarity, 5)
        # The seventh array slot remains locked even with a migrated blessing present.
        with self.assertRaises(EditorError) as caught:
            apply_equipment_edits(
                raised, [{"record_index": 0, "slot_index": 6,
                          "effect_id": EXTRA_MELEE.effect_id, "value": EXTRA_MELEE.value}],
                grace_db=GRACE_DB, layout=LEGACY)
        self.assertIn("空槽位不可修改", str(caught.exception))

    def test_accessory_vacated_slot_and_scroll_vacated_slot_are_editable_after_upgrade(self):
        # Accessory: real catalog affixes, set migrated to slot 6.
        # Build a full R4 prefix: 4 ordinary accessory affixes + blessing at index 4.
        normals = [e for e in ACC_DB.all() if not e.is_fixed and not e.is_star
                   and GRACE_DB.lookup(e.effect_id) is None]
        chosen, cats = [], set()
        for e in normals:
            if e.category not in cats and e.category != "其他":
                chosen.append(e); cats.add(e.category)
        self.assertGreaterEqual(len(chosen), 5)
        acc_effects = [(e.effect_id, e.value, PLAIN) for e in chosen[:4]]
        acc_effects.append((BLESSING.effect_id, BLESSING.value, GRACE_META))
        acc_data = support.build_plain_save(records_by_slot={
            0: support.build_record(record_type=ACCESSORY.item_id, rarity=4, level=160,
                                    effects=tuple(acc_effects))})
        acc_plan = plan_rarity_edit(acc_data, 0, 5, affix_db=ACC_DB, layout=LEGACY,
                                    progression_profile=PROFILE)
        acc_raised = apply_rarity_edits(acc_data, [acc_plan], grace_db=GRACE_DB)
        target = chosen[4]
        acc_filled = apply_edits(
            acc_raised, [{"record_index": 0, "slot_index": 4,
                          "effect_id": target.effect_id, "value": target.value}],
            affix_db=ACC_DB, grace_db=GRACE_DB, layout=LEGACY)
        av = records.read_item_record(acc_filled, 0)
        self.assertEqual(av.effects[4].effect_id, target.effect_id)
        self.assertEqual(av.effects[5].effect_id, BLESSING.effect_id)

        # Scroll: 绘卷只能有恩宠 -> 用恩宠验证 R4 -> R5 迁移后，腾出的第 5 槽可再写普通词条。
        scroll_data = RarityMigrationTests()._scroll_save(BLESSING, GRACE_META, count=5)
        scroll_raised = scrolls.apply_scroll_header_edits(
            scroll_data, [{"record_index": 0, "rarity": 5}], grace_db=GRACE_DB)
        scroll_target = scrolls_db()[4]
        scroll_filled = scrolls.apply_scroll_edits(
            scroll_raised, [{"record_index": 0, "slot_index": 4,
                             "effect_id": scroll_target.effect_id,
                             "value": scroll_target.value}],
            scroll_db=_scroll_db(), grace_db=GRACE_DB)
        sv = scrolls.list_scrolls(scroll_filled)[0]
        self.assertEqual(sv.effects[4].effect_id, scroll_target.effect_id)
        self.assertEqual(sv.effects[5].effect_id, BLESSING.effect_id)
        self.assertEqual(sv.rarity, 5)
        with self.assertRaises(scrolls.ScrollEditError) as caught:
            scrolls.apply_scroll_edits(
                scroll_raised, [{"record_index": 0, "slot_index": 6,
                                 "effect_id": scroll_target.effect_id,
                                 "value": scroll_target.value}],
                scroll_db=_scroll_db(), grace_db=GRACE_DB)
        self.assertIn("空槽不可修改", str(caught.exception))

    def test_r4_already_six_occupied_moves_special_to_seventh_slot_and_frees_sixth(self):
        """User case: historical six-slot R4 -> R5 appends the seventh array slot."""
        # Weapon: indices 0..4 normals, blessing at index 5 (the sixth slot).
        effects = [(e.effect_id, e.value, PLAIN) for e in MELEE_ENTRIES[:5]]
        effects.append((BLESSING.effect_id, 19, GRACE_META))
        self.assertEqual(len(effects), 6)
        data = _equipment_save(KATANA, 4, effects)
        before = records.read_item_record(data, 0)
        self.assertEqual(before.effects[5].effect_id, BLESSING.effect_id)
        plan = plan_rarity_edit(data, 0, 5, affix_db=ACC_DB, layout=LEGACY,
                                progression_profile=PROFILE)
        raised = apply_rarity_edits(data, [plan], grace_db=GRACE_DB)
        after = records.read_item_record(raised, 0)
        self.assertEqual(after.rarity, 5)
        self.assertEqual(after.effects[5].to_tuple(), (0, records.EMPTY_EFFECT_ID, 0, 0, 0, 0))
        self.assertEqual(after.effects[6].to_tuple(), before.effects[5].to_tuple())
        # The sixth slot (old blessing slot) is editable again; seventh is occupied.
        self.assertEqual(editor.opened_empty_slot_index(
            after, profile=PROFILE, big="武器", grace_db=GRACE_DB), 5)
        filled = apply_equipment_edits(
            raised, [{"record_index": 0, "slot_index": 5,
                      "effect_id": EXTRA_MELEE.effect_id, "value": EXTRA_MELEE.value}],
            grace_db=GRACE_DB, layout=LEGACY)
        ff = records.read_item_record(filled, 0)
        self.assertEqual(ff.effects[5].effect_id, EXTRA_MELEE.effect_id)
        self.assertEqual(ff.effects[6].effect_id, BLESSING.effect_id)

        # Accessory: five distinct ordinary categories plus a set at index 5.
        chosen, cats = [], set()
        for e in ACC_DB.all():
            if (e.is_fixed or e.is_star or e.category in cats or e.category == "其他"
                    or GRACE_DB.lookup(e.effect_id) is not None):
                continue
            chosen.append(e); cats.add(e.category)
            if len(chosen) == 6:
                break
        self.assertEqual(len(chosen), 6)
        acc_effects = [(e.effect_id, e.value, PLAIN) for e in chosen[:5]]
        acc_effects.append((SET_ENTRY.effect_id, SET_ENTRY.value, SET_META))
        acc_data = support.build_plain_save(records_by_slot={
            0: support.build_record(record_type=ACCESSORY.item_id, rarity=4, level=160,
                                    effects=tuple(acc_effects))})
        acc_plan = plan_rarity_edit(acc_data, 0, 5, affix_db=ACC_DB, layout=LEGACY,
                                    progression_profile=PROFILE)
        acc_raised = apply_rarity_edits(acc_data, [acc_plan], grace_db=GRACE_DB)
        av = records.read_item_record(acc_raised, 0)
        self.assertEqual(av.effects[5].to_tuple(), (0, records.EMPTY_EFFECT_ID, 0, 0, 0, 0))
        self.assertEqual(av.effects[6].effect_id, SET_ENTRY.effect_id)
        self.assertEqual(editor.opened_empty_slot_index(
            av, profile=PROFILE, big="饰品", grace_db=GRACE_DB), 5)
        acc_filled = apply_edits(
            acc_raised, [{"record_index": 0, "slot_index": 5,
                          "effect_id": chosen[5].effect_id, "value": chosen[5].value}],
            affix_db=ACC_DB, grace_db=GRACE_DB, layout=LEGACY)
        af = records.read_item_record(acc_filled, 0)
        self.assertEqual(af.effects[5].effect_id, chosen[5].effect_id)
        self.assertEqual(af.effects[6].effect_id, SET_ENTRY.effect_id)

        # Scroll: R4 already six occupied (five normals + blessing index5) -> R5 index6.
        scroll_data = self._scroll_save(BLESSING, GRACE_META, count=6)
        scroll_before = scrolls.list_scrolls(scroll_data)[0]
        self.assertEqual(scroll_before.effects[5].effect_id, BLESSING.effect_id)
        scroll_raised = scrolls.apply_scroll_header_edits(
            scroll_data, [{"record_index": 0, "rarity": 5}], grace_db=GRACE_DB)
        sv = scrolls.list_scrolls(scroll_raised)[0]
        self.assertEqual(sv.rarity, 5)
        self.assertEqual(sv.effects[5].to_tuple(), (0, records.EMPTY_EFFECT_ID, 0, 0, 0, 0))
        self.assertEqual(sv.effects[6].to_tuple(), scroll_before.effects[5].to_tuple())
        scroll_target = scrolls_db()[5]
        scroll_filled = scrolls.apply_scroll_edits(
            scroll_raised, [{"record_index": 0, "slot_index": 5,
                             "effect_id": scroll_target.effect_id,
                             "value": scroll_target.value}],
            scroll_db=_scroll_db(), grace_db=GRACE_DB)
        sf = scrolls.list_scrolls(scroll_filled)[0]
        self.assertEqual(sf.effects[5].effect_id, scroll_target.effect_id)
        self.assertEqual(sf.effects[6].effect_id, BLESSING.effect_id)

    def _scroll_save(self, special, meta, count=5, rarity=4):
        # 真实存档物品数组中始终有普通装备记录；放一条非绘卷刀作为 layout 锚点，
        # 避免纯绘卷夹具在模板 ID 改写后 +0x00 与夹具 +0x02 不等而找不到物品表。
        anchor_rec = support.build_record(record_type=KATANA.item_id, level=170, rarity=4,
                                          effects=((MELEE_ENTRIES[0].effect_id, 10, PLAIN),))
        data = bytearray(support.build_plain_save(records_by_slot={0: anchor_rec}))
        start = scrolls.SCROLL_START_PC3
        size = records.SCROLL_SLOT_COUNT * records.SCROLL_RECORD_SIZE
        data[start - 12:start + size] = (struct.pack("<III", 0xD73A7C7F, size + 4, size)
                                         + b"\x00" * size)
        effects = [(e.effect_id, e.value, 0x40) for e in scrolls_db()[:count - 1]]
        effects.append((special.effect_id, special.value, meta))
        rec = support.build_record(record_type=0xE604, level=180, rarity=rarity,
                                   effects=tuple(effects))
        data[start:start + records.SCROLL_RECORD_SIZE] = rec
        data[start + 0x31] = data[start + 0x30]
        return bytes(data)

    def test_scroll_r4_to_r5_relocates_blessing_but_refuses_set(self):
        # 恩宠正常迁移并清空原槽。
        data = self._scroll_save(BLESSING, GRACE_META, count=5)
        at = scrolls.SCROLL_START_PC3
        before_rec = bytes(data[at:at + records.SCROLL_RECORD_SIZE])
        out = scrolls.apply_scroll_header_edits(
            data, [{"record_index": 0, "rarity": 5}], grace_db=GRACE_DB)
        v = scrolls.list_scrolls(out)[0]
        self.assertEqual(v.rarity, 5)
        after_rec = out[at:at + records.SCROLL_RECORD_SIZE]
        self._assert_moved(before_rec, after_rec, 4, 5)
        self.assertEqual(v.effects[5].effect_id, BLESSING.effect_id)
        self.assertEqual((v.level, struct.unpack_from("<HH", after_rec, 6)), (180, (180, 180)))
        self.assertTrue(editor.save_checksum_is_valid(out))
        # 套装词条在绘卷上不允许存在：带着套装升品质直接拒绝，不自动迁套装。
        sdata = self._scroll_save(SET_ENTRY, SET_META, count=5)
        with self.assertRaises(scrolls.ScrollEditError) as caught:
            scrolls.apply_scroll_header_edits(
                sdata, [{"record_index": 0, "rarity": 5}], grace_db=GRACE_DB)
        self.assertIn("只能有恩宠", str(caught.exception))
        self.assertEqual(scrolls.list_scrolls(sdata)[0].rarity, 4)
        self.assertEqual(scrolls.list_scrolls(sdata)[0].effects[4].effect_id, SET_ENTRY.effect_id)

    def test_lowering_rarity_never_moves_or_clears_special(self):
        effects = [(e.effect_id, e.value, PLAIN) for e in MELEE_ENTRIES[:4]]
        effects.append((BLESSING.effect_id, 9, GRACE_META))
        effects.append((MELEE_ENTRIES[0].effect_id, 11, PLAIN))
        # R5-shaped six occupied slots with grace unexpectedly at index 4.
        rec = _equipment_record(KATANA, 5, effects)
        data = support.build_plain_save(records_by_slot={0: rec})
        plan = plan_rarity_edit(data, 0, 4, affix_db=ACC_DB, layout=LEGACY)
        out = apply_rarity_edits(data, [plan], grace_db=GRACE_DB)
        after = records.read_item_record(out, 0)
        self.assertEqual(after.rarity, 4)
        self.assertEqual(after.effects[4].effect_id, BLESSING.effect_id)
        self.assertEqual(after.effects[5].value, 11)

    def test_occupied_destination_is_never_overwritten(self):
        effects = [(e.effect_id, e.value, PLAIN) for e in MELEE_ENTRIES[:4]]
        effects.append((BLESSING.effect_id, 9, GRACE_META))
        # A seven-occupied anomalous R4: historical-extra destination index 6 is occupied.
        effects += [(MELEE_ENTRIES[0].effect_id, 11, PLAIN),
                    (MELEE_ENTRIES[1].effect_id, 12, PLAIN)]
        data = support.build_plain_save(records_by_slot={
            0: _equipment_record(KATANA, 4, effects)})
        plan = plan_rarity_edit(
            data, 0, 5, affix_db=ACC_DB, layout=LEGACY, progression_profile=PROFILE)
        with self.assertRaises(EditorError) as caught:
            apply_rarity_edits(data, [plan], grace_db=GRACE_DB)
        self.assertIn("不会覆盖现有词条", str(caught.exception))
        self.assertEqual(records.read_item_record(data, 0).rarity, 4)

    def test_scroll_set_with_generic_category_also_blocks_rarity_upgrade(self):
        data = self._scroll_save(GENERIC_SET, SET_META, count=5)
        with self.assertRaises(scrolls.ScrollEditError) as caught:
            scrolls.apply_scroll_header_edits(
                data, [{"record_index": 0, "rarity": 5}], grace_db=GRACE_DB)
        self.assertIn("只能有恩宠", str(caught.exception))
        self.assertEqual(scrolls.list_scrolls(data)[0].rarity, 4)
        self.assertEqual(scrolls.list_scrolls(data)[0].effects[4].effect_id, GENERIC_SET.effect_id)


def scrolls_db():
    db = _scroll_db()
    # Prefer four distinct categories so replacement never introduces a duplicate.
    chosen, cats = [], set()
    for e in db.all():
        if e.category not in cats and e.category != "其他" and not e.is_fixed:
            chosen.append(e); cats.add(e.category)
        if len(chosen) == 6:
            return chosen
    return chosen


class ScrollManualGraceTests(unittest.TestCase):
    def setUp(self):
        data = bytearray(support.build_plain_save())
        start = scrolls.SCROLL_START_PC3
        size = records.SCROLL_SLOT_COUNT * records.SCROLL_RECORD_SIZE
        data[start - 12:start + size] = (struct.pack("<III", 0xD73A7C7F, size + 4, size)
                                         + b"\x00" * size)
        effects = [(e.effect_id, e.value, 0x40) for e in scrolls_db()[:4]]
        effects.append((BLESSING.effect_id, BLESSING.value, GRACE_META))
        rec = support.build_record(record_type=0xE604, level=180, rarity=4, effects=tuple(effects))
        data[start:start + records.SCROLL_RECORD_SIZE] = rec
        data[start + 0x31] = data[start + 0x30]
        self.data = bytes(data); self.start = start; self.db = _scroll_db()

    def test_scroll_blessing_editable_existing_set_removable_but_set_target_refused(self):
        out = scrolls.apply_scroll_edits(
            self.data, [{"record_index": 0, "slot_index": 4,
                         "effect_id": records.EMPTY_EFFECT_ID}],
            scroll_db=self.db, grace_db=GRACE_DB)
        v = scrolls.list_scrolls(out)[0]
        self.assertTrue(v.effects[4].is_empty)
        self.assertEqual(v.effects[4].to_tuple(), (0, records.EMPTY_EFFECT_ID, 0, 0, 0, 0))
        target = scrolls_db()[4]
        replaced = scrolls.apply_scroll_edits(
            self.data, [{"record_index": 0, "slot_index": 4,
                         "effect_id": target.effect_id, "value": target.value}],
            scroll_db=self.db, grace_db=GRACE_DB)
        self.assertEqual(scrolls.list_scrolls(replaced)[0].effects[4].effect_id,
                         target.effect_id)
        # 异常带着套装的记录：允许清掉/换掉套装（修复手段），但不允许再写入套装。
        bad = bytearray(self.data)
        off = self.start + records.EFFECT_START + 4 * records.EFFECT_STRIDE
        struct.pack_into("<III", bad, off + 4, SET_ENTRY.effect_id, SET_ENTRY.value, SET_META)
        removed = scrolls.apply_scroll_edits(
            bytes(bad), [{"record_index": 0, "slot_index": 4,
                          "effect_id": records.EMPTY_EFFECT_ID}],
            scroll_db=self.db, grace_db=GRACE_DB)
        self.assertTrue(scrolls.list_scrolls(removed)[0].effects[4].is_empty)
        replaced = scrolls.apply_scroll_edits(
            bytes(bad), [{"record_index": 0, "slot_index": 4,
                          "effect_id": target.effect_id, "value": target.value}],
            scroll_db=self.db, grace_db=GRACE_DB)
        self.assertEqual(scrolls.list_scrolls(replaced)[0].effects[4].effect_id, target.effect_id)
        with self.assertRaises(scrolls.ScrollEditError) as caught:
            scrolls.plan_scroll_edits(
                self.data, [{"record_index": 0, "slot_index": 0,
                             "effect_id": SET_ENTRY.effect_id, "value": SET_ENTRY.value}],
                scroll_db=self.db, grace_db=GRACE_DB)
        self.assertIn("只能有恩宠", str(caught.exception))

    def test_scroll_blessing_may_change_to_another_blessing_but_not_from_normal(self):
        out = scrolls.apply_scroll_edits(
            self.data, [{"record_index": 0, "slot_index": 4,
                         "effect_id": BLESSING2.effect_id, "value": BLESSING2.value}],
            scroll_db=self.db, grace_db=GRACE_DB)
        v = scrolls.list_scrolls(out)[0]
        self.assertEqual(v.effects[4].effect_id, BLESSING2.effect_id)
        self.assertEqual(v.effects[4].metadata, GRACE_META, "恩宠换恩宠保留原槽标识")
        with self.assertRaises(scrolls.ScrollEditError) as caught:
            scrolls.plan_scroll_edits(
                self.data, [{"record_index": 0, "slot_index": 0,
                             "effect_id": BLESSING2.effect_id, "value": BLESSING2.value}],
                scroll_db=self.db, grace_db=GRACE_DB)
        self.assertIn("原本不是恩宠", str(caught.exception))
        with self.assertRaises(scrolls.ScrollEditError):
            scrolls.plan_scroll_edits(
                self.data, [{"record_index": 0, "slot_index": 4,
                             "effect_id": SET_ENTRY.effect_id}],
                scroll_db=self.db, grace_db=GRACE_DB)


@unittest.skipUnless(TK_AVAILABLE, f"Tk unavailable ({TK_ERROR})")
class AccessoryGraceUiTests(UiTestCase):
    def _normal_entries(self):
        chosen, cats = [], set()
        for entry in ACC_DB.all():
            if (entry.is_fixed or entry.is_star or entry.category in cats
                    or entry.category in ("其他", "恩宠", "上位恩宠", "套装", "武士套装", "忍者套装")):
                continue
            if GRACE_DB.lookup(entry.effect_id) is not None:
                continue
            chosen.append(entry); cats.add(entry.category)
            if len(chosen) == 5:
                break
        return chosen

    def _load(self, records_by_slot):
        data = support.build_plain_save(records_by_slot=records_by_slot)
        known = editor.accessory_catalog_ids(self.app.affix_db)
        layout = records.locate_layout(data, known_ids=known)
        self.app._populate_accessories(
            (data, editor.list_accessories(data, layout=layout, known_ids=known),
             True, layout))
        return data

    def test_blessing_slot_in_real_gui_is_editable_and_clears_without_rarity_change(self):
        normal = self._normal_entries()[0]
        data = self._load({0: support.build_record(
            record_type=ACCESSORY.item_id, rarity=4, level=160,
            effects=((normal.effect_id, normal.value, PLAIN),
                     (BLESSING.effect_id, BLESSING.value, GRACE_META)))})
        self.app.tree.selection_set("0"); self.app._on_accessory_selected()
        # blessing is trailing outside the accessory catalog -> rendered editable
        combo = self.app.slot_combos[1]
        self.assertNotIn("disabled", str(combo.state()))
        self.assertIn(ui.EMPTY_LABEL, tuple(combo.cget("values")))
        self.assertIn("普通词条", self.app.slot_labels[1].get())
        combo.set(ui.EMPTY_LABEL)
        self.app._on_slot_picked(1)
        edits = self.app._current_edits()
        self.assertEqual(edits, ({"slot_index": 1, "effect_id": records.EMPTY_EFFECT_ID,
                                  "record_index": 0},))
        with mock.patch.object(ui.messagebox, "askokcancel", return_value=True), \
                mock.patch.object(ui.messagebox, "showerror") as failed:
            self.app.apply_all_selection()
        self.assertFalse(failed.called, failed.call_args if failed.called else "")
        view = self.app.accessory_views[0]
        self.assertTrue(view.effects[1].is_empty)
        self.assertEqual(view.effects[0].effect_id, normal.effect_id)
        self.assertEqual(view.rarity, 4)
        self.assertNotEqual(self.app.decrypted, data)

    def test_real_gui_replaces_blessing_with_normal_but_locks_set(self):
        normals = self._normal_entries()
        first, target = normals[0], normals[1]
        data = self._load({0: support.build_record(
            record_type=ACCESSORY.item_id, rarity=4, level=160,
            effects=((first.effect_id, first.value, PLAIN),
                     (BLESSING.effect_id, BLESSING.value, GRACE_META)))})
        self.app.tree.selection_set("0"); self.app._on_accessory_selected()
        self.app.slot_combos[1].set(target.label); self.app._on_slot_picked(1)
        with mock.patch.object(ui.messagebox, "askokcancel", return_value=True), \
                mock.patch.object(ui.messagebox, "showerror") as failed:
            self.app.apply_all_selection()
        self.assertFalse(failed.called, failed.call_args if failed.called else "")
        self.assertEqual(self.app.accessory_views[0].effects[1].effect_id, target.effect_id)
        self.assertNotEqual(self.app.decrypted, data)

        set_data = self._load({0: support.build_record(
            record_type=ACCESSORY.item_id, rarity=4, level=160,
            effects=((first.effect_id, first.value, PLAIN),
                     (SET_ENTRY.effect_id, SET_ENTRY.value, SET_META)))})
        self.app.tree.selection_set("0"); self.app._on_accessory_selected()
        self.assertIn("disabled", str(self.app.slot_combos[1].state()))
        self.assertIn("不可替换", self.app.slot_combos[1].get())
        self.assertEqual(self.app._current_edits(), ())
        self.assertEqual(self.app.decrypted, set_data)

    def test_real_gui_rarity_upgrade_moves_accessory_special_to_new_sixth_slot(self):
        normals = self._normal_entries()
        effects = [(e.effect_id, e.value, PLAIN) for e in normals[:4]]
        effects.append((BLESSING.effect_id, BLESSING.value, GRACE_META))
        self._load({
            0: support.build_record(record_type=ACCESSORY.item_id, rarity=4, level=160,
                                    effects=tuple(effects)),
            # Existing orange accessory: evidence for DLC2 rarity cap 5.
            1: support.build_record(record_type=ACCESSORY.item_id, rarity=5, level=160,
                                    effects=((normals[0].effect_id, normals[0].value, PLAIN),)),
        })
        self.app.tree.selection_set("0"); self.app._on_accessory_selected()
        self.app.rarity_var.set("5")
        self.assertIn("disabled", str(self.app.slot_combos[5].state()))
        self.assertIn("自动迁入", self.app.slot_labels[5].get())
        with mock.patch.object(ui.messagebox, "askokcancel", return_value=True), \
                mock.patch.object(ui.messagebox, "showerror") as failed:
            self.app.apply_rarity_to_selection()
        self.assertFalse(failed.called, failed.call_args if failed.called else "")
        view = next(v for v in self.app.accessory_views if v.slot_index == 0)
        self.assertEqual(view.rarity, 5)
        self.assertTrue(view.effects[4].is_empty)
        self.assertEqual(view.effects[5].effect_id, BLESSING.effect_id)
        self.assertEqual(view.effects[5].metadata, GRACE_META)
        self.assertNotIn("disabled", str(self.app.slot_combos[4].state()))
        self.assertIn("迁出后的旧槽", self.app.slot_labels[4].get())
        self.assertIn("恩宠", self.app.slot_badge_vars[5].get())
        self.assertNotIn("锁定", self.app.slot_badge_vars[5].get())


@unittest.skipUnless(TK_AVAILABLE, f"Tk unavailable ({TK_ERROR})")
class ScrollGraceUiTests(UiTestCase):
    def _scroll_save(self, special, meta, *, count=5):
        anchor_rec = support.build_record(record_type=KATANA.item_id, level=170, rarity=4,
                                          effects=((MELEE_ENTRIES[0].effect_id, 10, PLAIN),))
        data = bytearray(support.build_plain_save(records_by_slot={0: anchor_rec}))
        start = scrolls.SCROLL_START_PC3
        size = records.SCROLL_SLOT_COUNT * records.SCROLL_RECORD_SIZE
        data[start - 12:start + size] = (struct.pack("<III", 0xD73A7C7F, size + 4, size)
                                         + b"\x00" * size)
        effects = [(e.effect_id, e.value, 0x40) for e in scrolls_db()[:count - 1]]
        effects.append((special.effect_id, special.value, meta))
        rec = support.build_record(record_type=0xE604, level=180, rarity=4,
                                   effects=tuple(effects))
        data[start:start + records.SCROLL_RECORD_SIZE] = rec
        data[start + 0x31] = data[start + 0x30]
        return bytes(data)

    def _load(self, data):
        self.app.decrypted = data
        known = editor.accessory_catalog_ids(self.app.affix_db)
        layout = records.locate_layout(data, known_ids=known)
        self.app._populate_accessories(
            (data, editor.list_accessories(data, layout=layout, known_ids=known), True, layout))
        self.app.scroll_tab.populate(scrolls.list_scrolls(data))
        tab = self.app.scroll_tab
        tab.tree.selection_set("0"); tab._on_selected()
        return tab

    def test_real_gui_scroll_blessing_clears_and_replaces_as_normal_pool_affix(self):
        for target in (None, scrolls_db()[4]):
            with self.subTest(target="clear" if target is None else target.label):
                data = self._scroll_save(BLESSING, GRACE_META)
                tab = self._load(data)
                self.assertNotIn("disabled", str(tab.combos[4].state()))
                self.assertIn("清空", tab.slot_vars[4].get())
                self.assertIn(ui.EMPTY_LABEL, tuple(tab.combos[4].cget("values")))
                tab.combos[4].set(ui.EMPTY_LABEL if target is None else target.label)
                with mock.patch.object(ui.messagebox, "showerror") as failed:
                    tab._apply_scroll_changes(write_after=False)
                self.assertFalse(failed.called, failed.call_args if failed.called else "")
                v = scrolls.list_scrolls(self.app.decrypted)[0]
                self.assertEqual(v.rarity, 4)
                if target is None:
                    self.assertEqual(v.effects[4].to_tuple(),
                                     (0, records.EMPTY_EFFECT_ID, 0, 0, 0, 0))
                else:
                    self.assertEqual(v.effects[4].effect_id, target.effect_id)
                self.assertTrue(editor.save_checksum_is_valid(self.app.decrypted))

    def test_real_gui_scroll_set_editable_for_removal_and_blocks_rarity_until_gone(self):
        data = self._scroll_save(SET_ENTRY, SET_META)
        tab = self._load(data)
        # 绘卷只能有恩宠：套装槽不锁死，允许用户换掉或清空；下拉里没有任何套装候选。
        self.assertNotIn("disabled", str(tab.combos[4].state()))
        self.assertIn("套装", tab.combos[4].get())
        self.assertIn("只能有恩宠", tab.slot_vars[4].get())
        self.assertFalse(any("套装）" in v and "恩宠" not in v
                            for v in tab.combos[4].cget("values")))
        self.assertEqual(self.app.decrypted, data)
        # 只点升品质而不处理套装：被拒绝，内存品质与套装保持不变。
        tab.rarity_var.set("5 神宝")
        with mock.patch.object(ui.messagebox, "showerror") as failed:
            tab._apply_scroll_changes(write_after=False)
        self.assertTrue(failed.called)
        self.assertIn("只能有恩宠", str(failed.call_args))
        v_unchanged = scrolls.list_scrolls(self.app.decrypted)[0]
        self.assertEqual(v_unchanged.rarity, 4)
        self.assertEqual(v_unchanged.effects[4].effect_id, SET_ENTRY.effect_id)
        # 同一动作里先把套装换成普通词条、再升品质到 5：套装被移除，升品质成功。
        normal_target = scrolls_db()[4]
        tab.combos[4].set(normal_target.label)
        with mock.patch.object(ui.messagebox, "showerror") as failed2:
            tab._apply_scroll_changes(write_after=False)
        self.assertFalse(failed2.called, failed2.call_args if failed2.called else "")
        v = scrolls.list_scrolls(self.app.decrypted)[0]
        self.assertEqual(v.rarity, 5)
        self.assertEqual(v.effects[4].effect_id, normal_target.effect_id)
        self.assertFalse(any(not e.is_empty and editor.grace_family_for_id(e.effect_id, GRACE_DB) == "套装"
                             for e in v.effects))
        self.assertTrue(editor.save_checksum_is_valid(self.app.decrypted))
        self.assertIn(normal_target.label, tab.combos[4].get())

    def test_real_gui_scroll_blessing_can_switch_to_another_blessing(self):
        data = self._scroll_save(BLESSING, GRACE_META)
        tab = self._load(data)
        wanted = next(label for label in self.app.grace_db.labels()
                      if label.startswith(f"{BLESSING2.effect_id:#06x} "))
        self.assertIn(wanted, tuple(tab.combos[4].cget("values")))
        tab.combos[4].set(wanted)
        with mock.patch.object(ui.messagebox, "showerror") as failed:
            tab._apply_scroll_changes(write_after=False)
        self.assertFalse(failed.called, failed.call_args if failed.called else "")
        v = scrolls.list_scrolls(self.app.decrypted)[0]
        self.assertEqual(v.effects[4].effect_id, BLESSING2.effect_id)
        self.assertEqual(v.effects[4].metadata, GRACE_META)
        self.assertEqual(v.rarity, 4)

    def test_real_gui_r4_with_six_slots_reserves_seventh_then_frees_old_sixth(self):
        data = self._scroll_save(BLESSING, GRACE_META, count=6)
        tab = self._load(data)
        self.assertEqual(tab.combos[5].get(), f"{BLESSING.effect_id:#06x} "
                         f"{BLESSING.name}（{BLESSING.category}）")
        self.assertNotIn("disabled", str(tab.combos[5].state()))
        self.assertIn("disabled", str(tab.combos[6].state()))
        tab.rarity_var.set("5 神宝")
        self.assertIn("disabled", str(tab.combos[6].state()))
        self.assertIn("自动迁入", tab.slot_vars[6].get())
        with mock.patch.object(ui.messagebox, "showerror") as failed:
            tab._apply_scroll_changes(write_after=False)
        self.assertFalse(failed.called, failed.call_args if failed.called else "")
        v = scrolls.list_scrolls(self.app.decrypted)[0]
        self.assertEqual(v.rarity, 5)
        self.assertEqual(v.effects[5].to_tuple(), (0, records.EMPTY_EFFECT_ID, 0, 0, 0, 0))
        self.assertEqual(v.effects[6].effect_id, BLESSING.effect_id)
        self.assertNotIn("disabled", str(tab.combos[5].state()))
        self.assertIn("迁出后的旧槽", tab.slot_vars[5].get())
        target = scrolls_db()[5]
        tab.combos[5].set(target.label)
        with mock.patch.object(ui.messagebox, "showerror") as failed:
            tab._apply_scroll_changes(write_after=False)
        self.assertFalse(failed.called, failed.call_args if failed.called else "")
        v = scrolls.list_scrolls(self.app.decrypted)[0]
        self.assertEqual(v.effects[5].effect_id, target.effect_id)
        self.assertEqual(v.effects[6].effect_id, BLESSING.effect_id)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
