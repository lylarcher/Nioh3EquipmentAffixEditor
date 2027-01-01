[English](README.md) | [Chinese](README.zh-CN.md)

# Nioh 3 Equipment Affix Editor

A local Windows desktop editor for PC **Nioh 3** saves, written in Python with
Tkinter. It edits equipment affixes and inventory records in a decrypted memory
copy, keeps rolling backups, and writes back only after confirmation. Chinese
documentation: [README.zh-CN.md](README.zh-CN.md). Chinese changelog:
[CHANGELOG.md](CHANGELOG.md); English changelog: [CHANGELOG.en.md](CHANGELOG.en.md).

> **For testing and learning only. Do not use it to disrupt online game balance.**
> Back up your save first. The author is not responsible for data loss. Never
> write the real save while the game is running unless it is confirmed to be on
> the title screen.

## Version 1.7.14 highlights

- **One-click "Align Scroll Quality Names" button** (next to the Set+ repair
  button): scans the scroll container for non-Calamity scrolls whose name
  template (`+0x00`) does not match their current rarity and aligns them with a
  fixed table: **R3 -> `0x516D` (Shogun suffix), R4 -> `0xE604` (Enlightened/Dun
  Wu suffix), R5 -> `0xDD82` (Nioh suffix)**. Calamity `0xD523` is never changed
  and already-aligned scrolls are skipped. Writes only the two `+0x00` template
  bytes in memory with checksum and byte-whitelist verification, refreshes the
  scroll list, and leaves disk write to **Write Save**. The rarity-increase
  rename rule now uses this exact same table, so upgrades and repairs agree.

- **One-click "Fix Missing Orange Set+" button** (bottom action bar): scans the
  entire save (PC 3.x backpack including worn items + storehouse containers)
  for weapon/armor/accessory records at **rarity 5** that carry a **set bonus**
  affix but lack the Set+ flag (`record +0x18` bit 19 `0x80000`). On confirm it
  sets only that bit in memory (other flag bits, slots and set `effect_id`
  unchanged) and refreshes the UI so the row shows `name+` in orange; **items
  with only graces are never touched**. Preview/confirm first; disk write still
  uses **Write Save** with backup. Idempotent—already-`+` items are skipped.
- **Picture Scroll names change on rarity increase:** game names come from the
  `+0x00` template item id (5 templates verified in installed PC 3.1.1 tables:
  base, Shogun `0x1E82/0x516D`, Enlightened `0xE604`, Nioh `0xDD82`, Calamity
  `0xD523`). Raising rarity advances ordinary scrolls along
  `base -> Shogun -> Enlightened -> Nioh` by the rarity steps gained (capped at
  Nioh `0xDD82`), so `0xE604` (Enlightened/Dun Wu) upgraded to R5 becomes
  `0xDD82` (Nioh); Calamity `0xD523` keeps itself and ordinary scrolls never
  turn into Calamity. Downgrades and level-only edits do not rename. The scroll
  list now shows a Name column and previews the name change before applying.

### Bilingual interface
- Switch instantly between Simplified Chinese and English with the **Chinese**
  and **EN** buttons in the header. The choice is saved locally in
  `ui-prefs.json`.
- Menus, tabs, buttons, help labels, the Warehouse Cleanup and Codex pages, and
  the preset editor use the English terms listed below. Stable internal filter
  values do not change when the language changes.

### Pool-authored slot presets
- Open **Slot Presets** at the bottom of Weapons, Armor, Accessories, Soul Cores
  or Picture Scrolls. Click **＋ New Preset…** without selecting an item.
- Fill seven slots directly from the scope's affix pool: type a keyword to
  narrow the list, then choose an entry with its `[0x…]` id. Leave any slot
  blank. Name it and save locally; no save file needs to be loaded or edited
  for authoring.
- Armor presets are independent for Head, Chest, Arms, Legs and Feet and each
  offers only non-fixed affixes legal for that body part. Weapon authoring
  offers the melee/ranged pools; applying still validates against the concrete
  target's kind tags. Accessories, Soul Cores and Scrolls each use their own
  pool. The nine scopes never share presets.
