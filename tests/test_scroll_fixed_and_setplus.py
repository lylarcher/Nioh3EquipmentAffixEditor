"""v1.7.11: scroll fixed slots editable; R5 fixed-set items gain Set+ (xxx+ / orange)."""
from __future__ import annotations

import struct
import unittest
from pathlib import Path
from unittest import mock

from nioh3_equipment_affix_editor import editor, equipmentdb, limits, records, scrolls, ui
from nioh3_equipment_affix_editor.affixdb import AffixDb, GraceDb
from nioh3_equipment_affix_editor.editor import (
    SET_BONUS_PLUS_FLAG, apply_rarity_edits, describe_grace_with_plus, plan_rarity_edit,
)
from nioh3_equipment_affix_editor.theme import PALETTE
from tests import support
from tests.test_ui import TK_AVAILABLE, TK_ERROR, UiTestCase

ITEM_DB = equipmentdb.load_equipment_item_db()
GRACE_DB = GraceDb.best_effort()
PROFILE = limits.Progression(True, None, "test-dlc2")
PLAIN_META = 0x40
SET_META = 0x00014C00

EAST_CHEST = next(it for it in ITEM_DB.all()
                  if it.fixed_set_id == 0x8685 and it.big == "防具" and it.small == "身体")
PLAIN_KATANA = next(it for it in ITEM_DB.all()
                    if it.big == "武器" and it.small == "刀" and it.fixed_set_id == 0)
PLAIN_ARMOR = next(it for it in ITEM_DB.all()
                   if it.big == "防具" and it.small == "身体" and it.fixed_set_id == 0)


def _armor_fillers(count: int = 4):
    pool = equipmentdb.load_pool(equipmentdb.POOL_ARMOR)
    out, cats = [], set()
    for entry in sorted(pool.db.all(), key=lambda e: e.effect_id):
        if (entry.is_fixed or entry.is_star or entry.category in cats
                or not editor.equipment_affix_allowed(pool, EAST_CHEST, entry.effect_id)):
            continue
        out.append(entry); cats.add(entry.category)
        if len(out) == count:
            return out
    raise AssertionError("not enough armor fillers")


