# Linstruct

A native Linux editor for **Construct 2** projects (`.capx` single files and
`.caproj` folder projects). Written from scratch in Python + Qt (PySide6);
it reads and writes Construct 2's own project format, so the same project
opens in Linstruct and in Construct 2.

It is **not** Construct 2 and contains none of its code. Plugin definitions
(for readable event sheets and the "Add condition/action" lists) are read at
run time from an existing Construct 2 install (`Settings ▸ Construct 2 folder`;
found automatically in `~/Documents/Projects/Construct/game-archives/Construct 2`
or a Bottles bottle).

## Running

On NixOS / with Nix (flake; tests run during the build):

    git clone https://github.com/Gibekkk/linstruct && cd linstruct
    nix run . -- "My game.capx"

or install it (adds a "Linstruct" menu entry) from a NixOS / home-manager
flake by adding the input `linstruct.url = "github:Gibekkk/linstruct";` and
`linstruct.packages.${system}.default` to your packages.

Elsewhere (Python ≥ 3.11):

    pip install --target .deps PySide6-Essentials
    ./linstruct.sh "My game.capx"

## What works (v0.1)

- Open/save `.capx` and `.caproj` projects. Saving is lossless:
  - files you did not change are written back byte for byte;
  - changed XML is written in Construct 2's exact style (BOM, CRLF,
    4-space indent, sorted attributes, `<a></a>` vs `<a />`);
  - `.capx` saves are atomic (temp file + rename) and the old file is kept as
    `<name>.capx.bak`.
- Project bar mirroring Construct 2's folders, with sprite thumbnails.
- Layout editor: sprites drawn with their initial animation frame, hotspot,
  angle, opacity, flip and tiled backgrounds; select, rubber-band select,
  drag to move, resize handles (Shift keeps aspect), arrow-key nudge, delete,
  duplicate (Ctrl+D), drag object types from the project bar to add instances,
  layer show/hide, Ctrl+wheel zoom.
- Properties bar: instance position/size/angle/opacity, plugin properties,
  instance variables, behavior properties; layout size/margins/event sheet;
  project settings.
- Event sheets: includes, global/local variables, comments, groups, events and
  sub-events (and/or blocks, inverted and disabled conditions). Edit events in a
  dialog: add/edit/delete/reorder/invert conditions and actions, add events,
  sub-events, comments, groups; enable/disable; move up/down.
- Layout editor state from Construct 2's `.uistate.xml` (read-only): layers you
  hid or locked in Construct 2 stay hidden/locked, the active layer, grid size,
  snap-to-grid and show-grid (toggle in View). Right-click a layer to lock it.
- Event sheets read like sentences even without a Construct 2 install for the
  common System conditions/actions ("typoPenalty > 0", "Add 1 to score"), and
  events are numbered through the whole sheet. Triggers ("On …") can't be
  inverted, as in Construct 2.
- Full undo/redo for every edit.

## Not yet

- **Preview/run the game.** Construct 2 compiles events and expressions into a
  `data.js` for its HTML5 runtime; Linstruct needs that compiler (planned,
  using the runtime from your own Construct 2 install).
- Image/animation editor, creating new object types, renaming objects (needs
  updating every reference), effects, sounds/music import.
- Export.

Until preview exists, keep Construct 2 (under Wine) for running and exporting;
Linstruct-saved projects open there unchanged.

## Tests

    PYTHONPATH=.deps:. python3 -m unittest discover -s tests

Put real projects in `samples/` (git-ignored): every `samples/**/*.capx` is
round-tripped (unchanged save must be byte-identical, and re-serializing every
XML file must reproduce Construct 2's bytes exactly).
