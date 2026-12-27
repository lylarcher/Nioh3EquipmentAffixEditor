"""Weapon-only Enhanced Martial Arts and Hell weapon conversion rules."""

from __future__ import annotations

import struct
import unittest

from nioh3_equipment_affix_editor import editor, limits, records, weaponskills as ws
from tests import support

DB = ws.load_skill_db()
PROFILE = limits.Progression(True, 4, 'test-unlocked')
LEGACY = limits.Progression(False, None, 'test-legacy')


def _weapon(*, family=0, eligible=True, melee=True):
    return next(i for i in DB.weapons.values() if i.family == family and i.melee == melee and (not melee or i.hell_eligible == eligible))


def _record(info, *, rarity=5, hell=False, hell_skill=0, enhanced=0, effects=()):
    rec = bytearray(support.build_record(record_type=info.item_id, rarity=rarity, level=170, effects=effects))
    if hell:
        rec[0x1A] |= 0x10
    struct.pack_into('<HH', rec, 0x10, hell_skill, enhanced)
    return bytes(rec)


def _save(info, **kw):
    return support.build_plain_save(records_by_slot={0: _record(info, **kw)})


def _skills(data, layout=None):
    raw = records.read_item_record(data, 0, layout=layout or records.locate_layout(data)).record
    return ws.read_weapon_skills(raw)


