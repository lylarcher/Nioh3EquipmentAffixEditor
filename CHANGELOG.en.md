# Changelog (English)

[English](CHANGELOG.en.md) | [Chinese](CHANGELOG.md)

An English summary of user-visible releases. The Chinese changelog remains the
detailed historical record. Format follows Keep a Changelog and semantic
versioning.

> For testing and learning only. Do not use it to disrupt online game balance.

## [1.7.14] - 2027-01-01

### New one-click button to align Picture Scroll quality names with rarity
- Added a second bottom-bar button labeled `Align Scroll Quality Names` next to
  the Set+ repair button. It targets scrolls whose rarity was raised by older
  versions while their template name stayed at the old quality. It read-scans
  the dedicated Picture Scroll container and finds non-Calamity scrolls whose
  `record +0x00` template id does not match a fixed rarity-to-name mapping:
  - Rarity 3 -> Shogun-tier suffix template `0x516D`
  - Rarity 4 -> Enlightened/Dun-Wu-tier suffix template `0xE604`
  - Rarity 5 -> Nioh suffix template `0xDD82`
- Scrolls already matching their rarity are skipped. **Calamity template
  `0xD523` is never changed**, whatever its rarity: it keeps its own Calamity
  name/template, and ordinary scrolls never become Calamity.
- Engine APIs `scrolls.plan_scroll_name_repairs` / `apply_scroll_name_repairs`
  (and `target_scroll_type_for_rarity`) write only the two template-id bytes at
  `+0x00..+0x01` of each selected scroll record; `+0x02`, rarity, level, seed and
  all affix slots remain byte-identical. User checksum is recomputed, a strict
  byte-range whitelist check verifies nothing else changed, and a post-check
  confirms every non-Calamity scroll now matches its rarity.
- UI flow: confirmation dialog shows the mapping table, total mismatch count
  and first 15 previews (old name -> new name). On confirm it updates the
  **memory copy**, refreshes the scroll list and detail name immediately, and
  reminds the user to use **Write Save** to persist with automatic backup.
  Cancel or zero targets leaves memory unchanged; repeated runs are idempotent.

### Rarity-up rename and one-click repair now share the same fixed mapping
- Replaces 1.7.13's relative one-step ladder on rarity increase with the same
  absolute `rarity -> template` table above (`target_scroll_type_for_rarity` /
  `scroll_type_name_after_rarity`). Raising a template-3 scroll to R5 now maps
  directly to the R5 name template `0xDD82` regardless of starting template
  (and the canonical `0xE604` R4 -> R5 case gives the template-3 to template-4
  transition requested by the user). Downgrades, level-only edits and
  Calamity `0xD523` behave as before. Future upgrades and one-click repair now
  produce identical names for the same rarity.
- Tests: `tests/test_setplus_repair_and_scroll_names.py` expanded to **8 tests**
  (engine selective repair over 6 mixed scrolls with byte-whitelist proof and
  idempotence, GUI confirm/cancel/no-op behavior and list-name updates).
  Read-only in-memory simulation on the real save (50 scrolls: 34 natural R4
  category-3 templates, 15 R4 Calamity templates, 1 old-version R5 still named
  as category 3) selected exactly that 1 mismatched scroll for repair, left all
  49 R4 scrolls byte-untouched and reported zero remaining mismatches after.

## [1.7.13] - 2027-01-01

