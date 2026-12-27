# Changelog (English)

[English](CHANGELOG.en.md) | [Chinese](CHANGELOG.md)

An English summary of user-visible releases. The Chinese changelog remains the
detailed historical record. Format follows Keep a Changelog and semantic
versioning.

> For testing and learning only. Do not use it to disrupt online game balance.

## [1.7.2] - 2026-12-27

### Workspace redesign: all seven affix slots visible at the default size
- After fixing the library dock at the bottom, the visible editor viewport was
  only 331 px. The header, save toolbar, footer and status bars were compacted
  without removing controls: header about 49 px, version info merged into the
  controls row, requirement and game status sharing one row, status and table
  detail sharing one row, title-screen acknowledgement shown only when the
  game is running, and a single-line disclaimer. At the default 941 px usable
  window height the editor viewport grew from 331 to 555 px while the fixed
  favorites/presets remain outside the scrolling canvas.
- Each affix slot keeps both lines (slot number + searchable combo; value entry
  + hint) with tighter control padding and no inter-row gap. The seven-row
  block is about 392 px high. At startup all seven slots are completely visible
  on Weapons, Armor, Accessories, Soul Cores and Picture Scrolls; Level,
  +Value and Weapon Skills remain reachable by scrolling the outer canvas.
- Removed the separate Soul Core explanatory row and folded its message into
  the existing slot search hint.
- Updated `tests/test_ui_outer_scroll.py` to require all seven full rows in the
  initial viewport, with the dock fixed while scrolling to Weapon Skills.
  Layout, dry-run notice, write notice, favorites/presets and mouse-wheel UI
  suites pass.

## [1.7.1] - 2026-12-27

### Favorites and presets fixed outside the scrolling editor area
- Moved the Favorite Affixes and Slot Presets panels into an app-level fixed
  library host below the outer scrolling canvas and above the bottom status
  bars. The five independent pools/scopes remain unchanged; selecting an item
  editing tab shows only that page's two panels.
- Warehouse Cleanup and Codex hide the fixed host and reclaim the full viewport
  (331 to 542 px in the measured default window); returning to an item editor
  restores it in the correct layout position.
- Only the main editor canvas scrolls. Scrolling from top through the seventh
  slot and down to Level/+Value/Weapon Skills never moves or hides the fixed
  panels. Right columns keep natural heights without inner vertical scrolling.
- Updated `test_ui_outer_scroll.py`; library UI (17), mouse wheel (3) and
  general layout (8) suites pass.

## [1.7.0] - 2026-12-27

### Natural-height editors inside one outer page scroll
- Removed the short internal vertical scroll viewport from the right editor
  columns on Weapons, Armor, Accessories, Soul Cores and Picture Scrolls.
  Their canvases now expand to the complete natural content height, so all
  seven affix slots and the Level, + Value, Rarity and Weapon Skills sections
  are fully laid out rather than clipped or hidden in a nested scroll box.
- The Notebook lives inside one outer main canvas that follows the selected
  page's natural height. Its scrollbar and mouse wheel scroll the whole page;
  switching tabs starts at the top, and content growth never resets the scroll.
  Tree/list widgets keep row scrolling and ComboBox wheel events never change
  values.
- Default window enlarged from 1280×900 to 1440×960 (minimum 1120×720). The
  initial outer viewport fully shows all seven weapon affix slots, with the
  lower Level, + Value and Weapon Skills controls reachable by outer scrolling.
- Long rule notes in Weapon/Armor and Accessory editors moved into a
  `Detailed Notes…` dialog button so they no longer push edit controls far
  below the slots.
- Added `tests/test_ui_outer_scroll.py` (2 tests) and updated wheel tests.

## [1.6.5] - 2026-12-27

### Fix frozen one-file exe smoke test exiting -1 under restricted TEMP
- The packaged exe needs a writable `%TEMP%` to create its PyInstaller
  `_MEI` extraction directory. In the restricted PowerShell/tool environment
  the smoke launch exited silently with -1 while building and icon checks
  succeeded; the same exe works with a project-local TEMP.
- `build.ps1` now sets TEMP/TMP to a freshly cleaned `build/smoke-tmp` only
  for the smoke child process and restores both variables in `finally`.
  Application code, release output, save handling and normal runtime are
  unchanged.
- Re-ran the normal build command without environment overrides: exit code 0,
  smoke passed, payload/exe/icon/zip all generated.

## [1.6.4] - 2026-12-27

