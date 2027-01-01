"""v1.7.13: one-click Set+ repair for R5 set items and scroll rarity name changes."""
from __future__ import annotations

import struct
import unittest
from pathlib import Path
from unittest import mock

from nioh3_equipment_affix_editor import (
    editor, equipmentdb, inventory, records, scrolls, ui,
)
from nioh3_equipment_affix_editor.affixdb import GraceDb
from tests import support
from tests.test_ui import TK_AVAILABLE, TK_ERROR, UiTestCase

ITEM_DB = equipmentdb.load_equipment_item_db()
GRACE_DB = GraceDb.best_effort()
SET_ID = 0x8685  # 东国无双的荣耀（武士套装）
GRACE = GRACE_DB.grace_entries()[0]
PLAIN = 0x40
SET_META = 0x00014C00
GRACE_META = 0x0002DC00

ARMOR_ITEM = next(it for it in ITEM_DB.all()
                  if it.big == "防具" and it.small == "身体" and it.fixed_set_id)
WEAPON_ITEM = next(it for it in ITEM_DB.all()
                   if it.big == "武器" and it.fixed_set_id)
ACC_ITEM = next(it for it in ITEM_DB.all() if it.big == "饰品")


def _set_record(record_type: int, rarity: int = 5, flags: int = 0x85) -> bytes:
    effects = tuple((0x1000 + i, 10, PLAIN) for i in range(4)) + ((SET_ID, 0, SET_META),)
    raw = bytearray(support.build_record(record_type=record_type, rarity=rarity, level=170,
                                        effects=effects))
    struct.pack_into("<I", raw, 0x18, flags)
    return bytes(raw)


def _grace_record(record_type: int, rarity: int = 5, flags: int = 0x85) -> bytes:
    effects = tuple((0x2000 + i, 10, PLAIN) for i in range(4)) + (
        (GRACE.effect_id, GRACE.value, GRACE_META),)
    raw = bytearray(support.build_record(record_type=record_type, rarity=rarity, level=170,
                                        effects=effects))
    struct.pack_into("<I", raw, 0x18, flags)
    return bytes(raw)


