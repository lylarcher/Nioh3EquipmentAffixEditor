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

    def test_ordinary_to_hell_sets_fields_clears_enhanced_then_back_to_ordinary(self):
        info = _weapon(); enhanced = DB.enhanced_for_family(info.family)[0].skill; hellart = DB.hell_for_family(info.family)[0].skill
        affix = next(iter(DB.hell_pool)); aval = DB.hell_pool[affix]['value']
        ordinary = _save(info, rarity=4, enhanced=enhanced)  # conversion also allowed on R4 like native hell R4
        with self.assertRaisesRegex(ws.WeaponSkillError, '必须选择一个地狱武器词条'):
            ws.apply_weapon_skill_edits(ordinary, [{'hell': True, 'hell_skill': hellart}], profile=PROFILE)
        hell = ws.apply_weapon_skill_edits(ordinary, [{'hell': True, 'hell_skill': hellart, 'hell_affix': affix}], profile=PROFILE)
        self.assertEqual(_skills(hell), (True, hellart, 0)); self.assertTrue(editor.save_checksum_is_valid(hell))
        hv = editor.list_equipment(hell)[0]; self.assertEqual((hv.effects[0].effect_id, hv.effects[0].value), (affix, aval))
        # 地狱状态可改选同种类地狱武技，且不需要 DLC2（仅强化武技受 DLC2 门禁）。
        alt = DB.hell_for_family(info.family)[1]
        hell2 = ws.apply_weapon_skill_edits(hell, [{'hell': True, 'hell_skill': alt.skill}], profile=LEGACY)
        self.assertEqual(_skills(hell2), (True, alt.skill, 0))
        self.assertEqual(editor.list_equipment(hell2)[0].effects[0].effect_id, affix, '只改地狱武技时保留地狱词条')
        normal = ws.apply_weapon_skill_edits(hell2, [{'hell': False}], profile=LEGACY)
        self.assertEqual(_skills(normal), (False, 0, 0))
        self.assertTrue(editor.list_equipment(normal)[0].effects[0].is_empty, '转普通后第1槽地狱词条必须消失')
        # 回到普通后（升至R5）可加同种类强化武技；也可一次地狱→普通+强化武技。
        r5 = _save(info, rarity=5, hell=True, hell_skill=hellart, effects=((affix, aval, 0x1f00),))
        both = ws.apply_weapon_skill_edits(r5, [{'hell': False, 'enhanced_skill': enhanced}], profile=PROFILE)
        self.assertEqual(_skills(both), (False, 0, enhanced))
        self.assertTrue(editor.list_equipment(both)[0].effects[0].is_empty)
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
        kinds = {k: sum(1 for e in DB.enhanced if e.kind == k) for k in ('damage_50','secondary_20','hell_override_no_extra')}
        self.assertEqual(kinds, {'damage_50': 267, 'secondary_20': 84, 'hell_override_no_extra': 2})


if __name__ == '__main__':  # pragma: no cover
    unittest.main()
