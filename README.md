# PoE MultiTool

A Windows companion app for Path of Exile with several tools behind one main window. The app runs in the system tray, and every tool's global hotkey works while the game has focus.

## Tools

### Campaign Overlay (PoE2)
- Press the hotkey (default **Ctrl+Alt+G**) to show or hide an always-on-top overlay. Drag the header to move it and the corner grip to resize it. 🔒 locks it in place.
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

The game must run in **Windowed** or **Windowed Fullscreen** mode, because overlays can't draw over exclusive fullscreen.

The tool only reads the log file. It never reads game memory and never sends input to the game.

## Run

```
pip install -e .[dev]
python -m multitool
```

Settings, progress and downloaded guides are stored in `%APPDATA%\MultiTool`. Set `MULTITOOL_HOME` to use a different folder.

## Test

```
pytest
```

## Regenerate the bundled guide

```
python scripts/scrape_poe2_guide.py            # from the live site
python scripts/scrape_poe2_guide.py --from-fixtures
```

## Package as a single .exe

```
pyinstaller --onefile --windowed --name PoEMultiTool --add-data "multitool/data;multitool/data" multitool/__main__.py
```

## Adding a tool
1. Subclass `multitool.tools.base.Tool`.
2. Implement `page()`. Optionally implement `hotkey_actions()`, `settings_widget()` and `on_game_changed()`.
3. Append the tool to `ctx.tools` in `multitool/app.py`. The Settings page lists its hotkeys automatically.
