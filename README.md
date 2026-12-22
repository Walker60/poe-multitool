# PoE MultiTool

A Windows companion app for Path of Exile with several tools behind one main window. The app runs in the system tray, and every tool's global hotkey works while the game has focus.

## Tools

### Campaign Overlay (PoE2)
- Press the hotkey (default **Ctrl+Alt+G**) to show or hide an always-on-top overlay. Drag the header to move it and the corner grip to resize it. 🔒 locks it in place.
- A second overlay, the **layout guide** (hotkey default **Ctrl+Alt+L**), shows zone layout images and navigation tips for your current zone. There is also an unset hotkey in Settings to lock or unlock the checklist overlay.
- It detects your current zone by reading the game's `Client.txt` log and shows that zone's steps from the [PoE2 leveling guide by domistae](https://domistae.github.io/poe2-leveling/poe2_leveling_guide.html), with checkboxes.
- Guide sections are matched in order. Towns that you visit many times show the next visit's steps.
- **XP panel:** shows the area level (taken from the game log when available), the **minimum character level with no XP penalty**, and whether your character is in range.
  - Formula: safe range = 3 + floor(level / 16).
- **Great XP zone badge:** appears for the zones listed in the [Mobalytics campaign XP guide](https://mobalytics.gg/poe-2/profile/guythatdies/guides/how-to-campaign-exp), along with recommended entering levels and low-XP warnings.
- **☰ menu:**
  - hide optional or done steps
  - show or hide cues and notes
  - jump to any zone
  - pick a progress profile (by default it follows the character in the log)
  - reset progress
- **Settings → Update guide from website:** re-downloads the guide. If the download fails or the site layout changed, the current guide is kept.

### Price Check (PoE2)
- Hover an item in game and press the hotkey (default **Ctrl+Alt+D**). MultiTool copies the item with Ctrl+Alt+C, matches its mods to the official trade site and shows live listings (price, item level, listed time, online status) in an overlay.
- Each mod has a checkbox and editable min/max boxes (arrow keys or the mouse wheel step by 1); the search re-runs when you change them. Resistances, life, mana, ES and attributes are combined into pseudo stats. The **Base item** tab controls base type, item level and corrupted state.
- Currency, fragments, runes, soul cores, omens, essences and other exchange-only items don't have trade-site listings. For those the overlay shows the current value (in the most readable unit, scaled by stack size), the 7-day change, traded volume and a 7-day price graph from [poe.ninja](https://poe.ninja/poe2/economy). Anything poe.ninja doesn't list falls back to the normal trade search.
- Pick the league you play in on the tool's page (list comes from the trade site; press refresh for new leagues). **Trade ↗** opens the same search in your browser.
- Needs an internet connection. Trade data is cached in the app data folder and refreshed every few days.

### Reward Prices (PoE2)
- Open a Ritual **Favours** window or a Rune Remnant **Runeshape Combinations** window (single remnants, expeditions and grand expeditions all use the same window) and press the hotkey (default **Ctrl+Alt+Q**). A price tag appears beside each reward, with the most valuable reward in green. A tag shows "?" when there is no price; hold the mouse over it to see why (for example nobody is selling the item, or it couldn't be identified). Press the hotkey again, or leave the game, to hide them.
- Rune Remnant rewards are read with the OCR built into Windows; lines that only name a kind of item ("Unique Spear") have nothing to price and are skipped. Any item poe.ninja lists is recognised, not a fixed list.
- The OCR needs an English Windows language pack, which English Windows already has. Ritual rewards are recognised by their picture, and a unique that covers several cells counts as one item. The first time a Ritual item is seen, MultiTool moves the mouse over it and copies it once to learn what it is; after that the picture alone is enough. Omens and most uniques are also recognised from poe.ninja's pictures, so they need no hover: the unique pictures (a few hundred small files) are downloaded once in the background, the first time a Ritual window is checked with uniques switched on or on the Wanted list, and kept in `%APPDATA%\MultiTool\rewards_icons\ninja_uniques\`. A unique poe.ninja doesn't list, or whose picture doesn't match clearly, is hovered as before. Uniques already identified by the developers ship with the app (`multitool/data/rewards/icons/`), so they are recognised without the hover; a developer adds the uniques their client has learned with `python scripts/rewards_export_icons.py`, then commits and pushes that folder.
- Rune Remnant rewards are priced on poe.ninja, except skill gems ("Skill Level 20: Rain of Blades"), which are priced on the trade site at that gem level. In Ritual windows, omens and other exchange items are priced on poe.ninja. Uniques are ignored by default; set **Uniques in Ritual windows** in the tool's settings to identify them by name, or to identify them and price them on poe.ninja (when several base types share a unique's name, the one the game copied is used). Greyed-out Ritual items are priced too. Uniques and omens you list under **Wanted** in the settings (one name per line) get a pink ★ tag when they show up in a Ritual window, even if uniques are otherwise ignored. To skip prices altogether, switch on **show item names only**: each Ritual item, uniques included, is just named, and wanted ones are still highlighted. Prices are in Exalted Orbs, or Divine Orbs once a reward is worth one. The league is the one picked for Price Check.
- Works at any resolution, aspect ratio and UI scale. Everything is measured from what is on screen (the Favours title and item grid, or the reward lines), so nothing needs setting up.

### Item Compare (PoE2)
- **Save what you wear first:** open the character panel, hover each equipped item and press **Ctrl+Alt+E**; a brief "Item equipped" popup confirms it and you can go straight on to the next item. The game never tells other programs what you have equipped, so MultiTool keeps its own copy per character (the character comes from the game log; **☰ → Character** picks one). Two rings and three charms are kept; saving another replaces the oldest.
- **Compare:** hover any item and press **Ctrl+Alt+C**. The overlay shows what changes if you swap it in for the equipped item in that slot: gains in green and losses in red, for modifiers and base properties (armour, evasion, energy shield, block, spirit, crit chance, attack speed). For rings you pick which of the two to compare against.
- **Weapons:** the overlay shows total, physical, elemental and chaos DPS, and how they change. DPS is average hit × attacks per second, taken from the weapon's own damage lines, so local mods and quality are included (crit isn't). Local mods such as "Adds # to # Fire Damage" or "% increased Armour" are already counted in those lines, so they aren't listed again as modifiers.
- After you put the item on, click **Set as equipped** so later comparisons use it. The tool's page lists and removes saved gear.

### Builds (PoE2)
- Paste a [Mobalytics](https://mobalytics.gg/poe-2) build guide link (a featured guide such as `https://mobalytics.gg/poe-2/builds/naviras-fracturing-varashta-league-starter`, or a community build at `https://mobalytics.gg/poe-2/profile/<user>/builds/<build>`; community builds the author never named, linked by an id instead of a name, work too) on the tool's page and press **Load build**. The guide is read from the page itself and saved, so it works offline afterwards. **Update** re-downloads it after the author changes the guide.
- **Path of Building:** you can also paste a Path of Building (PoE2) export code (in PoB: Import/Export Build → Generate, then copy) into the same box, or use **Load from clipboard**. The code is read offline. Each tree, skill set and item set in the build becomes a stage, named after the tree. PoB stores only passive node ids, so the Passives tab shows the point count and jewels but no node names, and gear and gems have no icons. To update the build, export it again in PoB, copy the code and press **Update**: it replaces the saved build. Importing the same build again never adds a duplicate.
- Press the hotkey (default **Ctrl+Alt+B**) to show or hide the overlay. Pick a stage of the guide at the top (for example "Act 3" or "Mid-Endgame"), then switch between **Gear** (items, mods, base stats), **Skills** (gems with their supports), **Passives** (ascendancy and key nodes, point count) and **Notes** (the author's overview, strengths and weaknesses, and per-stage notes). Icons come from Mobalytics' CDN and are cached.
- **☰ menu:** switch between saved builds, add a build from a link or PoB code on your clipboard (handy in game), open the guide in your browser, or copy its Path of Building code.
- Needs an internet connection only to load or update a build. If Mobalytics refuses the direct download (error 403), the guide opens in a small built-in browser window and the build is read from it once the page has loaded; if the site asks you to confirm you're human, do that in the window. The window loads only Mobalytics itself (and Cloudflare's check), so ads and trackers are blocked. As a fallback you can save the guide from your own browser (Ctrl+S, "Webpage, HTML only") and use **Load saved page…**, or copy the page source and use **Load from clipboard**.

### Regex Builder (PoE2)
- Four builders for the in-game search box: **Vendor**, **Waystone**, **Tablet** and **Relic**. Their options and generated strings follow [poe2.re](https://poe2.re/vendor):
  - **Vendor:** item properties, movement speed, resistances, damage, skill-level and attribute mods, item and character level ranges, rarity, and item class. Groupings are combined with AND, and each grouping matches its terms with OR or AND.
  - **Waystone:** minimum IIR, pack size, monster rarity, effectiveness and drop chance, plus tier and revive ranges, rarity, corrupted and delirious state, and wanted or unwanted mods with optional minimum values.
  - **Tablet:** rarity, type, minimum uses remaining, and modifiers to match (any or all), with a filter box.
  - **Relic:** prefix and suffix modifiers, matching either one or both.
  - Every builder has a character count (the game's search limit is 250), a custom-text field and Copy. **Round down to nearest 10** makes value matches shorter.
- **Saved Regex tab:** three panels side by side: **Characters**, **Groups** and **Saved Regex**. Save regexes in Saved Regex (a builder's **Add to Saved Regex**, or copy a string and click **Add from clipboard**). Drag saved regexes onto a group, then drag groups onto a character. Expand a character or group to see what's in it, and drag inside a panel to reorder. Ctrl- or Shift-click to select several items, then drag them together or remove them with one click.
  - **Saved Regex:** double-click a cell to edit it.
  - **Groups:** a regex's number is its key in game: 1–9 use 1–9 and the 10th uses 0.
- **Overlay:** press the hotkey (default **Ctrl+Alt+R**) to show the current character's groups.
  - **+ Add group** adds a group to the overlay, and ✕ removes it. The saved regex itself is kept.
  - Click a group's title to highlight it. Then **Shift+1…9 / Shift+0** pastes that entry into the game: the tool copies the entry, presses Ctrl+F to focus the search box (this replaces its text), and then presses Ctrl+V. Clicking an entry only copies it.
  - These keys only work while the overlay is visible, a group is highlighted and the game window has focus. To type `!` (Shift+1) while a group is highlighted, click the group again to turn them off. You can change the modifier, or turn off the Ctrl+F step, in Settings.
  - **Per character:** each character has its own groups in the overlay. The character comes from the game log ("is now level" lines). If that hasn't caught up, use **☰ → Character** to pick one or enter a name.
- **Settings → Update mod data:** downloads the current waystone, tablet and relic mod lists from poe2.re's data. A snapshot is bundled for offline use.

### Notes
- Press the hotkey (default **Ctrl+Alt+N**) to open a notes overlay over the game, ready to type into. Press **Esc** (or the hotkey again) to hide it and go back to the game. Drag the header to move it, the corner grip to resize it; 🔒 locks it.
- Notes are saved as you type. **☰ menu:** switch between notes, add, rename or delete one, change the text size and opacity. The tool's page in the main window edits the same notes, and you can drag notes in its list to reorder them.
- **Formatting:** bold, italic, underline and strike-through (Ctrl+B / I / U).
- **Lists:**
  - **•** makes a bulleted list, **1.** a numbered one (its arrow picks 1, a, A, i or I numbering). Typing `- ` or `1. ` at the start of a line does the same.
  - **★** makes icon bullets; its arrow picks the icon: ★ ➤ ✔ ✘ ⚠ ◆ ♥ → ⚑, or a ☐ checkbox that ticks when you click it (typing `[] ` starts a checklist).
  - **Enter** adds the next item, Enter on an empty item ends the list, **Tab** / **Shift+Tab** nest an item deeper or shallower, and Backspace at the start of an item removes its bullet.
- Notes are stored in `notes.json` in the app data folder.

### Map Timer
- **Map timer:** starts when you enter an atlas map and stops when you leave it. Going back into the same map (through a portal) continues its time. The game log's instance seed tells maps apart, so two runs of the same map layout are timed separately.
- **Sessions:** **Start session** (on the tool's page, in the overlay's ☰ menu, or with an optional hotkey) begins keeping the maps you run and adds a second timer for time spent outside maps. A session ends with **End session**, when the game closes, or when MultiTool quits. Without a session the map timer still runs, but nothing is saved.
- **Session names:** name a session with **Rename** on the tool's page (or double-click it in the list), including the one that's running, or with **☰ → Rename session…** in the overlay. Sessions without a name show their start time.
- **Overlay:** press the hotkey (default **Ctrl+Alt+M**) to show or hide it. **☰ menu:** start or end a session, show or hide either timer, and set the opacity.
- **Stats:** the tool's page lists your sessions. For the selected one it shows the maps run, the session time, the average time per map, time in and outside maps, each map's time, and the average and best time for each map name.
- Sessions are stored in `map_sessions.json` in the app data folder. Time spent before MultiTool started isn't counted, because it can't be read from the log.

The game must run in **Windowed** or **Windowed Fullscreen** mode, because overlays can't draw over exclusive fullscreen.

The tools only read the log file and never read game memory. The only input sent to the game is the Ctrl+F / Ctrl+V of a saved-regex key, which happens once for each key press.

## Install

Download [PoEMultiTool.exe](https://github.com/Walker60/poe-multitool/releases/latest/download/PoEMultiTool.exe) from the latest release and run it. It is self-contained: no Python or git needed. The exe is unsigned, so Windows SmartScreen may ask you to confirm the first launch (More info → Run anyway). Keep the exe in a folder you can write to (not Program Files), because it replaces itself when it updates.

The app checks GitHub for a newer release at startup and every 30 minutes (**File → Check for updates** checks right away). When there is one, an **⬇ Update available** button appears at the top right; hover it for the release notes. Clicking it downloads the new exe, checks its SHA-256, replaces the old one and restarts the app.

### Publishing a release

Merging to `main` does not update installed copies. To ship, push a version tag:

```
git tag v0.2.0
git push origin v0.2.0
```

The **Release** workflow (`.github/workflows/release.yml`) runs the tests, builds `PoEMultiTool.exe`, and publishes it with a checksum and auto-generated notes. Installed copies see it within 30 minutes.

## Run from source

```
pip install -e .[dev]
python -m multitool
```

Settings, progress and downloaded guides are stored in `%APPDATA%\MultiTool`. Set `MULTITOOL_HOME` to use a different folder.

### Run from an .exe

```
python scripts/build_exe.py
```

This builds `PoE MultiTool.exe` in the repo folder; double-click it (or pin it to the taskbar / Start menu) to start the app without a terminal. The exe is a small launcher that runs the code in this folder with the Python it was built with (or `.venv` if there is one), so you only need to rebuild it if you move or reinstall Python. Keep it inside the repo folder.

### Updates from source

A source checkout updates from git instead of releases. The app checks GitHub for new commits on its branch at startup and every 30 minutes (**File → Check for updates** checks right away). When there are any, an **⬇ Update available** button appears at the top right; hover it to see what changed. Clicking it pulls the new code (`git pull --ff-only`), installs any new dependencies and restarts the app. This needs `git` on PATH and a clone of the repo; if you have local commits or edits that conflict, the update stops and shows git's message without changing anything.

## Test

```
pytest
```

## Regenerate the bundled guide

```
python scripts/scrape_poe2_guide.py            # from the live site
python scripts/scrape_poe2_guide.py --from-fixtures
```

## Regenerate the bundled regex mod data

```
python scripts/update_regex_data.py
```

## Adding a tool
1. Subclass `multitool.tools.base.Tool`.
2. Implement `page()`. Optionally implement `hotkey_actions()`, `settings_widget()` and `on_game_changed()`.
3. Append the tool to `ctx.tools` in `multitool/app.py`. The Settings window (File → Settings…) lists its hotkeys automatically.