class SetPlusRepairEngineTests(unittest.TestCase):
    def _assert_only_expected_offsets_changed(self, before: bytes, after: bytes, offsets):
        from nioh3_equipment_affix_editor.checksum import USER_CHECKSUM_VALUE_OFFSET
        allowed = set()
        for off in offsets:
            allowed.update(range(off + 0x18, off + 0x1C))
        allowed.update(range(USER_CHECKSUM_VALUE_OFFSET, USER_CHECKSUM_VALUE_OFFSET + 4))
        changed = {i for i in range(len(before)) if before[i] != after[i]}
        self.assertTrue(changed <= allowed,
                        f"非预期字节改动：{sorted(changed - allowed)[:20]}")
        self.assertTrue(editor.save_checksum_is_valid(after))

    def test_legacy_array_repairs_only_r5_set_missing_plus_not_grace_or_r4(self):
        r4_set_off = support.legacy_layout().offset(1)
        r5_set_a_off = support.legacy_layout().offset(2)
        r5_grace_off = support.legacy_layout().offset(3)
        r5_already_off = support.legacy_layout().offset(4)
        r5_extra_set_off = support.legacy_layout().offset(40)
        data = support.build_plain_save(records_by_slot={
            1: _set_record(ARMOR_ITEM.item_id, rarity=4),
            2: _set_record(ARMOR_ITEM.item_id, rarity=5, flags=0x85),
            3: _grace_record(ACC_ITEM.item_id, rarity=5, flags=0x85),
            4: _set_record(ARMOR_ITEM.item_id, rarity=5,
                           flags=0x85 | editor.SET_BONUS_PLUS_FLAG),
            40: _set_record(WEAPON_ITEM.item_id, rarity=5, flags=0x86),
        })
        plans = editor.plan_setplus_repairs(data, grace_db=GRACE_DB, item_db=ITEM_DB)
        self.assertEqual({p.offset for p in plans}, {r5_set_a_off, r5_extra_set_off})
        self.assertTrue(all(p.before_flags | editor.SET_BONUS_PLUS_FLAG == p.after_flags
                            for p in plans))
        out = editor.apply_setplus_repairs(data, plans)
        self._assert_only_expected_offsets_changed(data, out, {r5_set_a_off, r5_extra_set_off})
        for untouched in (r4_set_off, r5_grace_off, r5_already_off):
            self.assertEqual(out[untouched:untouched + records.SCROLL_RECORD_SIZE],
                             data[untouched:untouched + records.SCROLL_RECORD_SIZE])
        views = {v.slot_index: v for v in editor.list_equipment(out, layout=support.legacy_layout())}
        self.assertTrue(views[2].set_bonus_plus)
        self.assertTrue(views[40].set_bonus_plus)
        self.assertFalse(editor.record_set_bonus_plus(
            out[r5_grace_off:r5_grace_off + records.SCROLL_RECORD_SIZE]))
        plans2 = editor.plan_setplus_repairs(out, grace_db=GRACE_DB, item_db=ITEM_DB)
        self.assertEqual(plans2, ())
        self.assertEqual(editor.apply_setplus_repairs(out, plans2), out)

    def test_pc3_bag_and_storehouse_both_scanned_and_store_updated(self):
        buf = bytearray(support.build_plain_save())
        buf[inventory.BAG_START - 12:inventory.BAG_START] = bytes.fromhex(
            "dd618a93c4270900c0270900")
        buf[inventory.STORE_START - 12:inventory.STORE_START] = bytes.fromhex(
            "502a42fe04290e0000290e00")
        bag_off = inventory.BAG_START + 5 * inventory.BAG_STRIDE
        store_off = inventory.STORE_START + 9 * inventory.STORE_STRIDE
        bag_rec = _set_record(ARMOR_ITEM.item_id, rarity=5, flags=0x82)
        store_rec = _set_record(ARMOR_ITEM.item_id, rarity=5, flags=0x84)
        buf[bag_off:bag_off + len(bag_rec)] = bag_rec
        buf[store_off:store_off + len(store_rec)] = store_rec
        grace_off = inventory.BAG_START + 6 * inventory.BAG_STRIDE
        grace_rec = _grace_record(ACC_ITEM.item_id, rarity=5, flags=0x82)
        buf[grace_off:grace_off + len(grace_rec)] = grace_rec
        raw = bytes(buf)
        plans = editor.plan_setplus_repairs(raw, grace_db=GRACE_DB, item_db=ITEM_DB)
        by_off = {p.offset: p for p in plans}
        self.assertIn(bag_off, by_off)
        self.assertIn(store_off, by_off)
        self.assertNotIn(grace_off, by_off)
        self.assertEqual(by_off[store_off].location, "仓库")
        out = editor.apply_setplus_repairs(raw, plans)
        self._assert_only_expected_offsets_changed(raw, out, {bag_off, store_off})
        self.assertEqual(out[grace_off:grace_off + records.SCROLL_RECORD_SIZE], grace_rec)


