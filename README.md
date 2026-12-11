# Linstruct

**A native Linux editor for Construct 2 projects.**

Construct 2 only runs on Windows (or under Wine, where parts of it break).
Linstruct opens the same `.capx` and `.caproj` projects natively on Linux, lets
you edit layouts, properties and event sheets, and saves them back in Construct
2's own format, so a project can go back and forth between Linstruct and
Construct 2 without conversion.

![Layout editor](docs/layout-editor.png)

> Linstruct is an independent, clean-room project. It is not made by, affiliated
> with, or endorsed by Scirra Ltd. "Construct" is a trademark of Scirra Ltd. It
> contains no Construct 2 code; it only reads and writes the project file
> format. Optional plugin definitions are read from your own Construct 2
> installation at run time and are never copied or redistributed.

## Status

Early (v0.1), but usable for editing: it has been tested round-tripping real
Construct 2 projects byte for byte. **It cannot preview, run or export games
yet**, so keep Construct 2 around for that. Always keep backups of your projects
(Linstruct also keeps a `.bak` of every file it overwrites).

## Features

**Safe, lossless saving**
- Files you didn't change are written back byte for byte.
- Changed files are written in Construct 2's exact XML style (BOM, CRLF,
  4-space indent, attribute order, escaping), so diffs stay minimal and
  Construct 2 opens them unchanged.
- `.capx` saves are atomic (write, verify, then replace) and keep the previous
  file as `<name>.capx.bak`.

**Layout editor**
- Draws sprites with their initial animation frame, hotspot, angle, opacity and
  mirroring; tiled backgrounds; text objects with their font, colour and
  alignment.
- Select, rubber-band select, drag to move, resize handles (Shift keeps the
  aspect ratio), arrow-key nudge (Shift: 10 px), duplicate (Ctrl+D), delete.
- Drag an object type from the project tree into the layout to add an instance.
- Layers panel: show/hide in the editor, lock/unlock (right-click), choose the
  layer new objects go to.
- Remembers the editor state Construct 2 saved: hidden and locked layers,
  active layer, grid size, snap to grid, show grid (toggle in View).
- Ctrl+wheel zoom, zoom to fit.

**Properties**
- Instances: position, size, angle, opacity, plugin properties, instance
  variables, behavior properties.
- Layouts: size, margins, event sheet. Project settings.

**Event sheets**
- Shows includes, global/local variables and constants, comments, groups,
  events and sub-events, "or" blocks, inverted and disabled conditions, with
  events numbered through the whole sheet like Construct 2.
- Common built-in System conditions and actions read as sentences
  (`score > 10`, `Add 1 to score`, `Go to Menu`) even without Construct 2
  installed.
- Edit events in a dialog: add, edit, delete, reorder and invert conditions and
  actions; add events, sub-events, comments and groups; enable/disable; move.
  Triggers ("On …") cannot be inverted, as in Construct 2.
- With your Construct 2 folder configured, the full list of every plugin's and
  behavior's conditions and actions is available, with proper parameter
  editors.

**Everything is undoable** (Ctrl+Z / Ctrl+Shift+Z).

![Event sheet](docs/event-sheet.png)

## Install and run

### Nix / NixOS

```sh
nix run github:Gibekkk/linstruct -- "My game.capx"
```

or add it to your flake:

```nix
inputs.linstruct = {
  url = "github:Gibekkk/linstruct";
  inputs.nixpkgs.follows = "nixpkgs";
};
# then, in your packages:
inputs.linstruct.packages.${system}.default
```

The package installs a "Linstruct" menu entry. The test suite runs during the
build.

### Any Linux (Python 3.11+)

```sh
git clone https://github.com/Gibekkk/linstruct
cd linstruct
pip install --target .deps PySide6-Essentials   # or: pip install .
./linstruct.sh "My game.capx"
```

To get a menu entry, icon and "Open with Linstruct" for `.capx`/`.caproj`
files without Nix:

```sh
install -Dm644 data/linstruct.desktop ~/.local/share/applications/linstruct.desktop
install -Dm644 linstruct/resources/linstruct.svg ~/.local/share/icons/hicolor/scalable/apps/linstruct.svg
install -Dm644 data/linstruct-mime.xml ~/.local/share/mime/packages/linstruct.xml
update-mime-database ~/.local/share/mime; update-desktop-database ~/.local/share/applications
```

(`Exec=linstruct` expects `linstruct` on your PATH, e.g. after `pip install .`.)

### Using your Construct 2 plugins (optional)

For readable plugin conditions/actions and the "Add condition/action" lists,
point Linstruct at a Construct 2 installation folder (the one that contains
`exporters/html5/plugins`): **Settings ▸ Construct 2 folder**. A Windows install
copied over, or one inside a Wine/Bottles prefix, both work. Linstruct also
looks in common places automatically. Without it, everything still works;
plugin conditions/actions are just shown by name with their raw parameters.

## Not yet supported

- Preview, run and export (needs a compiler from events to Construct 2's HTML5
  runtime data; planned).
- Image and animation editor, collision polygons.
- Creating or renaming object types, families and behaviors.
- Effects, sounds and music import, plugin property editors for every plugin.
- Construct 3 projects (`.c3p`) — different format.

## Development

```sh
pip install --target .deps PySide6-Essentials
PYTHONPATH=.deps:. python3 -m unittest discover -s tests
```

GUI tests run headless (`QT_QPA_PLATFORM=offscreen`). Put real projects in
`samples/` (git-ignored) and every `samples/**/*.capx` is also tested: opened
in the full editor, edited, saved, re-opened, fully undone, and compared byte
for byte with the original.

Project layout:

```
linstruct/model/   project files, XML style, Construct 2 object model, plugin catalog
linstruct/ui/      Qt windows: layout editor, event sheets, properties, main window
tests/             unit, GUI and round-trip tests; synthetic fixtures
```

Contributions and bug reports are welcome. If a project doesn't round-trip
cleanly, an issue with the affected XML file (or a minimal project) helps most.

## License

[MIT](LICENSE)