class SetPlusEngineTests(unittest.TestCase):
    def test_describe_with_plus_formats_set_and_not_grace(self) -> None:
        self.assertEqual(describe_grace_with_plus(GRACE_DB, 0x8685, set_plus=True),
                         "东国无双的荣耀+（武士套装）")
        self.assertEqual(describe_grace_with_plus(GRACE_DB, 0x8685, set_plus=False),
                         "东国无双的荣耀（武士套装）")
        grace = next(e for e in GRACE_DB.grace_entries() if e.name)
        self.assertEqual(describe_grace_with_plus(GRACE_DB, grace.effect_id, set_plus=True),
                         GRACE_DB.describe(grace.effect_id))

    def test_upgrade_r4_to_r5_sets_native_flag_and_keeps_effect_id(self) -> None:
        fillers = [(e.effect_id, e.value, PLAIN_META) for e in _armor_fillers(4)]
        effects = fillers + [(EAST_CHEST.fixed_set_id, 0, SET_META)]
        raw = support.build_record(record_type=EAST_CHEST.item_id, rarity=4, level=170,
                                   effects=tuple(effects))
        raw = bytearray(raw)
        struct.pack_into("<I", raw, 0x18, 0x00200085)  # unrelated +0x18 flags set, bit19 off
        data = support.build_plain_save(records_by_slot={3: bytes(raw)})
        plan = plan_rarity_edit(data, 3, 5, affix_db=AffixDb(), layout=support.legacy_layout(),
                                progression_profile=PROFILE)
        out = apply_rarity_edits(data, [plan], grace_db=GRACE_DB, item_db=ITEM_DB)
        self.assertNotEqual(out, data)
        view = next(v for v in editor.list_equipment(out, layout=support.legacy_layout())
                    if v.slot_index == 3)
        self.assertEqual(view.rarity, 5)
        self.assertTrue(view.set_bonus_plus, "升品质到5后固定套装物品 record+0x18 bit19 必须置1")
        # 原生 Set+ 不改 set effect_id：仍是 0x8685（东国无双的荣耀），由 flag 驱动游戏显示 '+'。
        self.assertEqual(view.effects[5].effect_id, EAST_CHEST.fixed_set_id)
        self.assertTrue(view.effects[4].is_empty)
        flags_after = struct.unpack_from("<I", out, view.offset + 0x18)[0]
        self.assertTrue(flags_after & SET_BONUS_PLUS_FLAG)
        self.assertEqual(flags_after & ~SET_BONUS_PLUS_FLAG, 0x00200085 & ~SET_BONUS_PLUS_FLAG)

    def test_setplus_also_applies_without_grace_db_and_clears_on_downgrade(self) -> None:
        fillers = [(e.effect_id, e.value, PLAIN_META) for e in _armor_fillers(4)]
        effects = fillers + [(EAST_CHEST.fixed_set_id, 0, SET_META)]
        raw = bytearray(support.build_record(record_type=EAST_CHEST.item_id, rarity=4,
                                            level=170, effects=tuple(effects)))
        data = support.build_plain_save(records_by_slot={3: bytes(raw)})
        plan = plan_rarity_edit(data, 3, 5, affix_db=AffixDb(), layout=support.legacy_layout(),
                                progression_profile=PROFILE)
        raised = apply_rarity_edits(data, [plan], grace_db=None)
        v5 = next(v for v in editor.list_equipment(raised, layout=support.legacy_layout())
                  if v.slot_index == 3)
        self.assertTrue(v5.set_bonus_plus)
        self.assertEqual(v5.effects[4].effect_id, EAST_CHEST.fixed_set_id,
                         "不传 grace_db 时只验证位19联动，不改槽位置")
        # 降回品质4（未达到原生 R5 条件）应清除套装+ 位，避免无效标记。
        down_plan = plan_rarity_edit(raised, 3, 4, affix_db=AffixDb(), layout=support.legacy_layout(),
                                     progression_profile=PROFILE)
        lowered = apply_rarity_edits(raised, [down_plan], grace_db=GRACE_DB)
        v4 = next(v for v in editor.list_equipment(lowered, layout=support.legacy_layout())
                  if v.slot_index == 3)
        self.assertEqual(v4.rarity, 4)
        self.assertFalse(v4.set_bonus_plus)

    def test_non_fixed_item_or_accessory_grace_does_not_get_invalid_setplus(self) -> None:
        # 普通非固定套装武器即使槽里放了套装词条 ID，也不是原生固定套装装备：不得加 bit19。
        effects = [(0x8685, 0, SET_META), (0x1001, 10, PLAIN_META)]
        raw = support.build_record(record_type=PLAIN_KATANA.item_id, rarity=4, level=170,
                                   effects=tuple(effects))
        data = support.build_plain_save(records_by_slot={3: raw})
        plan = plan_rarity_edit(data, 3, 5, affix_db=AffixDb(), layout=support.legacy_layout(),
                                progression_profile=PROFILE)
        # 传 grace_db=None 关闭套装迁移（这里只验证非固定套装物品不加 bit19）。
        out = apply_rarity_edits(data, [plan], grace_db=None)
        view = next(v for v in editor.list_equipment(out, layout=support.legacy_layout())
                    if v.slot_index == 3)
        self.assertFalse(view.set_bonus_plus)

        # 普通饰品挂恩宠升品质（若品质上限允许）也不碰 bit19；魂核同样不碰。
        soul_item = next(it for it in ITEM_DB.all() if it.big == "魂核")
        self.assertEqual(soul_item.fixed_set_id, 0)
        soul_raw = support.build_record(record_type=soul_item.item_id, rarity=2, level=150,
                                        effects=((0x1001, 10, PLAIN_META),))
        sdata = support.build_plain_save(records_by_slot={3: soul_raw})
        splan = plan_rarity_edit(sdata, 3, 4, affix_db=AffixDb(), layout=support.legacy_layout(),
                                 progression_profile=PROFILE)
        sout = apply_rarity_edits(sdata, [splan], grace_db=GRACE_DB)
        s_offset = support.legacy_layout().offset(3)
        self.assertFalse(struct.unpack_from("<I", sout, s_offset + 0x18)[0] & SET_BONUS_PLUS_FLAG)