class ScrollRarityNameEngineTests(unittest.TestCase):
    def _save(self, record_type: int, rarity: int = 4) -> bytes:
        data = bytearray(support.build_plain_save())
        start = scrolls.SCROLL_START_PC3
        size = records.SCROLL_SLOT_COUNT * records.SCROLL_RECORD_SIZE
        data[start - 12:start + size] = (struct.pack("<III", 0xD73A7C7F, size + 4, size)
                                         + b"\x00" * size)
        raw = bytearray(support.build_record(
            record_type=record_type, rarity=rarity, level=180,
            effects=((0x1ccc, 9, PLAIN), (0x2b3d, 10, PLAIN), (0x3a5e, 11, PLAIN),
                     (0x4b7f, 12, PLAIN), (GRACE.effect_id, GRACE.value, GRACE_META))))
        raw[0x02:0x04] = b"\x10\x01"  # +0x02 非模板镜像，应保持不动
        data[start:start + records.SCROLL_RECORD_SIZE] = raw
        data[start + 0x31] = data[start + 0x30]
        return bytes(data)

    def test_names_and_ladder_rules(self):
        self.assertEqual(scrolls.scroll_type_name(0x1E82), "百境百怪绘卷")
        self.assertEqual(scrolls.scroll_type_name(0x516D), "百境百怪绘卷·将军")
        self.assertEqual(scrolls.scroll_type_name(0xE604), "百境百怪绘卷·顿悟")
        self.assertEqual(scrolls.scroll_type_name(0xDD82), "百境百怪绘卷·仁王")
        self.assertEqual(scrolls.scroll_type_name(0xD523), "百境百怪绘卷·战界")
        cases = [
            (0xE604, 4, 5, 0xDD82),  # 顿悟 → 仁王（用户示例）
            (0x516D, 3, 4, 0xE604),  # R3→R4 对齐为顿悟
            (0x1E82, 3, 5, 0xDD82),  # R3→R5 直接对齐为 R5 对应名称仁王
            (0xDD82, 4, 5, 0xDD82),  # 仁王封顶，不变成战界
            (0xD523, 4, 5, 0xD523),  # 战界灾厄模板保留自身
            (0xE604, 4, 3, 0xE604),  # 降品质不改名
            (0xE604, 4, 4, 0xE604),  # 品质未变不改名
        ]
        for rt, r_old, r_new, expected in cases:
            with self.subTest(rt=hex(rt), r_old=r_old, r_new=r_new):
                self.assertEqual(scrolls.scroll_type_name_after_rarity(rt, r_old, r_new), expected)

    def test_apply_header_edits_changes_template_id_and_preserves_mirror_02(self):
        before = self._save(0xE604, rarity=4)
        out = scrolls.apply_scroll_header_edits(
            before, [{"record_index": 0, "rarity": 5}], grace_db=GRACE_DB)
        v = scrolls.list_scrolls(out)[0]
        self.assertEqual(v.rarity, 5)
        self.assertEqual(v.record_type, 0xDD82)
        self.assertEqual(scrolls.scroll_type_name(v.record_type), "百境百怪绘卷·仁王")
        self.assertEqual(out[v.offset + 2:v.offset + 4], b"\x10\x01")
        self.assertTrue(editor.save_checksum_is_valid(out))
        level_only = scrolls.apply_scroll_header_edits(before, [{"record_index": 0, "level": 190}])
        self.assertEqual(scrolls.list_scrolls(level_only)[0].record_type, 0xE604)
        down = scrolls.apply_scroll_header_edits(before, [{"record_index": 0, "rarity": 3}])
        self.assertEqual(scrolls.list_scrolls(down)[0].record_type, 0xE604)