### Fix external crypto helper scratch directory under Python subprocesses
- Root cause: `SaveCrypto.transform` placed the reference helper's working
  directory in the system `%TEMP%`. In the restricted Python-subprocess
  environment the exe started, printed `Success!` and exited 0, but never
  produced `output.bin`; 72 encrypted-fixture tests failed during setup.
- Fix: use the git-ignored project `tmp/` directory as the private scratch
  parent when writable, falling back to system temp otherwise. Every transform
  uses a unique `TemporaryDirectory`, copies only its input and cleans up on
  exit. A real-save temporary copy now completes decrypt, encrypt and decrypt
  with byte-identical plaintext.
- Product behavior is unchanged: confirmed Write Save backs up then overwrites
  the selected main `SAVEDATA.BIN`; dry-run/testing never overwrites it and
  tests use only their own temporary files.
- Re-ran all formerly failing groups: CLI 73, Commit 9, savefile 46, restore
  19 and inspect/report 14 tests, all passing (161 tests total across groups).

## [1.6.3] - 2026-12-27

### Final full-regression audit fixes
- Restored the empty `(Empty)` first option in complete accessory and
  soul-core per-slot dropdown lists after a keyword is cleared. All 19 tests
  in the per-slot search suite pass.
- Updated legacy UI assertions to the new rarity presentation: plain rarity
  name plus row-colour tag instead of a parenthesized colour suffix.
- Fixed two legacy UI mocks that used autospec on tkinter messagebox functions,
  which is incompatible with the current Python 3.12 runtime. All 76 legacy UI
  tests pass.
- Full run: 1579 tests. Ten genuine regressions identified and fixed. The
  remaining errors are environment-level failures of the bundled reference
  crypto executable when launched from Python subprocesses for synthetic save
  encryption, concentrated in CLI preparation and existing encrypted
  commit/backup/restore integration tests; they are not masked as passing.

## [1.6.2] - 2026-12-27

### Correction: Hell affixes are identified by displayed name
- User clarification: a Hell weapon affix means any affix whose displayed name
  contains the Hell-related wording, including the native `(Hell Weapon)`
  pool entries and ordinary/suffix `(Hell)` variants, not simply "slot 1".
- Extracted 26 such effect IDs from the installed melee/ranged affix catalogs.
- Ordinary to Hell no longer requires or forces replacing slot 1 with a Hell
  affix. It writes only the Hell marker and selected Hell art and clears the
  enhanced art, preserving all existing weapon affixes and their slots.
- Hell to ordinary clears every occupied affix slot whose effect ID is in the
  name-derived set (fixed Hell-named entries included), while all ordinary
  affixes keep their slots, values and metadata. It also clears the Hell art
  and marker. Enhanced art can be set in the same atomic request.
- Removed the forced Hell-affix selector. Regression tests cover mixed
  ordinary, Hell-pool and fixed Hell-named affixes; all 6 engine tests pass.

## [1.6.1] - 2026-12-27

### Strict same-family weapon arts and Hell affix add/remove
- Both Enhanced Martial Arts and Hell arts are strictly restricted to the
  current weapon's family. The UI lists only that family and the engine
  rejects valid IDs belonging to another family.
- Added the exact 14 native Hell-pool weapon affixes extracted from effect
  flags. Ordinary to Hell conversion now requires choosing one: slot 1 is
  replaced by that Hell affix (ID, default value, category metadata), the
  Hell marker and chosen Hell art are written, and the enhanced art is cleared.
- Hell to ordinary now clears slot 1 (the Hell weapon affix) in addition to
  clearing the Hell marker and Hell art. Remaining ordinary affixes are kept.
  Changing only Hell affix/art preserves Hell state; converting back may also
  set an Enhanced art in the same atomic request.
- Expanded weapon skill tests cover same-family rejection for both art types,
  required Hell affix, slot-1 write/readback, preservation while changing
  Hell art, slot-1 emptiness after conversion and simultaneous enhanced setup.
  The real save was inspected read-only and not modified.

## [1.6.0] - 2026-12-27

### Weapon-only Enhanced Martial Arts, Hell arts and Hell conversion
- Added `data/weapon_skills.json` extracted from the installed game tables and
  localization: 353 legal Enhanced arts, 43 Hell arts, and 467 weapon records
  with mode, weapon family and native Hell eligibility. Derived map_0x38 arts
  are excluded.
- Enhanced Martial Arts (`record +0x12`) can be set, changed or cleared only
  on ordinary (non-Hell) rarity-5 melee weapons and only after DLC2 + Shura
  progression is unlocked. The art must belong to that weapon's family.
