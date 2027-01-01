"""Scroll level / rarity editing following Scroll Generator's local header patch."""

from __future__ import annotations

import struct
import unittest
from unittest import mock

from nioh3_equipment_affix_editor import editor, scrolls, ui
from tests.test_user_library import LibraryUiTests, ScrollEngineTests


class ScrollHeaderEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        ScrollEngineTests.setUpClass()

    def _data(self) -> bytes:
        data = bytearray(ScrollEngineTests()._save())
        at = scrolls.SCROLL_START_PC3
        # 非目标头部字段给定非零特征值，后验必须逐字节不变。
        struct.pack_into('<H', data, at + 0x10, 177); struct.pack_into('<H', data, at + 0x12, 177)
        struct.pack_into('<I', data, at + 0x20, 0x12345678); struct.pack_into('<I', data, at + 0xDC, 7)
        # Real v3.1.1 scrolls carry identical +0x30/+0x31 rarity mirrors.
        data[at + 0x31] = data[at + 0x30]
        return bytes(data)

    def test_level_and_rarity_write_mirrors_and_preserve_other_header_bytes(self) -> None:
        before = self._data(); at = scrolls.SCROLL_START_PC3
        out = scrolls.apply_scroll_header_edits(before, [{"record_index": 0, "level": 200, "rarity": 5}])
        after = scrolls.list_scrolls(out)[0]
        self.assertEqual((after.level, after.rarity), (200, 5)); self.assertEqual(after.rarity_name, '神宝')
        self.assertTrue(editor.save_checksum_is_valid(out))
        self.assertEqual(after.record_type, 0xDD82, "0xE604（顿悟）升品质到5后名称应变为仁王（0xDD82）")
        for off in (0x02, 0x10, 0x12, 0x18, 0x20, 0x32, 0x34, 0xDC): self.assertEqual(out[at+off], before[at+off])
        self.assertEqual(struct.unpack_from('<HH', out, at + 6), (200, 200))
        self.assertEqual(out[at + 0x30:at + 0x32], b'\x05\x05')
        self.assertEqual(before[at+6:at+10], struct.pack('<HH', 180, 180))
        # Allowed raw diff outside checksum: 模板ID(+0x00 u16) + 等级镜像 + 品质镜像。
        changed = {i-at for i in range(at, at+232) if out[i] != before[i]}
        self.assertTrue(changed <= {0, 1, 6, 7, 8, 9, 0x30, 0x31})

    def test_partial_edit_leaves_other_dimension_untouched(self) -> None:
        before = self._data()
        only_level = scrolls.apply_scroll_header_edits(before, [{"record_index": 0, "level": 0}])
        v = scrolls.list_scrolls(only_level)[0]; self.assertEqual((v.level, v.rarity), (0, 4))
        self.assertEqual(v.record_type, 0xE604, "只改等级不改绘卷名称模板")
        only_rarity = scrolls.apply_scroll_header_edits(before, [{"record_index": 0, "rarity": 3}])
        v = scrolls.list_scrolls(only_rarity)[0]; self.assertEqual((v.level, v.rarity), (180, 3))
        self.assertEqual(v.record_type, 0xE604, "降低品质不更改绘卷名称模板")

    def test_out_of_range_fields_and_mirror_damage_fail_closed(self) -> None:
        data = self._data(); at = scrolls.SCROLL_START_PC3
        for bad in (-1, 201, True, '200', 1.5):
            with self.subTest(level=bad), self.assertRaises(scrolls.ScrollEditError):
                scrolls.apply_scroll_header_edits(data, [{"record_index": 0, "level": bad}])
        for bad in (2, 6, True, '4'):
            with self.subTest(rarity=bad), self.assertRaises(scrolls.ScrollEditError):
                scrolls.apply_scroll_header_edits(data, [{"record_index": 0, "rarity": bad}])
        with self.assertRaises(scrolls.ScrollEditError):
            scrolls.apply_scroll_header_edits(data, [{"record_index": 99, "level": 190}])
        with self.assertRaises(scrolls.ScrollEditError):
            scrolls.apply_scroll_header_edits(data, [{"record_index": 0, "level": 180, "rarity": 4}])
        damaged = bytearray(data); damaged[at + 0x09] ^= 1  # +0x08 mirror high byte damage
        with self.assertRaises(scrolls.ScrollEditError): scrolls.apply_scroll_header_edits(bytes(damaged), [{"record_index": 0, "level": 190}])
        mirror = bytearray(data); mirror[at + 0x31] = 3
        with self.assertRaises(scrolls.ScrollEditError): scrolls.apply_scroll_header_edits(bytes(mirror), [{"record_index": 0, "rarity": 5}])


class ScrollHeaderUiTests(LibraryUiTests):
    def test_scroll_tab_edits_level_rarity_in_memory_and_dedicated_button_calls_save_writer(self) -> None:
        ScrollEngineTests.setUpClass(); data = bytearray(ScrollEngineTests()._save())
        data[scrolls.SCROLL_START_PC3 + 0x31] = data[scrolls.SCROLL_START_PC3 + 0x30]
        self._load(bytes(data))
        tab = self.app.scroll_tab; tab.tree.selection_set('0'); tab._on_selected(); self.app.update()
        self.assertEqual((tab.level_var.get(), tab.rarity_var.get()), ('180', '4 神器'))
        tab.level_var.set('200'); tab.rarity_var.set('5 神宝')
        with mock.patch.object(self.app, 'write_save') as wrote:
            tab.apply_and_write(); wrote.assert_called_once_with()
            self.assertEqual(tab.level_var.get(), '200'); self.assertEqual(tab.rarity_var.get(), '5 神宝')
            v = scrolls.list_scrolls(self.app.decrypted)[0]
            self.assertEqual((v.level, v.rarity), (200, 5)); self.assertTrue(editor.save_checksum_is_valid(self.app.decrypted))
            self.assertTrue(self.app.checksum_ok)
        # UI display refreshes to persisted-memory values and tree rarity text/color tag.
        self.assertEqual(tab.tree.item('0', 'values')[1], '5 神宝'); self.assertIn('rarity_5', tab.tree.item('0', 'tags'))


if __name__ == '__main__':  # pragma: no cover
    unittest.main()
