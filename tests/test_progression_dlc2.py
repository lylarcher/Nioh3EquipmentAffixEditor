"""DLC2 + 修罗战场的条件上限：解锁证据、周目 +值阶梯与各编辑入口。

规则（用户口径）：
* 存档里任意一条橙色（稀有度 5）物品记录 → 已解锁；没有橙色 → 旧上限。
* 解锁后等级上限 200；武器/防具/饰品/绘卷稀有度 5（橙）、魂核 4（绿）。
* +值按存档周目 1..5 → 5/15/30/100/120；读不出周目时使用已解锁的最高值 120。
* 绘卷仍没有 +值；本工程不照搬参考工程的空槽/合法生成定义。
"""

from __future__ import annotations

import unittest

from nioh3_equipment_affix_editor import editor, equipmentdb, limits, progression, records
from nioh3_equipment_affix_editor.affixdb import AffixDb
from tests import support

ITEM_DB = equipmentdb.load_equipment_item_db()


def _item(big: str, **where):
    for entry in ITEM_DB.all():
        if entry.big != big:
            continue
        if all(getattr(entry, key) == value for key, value in where.items()):
            return entry
    raise AssertionError(f"目录里没有 {big} {where}")


WEAPON = _item("武器")
ARMOR = _item("防具")
ACCESSORY = _item("饰品")
SOUL = _item("魂核")
SCROLL_TYPE = 0xDD82
JOURNEY_TAG = bytes((0x59, 0xD3, 0xC2, 0xA6, 0x01, 0x00, 0x00, 0x00))
JOURNEY_OFFSET = 0x40000  # 在合成存档的记录区之外


def _record(item_id: int, *, rarity: int = 4, level: int = 170, plus: int = 0) -> bytes:
    return support.build_record(record_type=item_id, rarity=rarity, level=level,
                                plus=plus, effects=((0x25707, 200, 0x40),))


def _save(*, orange: bool = False, journey: int | None = None,
          records_by_slot: dict[int, bytes] | None = None) -> bytes:
    slots = {3: _record(WEAPON.item_id, rarity=5 if orange else 4)}
    slots.update(records_by_slot or {})
    data = bytearray(support.build_plain_save(records_by_slot=slots))
    if journey is not None:
        data[JOURNEY_OFFSET:JOURNEY_OFFSET + 9] = JOURNEY_TAG + bytes((journey,))
    return bytes(data)