- Ordinary to Hell conversion is limited to weapons with native item bit
  0xB0 bit 0x02 eligibility. It requires a Hell art from the same family and
  writes marker `+0x1A bit 0x10`, skill at `+0x10`, and forces `+0x12 = 0`.
  Hell conversion and Hell-art changes are not gated by DLC2 progression.
- Hell to ordinary clears the marker and `+0x10`; Enhanced Martial Arts can
  then be applied, including in the same atomic request. Other weapon bytes
  are preserved and the user checksum is recomputed.
- The Weapons page has a Weapon Skills card for these operations. Edits go to
  the shared in-memory copy and persist through the normal Write Save flow.
- Added `tests/test_weapon_skills.py` (6 tests). Read-only audit of the real
  save found 178 ordinary R5 weapons with enhanced arts and 42 Hell R4 weapons
  with Hell arts; the real save was not modified.

## [1.5.0] - 2026-12-27

### Picture-scroll level and rarity editing, including save writing
- Added scroll header edits following Nioh3-Scroll-Generator's local header
  patch and PC 3.x workshop bounds. Level writes both `+0x06` and its `+0x08`
  mirror (range 0..200). Rarity writes both `+0x30` and `+0x31` (native scroll
  domain 3 / 4 / 5). Seed, record type/playthrough, recommended level bytes,
  challenge/transfer fields and all affix bytes stay unchanged.
- The engine checks the stored level and rarity mirrors before editing and
  verifies byte-for-byte afterward; inconsistent mirrors fail closed.
- The Picture Scrolls tab now has Level and Rarity fields. Changing rarity
  refreshes writable empty-slot state immediately, so an R4 to R5 upgrade and
  filling the newly opened highest empty slot can be applied together.
- Memory edits remain and now recompute the user checksum. **Apply Scroll
  Changes to Memory** is memory-only; the new **Write Save (with scroll
  changes)…** button applies pending scroll edits and invokes the shared save
  writer (confirmation, rolling backup, encryption, verification and reopen).
  The global Write Save button can also persist the in-memory edits.
- Added `tests/test_scroll_header.py`. Read-only audit of the real save found
  97 scrolls with valid level mirrors and matching rarity pairs (3,3) or (4,4).
  No real save was written.

## [1.4.1] - 2026-12-27

### Fix: mouse wheel no longer edits Combobox values
- Problem: the native Windows ttk Combobox class binding changed the selected
  value on wheel ticks even with the dropdown closed. A stray wheel over an
  affix slot or a preset dialog slot could silently choose another affix.
- Fix: `theme.install_theme` now binds `TCombobox` mouse-wheel events to
  `break`, suppressing value changes at class-binding time. Existing per-widget
  handlers still scroll the right-side editor canvas when the pointer is over
  a slot combo; preset dialog combos simply ignore the wheel.
- Added `tests/test_mouse_wheel.py` (3 tests): right-side slot keeps its value
  while the editor scrolls, and preset-dialog slots stay unchanged across
  repeated wheel events in both directions.

## [1.4.0] - 2026-12-27

### Simplified Chinese / English interface switch
- Added always-visible **Chinese / EN** buttons at the top-right of the title area.
  Clicking one relabels the interface immediately without restarting, altering
  save bytes or changing stable internal filter/action values.
- The preference is stored in `ui-prefs.json` under the local user state root
  and restored on the next launch.
- New `i18n.py` presentation layer translates static labels/buttons, dynamic
  StringVar-backed status text through shadow variables and Tcl traces, notebook
  tab titles and Treeview headings. English vocabulary covers the top toolbar,
  all five editor pages, favorite pickers, slot presets and the seven-slot
  preset dialog, Warehouse Cleanup actions/warnings and the Offline Codex.
- Main interface terms: Weapons, Armor, Accessories, Soul Cores, Picture
  Scrolls, Warehouse Cleanup, Codex, Favorite Affixes, Slot Presets, Dismantle,
  Soul Forge, Offer, Offer Soul Core, Delete, Load Save, Apply Changes and
  Write Save.
- Game-data proper names and some older long-form notes may remain Chinese;
  switching language is display-only.

### English documentation
- `README.md` is now a fully English guide without mixed Chinese prose, and
  `CHANGELOG.en.md` is a fully English changelog. Both use the same terms as
  the English interface and are linked from the Chinese documentation.
- Regression tests cover live UI switching, persistence, restoration to
  Chinese, and absence of Chinese characters from the English documents.