@unittest.skipUnless(TK_AVAILABLE, f"Tk unavailable ({TK_ERROR})")
class OneClickAndScrollNameUiTests(UiTestCase):
    def _load_records(self, mapping: dict[int, bytes]):
        data = support.build_plain_save(records_by_slot=mapping)
        known = editor.accessory_catalog_ids(self.app.affix_db)
        layout = records.locate_layout(data, known_ids=known)
        self.app._populate_accessories(
            (data, editor.list_accessories(data, layout=layout, known_ids=known), True, layout))
        return data

    def test_repair_button_exists_and_repairs_on_confirm_not_on_cancel(self):
        set_a = _set_record(ARMOR_ITEM.item_id, rarity=5, flags=0x85)
        set_b = _set_record(WEAPON_ITEM.item_id, rarity=5, flags=0x82)
        grace = _grace_record(ACC_ITEM.item_id, rarity=5, flags=0x82)
        data = self._load_records({1: set_a, 2: set_b, 3: grace})
        btn = self.app.setplus_repair_button
        self.assertTrue(btn.winfo_exists())
        self.assertEqual(btn.cget("text"), "一键补齐橙色套装+")

        with mock.patch.object(ui.messagebox, "askokcancel", return_value=False):
            self.app.repair_missing_setplus()
        self.assertEqual(self.app.decrypted, data)

        with mock.patch.object(ui.messagebox, "askokcancel", return_value=True) as ask, \
                mock.patch.object(ui.messagebox, "showerror") as failed:
            self.app.repair_missing_setplus()
        self.assertTrue(ask.called)
        self.assertFalse(failed.called, failed.call_args if failed.called else "")
        new_data = self.app.decrypted
        self.assertTrue(editor.save_checksum_is_valid(new_data))
        grace_off = support.legacy_layout().offset(3)
        self.assertEqual(new_data[grace_off:grace_off + records.SCROLL_RECORD_SIZE], grace)
        tab = next(t for t in self.app.equipment_tabs if t.big == "防具")
        tab.tree.selection_set("1"); tab._on_selected()
        self.assertTrue(any("东国无双的荣耀+" in tab.slot_combos[i].get()
                            for i in range(ui.EFFECT_COUNT)))
        self.assertTrue(any(v.get() == "套装+ · 橙色" for v in tab.slot_badge_vars))
        with mock.patch.object(ui.messagebox, "showinfo") as info:
            self.app.repair_missing_setplus()
        self.assertTrue(info.called)
        self.assertEqual(self.app.decrypted, new_data)

    def test_scroll_tree_shows_name_and_rarity_upgrade_changes_it_to_nioh(self):
        data = bytearray(support.build_plain_save())
        start = scrolls.SCROLL_START_PC3
        size = records.SCROLL_SLOT_COUNT * records.SCROLL_RECORD_SIZE
        data[start - 12:start + size] = (struct.pack("<III", 0xD73A7C7F, size + 4, size)
                                         + b"\x00" * size)
        raw = support.build_record(
            record_type=0xE604, rarity=4, level=180,
            effects=tuple((e.effect_id, e.value, 0x40) for e in list(self.app.scroll_db.all())[:4]))
        data[start:start + records.SCROLL_RECORD_SIZE] = raw
        data[start + 0x31] = data[start + 0x30]
        raw_bytes = bytes(data)
        known = editor.accessory_catalog_ids(self.app.affix_db)
        layout = records.locate_layout(raw_bytes, known_ids=known)
        self.app._populate_accessories(
            (raw_bytes, editor.list_accessories(raw_bytes, layout=layout, known_ids=known), True, layout))
        tab = self.app.scroll_tab
        self.assertEqual(tab.tree.heading("type", "text"), "名称")
        tab.tree.selection_set("0"); tab._on_selected()
        self.assertEqual(tab.tree.item("0", "values")[2], "百境百怪绘卷·顿悟")
        self.assertIn("百境百怪绘卷·顿悟", tab.detail_var.get())

        tab.rarity_var.set("5 神宝")
        self.assertIn("百境百怪绘卷·顿悟 → 百境百怪绘卷·仁王", tab.detail_var.get())
        with mock.patch.object(ui.messagebox, "showerror") as failed:
            tab.apply_manual()
        self.assertFalse(failed.called, failed.call_args if failed.called else "")
        v = scrolls.list_scrolls(self.app.decrypted)[0]
        self.assertEqual(v.rarity, 5)
        self.assertEqual(v.record_type, 0xDD82)
        self.assertEqual(tab.tree.item("0", "values")[2], "百境百怪绘卷·仁王")
        self.assertIn("百境百怪绘卷·仁王", tab.detail_var.get())
        self.assertIn("rarity_5", tab.tree.item("0", "tags"))


def _scroll_container_save(items) -> bytes:
    """Build a framed scroll container from ``[(record_type, rarity, fill_byte), ...]``."""
    anchor = support.build_record(record_type=ACC_ITEM.item_id, rarity=4, level=170)
    data = bytearray(support.build_plain_save(records_by_slot={0: anchor}))
    start = scrolls.SCROLL_START_PC3
    size = records.SCROLL_SLOT_COUNT * records.SCROLL_RECORD_SIZE
    data[start - 12:start + size] = (struct.pack("<III", 0xD73A7C7F, size + 4, size)
                                     + b"\x00" * size)
    for index, (rt, rarity, tag) in enumerate(items):
        raw = bytearray(support.build_record(
            record_type=rt, rarity=rarity, level=170,
            effects=((0x1ccc, 9, PLAIN), (0x2b3d, 10, PLAIN))))
        raw[0x02:0x04] = struct.pack("<H", 0x0100 + tag)
        off = start + index * records.SCROLL_RECORD_SIZE
        data[off:off + records.SCROLL_RECORD_SIZE] = raw
        data[off + 0x31] = data[off + 0x30]
    return bytes(data)