- When “only select from this pool's favorites” is checked on a tab, the
  matching preset editor shows only entries that are both legal for its scope
  and favorited in that pool. For armor this is the intersection of the part
  candidate set and the armor favorites (not a union); fixed entries are never
  offered. An open preset dialog refreshes on favorite changes and clears
  selections that no longer qualify.
- The favorite picker's **pool affixes** input and each preset slot's input
  support multiple keywords separated by spaces (or full-width spaces): every
  keyword must match the same entry (AND), in any order, like the per-slot
  search boxes on the right. A blank input keeps showing everything. A unique
  multi-keyword query can resolve directly when favoriting or saving a preset.
- A blank preset slot means **do not touch**. **Apply to Current Item** only
  fills the pending slot widgets (affix labels and nominal values) and does
  not change memory. Review the slots, optionally edit them, then click
  **Apply Changes** to commit to memory; **Write Save** is still separate.
  Unconfigured target slots keep their original affix, value and metadata;
  fixed/set/locked slots are skipped and slot numbers never shift.
- Scroll special-affix rules: several **different** Deep Insight affixes (names
  ending in the insight suffix) may coexist, plus at most one Guidance affix
  (the "Guidance to ..." names). Duplicate names of the same insight are
  refused even when two different catalog ids display the same name. Two
  guidances are refused; replacing the only guidance is allowed.
- Picture Scroll fixed affix slots can be modified (replaced or cleared), and the
  slot **keeps its `0x4000` fixed marker** after replacement with an ordinary
  affix (while staying editable in the UI). Picture Scrolls may only carry graces,
  never set affixes: set IDs are refused on write, and final layout validation
  rejects a modified scroll that still contains a set. An anomalous pre-existing
  set slot can be replaced by a grace or pool affix or cleared so it can be
  removed. Fixed slots on weapons/armor/accessories/soul cores are unchanged.
- Fixed-set items upgraded to rarity 5 (orange) automatically get the native Set
  Bonus+ flag (`record +0x18` bit 19, mask `0x80000`) when the item has an ord 282
  fixed-set ID (`+0x154`, stored as `EquipmentItem.fixed_set_id` on 412 catalog
  items). The set's `effect_id` does not change; the game itself renders the set
  name with a `+` suffix and orange Set+ styling. The editor also shows the set
  name with `+` and paints that set row's combobox text and badge orange. Lowering
  below rarity 5 clears the flag; non-fixed-set items are not given it.
- **Edit Selected…** loads a preset back into the seven-slot editor. Renaming
  replaces the old name. Local preset storage is backward compatible.

### Favorites
- Each of the five pools has an independent **★ Favorite Affixes** panel.
- Choose any affix directly from this pool's picker (keyword search supported)
  and press **★ Favorite / Unfavorite Selected**. No slot staging is required.
- The shortcut for the current slot follows the slot you actually edit. Each
  pool persists separately in the local `user-library.json`.

### Workbench theme and rarity colours
- Three-column workbench on item pages: a left record browser card (about
  335-393 px), a central seven-slot card and a right stat/skill inspector, split
  in a controlled proportion instead of letting four filter dropdowns stretch
  the left pane to about 940 px while the editor got 455 px. Filters use a 2x2
  grid with Clear Filters in the record card header, and trees have vertical
  scrollbars and six rarity row colours (grey, gold-brown, blue, purple, green,
  orange) with plain game rarity names.
- Seven single-line slot rows (slot badge, expanding searchable dropdown, value
  box, one-line status excerpt) keep every slot in one natural-height column with
  no inner scrollbar; only the outer canvas scrolls vertically. Hovering or
  focusing a slot shows its full status note on the detail line above.
- Level, +Value and Rarity sit as three compact cards at the top of the inspector,
  next to Preview/Apply and Weapon Skills (Enhanced and Hell art dropdowns plus
  conversion buttons). At a 1366x768 client size all 7 slot rows, Level/+Value/
  Rarity and both skill dropdowns fit in the initial outer viewport without
  scrolling; the record browser shows about 9-11 complete rows. Long rules live
  behind the Detailed Notes dialog button.
