"""合法修改上限的**唯一来源**，以及按存档进度取上限的规则。

旧版把「三周目（本体 + DLC1）」的数值写成全局常量；DLC2 + 修罗战场开放后，
同一个游戏进度档位的上限取决于**这份存档是否已经真正解锁**，不能再一刀切。

规则（用户口径，2026-12 核对）
------------------------------

* **解锁证据**：存档里存在任意一条橙色（稀有度 5）的物品记录——武器、防具、
  饰品、绘卷均可；没有橙色就仍按旧上限（等级 180、武器/防具/饰品/绘卷稀有度 4、
  魂核 3、+值 30/30/30/15/无）。
* **已解锁 DLC2 + 修罗战场**：等级上限 200；武器/防具/饰品/绘卷稀有度 5（橙），
  魂核 4（绿）；+值跟随该存档当前周目的已解锁上限：

  ======  =====  =====  =====  =====  =====
  周目      1      2      3      4      5
  +值上限   5      15     30     100    120
  ======  =====  =====  =====  =====  =====

  这张阶梯来自隔壁 Nioh3-Scroll-Generator 的 PC 3.x 实测表（``PLUS_CAPS``）。
  进度字段读不出时，既然橙色已经证明解锁，则使用表里的最高上限 120（用户给出的
  极限值），而不是误退回旧版 30 或 180。绘卷仍然没有 +值。

颜色映射（0 白 / 1 黄 / 2 蓝 / 3 紫 / 4 绿 / 5 橙）只用于显示；能不能写由这里的
``level_cap`` / ``plus_cap`` / ``rarity_cap`` 决定。
"""

from __future__ import annotations

from dataclasses import dataclass

__all__ = [
    "Progression",
    "LEGACY",
    "LEVEL_CAP",
    "MIN_LEVEL",
    "LEGACY_PLUS_CAP_BY_BIG",
    "LEGACY_RARITY_CAP_BY_BIG",
    "PLUS_CAP_BY_BIG",
    "RARITY_CAP_BY_BIG",
    "DLC2_LEVEL_CAP",
    "DLC2_PLUS_CAPS",
    "DLC2_PLUS_CAP_UNKNOWN_JOURNEY",
    "DLC2_RARITY_CAP_BY_BIG",
    "RARITY_COLOR_BY_VALUE",
    "EMPTY_SLOT_EDITABLE",
    "DEFAULT_PLUS_CAP",
    "DEFAULT_RARITY_CAP",
    "CAP_ORIGIN",
    "level_cap",
    "plus_cap",
    "rarity_cap",
    "rarity_color_name",
    "describe_origin",
]

#: 旧版（未解锁 DLC2 + 修罗战场）的等级上限，也是旧存档可序列化的上限。
LEVEL_CAP = 180
#: DLC2 + 修罗战场解锁后的存储等级上限（PC 3.x ``STORED_LEVEL_CAP``）。
DLC2_LEVEL_CAP = 200

#: 等级下限（0 级的空记录不算物品，所以从 1 起）。
MIN_LEVEL = 1

#: 旧版 ``+値`` 上限：按大类。``None`` 表示该大类**没有** +値（绘卷）。
PLUS_CAP_BY_BIG: dict[str, int | None] = {
    "武器": 30,
    "防具": 30,
    "饰品": 30,
    "魂核": 15,
    "绘卷": None,
}
LEGACY_PLUS_CAP_BY_BIG = PLUS_CAP_BY_BIG

#: 旧版稀有度上限，按大类。
RARITY_CAP_BY_BIG: dict[str, int] = {
    "武器": 4,
    "防具": 4,
    "饰品": 4,
    "魂核": 3,
    "绘卷": 4,
}
LEGACY_RARITY_CAP_BY_BIG = RARITY_CAP_BY_BIG

#: DLC2 + 修罗战场解锁后的稀有度上限：武器/防具/饰品/绘卷 +1 -> 橙色(5)，
#: 魂核 +1 -> 绿色(4)。
DLC2_RARITY_CAP_BY_BIG: dict[str, int] = {
    "武器": 5,
    "防具": 5,
    "饰品": 5,
    "魂核": 4,
    "绘卷": 5,
}

#: 各周目的 +值解锁上限（索引 = 周目 - 1）。与参考工程 PC 3.x 的 ``PLUS_CAPS``
#: 一致：1..5 周目分别是 5 / 15 / 30 / 100 / 120，封顶 +120。
DLC2_PLUS_CAPS: tuple[int, ...] = (5, 15, 30, 100, 120)
#: 解锁证据成立但读不出周目时的回落（用户口径的极限值）。
DLC2_PLUS_CAP_UNKNOWN_JOURNEY = DLC2_PLUS_CAPS[-1]

#: 表里查不到的大类退回文档值（与旧版一致）。
DEFAULT_PLUS_CAP = 30
DEFAULT_RARITY_CAP = 4

#: 是否无条件放开**所有**空槽写入。默认 False：普通空槽仍不可写；提升品质 +1 时
#: 只开放随之新开的最高空槽（见 ``editor.STAGE_SLOT_COUNTS`` /
#: ``opened_empty_slot_index``，饰品/魂核/武器/防具统一走引擎的同一道闸门）。
#: 这不随 DLC2 解锁自动变成 True —— 本工程没有照搬参考工程的空槽生成规则。
EMPTY_SLOT_EDITABLE = False

