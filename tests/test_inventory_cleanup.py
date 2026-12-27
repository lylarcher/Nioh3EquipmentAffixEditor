"""仓库离线清理：真实 PC3 布局解析、五类动作适用性、保护闸门、原生空槽与校验和。"""

from __future__ import annotations

import struct
import unittest

from nioh3_equipment_affix_editor import editor, equipmentdb, inventory, records, scrolls
from nioh3_equipment_affix_editor.checksum import patch_user_checksum
from tests import support

DB = equipmentdb.load_equipment_item_db()


def _item(big: str, name_part: str = ""):
    return next(x for x in DB.all() if x.big == big and name_part in x.name and x.item_id not in records.SCROLL_TYPES)


WEAPON = _item("武器", "刀")
ARMOR = _item("防具")
ACCESSORY = _item("饰品")
SOUL = _item("魂核")


def _bag_rec(item, *, rarity=4, uid=100, inv=200, flags1=0x80, flags2=0, eq=(0x11, 0x11)) -> bytes:
    rec = bytearray(support.build_record(record_type=item.item_id, rarity=rarity, level=170, plus=3))
    rec[0x18] = flags1; rec[0x1A] = flags2
    struct.pack_into("<I", rec, 0x1C, inv); struct.pack_into("<I", rec, 0x28, uid)
    # 背包记录 0xF0：前 0xE8 是物品本体，+0xE8/+0xEC 为两风格穿戴槽，其后补零。
    return bytes(rec) + bytes(eq) + b"\x00" * (inventory.BAG_STRIDE - inventory.STORE_STRIDE - 2)


def synthetic_inventory():
    data = bytearray(support.build_plain_save(pattern_body=False))
    data[inventory.BAG_START:inventory.BAG_START + inventory.BAG_SLOTS * inventory.BAG_STRIDE] = (
        b"\x00" * (inventory.BAG_SLOTS * inventory.BAG_STRIDE))
    data[inventory.STORE_START:inventory.STORE_START + inventory.STORE_SLOTS * inventory.STORE_STRIDE] = (
        b"\x00" * (inventory.STORE_SLOTS * inventory.STORE_STRIDE))
    data[inventory.BAG_START - 12:inventory.BAG_START] = inventory._BAG_HEADER
    data[inventory.STORE_START - 12:inventory.STORE_START] = inventory._STORE_HEADER
    def putbag(slot, raw):
        off = inventory.BAG_START + slot * inventory.BAG_STRIDE; data[off:off + inventory.BAG_STRIDE] = raw
    def putstore(slot, raw):
        off = inventory.STORE_START + slot * inventory.STORE_STRIDE; data[off:off + inventory.STORE_STRIDE] = raw
    putbag(0, _bag_rec(WEAPON, uid=1, inv=1, rarity=4))
    putbag(1, _bag_rec(WEAPON, uid=2, inv=2, rarity=3))
    putbag(2, _bag_rec(ARMOR, uid=3, inv=3, flags1=0x84))
    putbag(3, _bag_rec(ARMOR, uid=4, inv=4, flags2=0x02))
    putbag(4, _bag_rec(WEAPON, uid=5, inv=5, eq=(1, 0x11)))
    putbag(5, _bag_rec(ACCESSORY, uid=6, inv=6))
    putbag(6, _bag_rec(SOUL, uid=7, inv=7))
    putstore(7, _bag_rec(ARMOR, uid=8, inv=8, rarity=5)[:inventory.STORE_STRIDE])
    start = scrolls.SCROLL_START_PC3; size = records.SCROLL_SLOT_COUNT * records.SCROLL_RECORD_SIZE
    data[start:start + size] = b"\x00" * size
    data[start - 12:start] = (0xD73A7C7F).to_bytes(4, "little") + (size + 4).to_bytes(4, "little") + size.to_bytes(4, "little")
    rec = support.build_record(record_type=0xE604, level=180, rarity=4)
    data[start:start + records.SCROLL_RECORD_SIZE] = rec
    patch_user_checksum(data)
    return bytes(data)


