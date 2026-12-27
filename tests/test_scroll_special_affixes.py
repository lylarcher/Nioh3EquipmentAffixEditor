"""Scroll-only deep-insight and guidance exception rules.

The workbook stores both groups under the catch-all 其他 category.  In game a
scroll may carry several *different* x之深奥 plus at most one 通往xx道的指引;
the same insight name must not be repeated (even through different catalog IDs
that display the same name).
"""
from __future__ import annotations

import struct
import unittest
from pathlib import Path

from nioh3_equipment_affix_editor import editor, records, scrolls
from nioh3_equipment_affix_editor.affixdb import AffixDb
from tests import support

DATA = Path(__file__).resolve().parents[1] / "data"


class ScrollSpecialRuleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.db = AffixDb.from_file(DATA / "scroll_affixes.json")
        cls.fillers = []
        cats = set()
        for entry in cls.db.all():
            if (entry.is_fixed or entry.category == "其他" or entry.category in cats
                    or "之深奥" in entry.name or "的指引" in entry.name):
                continue
            cls.fillers.append(entry); cats.add(entry.category)
            if len(cls.fillers) == 5:
                break
        assert len(cls.fillers) == 5

    def _save(self, effects) -> bytes:
        data = bytearray(support.build_plain_save())
        start = scrolls.SCROLL_START_PC3
        size = records.SCROLL_SLOT_COUNT * records.SCROLL_RECORD_SIZE
        data[start - 12:start + size] = (
            struct.pack("<III", 0xD73A7C7F, size + 4, size) + b"\x00" * size)
        raw = support.build_record(record_type=0xE604, level=180, rarity=4,
                                   effects=tuple(effects))
        data[start:start + records.SCROLL_RECORD_SIZE] = raw
        data[start + 0x31] = data[start + 0x30]
        return bytes(data)

    def _base_save(self) -> bytes:
        effects = [(e.effect_id, e.value, 0x40) for e in self.fillers[:5]]
        return self._save(effects)

    def _entry(self, effect_id: int):
        entry = self.db.lookup(effect_id)
        assert entry is not None
        return entry

    def _edit(self, slot: int, effect_id: int) -> dict[str, int]:
        entry = self._entry(effect_id)
        return {"record_index": 0, "slot_index": slot,
                "effect_id": effect_id, "value": entry.value}

    def test_multiple_different_insights_and_one_guidance_can_coexist(self) -> None:
        data = self._base_save()
        # 四门不同的深奥 + 一门指引，五个槽全部合法。
        targets = [0x23e8, 0x2b06, 0x3097, 0xa146, 0xc21e]
        edits = [self._edit(i, eid) for i, eid in enumerate(targets)]
        self.assertEqual(len({self._entry(eid).name.replace("(星)", "")
                              for eid in targets[:4]}), 4)
        out = scrolls.apply_scroll_edits(data, edits, scroll_db=self.db)
        view = scrolls.list_scrolls(out)[0]
        self.assertEqual([slot.effect_id for slot in view.effects[:5]], targets)
        self.assertTrue(editor.save_checksum_is_valid(out))
        self.assertNotEqual(out, data)
        # 重放/继续编辑同一类允许布局也不应被误拦（改指引为另一条指引仍只有一个）。
        changed = scrolls.apply_scroll_edits(
            out, [self._edit(4, 0x5a80)], scroll_db=self.db)
        after = scrolls.list_scrolls(changed)[0]
        self.assertEqual(after.effects[4].effect_id, 0x5a80)
        self.assertEqual([slot.effect_id for slot in after.effects[:4]], targets[:4])

    def test_two_distinct_guidance_entries_are_refused(self) -> None:
        data = self._base_save()
        before = scrolls.list_scrolls(data)[0]
        with self.assertRaises(scrolls.ScrollEditError) as caught:
            scrolls.plan_scroll_edits(
                data, [self._edit(0, 0xc21e), self._edit(1, 0xba1c)],
                scroll_db=self.db)
        message = str(caught.exception)
        self.assertIn("最多只能有一个", message)
        self.assertIn("指引", message)
        self.assertIn("欲界的指引", message)
        self.assertIn("人道的指引", message)
        self.assertEqual(scrolls.list_scrolls(data)[0], before)

    def test_the_same_insight_twice_is_refused(self) -> None:
        data = self._base_save()
        with self.assertRaises(scrolls.ScrollEditError) as caught:
            scrolls.apply_scroll_edits(
                data, [self._edit(0, 0x23e8), self._edit(1, 0x23e8)],
                scroll_db=self.db)
        message = str(caught.exception)
        self.assertIn("不能有多个相同的", message)
        self.assertIn("刚之深奥", message)
        self.assertIn("不同的深奥可以并存", message)
        # 拒绝时原内存字节不变。
        self.assertEqual(scrolls.list_scrolls(data)[0].effects[0].effect_id,
                         self.fillers[0].effect_id)

    def test_same_insight_name_via_two_different_catalog_ids_is_still_duplicate(self) -> None:
        one, two = self._entry(0x3097), self._entry(0xae5a)
        self.assertNotEqual(one.effect_id, two.effect_id)
        self.assertEqual(one.name, "(星)技之深奥")
        self.assertEqual(two.name, "(星)技之深奥")
        data = self._base_save()
        with self.assertRaises(scrolls.ScrollEditError) as caught:
            scrolls.apply_scroll_edits(
                data, [self._edit(0, one.effect_id), self._edit(1, two.effect_id)],
                scroll_db=self.db)
        message = str(caught.exception)
        self.assertIn("技之深奥", message)
        self.assertIn("同名也算重复", message)
        # 换成不同名的心之深奥就合法（名称而非仅 ID 判定）。
        out = scrolls.apply_scroll_edits(
            data, [self._edit(0, one.effect_id), self._edit(1, 0xa146)],
            scroll_db=self.db)
        self.assertEqual(scrolls.list_scrolls(out)[0].effects[1].effect_id, 0xa146)

    def test_existing_insight_plus_new_one_with_same_name_is_refused(self) -> None:
        effects = [(self.fillers[0].effect_id, self.fillers[0].value, 0x40),
                   (0x23e8, 150, 0x40)] + [(e.effect_id, e.value, 0x40)
                                          for e in self.fillers[1:4]]
        data = self._save(effects)
        # 在另一空/替换槽再放一个刚之深奥：最终记录重复，拒绝。
        with self.assertRaises(scrolls.ScrollEditError) as caught:
            scrolls.plan_scroll_edits(
                data, [self._edit(0, 0x23e8)], scroll_db=self.db)
        self.assertIn("刚之深奥", str(caught.exception))
        # 换成另一种深奥则通过（已有刚 + 新心，名字不同）。
        out = scrolls.apply_scroll_edits(
            data, [self._edit(0, 0xa146)], scroll_db=self.db)
        view = scrolls.list_scrolls(out)[0]
        self.assertEqual((view.effects[0].effect_id, view.effects[1].effect_id),
                         (0xa146, 0x23e8))

    def test_other_category_entries_keep_existing_behaviour(self) -> None:
        """只对深奥/指引追加上述规则；其它「其他」词条不新增无依据的限制。"""
        data = self._base_save()
        # 0x6e2b「不消耗药物」属于「其他」但不是深奥/指引：仍可按原规则编辑。
        out = scrolls.apply_scroll_edits(
            data, [self._edit(0, 0x6e2b)], scroll_db=self.db)
        self.assertEqual(scrolls.list_scrolls(out)[0].effects[0].effect_id, 0x6e2b)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
