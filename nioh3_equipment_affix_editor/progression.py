"""从已解密的存档字节判断 DLC2 + 修罗战场的解锁上限。

解锁证据只有一条（用户口径）：存档里存在任意一件橙色（稀有度 5）物品记录，
武器 / 防具 / 饰品 / 绘卷都算。判断发生在**写入之前**，所以一份还没有橙色的
旧存档不会被本工具凭空「解锁」。

周目（用于 +值阶梯）取自参考工程 PC 3.x 的 ``generation_progress``：
标签唯一命中，紧跟一个 1..5 的难度/周目字节。只读，不改存档。
"""

from __future__ import annotations

from . import limits, records

__all__ = [
    "progression_for_save",
    "detect_journey",
    "orange_record_evidence",
    "ORANGE_RARITY",
]

ORANGE_RARITY = 5

#: 参考工程 ``crates/nioh3-save/src/character.rs`` 的 DIFFICULTY_TAG。
_JOURNEY_TAG = bytes((0x59, 0xD3, 0xC2, 0xA6, 0x01, 0x00, 0x00, 0x00))


def _find_unique(data: bytes, tag: bytes) -> int | None:
    first = data.find(tag)
    if first < 0 or data.find(tag, first + 1) >= 0:
        return None
    return first + len(tag)


def detect_journey(decrypted: bytes) -> int | None:
    """读取当前周目 1..5；标签缺失 / 重复 / 数值越界都返回 ``None``。"""
    at = _find_unique(decrypted, _JOURNEY_TAG)
    if at is None or at >= len(decrypted):
        return None
    value = decrypted[at]
    return value if 1 <= value <= len(limits.DLC2_PLUS_CAPS) else None


def _raw_rarity(record: bytes) -> int:
    value = record[records.RECORD_RARITY_OFFSET] & 0x0F
    if value == 0:
        value = record[records.RECORD_RARITY_HIGH_OFFSET] & 0x0F
    return value


def _record_at(data: bytes, offset: int) -> bytes | None:
    if offset < 0 or offset + records.SCROLL_RECORD_SIZE > len(data):
        return None
    # 绘卷不满足 ``looks_like_item_record``（那个谓词专指非绘卷物品），但解锁
    # 证据明确包含橙色绘卷；这里用能同时识别两类记录的头部校验。
    if records._recognized_type(data, offset) is None:
        return None
    return data[offset:offset + records.SCROLL_RECORD_SIZE]


def _array_offsets(data: bytes, layout: records.InventoryLayout) -> list[int]:
    """主记录表里的有效记录 + 其它按固定步长成组出现的有效记录（绘卷等）。"""
    offsets = {
        offset
        for index in range(layout.slot_count)
        if (offset := layout.offset(index)) is not None
        and _record_at(data, offset) is not None
    }
    candidates = set(records.header_candidates(data))
    # 同一记录表的槽位相隔一个步长；零散的伪命中（记录内部恰好像记录头的
    # 自由槽字节）不会和别的候选相邻，因此不会被当成真实物品。
    for stride in records.CANDIDATE_STRIDES:
        groups: dict[int, list[int]] = {}
        for offset in candidates:
            groups.setdefault(offset % stride, []).append(offset)
        for group in groups.values():
            group.sort()
            run: list[int] = []
            for offset in group + [None]:  # type: ignore[list-item]
                if offset is not None and (not run or offset - run[-1] == stride):
                    run.append(offset)
                    continue
                if len(run) >= 2:
                    offsets.update(item for item in run
                                   if _record_at(data, item) is not None)
                run = [offset] if offset is not None else []
    return sorted(offsets)


def orange_record_evidence(
    decrypted: bytes,
    *,
    layout: records.InventoryLayout | None = None,
) -> tuple[int, ...]:
    """返回所有橙色（5）有效物品记录的偏移；空元组 = 未解锁。"""
    if layout is None:
        layout = records.locate_layout(decrypted)
    evidence: list[int] = []
    primary: set[int] = set()
    # 快捷路径：主装备表里通常就有橙色。只逐槽读头部，有证据就不必再对整份
    # 9 MB 存档做头部全扫描（普通编辑操作因此没有额外延迟）。
    for index in range(layout.slot_count):
        offset = layout.offset(index)
        record = _record_at(decrypted, offset)
        if record is not None:
            primary.add(offset)
            if _raw_rarity(record) == ORANGE_RARITY:
                evidence.append(offset)
    if evidence:
        return tuple(evidence)
    # PC 3.x 的绘卷在主装备表之外：存档固定有 400×0xE8 的绘卷容器（v3.1.1 起始
    # 0x176F6E，前置 0xD73A7C7F/0x16A84/0x16A80 三个 u32 框架字）。绘卷的
    # 类型字不一定自镜像，所以不能用上面的物品头校验；这里按参考工程
    # ``scroll_slot_is_empty`` 的口径：+0x00 的类型字非 0 即占用，稀有度是
    # +0x30 的整字节（5 = 橙色）。
    for offset in _orange_scroll_offsets(decrypted):
        if offset not in primary and offset not in evidence:
            evidence.append(offset)
    if evidence:
        return tuple(evidence)
    for offset in _array_offsets(decrypted, layout):
        if offset in primary:
            continue
        record = _record_at(decrypted, offset)
        if record is not None and _raw_rarity(record) == ORANGE_RARITY:
            evidence.append(offset)
    return tuple(evidence)


def _orange_scroll_offsets(decrypted: bytes) -> list[int]:
    """当前版绘卷容器里真正占用的橙色（+0x30 == 5）记录。"""
    import struct

    found: list[int] = []
    size = records.SCROLL_SLOT_COUNT * records.SCROLL_RECORD_SIZE
    for start in (0x176F6E, records.SCROLL_GROUP_OFFSET):
        if start < 12 or start + size > len(decrypted):
            continue
        framed = (struct.unpack_from("<III", decrypted, start - 12)
                  == (0xD73A7C7F, size + 4, size))
        if not framed:
            # 旧式合成夹具没有容器框架；只有起始记录确实像绘卷时才接受。
            first_type = struct.unpack_from("<H", decrypted, start)[0]
            if first_type not in records.SCROLL_TYPES:
                continue
        for index in range(records.SCROLL_SLOT_COUNT):
            offset = start + index * records.SCROLL_RECORD_SIZE
            record = decrypted[offset:offset + records.SCROLL_RECORD_SIZE]
            # 空槽定义为类型字为 0；删除后的陈旧 payload 不算已持有。
            if record[0] == 0 and record[1] == 0:
                continue
            if record[records.RECORD_RARITY_OFFSET] == ORANGE_RARITY:
                found.append(offset)
    return found


def progression_for_save(
    decrypted: bytes,
    *,
    layout: records.InventoryLayout | None = None,
) -> limits.Progression:
    """按存档内容给出上限档位；从不使用全局开关或写死的当前周目。"""
    evidence = orange_record_evidence(decrypted, layout=layout)
    if not evidence:
        return limits.LEGACY
    journey = detect_journey(decrypted)
    first = evidence[0]
    if layout is not None and (first - layout.anchor) % layout.stride == 0:
        where = f"#{layout.slot_index_of(first)}"
    else:
        where = f"@{first:#x}"
    source = f"orange {where}" + (f" + progress tier {journey}" if journey else "")
    return limits.Progression(dlc2_unlocked=True, journey=journey, source=source)