class InventoryParseTests(unittest.TestCase):
    def test_parses_bag_store_scroll_and_protection(self) -> None:
        data = synthetic_inventory(); self.assertTrue(inventory.inventory_supported(data))
        views = inventory.list_inventory(data)
        self.assertEqual(len(views), 9)
        self.assertEqual([(v.location, v.slot_index, v.big) for v in views[:3]],
                         [("背包", 0, "武器"), ("背包", 1, "武器"), ("背包", 2, "防具")])
        byslot = {v.slot_index: v for v in views if v.location == "背包"}
        self.assertEqual(byslot[0].reason, "")
        self.assertIn("已锁定", byslot[2].reason); self.assertIn("已加入喜好", byslot[3].reason)
        self.assertIn("穿戴中", byslot[4].reason)
        store = next(v for v in views if v.location == "仓库")
        self.assertEqual((store.slot_index, store.big), (7, "防具"))
        scroll = next(v for v in views if v.location == "绘卷")
        self.assertEqual((scroll.big, scroll.slot_index, scroll.rarity), ("绘卷", 0, 4))

    def test_duplicate_quick_selection_keeps_best_and_never_protected(self) -> None:
        cands = inventory.suggest_duplicate_cleanup(inventory.list_inventory(synthetic_inventory()))
        self.assertEqual([(v.slot_index, v.rarity) for v in cands], [(1, 3)])
        self.assertTrue(all(not v.protected for v in cands))


class CleanupActionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.data = synthetic_inventory()
        self.views = {v.slot_index: v for v in inventory.list_inventory(self.data) if v.location == "背包"}

    def test_delete_supports_all_five_classes_and_checksum(self) -> None:
        allviews = inventory.list_inventory(self.data)
        targets = [self.views[0], self.views[5], self.views[6],
                   next(v for v in allviews if v.location == "仓库"),
                   next(v for v in allviews if v.location == "绘卷")]
        out, removed, checksum = inventory.apply_cleanup(self.data, targets, action="delete")
        self.assertEqual(removed, 5)
        self.assertTrue(editor.save_checksum_is_valid(out))
        self.assertEqual(len(inventory.list_inventory(out)), 4)
        self.assertEqual(struct.unpack_from("<I", out, 0x900194)[0], checksum)
        off = inventory.BAG_START
        self.assertEqual(out[off:off + inventory.BAG_STRIDE], inventory.build_empty_bag_record())
        off = inventory.STORE_START + 7 * inventory.STORE_STRIDE
        self.assertEqual(out[off:off + inventory.STORE_STRIDE], inventory.build_empty_store_record())
        self.assertEqual(out[scrolls.SCROLL_START_PC3:scrolls.SCROLL_START_PC3 + 2], b"\x00\x00")

    def test_action_applicability_matrix(self) -> None:
        cases = {
            "dismantle": ({"武器", "防具"}, {"饰品", "魂核", "绘卷"}),
            "soul_forge": ({"武器", "防具"}, {"饰品", "魂核", "绘卷"}),
            "offer": ({"武器", "防具", "饰品", "魂核", "绘卷"}, set()),
            "soul_offer": ({"魂核"}, {"武器", "防具", "饰品", "绘卷"}),
            "delete": ({"武器", "防具", "饰品", "魂核", "绘卷"}, set()),
        }
        allviews = inventory.list_inventory(self.data)
        for action, (allowed, denied) in cases.items():
            self.assertEqual(inventory.ALLOWED_ACTIONS[action], allowed)
            for big in allowed:
                view = next(v for v in allviews if v.big == big and not v.protected)
                out, n, _ = inventory.apply_cleanup(self.data, [view], action=action)
                self.assertEqual(n, 1)
                self.assertFalse(any(x.key == view.key for x in inventory.list_inventory(out)), (action, big))
            for big in denied:
                view = next((v for v in allviews if v.big == big and not v.protected), None)
                if view is None:
                    continue
                with self.assertRaises(inventory.InventoryError):
                    inventory.apply_cleanup(self.data, [view], action=action)

    def test_protected_item_refuses_whole_batch_atomically(self) -> None:
        for view in (self.views[2], self.views[3], self.views[4]):
            with self.assertRaises(inventory.InventoryError) as caught:
                inventory.apply_cleanup(self.data, [self.views[0], view], action="delete")
            self.assertIn("受保护", str(caught.exception))
        self.assertEqual(len(inventory.list_inventory(self.data)), 9)

    def test_unknown_layout_fails_closed(self) -> None:
        with self.assertRaises(inventory.InventoryError):
            inventory.list_inventory(support.build_plain_save())


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