- The favorite and preset panels remain in a fixed dock outside the scrolling
  canvas, showing the current item page's pool; Warehouse Cleanup and Codex hide
  that dock. Minimum window size is 1120 x 720, default window is 1440 x 960.
- Mouse-wheel ticks never change affix or preset Combobox values. Wheeling over
  a right-side slot scrolls the outer canvas while the affix stays unchanged.

### Full native catalogs
- Item catalog: **2,512** entries — **467** weapons, **698** armor pieces,
  **100** accessories and **96** soul cores. Every named item in the supported
  PC 3.1.1.0 tables is included; unnamed template rows are omitted.
- Equipment affix pools cover **1,511 / 1,511** native rollable effect IDs:
  **470** melee, **189** ranged, **796** armor, **390** accessory, **410**
  soul core.
- Grace/Set table: **103** entries (**36** graces + **67** sets), matching the
  sibling planner's `set-bonuses.json` identifiers.
- Picture-scroll affixes: **127** entries (**81** from native scroll weight
  columns + **46** observed non-grace special effects). The real save contained
  **97** valid picture scrolls across the 400-slot container.
- Current-save pages load only native data; the offline Codex searches all
  local pools, Graces/Sets and equipment names without network requests.

### Save rules and limits
- **Weapon-only skills:** ordinary R5 melee weapons can edit Enhanced Martial
  Arts only when DLC2 + Shura is unlocked; Hell weapons refuse them. Eligible
  ordinary weapons can convert to Hell (marker, Hell art, enhanced cleared),
  and Hell weapons can convert back to ordinary then receive enhanced arts.
  Every enhanced or Hell art must belong to the weapon's own family. Converting
  ordinary to Hell preserves existing affixes; converting back removes every
  occupied affix whose displayed name contains Hell/Hell Weapon wording (and
  clears the Hell art and marker), preserving ordinary affixes.
- **Picture Scrolls** can edit level (0..200, writing both level mirrors) and
  rarity (3..5, writing both rarity bytes), following the sibling generator's
  header patch. Seed, type, recommended level and transfer fields are kept.
  The new dedicated write button applies pending changes and runs the shared
  backup/encrypt/verify save pipeline; memory-only apply is retained.
- Displayed journey uses `raw progress tier - 1`: the real PC 3.1.1.0 save's
  raw tier **4** means **third playthrough**, not fourth. The +value cap from
  that progression tier remains **100**.
- DLC2 + Shura completion is unlocked by any valid orange (rarity 5) equipment,
  armor, accessory or picture scroll, including the independent scroll
  container. Unlocked caps: level **200**; rarity **5** for weapons, armor,
  accessories and scrolls; **4** for soul cores; +value tiers for raw progress
  1..5 are **5 / 15 / 30 / 100 / 120**. Unknown progression falls back to +120.
  Without the unlock, legacy caps remain (level 180, lower rarity/+ caps).
- Raising rarity by +1 opens only the newly unlocked highest empty slot; sparse
  holes and jumps of more than +1 do not open slots.
- Edits validate catalog membership, item-kind tags, one affix per category,
  fixed-slot protection and empty-slot gates. Fixed affixes on weapons, armor,
  accessories and soul cores are never overwritten; Picture Scroll fixed slots
  can be replaced while keeping their fixed marker (or cleared), and Picture
  Scrolls only carry graces, never sets. Affix
  metadata is otherwise preserved when the encoding is unverified.
- Always preview, then write explicitly. Writes require a backup and are
  refused while the game is running unless the title-screen acknowledgement is
  ticked. Dry run is available and enabled by default in the shipped config.

## Warehouse Cleanup (offline cleanup only)

The **Warehouse Cleanup** tab lists the real backpack (`0x270306`, 2500 ×
`0xF0`), storehouse (`0x18D9FA`, 4000 × `0xE8`) and independent picture-scroll
container. It provides location/category/rarity/keyword filters, multi-select,
protection details and **Quick Cleanup: Select inferior duplicates** (same
category, kind and name; best rarity/+value/level/star count is kept; protected
items are never auto-selected).