class WeaponSkillEngineTests(unittest.TestCase):
    def test_ordinary_r5_melee_enhanced_add_change_and_clear(self):
        info = _weapon(); data = _save(info)
        target = DB.enhanced_for_family(info.family)[0]
        out = ws.apply_weapon_skill_edits(data, [{'record_index': 0, 'enhanced_skill': target.skill}], profile=PROFILE)
        self.assertEqual(_skills(out), (False, 0, target.skill)); self.assertTrue(editor.save_checksum_is_valid(out))
        view = editor.list_equipment(out)[0]; self.assertEqual((view.hell, view.hell_skill, view.enhanced_skill), (False, 0, target.skill))
        other = DB.enhanced_for_family(info.family)[1]
        out2 = ws.apply_weapon_skill_edits(out, [{'record_index': 0, 'enhanced_skill': other.skill}], profile=PROFILE)
        self.assertEqual(_skills(out2)[2], other.skill)
        cleared = ws.apply_weapon_skill_edits(out2, [{'record_index': 0, 'enhanced_skill': 0}], profile=PROFILE)
        self.assertEqual(_skills(cleared)[2], 0)

    def test_enhanced_requires_dlc2_unlock_r5_ordinary_melee_and_family(self):
        info = _weapon(); data = _save(info); good = DB.enhanced_for_family(info.family)[0].skill
        with self.assertRaisesRegex(ws.WeaponSkillError, 'DLC2'):
            ws.apply_weapon_skill_edits(data, [{'record_index': 0, 'enhanced_skill': good}], profile=LEGACY)
        r4 = _save(info, rarity=4)
        with self.assertRaisesRegex(ws.WeaponSkillError, '品质 5'):
            ws.apply_weapon_skill_edits(r4, [{'record_index': 0, 'enhanced_skill': good}], profile=PROFILE)
        # Clearing an anomalous existing enhanced value is allowed; DLC2 still gates any enhanced edit.
        with self.assertRaises(ws.WeaponSkillError): ws.apply_weapon_skill_edits(_save(info, enhanced=good), [{'enhanced_skill': 0}], profile=LEGACY)
        ranged = next(i for i in DB.weapons.values() if i.mode == 2)
        with self.assertRaisesRegex(ws.WeaponSkillError, '不是近战'):
            ws.apply_weapon_skill_edits(_save(ranged), [{'enhanced_skill': good}], profile=PROFILE)
        other_family = next(x for x in DB.enhanced if x.family != info.family)
        with self.assertRaisesRegex(ws.WeaponSkillError, '其他武器种类|不属于'):
            ws.apply_weapon_skill_edits(data, [{'enhanced_skill': other_family.skill}], profile=PROFILE)
        with self.assertRaises(ws.WeaponSkillError): ws.apply_weapon_skill_edits(data, [{'enhanced_skill': 0xFFFF}], profile=PROFILE)

    def test_hell_rejects_enhanced_and_respects_native_hell_eligibility(self):
        info = _weapon(); enhanced = DB.enhanced_for_family(info.family)[0].skill
        hellart = DB.hell_for_family(info.family)[0].skill
        hell_data = _save(info, hell=True, hell_skill=hellart)
        with self.assertRaisesRegex(ws.WeaponSkillError, '地狱武器不能拥有强化武技'):
            ws.apply_weapon_skill_edits(hell_data, [{'enhanced_skill': enhanced}], profile=PROFILE)
        with self.assertRaisesRegex(ws.WeaponSkillError, '普通武器不能写入地狱武技'):
            ws.apply_weapon_skill_edits(_save(info), [{'hell_skill': hellart}], profile=PROFILE)
        nohell = _weapon(family=12, eligible=False)
        with self.assertRaisesRegex(ws.WeaponSkillError, '没有原生地狱武器资格'):
            ws.apply_weapon_skill_edits(_save(nohell), [{'hell': True, 'hell_skill': DB.hell_for_family(12)[0].skill}], profile=PROFILE)
        with self.assertRaises(ws.WeaponSkillError): ws.apply_weapon_skill_edits(_save(info), [{'hell': True}], profile=PROFILE)
        wrong = next(x for x in DB.hell if x.family != info.family)
        with self.assertRaises(ws.WeaponSkillError): ws.apply_weapon_skill_edits(_save(info), [{'hell': True, 'hell_skill': wrong.skill}], profile=PROFILE)

    def test_conversion_preserves_ordinary_affixes_and_back_removes_only_hell_named(self):
        info = _weapon(); enhanced = DB.enhanced_for_family(info.family)[0].skill; hellart = DB.hell_for_family(info.family)[0].skill
        hell_affix = 0x3790; fixed_hell = 0xf6b6; normal_affix = 0xdaf5
        self.assertTrue({hell_affix, fixed_hell} <= DB.hell_named_ids and normal_affix not in DB.hell_named_ids)
        effects = ((normal_affix, 10, 0x4364), (hell_affix, 50, 0x125d), (fixed_hell, 60, 0x4364))
        ordinary = _save(info, rarity=4, enhanced=enhanced, effects=effects)
        hell = ws.apply_weapon_skill_edits(ordinary, [{'hell': True, 'hell_skill': hellart}], profile=PROFILE)
        self.assertEqual(_skills(hell), (True, hellart, 0)); self.assertTrue(editor.save_checksum_is_valid(hell))
        hv = editor.list_equipment(hell)[0]; self.assertEqual([e.effect_id for e in hv.effects[:3]], [normal_affix, hell_affix, fixed_hell], '转地狱不替换或新增词条')
        alt = DB.hell_for_family(info.family)[1]
        hell2 = ws.apply_weapon_skill_edits(hell, [{'hell': True, 'hell_skill': alt.skill}], profile=LEGACY)
        self.assertEqual(_skills(hell2), (True, alt.skill, 0)); self.assertEqual(editor.list_equipment(hell2)[0].effects[1].effect_id, hell_affix)
        normal = ws.apply_weapon_skill_edits(hell2, [{'hell': False}], profile=LEGACY)
        self.assertEqual(_skills(normal), (False, 0, 0)); nv = editor.list_equipment(normal)[0]
        self.assertEqual(nv.effects[0].effect_id, normal_affix, '普通词条必须保留')
        self.assertTrue(nv.effects[1].is_empty and nv.effects[2].is_empty, '所有名称含地狱/地狱武器的词条都必须消失，包括固定式地狱词条')
        r5 = _save(info, rarity=5, hell=True, hell_skill=hellart, effects=effects)
        both = ws.apply_weapon_skill_edits(r5, [{'hell': False, 'enhanced_skill': enhanced}], profile=PROFILE)
        self.assertEqual(_skills(both), (False, 0, enhanced)); bv = editor.list_equipment(both)[0]
        self.assertEqual([e.effect_id for e in bv.effects[:3]], [normal_affix, records.EMPTY_EFFECT_ID, records.EMPTY_EFFECT_ID])
        with self.assertRaises(ws.WeaponSkillError): ws.apply_weapon_skill_edits(r5, [{'hell': False, 'enhanced_skill': enhanced}], profile=LEGACY)

    def test_batch_is_atomic_and_unknown_or_malformed_refused(self):
        a = _weapon(family=0); b = _weapon(family=1)
        data = support.build_plain_save(records_by_slot={0: _record(a), 1: _record(b)})
        good = DB.enhanced_for_family(0)[0].skill; bad = DB.enhanced_for_family(1)[0].skill
        with self.assertRaises(ws.WeaponSkillError):
            ws.apply_weapon_skill_edits(data, [{'record_index': 0, 'enhanced_skill': good}, {'record_index': 1, 'enhanced_skill': good}], profile=PROFILE)
        # original bytes untouched because function raised before returning any output
        self.assertEqual(_skills(data, records.locate_layout(data))[2], 0)
        for edit in ({'enhanced_skill': True}, {'enhanced_skill': -1}, {'hell': 1}, {'bogus': 1}, {'record_index': 77, 'hell': False}):
            with self.subTest(edit=edit), self.assertRaises(ws.WeaponSkillError):
                ws.apply_weapon_skill_edits(data, [edit], profile=PROFILE)

    def test_catalog_counts_native_tables(self):
        self.assertEqual(len(DB.enhanced), 353); self.assertEqual(len(DB.hell), 43)
        self.assertEqual(len({x.family for x in DB.enhanced}), 16)
        self.assertEqual(sum(len(DB.enhanced_for_family(f)) for f in range(16)), 353)
        self.assertEqual(len(DB.weapons), 467); self.assertTrue(all(not x.hell_eligible for x in DB.weapons.values() if x.mode == 2))
        self.assertEqual(len(DB.hell_named_ids), 26); self.assertTrue({0x3790, 0xf6b6, 0x36e6, 0x89c2} <= DB.hell_named_ids)
        kinds = {k: sum(1 for e in DB.enhanced if e.kind == k) for k in ('damage_50','secondary_20','hell_override_no_extra')}
        self.assertEqual(kinds, {'damage_50': 267, 'secondary_20': 84, 'hell_override_no_extra': 2})


if __name__ == '__main__':  # pragma: no cover
    unittest.main()
