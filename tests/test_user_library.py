"""喜爱词条（五池独立）+ 槽位预设（九范围独立、按槽号套用、跳过固定槽）+ 绘卷词条引擎。"""

from __future__ import annotations

import tempfile
import unittest
from unittest import mock
from pathlib import Path

from nioh3_equipment_affix_editor import editor, equipmentdb, records, scrolls, ui
from nioh3_equipment_affix_editor.affixdb import AffixDb
from nioh3_equipment_affix_editor.userdata import (
    FAVORITE_CATEGORIES, PRESET_SCOPES, Preset, PresetSlot, UserDataError,
    UserDataStore, preset_edits_for_target, preset_scope_for_armor_small,
)
from tests import support
from tests.test_ui import TK_AVAILABLE, TK_ERROR, UiTestCase


class UserDataTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="nioh3-library-")
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "state" / "user-library.json"

    def test_favorites_are_independent_per_category_and_persist(self) -> None:
        self.assertEqual(FAVORITE_CATEGORIES, ("武器", "防具", "饰品", "绘卷", "魂核"))
        store = UserDataStore.open(self.path)
        self.assertTrue(store.toggle_favorite("武器", 0x1234))
        self.assertTrue(store.toggle_favorite("武器", 0x5678))
        self.assertTrue(store.toggle_favorite("绘卷", 0x1234))
        self.assertEqual(store.favorite_ids("武器"), (0x1234, 0x5678))
        self.assertEqual(store.favorite_ids("绘卷"), (0x1234,))
        for category in ("防具", "饰品", "魂核"):
            self.assertEqual(store.favorite_ids(category), ())
        self.assertFalse(store.toggle_favorite("武器", 0x1234))
        reloaded = UserDataStore.open(self.path)
        self.assertEqual(reloaded.favorite_ids("武器"), (0x5678,))
        self.assertEqual(reloaded.favorite_ids("绘卷"), (0x1234,))
        self.assertTrue(self.path.exists())

    def test_presets_are_independent_scopes_and_roundtrip(self) -> None:
        self.assertEqual(len(PRESET_SCOPES), 9)
        store = UserDataStore.open(self.path)
        store.save_preset("weapon", "日常", {0: 11, 2: 22})
        store.save_preset("armor_head", "头部", [PresetSlot(0, 31)])
        store.save_preset("armor_body", "胸甲", [PresetSlot(1, 32)])
        self.assertEqual([p.name for p in store.presets_for("weapon")], ["日常"])
        self.assertEqual(store.find_preset("armor_head", "头部").slots, (PresetSlot(0, 31),))
        self.assertEqual(store.find_preset("armor_body", "胸甲").slots, (PresetSlot(1, 32),))
        store.save_preset("weapon", "日常", {1: 33})
        reloaded = UserDataStore.open(self.path)
        self.assertEqual(len(reloaded.presets_for("weapon")), 1)
        self.assertEqual(reloaded.find_preset("weapon", "日常").slots, (PresetSlot(1, 33),))
        self.assertTrue(reloaded.delete_preset("weapon", "日常"))
        self.assertIsNone(reloaded.find_preset("weapon", "日常"))

    def test_bad_file_fails_soft_without_overwriting(self) -> None:
        self.path.parent.mkdir(parents=True)
        self.path.write_text("{broken", encoding="utf-8")
        store = UserDataStore.open(self.path)
        self.assertIn("无法解析", store.error)
        self.assertEqual(store.favorites["武器"], [])
        self.assertEqual(self.path.read_text(encoding="utf-8"), "{broken")
        with self.assertRaises(UserDataError):
            store.save_preset("weapon", "x", {})

    def test_preset_maps_same_slot_numbers_and_skips_fixed_target_without_shifting(self) -> None:
        preset = Preset("套", (PresetSlot(0, 101), PresetSlot(1, 102), PresetSlot(2, 103)))
        target = (201, 202, 203, 0xFFFFFFFF)
        edits = preset_edits_for_target(preset, target_effect_ids=target, fixed_slots={0})
        self.assertEqual([e["slot_index"] for e in edits], [1, 2])
        self.assertEqual([e["effect_id"] for e in edits], [102, 103])
        self.assertEqual(edits[0], {"slot_index": 1, "effect_id": 102})
        self.assertEqual(preset_edits_for_target(preset, target_effect_ids=target, fixed_slots={0, 1, 2}), ())
        self.assertEqual([e["slot_index"] for e in preset_edits_for_target(
            preset, target_effect_ids=(201, 202), fixed_slots=set())], [0, 1])

    def test_armor_scopes_split_head_chest_arms_legs_feet(self) -> None:
        self.assertEqual({small: preset_scope_for_armor_small(small)
                          for small in ("头部", "身体", "手臂", "腿部", "足部")},
                         {"头部": "armor_head", "身体": "armor_body", "手臂": "armor_arms",
                          "腿部": "armor_legs", "足部": "armor_feet"})

    def test_all_nine_preset_scopes_are_strictly_isolated(self) -> None:
        """武器/饰品/魂核/绘卷与防具五部位各存各的，读回时绝不串范围。"""
        store = UserDataStore.open(self.path)
        for index, scope in enumerate(PRESET_SCOPES):
            store.save_preset(scope, f"only-{scope}", {0: 0x1000 + index})
        reloaded = UserDataStore.open(self.path)
        for index, scope in enumerate(PRESET_SCOPES):
            own = reloaded.presets_for(scope)
            self.assertEqual([p.name for p in own], [f"only-{scope}"])
            self.assertEqual(own[0].slots, (PresetSlot(0, 0x1000 + index),))
            for other in PRESET_SCOPES:
                if other != scope:
                    self.assertEqual(reloaded.find_preset(other, f"only-{scope}"), None)


class ScrollEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.db = AffixDb.from_file(Path(__file__).resolve().parents[1] / "data" / "scroll_affixes.json")
        entries, cats = [], set()
        for entry in cls.db.all():
            if entry.category not in cats and entry.category != "其他":
                entries.append(entry); cats.add(entry.category)
            if len(entries) == 8:
                break
        cls.entries = entries

    def _save(self) -> bytes:
        weapon = next(x for x in equipmentdb.load_equipment_item_db().all() if x.big == "武器")
        data = bytearray(support.build_plain_save(records_by_slot={
            0: support.build_record(record_type=weapon.item_id, rarity=5, level=170)}))
        start = scrolls.SCROLL_START_PC3
        size = records.SCROLL_SLOT_COUNT * records.SCROLL_RECORD_SIZE
        data[start:start + size] = b"\x00" * size
        data[start - 12:start] = (0xD73A7C7F).to_bytes(4, "little") + (size + 4).to_bytes(4, "little") + size.to_bytes(4, "little")
        effects = tuple((e.effect_id, e.value, 0x40 | 0x0C00) for e in self.entries[:4])
        rec = support.build_record(record_type=0xE604, level=180, rarity=4, effects=effects)
        data[start:start + records.SCROLL_RECORD_SIZE] = rec
        fixed_effects = ((self.entries[0].effect_id, self.entries[0].value, 0x4000),) + effects[:2]
        rec2 = support.build_record(record_type=0xD523, level=180, rarity=4, effects=fixed_effects)
        data[start + records.SCROLL_RECORD_SIZE:start + 2 * records.SCROLL_RECORD_SIZE] = rec2
        return bytes(data)

    def test_lists_scrolls_and_replaces_nonfixed_affix(self) -> None:
        data = self._save()
        self.assertEqual(scrolls.scroll_layout_info(data)[1], 2)
        views = scrolls.list_scrolls(data)
        self.assertEqual([v.record_type for v in views], [0xE604, 0xD523])
        self.assertEqual(views[0].rarity, 4)
        target = self.entries[4]
        out = scrolls.apply_scroll_edits(data, [{"record_index": 0, "slot_index": 1,
                                                "effect_id": target.effect_id,
                                                "value": target.value}], scroll_db=self.db)
        after = scrolls.list_scrolls(out)[0]
        self.assertEqual(after.effects[1].effect_id, target.effect_id)
        self.assertEqual((after.level, after.rarity), (180, 4))
        self.assertEqual(after.effects[0].effect_id, self.entries[0].effect_id)

    def test_fixed_scroll_slot_can_be_replaced_or_cleared(self) -> None:
        """v1.7.11：绘卷原固定词条槽可改普通词条或清空；改后不再带固定标记。"""
        data = self._save()
        view = scrolls.list_scrolls(data)[1]
        self.assertTrue(view.slot_is_fixed(0, self.db), "夹具槽1的元数据带 0x4000 固定标记")
        target = self.entries[4]
        out = scrolls.apply_scroll_edits(
            data, [{"record_index": 1, "slot_index": 0,
                    "effect_id": target.effect_id, "value": target.value}], scroll_db=self.db)
        after = scrolls.list_scrolls(out)[1]
        self.assertEqual(after.effects[0].effect_id, target.effect_id)
        self.assertEqual(after.effects[0].value, target.value)
        self.assertFalse(after.slot_is_fixed(0, self.db), "替换后固定标记 0x4000 必须清掉")
        self.assertFalse(after.effects[0].metadata & 0x4000)
        # 未改的槽保留原词条与原 metadata；原记录不被原地改写。
        self.assertEqual([e.effect_id for e in after.effects[1:3]],
                         [e.effect_id for e in view.effects[1:3]])
        self.assertTrue(scrolls.list_scrolls(data)[1].slot_is_fixed(0, self.db))
        # 也可以直接清空固定槽。
        cleared = scrolls.apply_scroll_edits(
            data, [{"record_index": 1, "slot_index": 0,
                    "effect_id": records.EMPTY_EFFECT_ID}], scroll_db=self.db)
        slot0 = scrolls.list_scrolls(cleared)[1].effects[0]
        self.assertTrue(slot0.is_empty)
        self.assertEqual(slot0.metadata, 0)
        self.assertFalse(scrolls.list_scrolls(cleared)[1].slot_is_fixed(0, self.db))

    def test_unknown_or_out_of_range_affix_is_refused(self) -> None:
        data = self._save()
        for eid in (0xDEAD, 0x3E3F, 0xFFFFFFFF - 10):
            with self.subTest(eid=hex(eid)), self.assertRaises(scrolls.ScrollEditError):
                scrolls.plan_scroll_edits(data, [{"record_index": 0, "slot_index": 1,
                                                  "effect_id": eid, "value": 1}], scroll_db=self.db)