## [1.3.1] - 2026-12-27

### Pool-authored slot presets
- Presets can be built directly from affix pools without loading a save or
  selecting a template item. **＋ New Preset…** opens seven slots per scope:
  type to filter, pick an entry with its `[0x…]` id or leave it unset.
- Scope selection for armor covers Head, Chest, Arms, Legs and Feet without an
  armor target. Weapons, accessories, soul cores and scrolls use their own
  pools. Nine scopes remain isolated; the local storage format is unchanged.
- Blank preset slots emit no edit: applying preserves the target's existing
  affix, value and metadata in those slots. Fixed targets are skipped and slot
  numbers never shift. Incompatible target kind tags still reject the batch.
- **Edit Selected…** reopens a saved preset; renaming does not leave the old
  name behind.

### Rarity colours instead of colour-word suffixes
- Weapons, armor, accessories, soul cores and picture scrolls now colour the
  entire row by rarity with the same palette as Warehouse Cleanup: grey,
  gold-brown, blue, purple, green, orange.
- Rarity text contains only the game rarity name (for example `Mythic`), with
  no parenthesized colour words. Colours are display-only.
- `rarity_label()` returns the unchanged rarity name; shared theme helpers
  attach foreground tags.

### Verification
- Library/favorites/preset UI tests: 17 passing; rarity suite: 43 passing.
- Real saves are still not written by tests; release notes describe only
  read-only memory-copy verification.

## [1.3.0] - 2026-12-27

### Modern theme
- Unified light Apple-Pro style ttk theme: neutral surfaces, white cards,
  Microsoft YaHei UI typography, blue accents, rounded spacing, hover/focus
  feedback and semantic danger colours. Existing widget behaviour is kept.

### Warehouse Cleanup
- New tab decodes PC 3.x backpack, storehouse and scroll containers with
  filters, multi-select and quick duplicate selection. Protected locked,
  favorited, equipped or Onmyo-box records are never auto-selected and cause
  destructive batches to be refused.
- Actions: Dismantle and Soul Forge for weapons/armor; Offer for weapons,
  armor, accessories, soul cores and scrolls; Offer Soul Core for soul cores;
  Delete for all five classes.
- **Limitation:** offline cleanup removes records to native empty slots only.
  It does not settle forge materials, soul-forge materials, offering rewards or
  Tokoyo Remnants. No backpack/storehouse transfer action is added.

### Offline Codex
- Local search over every affix pool, 103 Grace/Set names and equipment items;
  no network access.

### Favorites usability
- Direct pool picker with keyword narrowing, explicit favorite/unfavorite
  confirmation and picker reset; current-slot shortcut follows the edited slot.
- Favorites and presets were moved to a full-width dock beneath the main editor
  in commit for the layout fix; no more narrow right-column squeeze.

## [1.2.0] - 2026-12-26

### Catalogs and progression
- Corrected journey display: raw progress tier 4 means third playthrough, not
  fourth. +value cap 100 from that tier retained.
- Full native item catalog: 2,512 entries. Native rollable equipment effects:
  1,511/1,511 covered. Grace/Set table: 103 entries (36 graces + 67 sets).
- New picture-scroll container tab and catalog: 127 affixes (81 native
  rollable + 46 observed special non-grace effects); 97 valid scrolls found in
  the real save. Scroll affix replacement only; no generation or reroll.
- Five independent favorite pools with direct picker later refined in 1.3.1.
- Nine independent preset scopes (weapon, accessory, soul core, scroll and five
  armor parts), initially authored from the selected item's first N slots.
- Raising rarity by +1 opens only the newly unlocked highest empty slot.

## [1.1.0] - 2026-12-26

### Progression-aware limits
- Any valid orange equipment record unlocks DLC2 + Shura caps: level 200,
  rarity 5 for weapons/armor/accessories/scrolls and 4 for soul cores.
- +value follows raw progression tiers 1..5: 5 / 15 / 30 / 100 / 120; unknown
  tier falls back to +120. Legacy saves keep prior caps.
- Engine planning, GUI defaults and CLI creation share dynamic limits.

## Earlier history

- 1.0.x established the Tkinter editor, backup/restore workflow, encrypted save
  handling, equipment/accessory/soul-core affix editing, level, +value, rarity
  and kind-swap support. See `CHANGELOG.md` for full Chinese historical detail.

## Version information

- Current version: 1.7.2. Build metadata is generated at packaging time.
- For testing and learning only; no online balance disruption is intended.