#: 稀有度数值 -> 游戏内颜色（用户实测口径，0..5 一一对应）。
RARITY_COLOR_BY_VALUE: dict[int, str] = {
    0: "白色",
    1: "黄色",
    2: "蓝色",
    3: "紫色",
    4: "绿色",
    5: "橙色",
}


@dataclass(frozen=True, slots=True)
class Progression:
    """一份存档的已解锁上限。默认构造 = 未解锁的旧版上限。"""

    dlc2_unlocked: bool = False
    #: 存档进度字段的原始档位（与参考工程 PC 3.x 的 +值阶梯索引同源；4 = 当前
    #: 只到三周目的真实 v3.1.1 存档）。显示给用户的周目见 :attr:`display_journey`。
    journey: int | None = None
    #: 供界面/诊断显示的证据来源，例如 ``rarity5@#12`` 或 ``rarity5+journey4``。
    source: str = "legacy"

    @property
    def display_journey(self) -> int | None:
        """游戏里显示的周目：原始进度档位 4 对应玩家口中的三周目（尚未四周目）。"""
        if self.journey is None or not 1 <= self.journey <= len(DLC2_PLUS_CAPS):
            return None
        return max(1, self.journey - 1)

    @property
    def plus_limit(self) -> int:
        """已解锁时的 +值上限：有周目按阶梯，读不出周目用极限值 120。"""
        if not self.dlc2_unlocked:
            return DEFAULT_PLUS_CAP
        if self.journey is not None and 1 <= self.journey <= len(DLC2_PLUS_CAPS):
            return DLC2_PLUS_CAPS[self.journey - 1]
        return DLC2_PLUS_CAP_UNKNOWN_JOURNEY

    def describe(self) -> str:
        if not self.dlc2_unlocked:
            return "未检测到橙色记录：沿用旧版上限（等级 180；+值 30/30/30/15；稀有度 4/3）"
        shown = self.display_journey
        journey = f"第 {shown} 周目" if shown else "周目未知"
        return (f"已解锁 DLC2 + 修罗战场（{journey}，证据 {self.source}）："
                f"等级上限 {DLC2_LEVEL_CAP}；+值上限 {self.plus_limit}；"
                f"稀有度上限 武器/防具/饰品/绘卷 5、魂核 4")


LEGACY = Progression()

#: 未解锁时的来历文本（保留旧测试/旧界面依赖的措辞）。
CAP_ORIGIN = ("当前游戏为三周目（本体 + DLC1）：等级上限 180；+值上限武器/防具/饰品 30、"
              "魂核 15、绘卷无 +值；稀有度上限武器/防具/饰品/绘卷 4、魂核 3。"
              "稀有度的游戏内颜色：0 白 / 1 黄 / 2 蓝 / 3 紫 / 4 绿 / 5 橙，"
              "其中橙色（5）在当前周目不可达，DLC2 之后才可能开放。"
              "检测到任意橙色记录后，按存档当前周目解锁等级 200 / +值至多 120 / "
              "武器·防具·饰品·绘卷稀有度 5、魂核 4。")


def _profile(progression: Progression | None) -> Progression:
    return LEGACY if progression is None else progression


def level_cap(big: str | None = None, progression: Progression | None = None) -> int:
    """等级上限：未解锁 180，已解锁 DLC2 + 修罗战场 200。"""
    return DLC2_LEVEL_CAP if _profile(progression).dlc2_unlocked else LEVEL_CAP


def plus_cap(big: str | None, progression: Progression | None = None) -> int | None:
    """``+値`` 上限；``None`` = 该大类没有 +値（绘卷）。

    未解锁时按旧版大类表；解锁后武器/防具/饰品/魂核都跟随当前周目的上限阶梯。
    """
    profile = _profile(progression)
    if big == "绘卷":
        return None
    if profile.dlc2_unlocked:
        return profile.plus_limit
    if big is None or big not in PLUS_CAP_BY_BIG:
        return DEFAULT_PLUS_CAP
    return PLUS_CAP_BY_BIG[big]


def rarity_cap(big: str | None, progression: Progression | None = None) -> int:
    """稀有度上限：未解锁沿用旧表；解锁后武器/防具/饰品/绘卷 5、魂核 4。"""
    table = (DLC2_RARITY_CAP_BY_BIG if _profile(progression).dlc2_unlocked
             else RARITY_CAP_BY_BIG)
    if big is None:
        return 5 if _profile(progression).dlc2_unlocked else DEFAULT_RARITY_CAP
    return table.get(big, max(table.values()))


def rarity_color_name(value: object) -> str:
    """稀有度数值对应的游戏内颜色名；未知值返回空串（只做显示）。"""
    if not isinstance(value, int) or isinstance(value, bool):
        return ""
    return RARITY_COLOR_BY_VALUE.get(value, "")


def describe_origin(progression: Progression | None = None) -> str:
    """上限来历的一句话（拒绝信息与界面提示用）。"""
    profile = _profile(progression)
    if not profile.dlc2_unlocked:
        return CAP_ORIGIN
    return profile.describe()