@unittest.skipUnless(TK_AVAILABLE, f"Tk unavailable ({TK_ERROR})")
class ScrollAndSetPlusUiTests(UiTestCase):
    def _load(self, records_by_slot: dict[int, bytes]):
        data = support.build_plain_save(records_by_slot=records_by_slot)
        self._load_bytes(data)
        return data

    def _load_bytes(self, data: bytes):
        data = bytes(data)
        known = editor.accessory_catalog_ids(self.app.affix_db)
        layout = records.locate_layout(data, known_ids=known)
        self.app._populate_accessories(
            (data, editor.list_accessories(data, layout=layout, known_ids=known), True, layout))

    def test_scroll_fixed_slot_editable_in_real_gui(self) -> None:
        db = scrolls.AffixDb.from_file(Path(__file__).resolve().parents[1] / "data" / "scroll_affixes.json")
        fillers = []
        cats = set()
        for e in db.all():
            if not e.is_fixed and e.category != "其他" and e.category not in cats:
                fillers.append(e); cats.add(e.category)
            if len(fillers) == 4:
                break
        # 槽0 是带 0x4000 的原固定词条（非星普通词条，metadata 0x4000）。
        effects = tuple((e.effect_id, e.value, (0x4000 if i == 0 else 0x40))
                        for i, e in enumerate(fillers))
        data = bytearray(support.build_plain_save())
        start = scrolls.SCROLL_START_PC3
        size = records.SCROLL_SLOT_COUNT * records.SCROLL_RECORD_SIZE
        data[start - 12:start + size] = (struct.pack("<III", 0xD73A7C7F, size + 4, size)
                                         + b"\x00" * size)
        raw = support.build_record(record_type=0xE604, rarity=4, level=180, effects=effects)
        data[start:start + records.SCROLL_RECORD_SIZE] = raw
        data[start + 0x31] = data[start + 0x30]
        self._load_bytes(bytes(data))
        tab = self.app.scroll_tab
        tab.tree.selection_set("0"); tab._on_selected()
        self.assertTrue(tab.views[0].slot_is_fixed(0, db))
        self.assertNotIn("disabled", str(tab.combos[0].state()))
        self.assertIn("可改", tab.slot_vars[0].get())
        self.assertNotIn(0, tab._preset_apply_skip(tab.views[0]))
        target = next(e for e in db.all() if not e.is_fixed
                      and e.category not in {fillers[1].category, fillers[2].category, fillers[3].category}
                      and "之深奥" not in e.name and "指引" not in e.name)
        tab.combos[0].set(target.label)
        with mock.patch.object(ui.messagebox, "showerror") as failed:
            tab.apply_manual()
        self.assertFalse(failed.called, failed.call_args if failed.called else "")
        after = scrolls.list_scrolls(self.app.decrypted)[0]
        self.assertEqual(after.effects[0].effect_id, target.effect_id)
        self.assertTrue(after.slot_is_fixed(0, db), "GUI 修改固定槽后仍须保留固定标记")
        self.assertTrue(after.effects[0].metadata & 0x4000)
        # 再选 (空) 清空该固定槽：固定槽在控件里依然保持可改。
        tab.tree.selection_set("0"); tab._on_selected()
        self.assertNotIn("disabled", str(tab.combos[0].state()))
        tab.combos[0].set(ui.EMPTY_LABEL)
        with mock.patch.object(ui.messagebox, "showerror") as failed:
            tab.apply_manual()
        self.assertFalse(failed.called, failed.call_args if failed.called else "")
        self.assertTrue(scrolls.list_scrolls(self.app.decrypted)[0].effects[0].is_empty)

    def test_setplus_upgrade_updates_widget_plus_badge_and_orange(self) -> None:
        fillers = _armor_fillers(4)
        effects = tuple((e.effect_id, e.value, PLAIN_META) for e in fillers) + (
            (EAST_CHEST.fixed_set_id, 0, SET_META),)
        raw = bytearray(support.build_record(record_type=EAST_CHEST.item_id, rarity=4,
                                            level=170, effects=effects))
        struct.pack_into("<I", raw, 0x18, 0x00000085)
        # 另放一件已橙色、非固定套装的防具作为 DLC2 进度证据（允许品质4→5）。
        plain_fillers = tuple((e.effect_id, e.value, PLAIN_META) for e in _armor_fillers(3))
        orange = support.build_record(record_type=PLAIN_ARMOR.item_id, rarity=5, level=170,
                                      effects=plain_fillers)
        self._load({3: bytes(raw), 4: orange})
        tab = next(t for t in self.app.equipment_tabs if t.big == "防具")
        tab.tree.selection_set("3"); tab._on_selected()
        self.assertIn("东国无双的荣耀", tab.slot_combos[4].get())
        self.assertNotIn("东国无双的荣耀+", tab.slot_combos[4].get())
        self.assertEqual(tab.slot_badge_vars[4].get(), "套装 · 锁定")

        tab.rarity_var.set("5")
        with mock.patch.object(ui.messagebox, "askokcancel", return_value=True), \
                mock.patch.object(ui.messagebox, "showerror") as failed:
            tab.apply_rarity()
        self.assertFalse(failed.called, failed.call_args if failed.called else "")
        view = next(v for v in tab.views if v.slot_index == 3)
        self.assertEqual(view.rarity, 5)
        self.assertTrue(view.set_bonus_plus)
        # 套装自动迁到新增的第6槽（下标5）。
        set_slot = next(i for i, e in enumerate(view.effects)
                        if not e.is_empty and e.effect_id == EAST_CHEST.fixed_set_id)
        combo = tab.slot_combos[set_slot]
        self.assertIn("东国无双的荣耀+", combo.get())
        self.assertEqual(combo.cget("style"), "SetPlus.TCombobox")
        self.assertEqual(tab.slot_badge_vars[set_slot].get(), "套装+ · 橙色")
        self.assertEqual(tab.slot_hint_labels[set_slot].cget("style"), "SetPlusBadge.TLabel")
        # 直接用 style.lookup API 检查 disabled 映射仍为橙色。
        ttk_style = ui.ttk.Style(self.app)
        fg_disabled = ttk_style.lookup("SetPlus.TCombobox", "foreground", ["disabled"])
        self.assertEqual(str(fg_disabled).lower(), PALETTE["rarity"][5].lower())
        # 套装名（列表“恩宠/套装”列）也带 +。
        self.assertIn("东国无双的荣耀+", tab.tree.item("3", "values")[1])
        flags_after = struct.unpack_from("<I", self.app.decrypted, view.offset + 0x18)[0]
        self.assertEqual(flags_after & ~SET_BONUS_PLUS_FLAG, 0x85)

        # 切换到另一件非套装物品，橙色样式被清回普通样式，不串行污染。
        self.assertIn("4", tab.tree.get_children())
        tab.tree.selection_set("4"); tab._on_selected()
        self.assertTrue(all(tab.slot_combos[i].cget("style") == "TCombobox"
                            for i in range(ui.EFFECT_COUNT)))
        self.assertTrue(all(tab.slot_badge_vars[i].get() != "套装+ · 橙色"
                            for i in range(ui.EFFECT_COUNT)))

    def test_accessory_fixed_set_with_existing_flag_shows_plus_and_orange(self) -> None:
        accessory = next(it for it in ITEM_DB.all() if it.fixed_set_id
                         and it.big == "饰品" and GRACE_DB.lookup(it.fixed_set_id) is not None)
        normals = [e for e in self.app.affix_db.all() if not e.is_fixed and not e.is_star][:2]
        effects = ((normals[0].effect_id, normals[0].value, PLAIN_META),
                   (normals[1].effect_id, normals[1].value, PLAIN_META),
                   (accessory.fixed_set_id, 0, SET_META))
        raw = bytearray(support.build_record(record_type=accessory.item_id, rarity=5, level=160,
                                            effects=effects))
        struct.pack_into("<I", raw, 0x18, SET_BONUS_PLUS_FLAG | 0x85)
        data = support.build_plain_save(records_by_slot={3: bytes(raw)})
        known = editor.accessory_catalog_ids(self.app.affix_db)
        layout = records.locate_layout(data, known_ids=known)
        self.app._populate_accessories(
            (data, editor.list_accessories(data, layout=layout, known_ids=known), True, layout))
        self.app.tree.selection_set("3"); self.app._on_accessory_selected()
        view = self.app._selected_view()
        self.assertIsNotNone(view)
        self.assertTrue(view.set_bonus_plus)
        gname = GRACE_DB.lookup(accessory.fixed_set_id).name
        combo = self.app.slot_combos[2]
        self.assertIn(gname + "+", combo.get())
        self.assertEqual(combo.cget("style"), "SetPlus.TCombobox")
        self.assertEqual(self.app.slot_badge_vars[2].get(), "套装+ · 橙色")