| Cleanup action | Allowed item classes |
|---|---|
| Dismantle | Weapons, Armor |
| Soul Forge | Weapons, Armor |
| Offer | Weapons, Armor, Accessories, Soul Cores, Picture Scrolls |
| Offer Soul Core (the soul-core-only in-game action) | Soul Cores only |
| Delete | All five classes |

**Important:** these buttons are offline slot cleanup. They restore the record
to a native empty slot (or clear the scroll type word) and recompute the user
checksum, but **do not grant in-game rewards**: no forge materials, soul-forge
materials, Amrita/items or Tokoyo Remnants. Reward settlement is not verified
and is deliberately not fabricated. Use the real in-game menus for rewards.
Locked, favorited, equipped or Onmyo-box items cause the whole batch to be
refused. Changes stay in memory until **Write Save**. Backpack/storehouse
transfer buttons are not implemented in this release.

## Installation and launch

- Requirements for running from source: Windows 10/11 x64 and **Python 3.10+**
  with Tkinter (standard library only at runtime).
- Run `python launch_editor.py` from the project directory.
- Read-only checks and edits are also available from the CLI; run
  `python launch_editor.py --help`.
- Build a single-file executable with PowerShell 7 (`pwsh`) or Windows
  PowerShell: `pwsh -NoProfile -File .\build.ps1`. Add `-Test` to run the test
  suite before packaging. PyInstaller is installed only into `.build-venv`.
- Built release artifacts are placed under `dist/`.

## Save locations and safety

- Default discovery looks under the local Koei Tecmo NIOH3 Steam save data.
  The editor works on decrypted copies of `SAVEDATA.BIN`; the real file is only
  overwritten by the explicit save path with backup protection.
- Exit the game, or return to its title screen and tick the confirmation box,
  before writing. Keep independent backups of important saves.
- Real-save verification for the new 1.3 features was performed on read-only
  memory copies. No new in-game load test has been performed for offline
  cleanup or hand-authored presets; review changes before writing.

## Verification summary

- `tests/test_user_library.py`: 19 tests (favorites, direct presets, blank-slot
  preservation, layout, rarity tags).
- `tests/test_preset_favorites_staging.py`: 11 tests (favorite-only preset
  intersections in all pools, live dialog refresh, staged-then-applied presets,
  multi-keyword AND in the favorite picker and preset slot inputs).
- `tests/test_scroll_special_affixes.py`: 6 tests (different insights and one
  guidance coexistence, duplicate insight name/ID refusal, multiple guidance
  refusal).
- `tests/test_scroll_fixed_and_setplus.py`: 10 tests (scroll fixed slot replace
  keeping fixed marker and clear, scroll grace-only/no-set enforcement and
  recovery, Set+ flag set/clear and bit preservation, non-fixed items unaffected,
  Set+ `+` name and orange widget styling and reset).
- `tests/test_setplus_repair_and_scroll_names.py`: 8 tests (one-click Set+ repair
  filtering/enumeration across bag/storehouse, grace-only exclusion and
  byte whitelist, real GUI repair confirm/cancel and idempotence, scroll
  template-name ladder, scroll-name alignment repair and GUI name updates).
- `tests/test_rarity.py`: 43 tests. `tests/test_inventory_cleanup.py`: 6 tests.
- `tests/test_changelog.py`: 10 tests, plus UI construction/layout suites.
- `tests/test_ui.py` (76 tests) and `tests/test_ui_outer_scroll.py` pass on Python 3.12.

## Version information

- Current version: **1.7.14**.
- Build metadata is generated into `_buildinfo.py`, `BUILD-INFO.json` and
  `BUILD-INFO.txt`; the footer reports commit, build time and runtime.
- For testing and learning only; no online game balance impact is intended.

## License and credits

See [LICENSE](LICENSE) and `THIRD_PARTY_NOTICES` where present. Nioh 3 is a
trademark of its respective owners. This is an unofficial fan-made tool.