class UnlockDetectorTests(unittest.TestCase):
    def test_no_orange_keeps_legacy_caps(self) -> None:
        data = _save(orange=False, journey=5)
        profile = progression.progression_for_save(data)
        self.assertFalse(profile.dlc2_unlocked)
        self.assertEqual(limits.level_cap(None, profile), 180)
        self.assertEqual(limits.plus_cap("武器", profile), 30)
        self.assertEqual(limits.plus_cap("魂核", profile), 15)
        self.assertEqual(limits.rarity_cap("武器", profile), 4)
        self.assertEqual(limits.rarity_cap("魂核", profile), 3)

    def test_any_orange_record_of_any_editable_family_is_enough(self) -> None:
        cases = {
            "武器": (WEAPON.item_id, ()),
            "防具": (ARMOR.item_id, ()),
            "饰品": (ACCESSORY.item_id, ()),
            "绘卷": (SCROLL_TYPE, ()),
        }
        for label, (item_id, effects) in cases.items():
            with self.subTest(label=label):
                data = support.build_plain_save(records_by_slot={
                    5: support.build_record(record_type=item_id, rarity=5,
                                            level=170, effects=effects),
                })
                profile = progression.progression_for_save(data)
                self.assertTrue(profile.dlc2_unlocked, label)
                self.assertTrue(progression.orange_record_evidence(data), label)

    def test_green_only_is_not_unlocked(self) -> None:
        data = _save(orange=False, journey=5)
        self.assertEqual(progression.orange_record_evidence(data), ())
        self.assertFalse(progression.progression_for_save(data).dlc2_unlocked)

    def test_orange_picture_scroll_in_the_pc3_scroll_container_unlocks(self) -> None:
        """PC 3.x 绘卷不在主装备表里，且类型字不必自镜像；必须单独识别。"""
        start = 0x176F6E
        size = records.SCROLL_SLOT_COUNT * records.SCROLL_RECORD_SIZE
        data = bytearray(_save(orange=False))
        record = support.build_record(record_type=0xE604, level=180, rarity=5)
        data[start:start + records.SCROLL_RECORD_SIZE] = record
        data[start - 12:start] = (0xD73A7C7F).to_bytes(4, "little") + \
            (size + 4).to_bytes(4, "little") + size.to_bytes(4, "little")
        layout = support.legacy_layout()
        profile = progression.progression_for_save(bytes(data), layout=layout)
        self.assertTrue(profile.dlc2_unlocked)
        self.assertIn(start, progression.orange_record_evidence(bytes(data), layout=layout))

    def test_cleared_scroll_slot_with_stale_orange_rarity_does_not_unlock(self) -> None:
        start = 0x176F6E
        size = records.SCROLL_SLOT_COUNT * records.SCROLL_RECORD_SIZE
        data = bytearray(_save(orange=False))
        record = bytearray(support.build_record(record_type=0xE604, level=180, rarity=5))
        record[0:2] = b"\x00\x00"  # 原生的空槽：类型字清零，后面的旧字节可能残留
        data[start:start + records.SCROLL_RECORD_SIZE] = record
        data[start - 12:start] = (0xD73A7C7F).to_bytes(4, "little") + \
            (size + 4).to_bytes(4, "little") + size.to_bytes(4, "little")
        self.assertFalse(progression.progression_for_save(
            bytes(data), layout=support.legacy_layout()).dlc2_unlocked)

    def test_journey_is_read_from_the_tag_and_invalid_values_fail_soft(self) -> None:
        data = bytearray(_save(orange=True))
        data[JOURNEY_OFFSET:JOURNEY_OFFSET + 9] = JOURNEY_TAG + b"\x04"
        self.assertEqual(progression.detect_journey(bytes(data)), 4)
        data[JOURNEY_OFFSET + 8] = 0
        self.assertIsNone(progression.detect_journey(bytes(data)))
        data[JOURNEY_OFFSET + 8] = 9
        self.assertIsNone(progression.detect_journey(bytes(data)))


class ProgressionCapTableTests(unittest.TestCase):
    def test_plus_ladder_matches_reference_pc3_table(self) -> None:
        self.assertEqual(limits.DLC2_PLUS_CAPS, (5, 15, 30, 100, 120))
        for journey, expected in enumerate(limits.DLC2_PLUS_CAPS, start=1):
            profile = limits.Progression(True, journey, "test")
            self.assertEqual(profile.plus_limit, expected)
            for big in ("武器", "防具", "饰品", "魂核"):
                self.assertEqual(limits.plus_cap(big, profile), expected)
            self.assertIsNone(limits.plus_cap("绘卷", profile))

    def test_unlocked_without_readable_journey_uses_the_120_ceiling(self) -> None:
        profile = limits.Progression(True, None, "orange")
        self.assertEqual(profile.plus_limit, 120)
        self.assertEqual(limits.rarity_cap("武器", profile), 5)
        self.assertEqual(limits.rarity_cap("防具", profile), 5)
        self.assertEqual(limits.rarity_cap("饰品", profile), 5)
        self.assertEqual(limits.rarity_cap("绘卷", profile), 5)
        self.assertEqual(limits.rarity_cap("魂核", profile), 4)

    def test_raw_progress_4_displays_as_third_playthrough_not_fourth(self) -> None:
        """用户澄清：本机真实存档原始进度值 4 只到三周目，尚未四周目。"""
        profile = limits.Progression(True, 4, "real-save-shape")
        self.assertEqual(profile.display_journey, 3)
        self.assertEqual(profile.plus_limit, 100)  # +值仍跟随该进度档位的解锁阶梯
        self.assertIn("第 3 周目", profile.describe())
        self.assertNotIn("第 4 周目", profile.describe())
        self.assertEqual(limits.Progression(True, 5, "t").display_journey, 4)
        self.assertIsNone(limits.Progression(True, None, "u").display_journey)

    def test_all_equipment_classes_scale_level_from_180_to_200_only_when_unlocked(self) -> None:
        for profile, expected in ((limits.LEGACY, 180), (limits.Progression(True), 200)):
            for big in ("武器", "防具", "饰品", "魂核", "绘卷"):
                self.assertEqual(limits.level_cap(big, profile), expected)


class ConditionalEditEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.affix_db = AffixDb()

    def _plan_level(self, data: bytes, slot: int, level: int):
        return editor.plan_level_edit(data, slot, level, affix_db=self.affix_db)

    def _plan_plus(self, data: bytes, slot: int, value: int):
        return editor.plan_plus_edit(data, slot, value, affix_db=self.affix_db)

    def _plan_rarity(self, data: bytes, slot: int, rarity: int):
        return editor.plan_rarity_edit(data, slot, rarity, affix_db=self.affix_db)

    def test_without_orange_200_and_31_plus_are_still_refused(self) -> None:
        data = _save(orange=False, records_by_slot={10: _record(WEAPON.item_id)})
        with self.assertRaises(editor.LevelEditError):
            self._plan_level(data, 10, 200)
        self.assertEqual(self._plan_level(data, 10, 180).new_level, 180)
        with self.assertRaises(editor.EditorError):
            self._plan_plus(data, 10, 31)
        with self.assertRaises(editor.EditorError):
            self._plan_rarity(data, 10, 5)
        soul = _save(orange=False, records_by_slot={10: _record(SOUL.item_id)})
        with self.assertRaises(editor.EditorError):
            self._plan_rarity(soul, 10, 4)

    def test_orange_save_allows_level_200_and_refuses_201_for_every_family(self) -> None:
        for big, item in (("武器", WEAPON), ("防具", ARMOR), ("饰品", ACCESSORY), ("魂核", SOUL)):
            with self.subTest(big=big):
                data = _save(orange=True, journey=4,
                             records_by_slot={10: _record(item.item_id, level=180)})
                plan = self._plan_level(data, 10, 200)
                self.assertEqual(plan.new_level, 200)
                written = editor.apply_level_edits(data, [plan])
                self.assertEqual(records.read_item_record(written, 10).level, 200)
                with self.assertRaises(editor.LevelEditError):
                    self._plan_level(data, 10, 201)

    def test_orange_save_plus_follows_journey_and_caps_at_120(self) -> None:
        for journey, cap in enumerate(limits.DLC2_PLUS_CAPS, start=1):
            with self.subTest(journey=journey):
                data = _save(orange=True, journey=journey,
                             records_by_slot={10: _record(WEAPON.item_id, plus=0)})
                plan = self._plan_plus(data, 10, cap)
                written = editor.apply_plus_edits(data, [plan])
                self.assertEqual(records.read_record_plus(records.read_item_record(written, 10).record), cap)
                with self.assertRaises(editor.EditorError):
                    self._plan_plus(data, 10, cap + 1)
        unknown = _save(orange=True, journey=None, records_by_slot={10: _record(WEAPON.item_id)})
        self.assertEqual(self._plan_plus(unknown, 10, 120).new_value, 120)
        with self.assertRaises(editor.EditorError):
            self._plan_plus(unknown, 10, 121)

    def test_orange_save_rarity_caps_follow_each_family(self) -> None:
        cases = (("武器", WEAPON, 5), ("防具", ARMOR, 5),
                 ("饰品", ACCESSORY, 5), ("魂核", SOUL, 4))
        for big, item, cap in cases:
            with self.subTest(big=big):
                data = _save(orange=True, journey=4,
                             records_by_slot={10: _record(item.item_id, rarity=1)})
                plan = self._plan_rarity(data, 10, cap)
                written = editor.apply_rarity_edits(data, [plan])
                self.assertEqual(records.read_item_record(written, 10).rarity, cap)
                with self.assertRaises(editor.EditorError):
                    self._plan_rarity(data, 10, cap + 1)

    def test_plan_objects_carry_the_dynamic_cap_for_the_apply_step(self) -> None:
        data = _save(orange=True, journey=5,
                     records_by_slot={10: _record(WEAPON.item_id, rarity=4, level=180, plus=0)})
        plans = [self._plan_level(data, 10, 200),
                 editor.plan_plus_edit(data, 10, 120, affix_db=self.affix_db),
                 editor.plan_rarity_edit(data, 10, 5, affix_db=self.affix_db)]
        written = editor.apply_level_edits(data, [plans[0]])
        written = editor.apply_plus_edits(written, [plans[1]])
        written = editor.apply_rarity_edits(written, [plans[2]])
        view = records.read_item_record(written, 10)
        self.assertEqual((view.level, records.read_record_plus(view.record), view.rarity), (200, 120, 5))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