class ScrollGraceOnlyEngineTests(unittest.TestCase):
    """Fixed slots keep 0x4000 after edit; scrolls only carry graces, never sets."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.db = AffixDb.from_file(Path(__file__).resolve().parents[1] / "data" / "scroll_affixes.json")

    def _fillers(self, count: int = 4, exclude_cats=()):
        out, cats = [], set(exclude_cats)
        for e in self.db.all():
            if e.is_fixed or e.category == "其他" or e.category in cats:
                continue
            out.append(e); cats.add(e.category)
            if len(out) == count:
                return out
        raise AssertionError("not enough fillers")

    def _save(self, effects, rarity: int = 4) -> bytes:
        data = bytearray(support.build_plain_save())
        start = scrolls.SCROLL_START_PC3
        size = records.SCROLL_SLOT_COUNT * records.SCROLL_RECORD_SIZE
        data[start - 12:start + size] = (struct.pack("<III", 0xD73A7C7F, size + 4, size)
                                         + b"\x00" * size)
        raw = support.build_record(record_type=0xE604, rarity=rarity, level=180,
                                   effects=tuple(effects))
        data[start:start + records.SCROLL_RECORD_SIZE] = raw
        data[start + 0x31] = data[start + 0x30]
        return bytes(data)

    def test_fixed_slot_keeps_marker_even_for_star_target(self) -> None:
        # 真实固定星词条的 metadata 形态：0x4000 固定位置位、byte2 独立 ★ 位为 0。
        base = [(0x23e8, 150, 0x4D46)] + [(e.effect_id, e.value, 0x40)
                                         for e in self._fillers(4)]
        data = self._save(base)
        view = scrolls.list_scrolls(data)[0]
        self.assertTrue(view.slot_is_fixed(0, self.db))
        target = self._fillers(5, exclude_cats=set())[4]
        # 换为普通词条
        out = scrolls.apply_scroll_edits(
            data, [{"record_index": 0, "slot_index": 0,
                    "effect_id": target.effect_id, "value": target.value}],
            scroll_db=self.db, grace_db=GRACE_DB)
        slot0 = scrolls.list_scrolls(out)[0].effects[0]
        self.assertTrue(slot0.metadata & 0x4000, "修改后必须保留 0x4000 固定标记")
        self.assertTrue(scrolls.list_scrolls(out)[0].slot_is_fixed(0, self.db))
        # 再换成一条带 (星) 前缀的词条：固定标记仍在且仍判定为固定槽。
        star_target = self.db.lookup(0x3097)  # 技之深奥（★，且不与其它槽同类冲突）
        assert star_target is not None
        out2 = scrolls.apply_scroll_edits(
            out, [{"record_index": 0, "slot_index": 0,
                   "effect_id": star_target.effect_id, "value": star_target.value}],
            scroll_db=self.db, grace_db=GRACE_DB)
        v2 = scrolls.list_scrolls(out2)[0]
        self.assertEqual(v2.effects[0].effect_id, star_target.effect_id)
        self.assertTrue(v2.effects[0].metadata & 0x4000)
        self.assertTrue(v2.slot_is_fixed(0, self.db))

    def test_set_affix_targets_are_refused_and_existing_sets_must_be_removed(self) -> None:
        fillers = self._fillers(4)
        # 槽0 放一条套装（模拟异常记录），元数据带 Set 角色位 0x01 与 0x4000。
        set_id = EAST_CHEST.fixed_set_id  # 0x8685 东国无双的荣耀（武士套装）
        data = self._save([(set_id, 0, SET_META)] + [(e.effect_id, e.value, 0x40) for e in fillers])
        # 往任意槽写入套装词条 id：直接拒绝。
        for slot in (0, 1):
            with self.assertRaises(scrolls.ScrollEditError) as caught:
                scrolls.plan_scroll_edits(
                    data, [{"record_index": 0, "slot_index": slot,
                            "effect_id": set_id, "value": 0}],
                    scroll_db=self.db, grace_db=GRACE_DB)
            self.assertIn("只能有恩宠", str(caught.exception))
        # 原套装留着不动、只改别的槽：最终布局仍含套装，也拒绝。
        with self.assertRaises(scrolls.ScrollEditError) as caught:
            scrolls.plan_scroll_edits(
                data, [{"record_index": 0, "slot_index": 1,
                        "effect_id": self._fillers(5)[4].effect_id,
                        "value": self._fillers(5)[4].value}],
                scroll_db=self.db, grace_db=GRACE_DB)
        self.assertIn("只能有恩宠", str(caught.exception))
        # 带套装直接升品质也被拒绝。
        with self.assertRaises(scrolls.ScrollEditError):
            scrolls.apply_scroll_header_edits(
                data, [{"record_index": 0, "rarity": 5}], grace_db=GRACE_DB)

        # 把原套装槽换成恩宠：成功，写入 Grace 角色位（0x02）且仍保留固定位。
        grace = GRACE_DB.grace_entries()[0]
        grace_out = scrolls.apply_scroll_edits(
            data, [{"record_index": 0, "slot_index": 0,
                    "effect_id": grace.effect_id, "value": grace.value}],
            scroll_db=self.db, grace_db=GRACE_DB)
        vg = scrolls.list_scrolls(grace_out)[0]
        self.assertEqual(vg.effects[0].effect_id, grace.effect_id)
        self.assertEqual((vg.effects[0].metadata >> 16) & 0x03, 0x02, "换成恩宠后角色位应为 Grace")
        self.assertTrue(vg.effects[0].metadata & 0x4000)
        # 现在不再带套装，品质升到 5 正常通过（恩宠自动迁移到新槽）。
        raised = scrolls.apply_scroll_header_edits(
            grace_out, [{"record_index": 0, "rarity": 5}], grace_db=GRACE_DB)
        vr = scrolls.list_scrolls(raised)[0]
        self.assertEqual(vr.rarity, 5)
        self.assertTrue(any(not e.is_empty and e.effect_id == grace.effect_id for e in vr.effects))
        # 也可以直接清空原套装槽。
        cleared = scrolls.apply_scroll_edits(
            data, [{"record_index": 0, "slot_index": 0,
                    "effect_id": records.EMPTY_EFFECT_ID}],
            scroll_db=self.db, grace_db=GRACE_DB)
        self.assertTrue(scrolls.list_scrolls(cleared)[0].effects[0].is_empty)


@unittest.skipUnless(TK_AVAILABLE, f"Tk unavailable ({TK_ERROR})")
class ScrollOnlyGraceUiTests(UiTestCase):
    def test_set_slot_editable_and_no_set_candidates_in_any_dropdown(self) -> None:
        db = AffixDb.from_file(Path(__file__).resolve().parents[1] / "data" / "scroll_affixes.json")
        set_id = EAST_CHEST.fixed_set_id
        grace1, grace2 = GRACE_DB.grace_entries()[0], GRACE_DB.grace_entries()[1]
        fillers, cats = [], set()
        for e in db.all():
            if not e.is_fixed and e.category != "其他" and e.category not in cats:
                fillers.append(e); cats.add(e.category)
            if len(fillers) == 4:
                break
        effects = ((set_id, 0, SET_META),
                   (grace1.effect_id, grace1.value, 0x0C00),
                   *[(e.effect_id, e.value, 0x40) for e in fillers])
        data = bytearray(support.build_plain_save())
        start = scrolls.SCROLL_START_PC3
        size = records.SCROLL_SLOT_COUNT * records.SCROLL_RECORD_SIZE
        data[start - 12:start + size] = (struct.pack("<III", 0xD73A7C7F, size + 4, size)
                                         + b"\x00" * size)
        raw = support.build_record(record_type=0xE604, rarity=4, level=180, effects=effects)
        data[start:start + records.SCROLL_RECORD_SIZE] = raw
        data[start + 0x31] = data[start + 0x30]
        raw_bytes = bytes(data)
        known = editor.accessory_catalog_ids(self.app.affix_db)
        layout = records.locate_layout(raw_bytes, known_ids=known)
        self.app._populate_accessories(
            (raw_bytes, editor.list_accessories(raw_bytes, layout=layout, known_ids=known), True, layout))
        tab = self.app.scroll_tab
        tab.tree.selection_set("0"); tab._on_selected()

        for slot in (0, 1):
            combo = tab.combos[slot]
            self.assertNotIn("disabled", str(combo.state()))
            values = tuple(combo.cget("values"))
            self.assertIn(ui.EMPTY_LABEL, values)
            # 绝不提供任何套装词条选项。
            self.assertTrue(all(
                GRACE_DB.lookup(int(v.split(" ", 1)[0], 16)) is None
                or editor.grace_family_for_id(int(v.split(" ", 1)[0], 16), GRACE_DB) != "套装"
                for v in values if v != ui.EMPTY_LABEL and v[:2].lower() == "0x"))
            self.assertFalse(any("套装）" in v and "恩宠" not in v for v in values))
        # 套装槽改选恩宠成功，随后原恩宠槽清空也成功。
        tab.combos[0].set(f"{grace2.effect_id:#06x} {grace2.name}（{grace2.category}）")
        with mock.patch.object(ui.messagebox, "showerror") as failed:
            tab.apply_manual()
        self.assertFalse(failed.called, failed.call_args if failed.called else "")
        v = scrolls.list_scrolls(self.app.decrypted)[0]
        self.assertEqual(v.effects[0].effect_id, grace2.effect_id)
        self.assertNotEqual(editor.grace_family_for_id(v.effects[0].effect_id, GRACE_DB), "套装")
        tab.tree.selection_set("0"); tab._on_selected()
        tab.combos[1].set(ui.EMPTY_LABEL)
        with mock.patch.object(ui.messagebox, "showerror") as failed:
            tab.apply_manual()
        self.assertFalse(failed.called, failed.call_args if failed.called else "")
        v2 = scrolls.list_scrolls(self.app.decrypted)[0]
        self.assertTrue(v2.effects[1].is_empty)
        self.assertFalse(any(not e.is_empty and editor.grace_family_for_id(e.effect_id, GRACE_DB) == "套装"
                             for e in v2.effects))
        # 预设范围只来自绘卷池，不含任何套装；预设跳过表也不含槽号。
        scope_ids = {eid for eid, _label in tab._preset_entries_for_scope("scroll")}
        self.assertTrue(all(editor.grace_family_for_id(eid, GRACE_DB) != "套装" for eid in scope_ids))
        self.assertEqual(tab._preset_apply_skip(tab.views[0]), set())


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
