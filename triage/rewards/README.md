# Reward Prices: misidentified items

Put Ritual windows here where an item got the wrong name, or no name when it should have one. Each
case is checked against the recognition code, and those worth keeping become test screenshots in
`tests/fixtures/rewards/`.

## What to add for each case

Make a folder named for the date and a few words, for example `2026-12-22-gloamgown-as-icetomb/`,
with:

1. **`capture.png`**: the exact image MultiTool read. Switch on *Save the last capture and the text
   read from it* in the Reward Prices settings, press the hotkey on the window, then copy
   `%APPDATA%\MultiTool\rewards_debug\capture.png` (and `ocr.json` beside it) into the folder. The
   capture has no price tags drawn on it, so it can be read again as it is.
2. **`tags.png`** (optional): a normal screenshot with the tags showing, so it's clear which tag was
   wrong.
3. **`notes.md`**: one line per wrong item: where it is in the grid, what MultiTool showed, and what
   the item really is (hover it in game and press Ctrl+Alt+C to get its name). For example:

   ```
   column 1, row 4 (2x3): showed "Icetomb", is "Gloamgown" (Elementalist Robe)
   column 3, row 1 (1x1): showed "?", is "Valako's Roar" (Topaz Charm)
   ```

   Also add the league, your game resolution and UI scale, and whether the item was greyed out.

If a wrong name was learned, it stays wrong until it's forgotten: use *Forget learned Ritual items*
in the Reward Prices settings after taking the capture.

Nothing in this folder ships with the app or is read by the tests.