class ScrollNameRepairEngineTests(unittest.TestCase):
    def test_plan_and_apply_repair_only_mismatched_non_calamity_and_keep_fields(self):
        from nioh3_equipment_affix_editor.checksum import USER_CHECKSUM_VALUE_OFFSET
        data = _scroll_container_save([
            (0xE604, 5, 1),  # 0：旧版升过品质但名字仍是顿悟 → 应为仁王
            (0x516D, 4, 2),  # 1：品质4名字是将军 → 应为顿悟
            (0x1E82, 3, 3),  # 2：品质3名字是基础模板 → 应为将军
            (0xE604, 4, 4),  # 3：品质4顿悟 → 已对应，不动
            (0xD523, 4, 5),  # 4：战界 → 保持自身不动
            (0xDD82, 5, 6),  # 5：品质5仁王 → 已对应，不动
        ])
        before_views = scrolls.list_scrolls(data)
        plans = scrolls.plan_scroll_name_repairs(data)
        self.assertEqual({p.slot_index for p in plans}, {0, 1, 2})
        self.assertEqual([(p.old_name, p.new_name) for p in plans], [
            ("百境百怪绘卷·顿悟", "百境百怪绘卷·仁王"),
            ("百境百怪绘卷·将军", "百境百怪绘卷·顿悟"),
            ("百境百怪绘卷", "百境百怪绘卷·将军"),
        ])
        out = scrolls.apply_scroll_name_repairs(data, plans)
        allowed = set(range(USER_CHECKSUM_VALUE_OFFSET, USER_CHECKSUM_VALUE_OFFSET + 4))
        for idx in (0, 1, 2):
            off = before_views[idx].offset
            allowed.update((off, off + 1))
        changed = {i for i in range(len(data)) if data[i] != out[i]}
        self.assertTrue(changed <= allowed, f"越界字节改动：{sorted(changed - allowed)[:10]}")
        self.assertTrue(editor.save_checksum_is_valid(out))
        after_views = scrolls.list_scrolls(out)
        for idx in range(6):
            bv, av = before_views[idx], after_views[idx]
            self.assertEqual(av.rarity, bv.rarity)
            self.assertEqual(av.level, bv.level)
            # +0x02 与全部槽位字节完全一致。
            self.assertEqual(out[av.offset + 2:av.offset + records.SCROLL_RECORD_SIZE],
                             data[bv.offset + 2:bv.offset + records.SCROLL_RECORD_SIZE])
        self.assertEqual([v.record_type for v in after_views],
                         [0xDD82, 0xE604, 0x516D, 0xE604, 0xD523, 0xDD82])
        # 幂等：再次计划为 0，apply 原样返回。
        plans2 = scrolls.plan_scroll_name_repairs(out)
        self.assertEqual(plans2, ())
        self.assertEqual(scrolls.apply_scroll_name_repairs(out, plans2), out)


@unittest.skipUnless(TK_AVAILABLE, f"Tk unavailable ({TK_ERROR})")
class ScrollNameRepairUiTests(UiTestCase):
    def test_gui_button_aligns_names_in_memory_and_skips_when_aligned(self):
        data = _scroll_container_save([
            (0xE604, 5, 11),  # slot 0：旧版 R5 顿悟 → 应修成仁王
            (0xE604, 4, 12),  # slot 1：R4 顿悟已对应，不动
            (0xD523, 4, 13),  # slot 2：战界保护，不动
        ])
        known = editor.accessory_catalog_ids(self.app.affix_db)
        layout = records.locate_layout(data, known_ids=known)
        self.app._populate_accessories(
            (data, editor.list_accessories(data, layout=layout, known_ids=known), True, layout))
        self.app.scroll_tab.populate(scrolls.list_scrolls(data))
        btn = self.app.scroll_name_repair_button
        self.assertTrue(btn.winfo_exists())
        self.assertEqual(btn.cget("text"), "一键对齐绘卷名称")

        with mock.patch.object(ui.messagebox, "askokcancel", return_value=False):
            self.app.repair_scroll_quality_names()
        self.assertEqual(self.app.decrypted, data)

        with mock.patch.object(ui.messagebox, "askokcancel", return_value=True), \
                mock.patch.object(ui.messagebox, "showerror") as failed:
            self.app.repair_scroll_quality_names()
        self.assertFalse(failed.called, failed.call_args if failed.called else "")
        out = self.app.decrypted
        views = scrolls.list_scrolls(out)
        self.assertEqual([v.record_type for v in views], [0xDD82, 0xE604, 0xD523])
        tab = self.app.scroll_tab
        self.assertEqual(tab.tree.item("0", "values")[2], "百境百怪绘卷·仁王")
        self.assertEqual(tab.tree.item("1", "values")[2], "百境百怪绘卷·顿悟")
        self.assertEqual(tab.tree.item("2", "values")[2], "百境百怪绘卷·战界")

        with mock.patch.object(ui.messagebox, "showinfo") as info:
            self.app.repair_scroll_quality_names()
        self.assertTrue(info.called)
        self.assertEqual(self.app.decrypted, out)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