@unittest.skipUnless(TK_AVAILABLE, f"Tk unavailable ({TK_ERROR})")
class LibraryUiTests(UiTestCase):
    """真实 GUI：分池收藏过滤、预设保存前 N 槽、绘卷页签列表与词条替换。"""

    def setUp(self) -> None:
        super().setUp()
        # 不用工作目录里的真实收藏文件；每个用例只在临时目录读/写。
        self.app.userdata = UserDataStore.open(Path(self.root) / "user-library.json")
        self.pool = equipmentdb.load_pool(equipmentdb.POOL_ARMOR)
        self.item = next(x for x in equipmentdb.load_equipment_item_db().all()
                         if x.big == "防具" and x.small == "身体")
        self.entries = []
        cats = set()
        for entry in self.pool.db.all():
            if (entry.is_fixed or entry.is_star or entry.category in cats
                    or not editor.equipment_affix_allowed(self.pool, self.item, entry.effect_id)):
                continue
            self.entries.append(entry); cats.add(entry.category)
            if len(self.entries) == 7:
                break

    def _data(self) -> bytes:
        effects = tuple((e.effect_id, e.value, 0x40) for e in self.entries[:5])
        weapon = next(x for x in equipmentdb.load_equipment_item_db().all()
                      if x.big == "武器")
        return support.build_plain_save(records_by_slot={
            0: support.build_record(record_type=weapon.item_id, rarity=5, level=170),
            4: support.build_record(record_type=self.item.item_id, rarity=4, level=170, effects=effects),
        })

    def _load(self, data: bytes) -> None:
        layout = records.locate_layout(data)
        known = ui.accessory_catalog_ids(self.app.affix_db)
        self.app._populate_accessories(
            (data, ui.list_accessories(data, layout=layout, known_ids=known), True, layout))

    def _armor(self):
        tab = next(t for t in self.app.equipment_tabs if t.big == "防具")
        tab.tree.selection_set("4")
        tab._on_selected()
        return tab

    def test_favorite_only_filters_equipment_candidates_and_is_pool_local(self) -> None:
        self._load(self._data())
        tab = self._armor()
        fav = self.entries[3]
        tab.slot_combos[0].set(fav.label)
        tab.fav_panel.toggle_current()
        self.assertTrue(self.app.userdata.is_favorite("防具", fav.effect_id))
        self.assertFalse(self.app.userdata.is_favorite("武器", fav.effect_id))
        self.assertIn(fav.effect_id, [i for i, _ in tab._favorite_entries()])
        tab.fav_panel.only_var.set(True)
        tab.fav_panel._filter_changed()
        candidates = tab._candidates[1:]
        self.assertTrue(candidates)
        self.assertTrue(all(self.pool.db.lookup(
            int(self.app.userdata.favorite_ids("防具")[0])) is not None for _ in candidates[:1]))
        allowed = {self.app.userdata.favorite_ids("防具")[0]}
        self.assertEqual({tab._candidate_entries[label].effect_id for label in candidates}, allowed)
        tab.fav_panel.only_var.set(False)
        tab.fav_panel._filter_changed()
        self.assertGreater(len(tab._candidates), 2)

    def test_preset_is_authored_directly_from_pool_without_any_selected_item(self) -> None:
        """用户要求：不依赖存档实际物品/记录快照，直接按池逐槽搭预设；空槽保持未设置。"""
        self.assertIsNone(self.app.decrypted, "全程未读取/选择任何物品")
        tab = next(t for t in self.app.equipment_tabs if t.big == "防具")
        panel = tab.preset_panel
        self.assertIsNone(panel._get_view())
        panel.open_new()
        w = panel.editor_window
        self.assertIsNotNone(w)
        # 新预设可自由选防具五部位范围；默认是头部，这里切到胸（身体）。
        self.assertTrue(w._choosing, "下拉已填入本池候选")
        w.scope_var.set("防具·胸")
        w._on_scope_changed()
        w.name_var.set("胸甲两槽直编")
        entries = self.entries
        disp = {eid: text for text, eid, _label in w._choosing}
        # 只设槽2、槽4；槽1/3/5/6/7 留空（不是从某件物品复制）。
        w.slot_vars[1].set(disp[entries[1].effect_id])
        w.slot_vars[3].set(disp[entries[3].effect_id])
        w._save()
        self.assertFalse(w.winfo_exists())
        preset = self.app.userdata.find_preset("armor_body", "胸甲两槽直编")
        self.assertIsNotNone(preset)
        self.assertEqual([(s.slot_index, s.effect_id) for s in preset.slots],
                         [(1, entries[1].effect_id), (3, entries[3].effect_id)])
        self.assertEqual(self.app.userdata.presets_for("weapon"), ())
        self.assertEqual(self.app.userdata.presets_for("armor_head"), ())
        self.assertIn("槽2=", panel.status_var.get())
        self.assertNotIn("槽1=", panel.status_var.get())
        # 重新打开编辑：槽2/4回填，空槽仍空；改名保存不留下旧名重复项。
        panel.choice_var.set("胸甲两槽直编"); panel.open_selected()
        w2 = panel.editor_window
        self.assertIn(f"{entries[1].effect_id:#06x}", w2.slot_vars[1].get())
        self.assertEqual(w2.slot_vars[0].get(), ""); self.assertEqual(w2.slot_vars[6].get(), "")
        w2.name_var.set("胸甲两槽改名")
        w2._save()
        reloaded = UserDataStore.open(self.app.userdata.path)
        self.assertEqual([p.name for p in reloaded.presets_for("armor_body")], ["胸甲两槽改名"])
        self.assertEqual(reloaded.find_preset("armor_body", "胸甲两槽改名").slots, preset.slots)

    def test_armor_preset_choices_are_limited_to_each_body_part(self) -> None:
        """v1.7.8：防具预设按头/胸/手臂/腿/足各自能出的词条过滤，不能混选所有防具池。"""
        from nioh3_equipment_affix_editor import equipmentdb as _equipmentdb
        tab = next(t for t in self.app.equipment_tabs if t.big == "防具")
        pool = _equipmentdb.load_pool(_equipmentdb.POOL_ARMOR)
        parts = {"armor_head": "头部", "armor_body": "身体", "armor_arms": "手臂",
                 "armor_legs": "腿部", "armor_feet": "足部"}
        expected: dict[str, set[int]] = {}
        for scope, part in parts.items():
            wanted = {entry.effect_id for entry in pool.db.all()
                      if not entry.is_fixed and part in pool.tags_of(entry.effect_id)}
            got = {effect_id for effect_id, _label in tab._preset_entries_for_scope(scope)}
            self.assertEqual(got, wanted, scope)
            self.assertTrue(got)
            expected[scope] = wanted
        self.assertTrue(all(len(ids) > 100 for ids in expected.values()))
        # 多部位词条可以出现在每个相容部位的列表；单部位词条不能串到其他部位。
        body_only = next(entry for entry in pool.db.all()
                         if not entry.is_fixed and "身体" in pool.tags_of(entry.effect_id)
                         and "头部" not in pool.tags_of(entry.effect_id))
        self.assertIn(body_only.effect_id, expected["armor_body"])
        self.assertNotIn(body_only.effect_id, expected["armor_head"])
        self.assertEqual(tab._preset_entries_for_scope("armor_unknown"), [])

        panel = tab.preset_panel
        panel.open_new()
        editor = panel.editor_window
        self.assertIsNotNone(editor)
        from nioh3_equipment_affix_editor.userdata import PRESET_SCOPE_LABELS
        for scope in parts:
            editor.scope_var.set(PRESET_SCOPE_LABELS[scope])
            editor._on_scope_changed()
            shown = {effect_id for _text, effect_id, _name in editor._choosing}
            self.assertEqual(shown, expected[scope], scope)
            self.assertIn(PRESET_SCOPE_LABELS[scope], editor.hint_var.get())
            self.assertIn("部位", editor.hint_var.get())

        # A body-only affix must not be saved into a head preset.
        editor.scope_var.set("防具·头")
        editor._on_scope_changed()
        editor.name_var.set("非法头预设")
        editor.slot_vars[0].set(f"{body_only.label}  [{body_only.effect_id:#06x}]")
        with mock.patch.object(ui.messagebox, "showwarning") as warned:
            editor._save()
        self.assertTrue(warned.called)
        self.assertIsNone(self.app.userdata.find_preset("armor_head", "非法头预设"))
        # The same affix is valid when authoring the body preset.
        editor.scope_var.set("防具·胸")
        editor._on_scope_changed()
        editor.name_var.set("合法胸预设")
        display = next(text for text, eid, _label in editor._choosing
                       if eid == body_only.effect_id)
        editor.slot_vars[0].set(display)
        editor._save()
        saved = self.app.userdata.find_preset("armor_body", "合法胸预设")
        self.assertIsNotNone(saved)
        self.assertEqual([(slot.slot_index, slot.effect_id) for slot in saved.slots],
                         [(0, body_only.effect_id)])

    def test_legacy_wrong_part_preset_is_refused_without_changing_memory(self) -> None:
        """旧版本存下的串部位预设不会被自动删除，但套用时引擎仍整份拒绝、零字节改动。"""
        pool = equipmentdb.load_pool(equipmentdb.POOL_ARMOR)
        body_only = next(entry for entry in pool.db.all()
                         if not entry.is_fixed and "身体" in pool.tags_of(entry.effect_id)
                         and "头部" not in pool.tags_of(entry.effect_id))
        self.app.userdata.save_preset("armor_head", "旧版串部位", {0: body_only.effect_id})
        item_db = equipmentdb.load_equipment_item_db()
        head = next(item for item in item_db.all() if item.big == "防具" and item.small == "头部")
        weapon = next(item for item in item_db.all() if item.big == "武器")
        normal_head = next(entry for entry in pool.db.all()
                           if not entry.is_fixed and "头部" in pool.tags_of(entry.effect_id))
        data = support.build_plain_save(records_by_slot={
            0: support.build_record(record_type=weapon.item_id, rarity=5, level=170),
            5: support.build_record(record_type=head.item_id, rarity=4, level=170,
                                    effects=((normal_head.effect_id, normal_head.value, 0x40),))})
        self._load(data)
        tab = next(t for t in self.app.equipment_tabs if t.big == "防具")
        tab.tree.selection_set("5"); tab._on_selected()
        panel = tab.preset_panel
        self.assertEqual(panel._scope, "armor_head")
        self.assertEqual(panel.choice_var.get(), "旧版串部位")
        with mock.patch.object(ui.messagebox, "showerror") as failed:
            panel.apply_chosen()
        self.assertTrue(failed.called)
        self.assertIn("没有交集", failed.call_args.args[1])
        self.assertEqual(self.app.decrypted, data)
        self.assertEqual(records.read_item_record(data, 5).effects[0].effect_id,
                         normal_head.effect_id)

    def test_preset_apply_skips_fixed_target_slot_and_keeps_original_slot_numbers(self) -> None:
        entries = self.entries
        weapon = next(x for x in equipmentdb.load_equipment_item_db().all() if x.big == "武器")
        target_effects = ((entries[0].effect_id, 901, 0x4000),
                          (entries[5].effect_id, 902, 0x40),
                          (entries[2].effect_id, 903, 0x40),
                          (entries[1].effect_id, 904, 0x40),
                          (entries[6].effect_id, 905, 0x40))
        data = support.build_plain_save(records_by_slot={
            0: support.build_record(record_type=weapon.item_id, rarity=5, level=170),
            5: support.build_record(record_type=self.item.item_id, rarity=4, level=170, effects=target_effects)})
        # 预设独立创建，槽1固定不动、槽2/槽3替换、槽4/槽5留空保留目标；没有源模板物品。
        self.app.userdata.save_preset("armor_body", "保留空槽", {1: entries[3].effect_id, 3: entries[4].effect_id})
        self._load(data)
        tab = next(t for t in self.app.equipment_tabs if t.big == "防具")
        panel = tab.preset_panel
        tab.tree.selection_set("5"); tab._on_selected()
        self.assertEqual(panel._scope, "armor_body")
        self.assertEqual(panel.choice_var.get(), "保留空槽")
        panel.apply_chosen()
        # v1.7.9: 套用预设只填入词条槽控件，不自动执行【应用修改】。
        self.assertIs(self.app.decrypted, data, "套用预设后内存应保持原样，等用户点应用修改")
        self.assertIn("待应用", panel.status_var.get())
        self.assertIn("尚未修改内存", panel.status_var.get())
        self.assertEqual(tab.slot_combos[1].get(), entries[3].label)
        self.assertEqual(tab.slot_combos[3].get(), entries[4].label)
        self.assertEqual(tab.value_vars[1].get(), str(entries[3].value))
        self.assertEqual(tab.value_vars[3].get(), str(entries[4].value))
        self.assertEqual(tab.slot_combos[0].get(), f"{entries[0].label}（固定，不可修改）")
        self.assertEqual(tab.slot_combos[2].get(), entries[2].label)
        self.assertEqual(tab.slot_combos[4].get(), entries[6].label)
        pending = tab.current_edits()
        self.assertEqual([(e["slot_index"], e["effect_id"]) for e in pending],
                         [(1, entries[3].effect_id), (3, entries[4].effect_id)])
        # 用户再点应用修改才真正写入内存。
        with mock.patch.object(ui.messagebox, "askokcancel", return_value=True), \
                mock.patch.object(ui.messagebox, "showerror") as failed:
            tab.apply_all()
        self.assertFalse(failed.called, failed.call_args if failed.called else "")
        rec = records.read_item_record(self.app.decrypted, 5)
        self.assertEqual([e.effect_id for e in rec.effects[:5]],
                         [entries[i].effect_id for i in (0, 3, 2, 4, 6)])
        # 预设槽下标1/3 => 槽2/槽4；目标固定槽1、未设置的槽3/槽5全部保留。
        self.assertEqual((rec.effects[0].effect_id, rec.effects[0].value, rec.effects[0].metadata & 0x4000),
                         (entries[0].effect_id, 901, 0x4000))
        self.assertEqual((rec.effects[2].effect_id, rec.effects[2].value, rec.effects[2].metadata),
                         (entries[2].effect_id, 903, 0x40))  # 预设未设置的槽3原样保留，不清空
        self.assertEqual((rec.effects[4].effect_id, rec.effects[4].value, rec.effects[4].metadata),
                         (entries[6].effect_id, 905, 0x40))  # 预设未设置的槽5原样保留
        self.assertIn("未设置的槽 [1, 3, 5, 6, 7] 保留目标原词条", panel.status_var.get())

    def test_scroll_tab_lists_native_container_and_replaces_selected_affix(self) -> None:
        ScrollEngineTests.setUpClass()
        engine = ScrollEngineTests()
        data = engine._save()
        self._load(data)
        self.assertEqual(len(self.app.scroll_tab.views), 2)
        labels = [self.app.notebook.tab(t, "text") for t in self.app.notebook.tabs()]
        self.assertIn("绘卷", labels)
        self.assertEqual(labels[-2:], ["仓库清理", "图鉴"])
        tab = self.app.scroll_tab
        tab.tree.selection_set("0")
        tab._on_selected()
        target = engine.entries[4]
        self.assertIn(target.label, tuple(tab.combos[1].cget("values")))
        tab.combos[1].set(target.label)
        with mock.patch.object(ui.messagebox, "askokcancel", return_value=True):
            tab.apply_manual()
        views = scrolls.list_scrolls(self.app.decrypted)
        self.assertEqual(views[0].effects[1].effect_id, target.effect_id)
        self.assertEqual(len(tab.views), 2)

    def test_direct_favorite_picker_works_in_all_five_pools_without_staging_a_slot(self) -> None:
        """用户反馈回归：直接在本池词条选择器里收藏/取消，不依赖当前槽位。"""
        panels = [tab.fav_panel for tab in self.app.equipment_tabs] + [
            self.app.accessory_favorite_panel, self.app.soul_favorite_panel,
            self.app.scroll_tab.fav_panel]
        self.assertEqual([p.category for p in panels], ["武器", "防具", "饰品", "魂核", "绘卷"])
        for panel in panels:
            with self.subTest(category=panel.category):
                panel.refresh()
                choices = panel.pick_combo.cget("values")
                self.assertTrue(choices)
                text = choices[0]
                effect_id = panel._pick_by_text[text][0]
                panel.pick_var.set(text)
                panel.toggle_picked()
                self.assertTrue(self.app.userdata.is_favorite(panel.category, effect_id))
                self.assertEqual(panel.pick_var.get(), "", "收藏后应清空选择器，方便连续收藏下一条")
                self.assertIn("已收藏", panel.status_var.get())
                listed = panel.listbox.get(0, "end")
                self.assertIn(f"{effect_id:#06x}", listed[0])
                # 再选同一条并点同一按钮即取消收藏。
                panel.pick_var.set(text)
                panel.toggle_picked()
                self.assertFalse(self.app.userdata.is_favorite(panel.category, effect_id))
                self.assertIn("已取消收藏", panel.status_var.get())
        reloaded = UserDataStore.open(self.app.userdata.path)
        self.assertTrue(reloaded.path.exists())

    def test_favorite_picker_search_and_current_slot_target_the_edited_slot(self) -> None:
        self._load(self._data())
        tab = self._armor()
        # 直接在本池搜索“星”：下拉收窄到包含关键词的条目，且不改变槽位内容。
        before = [combo.get() for combo in tab.slot_combos]
        tab.fav_panel.pick_var.set("星")
        tab.fav_panel._on_pick_typed()
        narrowed = tuple(tab.fav_panel.pick_combo.cget("values"))
        self.assertTrue(narrowed)
        self.assertTrue(all("星" in text.lower() for text in narrowed))
        self.assertLess(len(narrowed), len(tab.fav_panel._pick_by_text))
        self.assertEqual([combo.get() for combo in tab.slot_combos], before)
        # 当前槽快捷收藏：明确追踪用户正在编辑的槽2，而不是永远抓第一条可识别词条。
        slot_two = tab._candidate_entries[tab.slot_combos[1].get()]
        tab._active_slot_index = 1
        tab.fav_panel.toggle_current()
        self.assertTrue(self.app.userdata.is_favorite("防具", slot_two.effect_id))
        self.assertIn(slot_two.label, tab.fav_panel.status_var.get())

    def test_favorite_and_preset_panels_are_full_width_below_all_five_editors(self) -> None:
        """用户截图回归：工具区不得再塞进右侧窄列，选择器也不得被挤成小方块。"""
        self.app.deiconify()
        cases = [(self.app.accessory_tab, self.app.accessory_favorite_panel,
                  self.app.accessory_preset_panel, self.app.accessory_library_dock),
                 (self.app.soul_tab, self.app.soul_favorite_panel,
                  self.app.soul_preset_panel, self.app.soul_library_dock)]
        cases += [(tab, tab.fav_panel, tab.preset_panel, tab.library_dock)
                  for tab in (*self.app.equipment_tabs, self.app.scroll_tab)]
        for tab, fav, preset, dock in cases:
            with self.subTest(tab=str(tab)):
                self.app.notebook.select(tab)
                for _ in range(3):
                    self.app.update_idletasks(); self.app.update()
                main = next(child for child in tab.winfo_children()
                            if child.winfo_class() == "TPanedwindow")
                self.assertEqual(str(fav.master), str(dock), "喜爱面板必须位于底部工具区")
                self.assertEqual(str(preset.master), str(dock), "预设面板必须位于底部工具区")
                # v1.7.1: the library panels live in the app-level fixed host,
                # outside the notebook and outside the outer scrolling canvas.
                self.assertIs(dock.master, self.app.library_host)
                self.assertFalse(str(dock).startswith(str(self.app.main_canvas)))
                self.assertGreater(dock.winfo_rooty(), main.winfo_rooty())
                self.assertLessEqual(dock.winfo_rooty() + dock.winfo_height(),
                                     self.app.winfo_rooty() + self.app.winfo_height())
                self.assertGreaterEqual(fav.winfo_width(), 600)
                self.assertGreaterEqual(preset.winfo_width(), 580)
                self.assertGreaterEqual(fav.pick_combo.winfo_width(), 350)
                for panel in (fav, preset):
                    self.assertTrue(panel.winfo_ismapped())
                    children = panel.winfo_children()
                    right = max(child.winfo_x() + child.winfo_width() for child in children)
                    bottom = max(child.winfo_y() + child.winfo_height() for child in children)
                    self.assertLessEqual(right, panel.winfo_width())
                    self.assertLessEqual(bottom, panel.winfo_height())

    def test_item_trees_use_rarity_colors_and_plain_rarity_names(self) -> None:
        from nioh3_equipment_affix_editor.theme import PALETTE
        trees = [tab.tree for tab in self.app.equipment_tabs] + [self.app.tree, self.app.soul_tree, self.app.scroll_tab.tree]
        for tree in trees:
            for rarity, color in enumerate(PALETTE["rarity"]):
                self.assertEqual(str(tree.tag_configure(f"rarity_{rarity}", "foreground")).lower(), color.lower())
        self._load(self._data())
        tab = next(t for t in self.app.equipment_tabs if t.big == "防具")
        self.assertIn("rarity_4", tab.tree.item("4", "tags"))
        rarity_text = tab.tree.item("4", "values")[4]
        self.assertEqual(rarity_text, "神器")
        for banned in ("绿色", "紫色", "橙色", "蓝色", "金色", "灰色", "白色"):
            self.assertNotIn(banned, rarity_text)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