### New one-click "Fix Missing Orange Set+" button
- Items upgraded to rarity 5 by older versions could end up with a set affix at
  rarity 5 but without the Set+ (`+` name suffix) flag. A new bottom-bar button
  labeled `Fix Missing Orange Set+` (Chinese UI label meaning "one-click fill
  missing orange set-plus") scans the whole save in one click: on PC 3.x saves
  it scans both the 2500-slot backpack
  container (including equipped items stored there) and the 4000-slot storehouse
  container; on non-standard layouts it falls back to the main item array.
- A record qualifies only when all four hold: item category is weapon, armor or
  accessory; `rarity == 5`; an occupied slot carries a **set bonus** affix
  (`grace_db` category family set — samurai set, ninja set or generic set, never
  grace); and `record +0x18` bit 19
  (`0x80000`) is not yet set. **Graces are never touched:** items carrying only
  graces or upper graces are never selected, and no grace affix is ever converted
  into a set or given the flag. Items already having `0x80000` are skipped
  (idempotent).
- Engine APIs `editor.plan_setplus_repairs` / `apply_setplus_repairs` (and
  `SetPlusRepair` plans) OR only bit 19 into `record +0x18` and recompute the user
  checksum. A strict byte-range whitelist check aborts if any byte outside the
  touched records' `+0x18..+0x1B` flag word and the checksum field changed; empty
  plans return the input bytes unchanged.
- Click flow: previews total count, per-big counts and the first 12 entries
  (`set name -> set name+`), asks confirmation, writes into the **memory copy**
  and immediately refreshes equipment, accessory and cleanup views so the set
  row shows `name+` in orange. Disk write remains a separate explicit
  **Write Save** action with automatic backup. Cancelling or having zero targets
  never mutates memory.

### Picture Scroll names now update on rarity increase
- In-game scroll names come from the item template id at **`record +0x00` (u16)**,
  matching the sibling generator's `CATEGORY_TO_TYPE` / title lookup. Verified
  directly against the installed PC 3.1.1 `archive_17` zh-CN text bundles
  (the exact five scroll template item ids with `+0x182 == 18`):
  - `0x1E82` = base template (no difficulty suffix, category 1)
  - `0x516D` = Shogun difficulty suffix (category 2)
  - `0xE604` = Enlightened difficulty suffix (category 3; the Chinese name the
    user refers to by its "Enlightenment / Dun Wu" tier suffix)
  - `0xDD82` = Nioh difficulty suffix (category 4)
  - `0xD523` = Calamity / War Realm suffix (category 5 Calamity)
- `scrolls.SCROLL_TYPE_NAMES`, `scroll_type_name` and
  `scroll_type_name_after_rarity` back a new step in `apply_scroll_header_edits`:
  when **rarity increases**, the `+0x00` template id advances along the
  non-calamity ladder `0x1E82 -> 0x516D -> 0xE604 -> 0xDD82` by the number of
  rarity steps gained, capped at `0xDD82` (the Nioh-named tier). For example an
  `0xE604` (category-3 / Dun Wu name) scroll raised to rarity 5 becomes `0xDD82`
  (category-4 / Nioh name) — matching the user's requested example.
- Ordinary scrolls never turn into the Calamity template `0xD523` (which has its
  own mode/grace pool flags); an existing `0xD523` Calamity scroll keeps `0xD523`
  on upgrade. Downgrades and level-only edits leave the template id unchanged.
  Only bytes `+0x00..+0x01` are written for the template; `+0x02` is untouched
  (same as the sibling `patch_local_scroll_header`). Grace migration and the
  graces-only/no-set rule still apply alongside it.
- Scroll UI: the left list's hex "type" column is now a **Name** column showing
  the localized template name, and the detail line shows the full name and id.
  Entering a higher rarity previews `old name -> new name` before applying, and
  the list/detail refresh to the new name after applying.
- Added `tests/test_setplus_repair_and_scroll_names.py` (6 tests) and updated
  `tests/test_scroll_header.py` header-diff expectations for the template word
  changing on rarity increases only. Read-only in-memory simulation on the real
  save found the 28 legacy missing-flag R5 set armor pieces, repaired all 28 in
  memory (zero grace-only items flagged, zero remaining on a second plan pass),
  and renamed an R4 category-3 scroll to `0xDD82` on upgrade to R5 with grace
  migration intact.

## [1.7.12] - 2026-12-31

### Correction: scroll fixed slots keep their fixed marker; scrolls only carry graces, never sets
- **Fixed marker retained on edit:** a Picture Scroll fixed slot can still be
  replaced or cleared, but replacing it with an ordinary affix now **keeps the
  `0x4000` fixed marker** (reversing 1.7.11's marker clearing). The metadata keeps
  `0x4000`, sets ordinary role bits to 0 and leaves the standalone star bit clear
  (matching native fixed star-affix metadata in real saves), while updating the
  category code. After reloading, the slot still satisfies `slot_is_fixed` and
  remains editable in the UI (badge note now states the fixed marker is kept).
- **Scrolls only carry graces, never set affixes:** a read-only audit
  of the real save's 97 scrolls found 45 grace/upper-grace affixes and zero sets.
  The planner now hard-enforces this:
  - Writing any set-affix ID is refused (`_normalize` / `plan_scroll_edits`) with
    an explicit message that scrolls only allow graces and never set affixes.
  - Final layout validation rejects any modified scroll that would still contain
    a set affix in any slot (even an untouched pre-existing one), reporting the
    slot and set name.
  - No set appears in any scroll combo choices: grace/special slots list only
    empty + `grace_db.labels()` (only the 36 graces/upper graces) + scroll pool
    labels; scroll presets continue to draw only from `scroll_affixes.json`.
  - An anomalous pre-existing set affix on a scroll is no longer trapped in a
    locked slot: the user may replace it with a grace, a normal scroll affix, or
    clear it. Replacing a set with a grace writes the Grace role bits (`0x02`)
    and retains `0x4000` if the slot was fixed.
  - Raising scroll rarity (`apply_scroll_header_edits`) also refuses to upgrade
    while a set affix is still present (in the UI, same-apply replacements run
    first, so replacing/removing it in the same click succeeds before the grace
    migration). Presets no longer skip scroll set slots on apply.
- Only Picture Scroll behavior changed; 1.7.11's equipment Set Bonus+ behavior on
  rarity 5 remains unchanged.
- Tests: `tests/test_scroll_fixed_and_setplus.py` expanded to 10 tests covering
  marker retention (including star targets), set-target refusal, final-layout
  refusal, header-upgrade refusal, set-to-grace/clear recovery, and real Tk
  dropdown/set-removal/preset assertions; `tests/test_user_library.py` updated to
  assert fixed-marker retention on replacement.

## [1.7.11] - 2026-12-31

### Picture Scroll fixed affix slots are now editable
- A scroll slot whose stored metadata carries the `0x4000` fixed marker (or a fixed
  catalog flag) is no longer locked on Picture Scrolls. The user can replace it
  with an affix from the scroll pool or clear it with the empty option. This
  exception is limited to Picture Scrolls: fixed affixes on weapons, armor,
  accessories and soul cores stay locked as before.
- `scrolls.plan_scroll_edits` drops the fixed-slot refusal. Replacing a formerly
  fixed slot with an ordinary affix updates the category code and star marker and
  also clears the `0x4000` fixed bit and the slot role bits (`0x03`), so the new
  affix is not re-detected as fixed after reloading. Clearing normalizes the slot
  metadata to 0. Set-affix locking (only auto-migrated on rarity up) and empty-slot
  unlock rules are unchanged.
- Scroll UI slots for fixed affixes are enabled and show an editable hint; scroll
  presets no longer skip formerly fixed slots when saving from or applying to a
  scroll (only set and locked-empty slots are skipped).

### Fixed-set gear upgraded to rarity 5 (orange) automatically gains Set Bonus+
- Native mechanism (verified against the installed PC 3.1.1 `archive_03` data and
  the sibling reverse-engineering reference): Set Bonus+ is **not** a separate
  effect id. It is bit 19 (`0x80000`, `SET_BONUS_PLUS_FLAG`) of the u32 at
  `record +0x18`. Native R4→R5 Purification/Conversion and Crucible upgrades set
  it when `rarity == 5` and the item table field `ord 282 +0x154` (`set_id` /
  `fixed_set_id`) is nonzero. The game UI then appends `+` to the set name and
  renders the Set+ line with orange styling while keeping the same set effect id.
- `EquipmentItem` gained `fixed_set_id`, populated into `data/equipment_items.json`
  from a read-only decode of the installed `ord 282` item table (3785 rows, 416-byte
  stride, PC 3.1.1 SHA-256 verified): 412 named items in the bundled catalog carry
  a fixed-set ID (including the fixed-set accessories that also use `+0x154`).
  `tools/build_equipment_db.py` preserves this field if re-run from the workbook.
- `apply_rarity_edits` now updates bit 19 on rarity changes:
  raising a fixed-set item (`fixed_set_id != 0`) to rarity 5 sets `0x80000` while
  preserving every other flag bit in `record +0x18` and keeping the set
  `effect_id` unchanged (set/grace auto-migration into the newly added slot still
  runs as before). Lowering below rarity 5 clears bit 19 if present, and
  non-fixed-set items or ordinary graces never get this invalid flag.
- Editor display: `EquipmentView` and `AccessoryView` expose `set_bonus_plus` and
  `fixed_set_id`; `describe_grace_with_plus` renders a Set+ piece's set name with
  a `+` suffix (including the item list's grace/set column). Set+ set rows render
  their combobox text in orange (`SetPlus.TCombobox`, also mapped to orange in
  the disabled state) and an orange bold badge via `SetPlusBadge.TLabel`.
  Selecting non-Set+ rows restores the default style.
  The rarity confirmation dialog mentions the new Set+ flag for eligible items.

### Tests and read-only real-save audit
- Added `tests/test_scroll_fixed_and_setplus.py` (7 tests): name formatting only
  adds `+` to sets; engine R4→R5 Set+ flagging with other flag bits preserved and
  unchanged set id; flagging with or without `grace_db` and clearing on downgrade;
  non-fixed items and soul cores unaffected; real Tk scroll fixed-slot replacement
  and clearing; real GUI rarity upgrade rendering `+` name, orange combobox style
  and `Set+` badge, and style reset on switching records; accessories already
  carrying Set+ display with `+` and orange.
- Updated `tests/test_user_library.py` fixed-scroll test from refusal to replace/
  clear success with the fixed marker cleared.
- Read-only in-memory simulation on the real save (real save file never written):
  20 sampled R4 fixed-set pieces all gained Set+ on upgrade to R5 with their
  native set affix preserved, and a real scroll with a fixed slot accepted a
  normal-affix replacement with the fixed status removed.

## [1.7.10] - 2026-12-27

### Space-separated AND keywords for the favorite picker and preset slot inputs
- Both UI inputs now match like the per-slot search boxes on the right:
  whitespace (ASCII or full-width) splits the query into tokens and every token
  must hit the same entry. Token order does not matter; this is AND, not OR.
  For example, a query meaning "star" plus "recovery" lists only entries
  containing both words, and reversing the two words gives the same set.
  Blank or whitespace-only input still means no filter.
- `FavoritePanel._on_pick_typed` uses the shared
  `affixdb.text_matches_all_keywords`; the fallback unique resolution when
  clicking Favorite/Unfavorite also honors AND, so a unique phrase such as an
  id plus a name word can be favorited directly without copying the full label.
- `PresetEditorDialog._filter_slot` filters each independent slot dropdown with
  the same AND helper and states "space-separated token AND" in its match hint.
  `PresetEditorDialog._resolve` accepts a unique multi-keyword query when
  saving; zero or multiple matches are still rejected with a request to pick a
  concrete `[0x...]` entry.
- Restored the missing `_normalize_slot` focus-out handler already referenced
  by the preset dialog: a uniquely resolved multi-keyword query is replaced by
  its canonical `[0x...]` option on leaving the field; ambiguous or unmatched
  text is kept unchanged for further editing.
- Added reusable `keyword_tokens` / `text_matches_all_keywords` in
  `affixdb.py`; the existing `AffixDb.search` behavior on the right is unchanged.

### Scroll rules for the Deep Insight and Guidance affix families
- `scrolls.plan_scroll_edits` now explicitly recognises these two groups by
  displayed name (after stripping a leading star marker): names ending in the
  Deep Insight suffix, and names beginning with the Guidance prefix and ending
  in its Guidance suffix. Both live in the workbook's catch-all Other category;
  they receive dedicated rules instead of merely relying on that exemption.
- Multiple **different** insights may coexist in one scroll (for example the
  insight entries at ids 0x23e8, 0x2b06, 0x3097, 0xa146 and 0xdff0). Repeating
  the same insight name is refused; this is name-level deduplication, so two
  different catalog ids that display the same name (for example 0x3097 and
  0xae5a, which both display as a starred Technique Insight) count as
  duplicates. The refusal reports both slots and leaves memory unchanged.
- At most one guidance affix may be carried by a scroll, and it may coexist
  with several different insights. Two different guidances are refused.
  Replacing the sole guidance with another guidance remains allowed.
- Read-only audit of the real save supports the rule: none of the 79 scrolls
  carrying a guidance had more than one; 8 had both guidance and insight, and
  up to 2 distinct insights appeared together. The rules apply to manual scroll
  edits, preset staging/application and later edits after reloading; other
  categories and ordinary scroll entries are unchanged.
- Added `tests/test_scroll_special_affixes.py` (6 tests) and expanded
  `tests/test_preset_favorites_staging.py` to 11 tests covering multi-keyword
  AND behavior in both UI inputs (order/full-width space/no match/unique
  resolution) and all scroll coexist/duplicate/refusal paths.

## [1.7.9] - 2026-12-27

### Favorite-only now also filters the preset editor (intersection, not union)
- With “Only select from this pool's favorites” checked, each preset-authoring
  option must be both legal for the preset scope and favorited in that pool.
  For armor this is the intersection of the body-part candidate set and the
  armor favorites: a legal but unfavorited head affix is hidden, and a
  favorited body-only affix never appears in the head/arms scopes.
- Weapons use the combined melee/ranged presets intersected with Weapon
  favorites; head/chest/arms/legs/feet each intersect Armor favorites with
  their legal part candidates; Accessories, Soul Cores and Picture Scrolls
  intersect their own pool entries with their own favorites. Fixed entries are
  never offered even if favorited.
- Favorite toggles, favorite changes/removal/clear now refresh an already-open
  preset dialog. Valid selected slots stay; entries that no longer fit the
  filter are cleared with their slot numbers listed in the hint. The hint
  states the active favorite-only constraint and count; unchecking restores
  the full legal scope candidates.

### Applying a preset only fills the slot widgets until Apply Changes is clicked
- “Apply to Current Item” on Weapons/armor, Accessories, Scrolls and Soul
  Cores now stages the preset's affixes into the target slot controls (combo
  labels, nominal values and control states) only. It does not mutate the
  in-memory save bytes, refresh records from them, or write any file.
- The user must explicitly click Apply Changes afterward to commit the staged
  edits to memory; Write Save remains a separate final step.
- Existing mapping rules are retained: same slot numbers without shifting,
  unconfigured slots keep their original affixes/values/metadata, fixed and
  set slots (plus locked empty slots) are skipped. Users may continue editing
  staged values/affixes before applying.
- Each entry is fully validated with its engine planner first, atomically:
  invalid whole presets stage nothing.
- Fixed an exposed accessory preset bug: `AccessoryView.fixed_slots()` now
  accepts optional `grace_db` and forwards it to `slot_is_fixed`, matching the
  equipment view and grace-aware skip logic.
- Status/panel text now says the preset was filled into the slot controls and
  is pending Apply Changes, not that memory was changed.
- Added `tests/test_preset_favorites_staging.py` (9 tests) covering favorites
  intersections for all pools, live refresh/clearing, and four real-GUI staged
  then applied flows; updated the existing armor preset test in
  `test_user_library.py`.

## [1.7.8] - 2026-12-27

### Armor presets are limited to affixes available on the selected body part
- Problem: the preset editor already exposed five armor scopes (head, chest,
  arms, legs, feet), but its candidate provider returned the entire ordinary
  armor pool for every scope, so a head preset could choose body-only or
  legs-only affixes.
- `EquipmentTab._preset_entries_for_scope` now selects a representative armor
  item for each `armor_head/body/arms/legs/feet` scope via
  `ARMOR_SCOPE_BY_SMALL` and filters the non-fixed pool with the same
  `equipment_affix_allowed` predicate used by normal editing and preset
  application. Unknown scopes return no candidates (fail closed).
- Current non-fixed candidate counts: head 264, chest 212, arms 317, legs 178,
  feet 192 (previously all five scopes incorrectly exposed the same roughly
  705 armor entries). Multi-part affixes appear in each compatible part's
  list; single-part affixes never leak into another part's scope.
- The preset editor hint now states that only affixes available on that armor
  part are listed. A hand-typed name/id outside the scope cannot be saved.
- Legacy wrong-part presets are not silently deleted or rewritten. Editing
  shows out-of-scope slots as not belonging to the preset pool and saving
  unchanged is refused until cleared/changed. Applying one to an incompatible
  target is still rejected atomically by the existing engine rule (no bytes
  changed).
- Weapon presets still use the combined melee/ranged pool; accessory, scroll
  and soul scopes, the preset storage format and slot-preservation semantics
  are unchanged.
- Added two tests in `test_user_library.py`: exact per-part candidate sets,
  UI save of a body-only affix accepted for chest and rejected for head; plus
  refusal of a legacy wrong-part preset with completely unchanged memory.

## [1.7.7] - 2026-12-27

### Handle historical six-slot rarity-4 records: R4 -> R5 moves the special to slot 7
- Raised by the user: some records at rarity 4 already occupy six slots
  (a historical extra). On rarity 4 -> 5 the newly added slot is the seventh
  array slot, not always the sixth. v1.7.6's fixed target-native-stage rule
  missed this case; destination calculation is now based on the actual layout.
- Added `rarity_upgrade_destination`: target native last-slot index, plus one
  when the actual highest occupied index already exceeds the old rarity's
  native last slot. For R4 -> R5: five occupied slots go to slot 6 (index 5);
  six occupied slots go to slot 7 (index 6). The same rule handles analogous
  historical extras at lower rarities. A record already occupying all seven
  slots has nowhere to migrate and is refused without overwriting anything.
- `vacated_grace_slot_index` now follows the actual trailing occupied slot:
  when it is still a catalogued grace/set and the slot immediately before it
  is empty with a full earlier prefix, that preceding source slot is writable
  again. Normal five-slot upgrade -> special at 6, old slot 5 editable;
  historical six-slot upgrade -> special at 7, old slot 6 editable. Engine
  gates and Weapons/Armor, Accessory and Picture Scroll GUI share this check;
  it also works after reloading the save.
- Pre-upgrade GUI reservation uses the same computed destination, so a
  six-slot R4 marks slot 7 as reserved for automatic migration instead of the
  already occupied slot 6. After applying, slot 6 is enabled and accepts a
  legal ordinary affix through the GUI.
- `tests/test_grace_slot_changes.py` now has 23 passing tests: new engine tests
  for weapon, accessory and scroll six-slot R4 -> R5 movement to slot 7 and
  refilling the freed sixth slot, plus real-GUI tests for scroll and weapon
  reservation/editing. Tests for the regular five-slot R4 -> R5 move to slot 6
  remain passing.

## [1.7.6] - 2026-12-27

### Fix: the original slot is editable again after automatic rarity migration
- Reported from a screenshot: after rarity 4 -> 5 moved the blessing from slot 5
  to slot 6, slot 5 became empty but stayed greyed out under the old
  "only the newly opened highest slot is writable" rule.
- `opened_empty_slot_index(..., grace_db=...)` now recognises the vacated source:
  when the current rarity's last native slot (slot 6 for R5) is still occupied
  by a catalogued grace/set, the slot immediately before it is empty, and all
  earlier slots are occupied, that vacated slot accepts ordinary affixes and
  values again. The rule reads the persisted slot layout, so it also holds after
  reopening the save.
- Weapons/armor, accessories and picture scrolls pass the grace catalogue into
  both engine gates and GUI state. After migration slot 5's combo and value box
  are enabled and labelled as the old slot freed by migration; a user can pick a
  legal normal affix and Apply it. The seventh array slot, unrelated empty slots,
  occupied destinations and anomalous sparse layouts remain protected/locked.
- Also fixed the status badge in the screenshot: a blessing's explanation ends
  with a “sets cannot be edited manually” reminder, and the old badge saw the
  word "set" and labelled the actual blessing as a locked set. Badge family now
  follows the slot category immediately after the arrow: blessings show
  “Blessing · swappable”, only real sets show “Set · locked”.
- Added weapon/accessory/scroll engine tests that refill the vacated fifth slot
  after upgrade while the seventh slot is still refused, and real-GUI tests that
  edit and apply an ordinary affix into that freed slot. The new rule suite has
  21 passing tests.

## [1.7.5] - 2026-12-27

### Original blessing slots become editable; set slots stay locked for people
- On weapons, armor, accessories and picture scrolls, an originally present
  grace/blessing affix slot can now be cleared to `(Empty)`, replaced with a
  legal ordinary affix from that item's own pool/tags, or changed to another
  blessing. Normal pool, fixed-affix, category-uniqueness and value-range gates
  still apply. Clearing zeroes the complete slot and writes the empty id.
- Replacing a blessing with an ordinary affix stamps the new category code and
  clears the old grace `0x40` marker so the new ordinary affix is not later
  mistaken for a fixed affix.
- Set entries (samurai set, ninja set and the generic set category) remain
  read-only for people: UI disables them, collectors and presets skip them and
  the engine refuses manual clear/replacement even with a blessing target.

### Automatic migration only when rarity increases
- `relocate_grace_for_rarity_upgrade` now moves a grace/set still present on
  the record into the newly available last editable slot of the target
  rarity: R1/R2 index 2, R3 index 3, R4 index 4, R5 index 5. The common
  rarity 4 -> 5 upgrade therefore moves it into the newly opened sixth slot,
  not blindly into the seventh array slot.
- The whole source slot (prefix, effect id, value, metadata and both tails) is
  copied byte-for-byte and the old slot becomes a canonical empty slot. This
  applies to both blessings and sets, on weapons, armor, accessories and
  scrolls through the catalogue-aware rarity APIs and their GUI handlers.
- If the destination is occupied by an ordinary affix, or the lower prefix is
  incomplete so the new writable slot cannot be proven, the whole change is
  refused without overwriting anything. Lowering or keeping rarity never moves
  anything. A manually cleared/replaced blessing is no longer present to move.
- Scroll UI marks the future migration destination as reserved, supports
  blessing -> empty / ordinary scroll affix / another blessing, and keeps sets
  locked. Guard notes and confirmation dialogs explain the migration.

### Verification
- Added `tests/test_grace_slot_changes.py` (19 tests): engine and real-GUI
  coverage for empty/replacement, blessing-to-blessing, both set categories,
  R4->R5 on weapons/armor/accessories/scrolls, byte-for-byte slot movement,
  complete clearing, target-occupied refusal and no move on rarity decrease.
- Updated obsolete UI assertions that required blessing slots to be disabled;
  reran grace, rarity, scroll, editor, library and UI suites.

## [1.7.4] - 2026-12-27

### Review polish: remove clipped text from the new cards
- WorkBuddy's v1.7.3 three-column workbench already puts all seven slots,
  Level / +Value / Rarity and Weapon Skills in the initial viewport. Review of
  its screenshots found a few hard-clipped secondary texts; this patch only
  polishes those without changing the layout skeleton or any save/business logic.
- Per-slot status pills now show a complete short state such as Editable,
  Fixed, Set locked, Grace swappable, Empty or Out-of-table. The full
  `slot_labels` detail remains available on hover/focus in the detail line;
  numeric values already appear directly in their entries.
- Initial candidate/search hints are shortened to fit on one line. Error and
  typed-query feedback is unchanged, and full rules remain in Detailed Notes.
- Accessory record rows show the complete item name without the byte offset or
  catalog-hit suffix in the narrow column. The selected summary retains the
  catalog-hit count; underlying model data is unchanged.
- The compact footer now shows the build date to the minute and the Python
  runtime version instead of the long language capability banner, so real
  source/frozen runtimes no longer clip it inside the controls row. The full
  banner remains unchanged in the Version Info dialog.
- Re-ran the UI, layout, search, library, mouse-wheel, branding, localization
  and changelog suites after WorkBuddy's commit; review fixes passed targeted
  reruns and updated captures are stored in `build/ui-review-v1.7.4/`.
- Boundary: with the client height squeezed to 728 px, all seven slots and
  Level/+Value/Rarity still fit initially, but the Hell art dropdown requires
  scrolling the outer canvas. Default, 1366x768, 1440x900 and 1440x960 layouts
  show it initially.

## [1.7.3] - 2026-12-27

### Three-column card workbench: real information architecture, not smaller padding

- Root cause of the v1.7.0-v1.7.2 crowding: in the default 1440 px window the record
  list measured about 940 px wide while the affix editor column got only about
  455 px. Four filters in one horizontal row pushed Clear Filters past the left
  pane edge, and multi-line slot/search hints made each slot about 69 px tall, so
  slots 6-7 and all Level / +Value / Rarity / Weapon Skill controls fell below the
  initial fold. Five stacked footer lines plus the fixed library dock consumed
  most of the remaining height.
- Every item editor tab now uses three protagonists: a left record browser card
  (about 335-393 px wide), a central seven-slot card (slot rows about 564-602 px
  wide inside a 3:2 inner split), and a right stat/skill inspector (about 380-400 px).
  The right side keeps a natural-height container (`yview=(0,1)`, no internal
  vertical scrollbar); overflow scrolls only through the outer `main_canvas`.
- Seven single-line slot rows: slot number badge, expanding searchable affix
  combobox, compact value entry and one-line status excerpt. Hovering or focusing
  a slot (or the search status strip) shows its full status text on the detail
  line above. Space-separated multi-keyword search is unchanged.
- Level, +Value and Rarity are three compact cards across the top of the
  inspector (clean range captions; long rarity color tables no longer wrap into
  12-line columns). Preview/Apply actions and Weapon Skills (Enhanced / Hell art
  dropdowns and conversion buttons) follow immediately below; current item
  details sit in a summary card beneath, and long rules (including weapon skill
  rules) live behind the Detailed Notes button.
- The left/right split no longer derives from oversized filter Combobox requests:
  initial sash position is proportional (left pane about 28%, 340-430 px), filters
  sit in a 2x2 grid, and Clear Filters lives in the record card header. Record
  trees have their own vertical scrollbar, tuned column widths and rarity row
  colors.
- The fixed `library_host` stays outside the outer canvas with the same five
  per-page pools (hidden on Warehouse Cleanup and Codex). Panels are compact white
  LabelFrames with Small/AccentSmall buttons, single-line status labels and an
  expanding preset picker. Brand and save-toolbar rows merged into one white top
  bar; bottom bars consolidated without removing Dry run, Verify, Apply Changes,
  Write Save, write requirement, game status or version info.
- Refined palette: `#F2F4F8` cool gray canvas, white cards with `#DCE2EC` hairline
  borders and matching white interior ttk backgrounds, restrained `#1F5BD6` accent
  and `#B42318` warning red. Chinese/English live switching is preserved; new
  labels, buttons and dynamic range captions were added to the English table.

### Measured geometry and test assertion updates

- Measured with temporary `EditorConfig(backup_root=<temp dir>)` and synthetic
  in-memory saves, captured offscreen via Win32 PrintWindow:
  - 1366x768 client: outer viewport 438 px (y=104..542). On all five item pages all
    7 slot rows (last row bottom y=431) and Level/+Value or Rarity entries are fully
    visible without scrolling. On Weapons both Enhanced and Hell skill dropdowns
    (bottoms about 474/505 px) are in the initial viewport. The browser shows 9-11
    complete records initially (tree 335 px wide; slot area about 564-593 px).
    Simulated 1366x728 maximized work area: outer viewport 398 px, all 7 slots and
    Level/+Value still visible initially.
  - 1440x900: outer viewport 570 px, 14 complete tree rows plus all core controls
    and skills in view. 1440x960 full client: outer viewport 630 px. True
    1920x1080 client (verified by lifting WM_GETMINMAXINFO tracking limits offscreen
    so the physical 1707x960 monitor cannot clamp it to 1711x941): outer viewport
    750 px, slot area about 861 px wide.
  - On every tested resolution the fixed dock's rooty stays unchanged while the
    outer canvas scrolls; Warehouse Cleanup and Codex hide the dock (viewport at
    1366x768 grows from 438 to 576 px) and returning restores it; right natural
    canvases all report `yview=(0.0, 1.0)`.
- Updated only layout-specific assertions; business coverage is unchanged:
  - `test_ui_outer_scroll.py` replaces fragile `master.master` chains with Canvas
    ancestor lookup, replaces the two-line `slot_frame >= 390` check with the
    single-line seven-row layout plus initial-viewport visibility of all 7 rows,
    >=5 complete record rows (layout fixture rows inserted directly), and
    Level/+Value/Rarity/Enhanced/Hell dropdowns. Outer canvas overflow is asserted
    whenever natural content exceeds the viewport instead of requiring every tab
    to overflow; Detailed Notes button is found recursively.
  - `test_ui_branding.py` now expects `logo_path(32)` in the compact header; the
    baseline v1.7.2 assertion expected 64 px while the header already used 32 px.
- Save format, checksums, encryption, backup/confirmation/write semantics, dry-run
  gate, pool-scoped favorites and presets, per-slot search and wheel safety are
  untouched. No new pip dependencies; exe not repackaged.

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

- Current version: 1.7.14. Build metadata is generated at packaging time.
- For testing and learning only; no online balance disruption is intended.
