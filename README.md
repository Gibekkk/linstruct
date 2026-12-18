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
> format. Plugin definitions, the HTML5 runtime, page templates and texts used
> for preview and export are read from **your own** copy of Construct 2 (or a private
> import of it on your computer) and are never copied into this repository or
> redistributed.

## Status

Early (v0.7), but usable: it has been tested round-tripping real Construct 2
projects byte for byte, and with a Construct 2 install available it can
preview, debug and export (HTML5) games using Construct 2's own runtime. Always
keep backups of your projects (Linstruct also keeps a `.bak` of every file it
overwrites).

## Features

**Safe, lossless saving**
- Files you didn't change are written back byte for byte.
- Changed files are written in Construct 2's exact XML style (BOM, CRLF,
  4-space indent, attribute order, escaping), so diffs stay minimal and
  Construct 2 opens them unchanged.
- `.capx` saves are atomic (write, verify, then replace) and keep the previous
  file as `<name>.capx.bak`.

**Construct 2 style workspace**
- Themes (File ▸ Preferences): Catppuccin Frappé (the default, a soft dark),
  Macchiato, Mocha and Latte (light), or the original Linstruct dark.
- Preferences also sets the folder Open project starts in and the folder
  Export project exports to.
- Ribbon with File menu, Home (clipboard, undo, preview and export, insert,
  save), View and Events tabs.
- Properties bar on the left; Projects, Objects and Layers bars on the right;
  layouts and event sheets as tabs. Bars can be moved and reset.
- The status bar shows the active layer, mouse position and zoom.

**Preview, debug and export** (needs your Construct 2 folder)
- Run layout (F5), Debug layout with Construct 2's debugger (Ctrl+F5) and Run
  project (Shift+F5, File menu) open in your browser from a local preview server, with
  unsaved changes included.
- Export to an HTML5 website with Construct 2's page template, offline support
  files, icons and sprite sheets; optionally minified and obfuscated with the
  Closure Compiler from the Construct 2 install (needs Java; the Nix package
  includes it).
- The project compiler is tested against data Construct 2 itself generated.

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
- Ctrl+wheel zooms at the cursor, Shift+wheel scrolls sideways; right-drag or
  hold Space and left-drag to move around the layout (the layout follows the
  mouse; a right click without dragging opens the menu); zoom to fit, 100 %.
- Double-click empty space to insert a new object there; double-click an
  instance to edit its animations or image.
- Copy, cut and paste instances (pasted at the mouse, on the current layer).

**Editing the project** (all from the Projects bar's right-click menus, the
Properties bar, the Layers bar, the layout's right-click menu and the ribbon)
- Insert new object: every plugin of your Construct 2 install by category, with
  icons, descriptions and search; optionally pick its image. Single global
  objects (Keyboard, Mouse, …) can only be added once, like in Construct 2.
- Rename, clone and delete object types and families. Renames update every
  layout, family, container and event, including expressions
  (`Player.X` → `Hero.X`); deleting removes the instances and the conditions and
  actions that used it.
- Families: create, add/remove members (same plugin only), family instance
  variables and behaviors.
- Instance variables (add, edit, rename, change type, delete, reorder) and
  behaviors (add from the catalog, rename, delete, reorder), kept in sync with
  every instance and event.
- Animation editor for sprites: animations (add, rename, delete, speed, loop,
  repeat, ping-pong), frames (add from files, add blank, duplicate, replace,
  delete, reorder, duration, export), origin, image points and collision
  polygons.
- Built-in image editor for frames and tiled background / texture images:
  pencil, brush, eraser, line, rectangle, ellipse, fill, colour picker (with
  alpha), selection (crop, clear, copy, paste), resize, canvas size, crop to
  content, flip, rotate, zoom, pixel grid, its own undo. Or edit in your own
  image editor with live reload.
- Effects (WebGL shaders from your Construct 2 install's `effects/` folder) on
  object types, families, layers and layouts: add, rename, delete, reorder,
  and edit their parameters (per instance for objects); fallback blend modes.
- Containers: pick the objects created, picked and destroyed together; placing
  one places the others.
- Layouts and event sheets: add (optionally with an event sheet), rename,
  duplicate, delete, set first layout; folders for objects, layouts and event
  sheets (add, rename, delete, move into).
- Layers: add, rename, delete, reorder, move instances between layers, and all
  layer properties.
- Sounds, music and files: import, remove, save a copy.

**Properties**
- Typed editors like Construct 2's: drop-downs for every plugin's and
  behavior's options, colour and font pickers, checkboxes, numbers.
- Instances: position, size, angle (degrees), opacity (%), layer, plugin
  properties, instance variables, behavior properties, then the object type's
  own properties (name, global, variables, behaviors, animations, families).
- Object types, families, layouts, layers, event sheets and project settings.

**Event sheets**
- Drawn like Construct 2's: object icons, conditions on the left and actions on
  the right, nested sub-events, groups, comments, variables and includes,
  numbered events, trigger and inverted markers, smooth scrolling, Ctrl+wheel
  zoom.
- Click, Ctrl+click and Shift+click selection; drag and drop events, sub-events,
  conditions and actions (Ctrl+drag copies); copy, cut and paste.
- Construct 2's keyboard shortcuts: E event, S sub-event, C condition,
  A action, Q comment, G group, V variable, D disable, I invert, Y "or" block,
  R replace object, Enter edit, Del delete.
- Add/edit condition and action wizard as in Construct 2: object chooser with
  icons (System, objects, families), conditions/actions by category with
  descriptions and search, then parameters with matching editors (objects,
  layers, layouts, keys, comparisons, combos, variables, audio, expressions).
- All System and common (per-plugin feature) conditions and actions; every
  plugin's and behavior's from your Construct 2 install, including family
  behaviors and instance variables.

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

#### Home Manager module (optional settings)

The flake also has a Home Manager module, `programs.linstruct`. Every setting
is optional and `null` by default, and `null` means "do what Linstruct does
without Nix". A folder that is set but doesn't exist on a machine is ignored in
the same way, so one configuration works on every machine, with or without
Construct 2. Settings made here are shown in Preferences but can't be changed
there.

```nix
imports = [ inputs.linstruct.homeManagerModules.default ];
programs.linstruct = {
  enable = true;                                   # installs Linstruct
  c2ImportFrom = "/path/to/Construct 2";           # or a .zip of it; see below
  projectsDir = "/path/to/my/games";               # where Open project starts
  exportDir = "/path/to/exports";                  # where Export project puts <project>-html5
  theme = "catppuccin-frappe";                     # -macchiato, -mocha, -latte, classic-dark
};
```

| Option | What it does | When `null` (or the folder is missing) |
| --- | --- | --- |
| `c2ImportFrom` | Imports Construct 2's files from this folder or `.zip` when Linstruct starts, and again whenever the source changes ([why](#construct-2s-files)). | Nothing is imported automatically; the copy you already have is kept. |
| `c2Install` | Uses this Construct 2 folder directly instead of a copy. It has to stay there, and it overrides everything else. | Preferences, then the imported copy, then the usual places. |
| `projectsDir` | The folder Open project starts in. | Preferences, then the last folder used, then home. |
| `exportDir` | The folder Export project exports into, each project in its own `<project name>-html5` subfolder. A project you've exported before keeps the folder you used last time. | Preferences, then the folder the project file is in. |
| `theme` | The colour theme. | Preferences (Catppuccin Frappé until you pick one). |

You only need one of `c2ImportFrom` and `c2Install`; `c2ImportFrom` is the
better choice because Linstruct keeps working after the original folder is
gone.

Without the module, the same settings are environment variables:
`LINSTRUCT_C2_IMPORT`, `LINSTRUCT_C2_INSTALL`, `LINSTRUCT_PROJECTS_DIR`,
`LINSTRUCT_EXPORT_DIR` and `LINSTRUCT_THEME`.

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

### Construct 2's files

**Why Linstruct needs them.** Construct 2 games run on Scirra's HTML5 runtime
and its plugins and behaviours. Linstruct uses those same files for:

- plugin and behaviour icons, and their conditions, actions and expressions
  (with descriptions from `languages/en-US.xml`);
- **Run layout / Debug layout** and **Export project** (the runtime, page
  templates and effects; minify uses the bundled Closure Compiler).

These files belong to Scirra and are covered by Construct 2's licence, so
Linstruct can't include them. Instead, each user takes them from their own copy
of Construct 2 (free edition or licensed).

**Without them,** editing projects still works, but plugin conditions and
actions are shown by name with raw parameters, and Run, Debug and Export are
unavailable.

**Import them once (recommended).** **File ▸ Import Construct 2 files…** copies
only the parts Linstruct uses (about 15 MB) into
`~/.local/share/linstruct/construct2`. After that, the original folder, Wine
and Bottles are no longer needed. The copy stays on your computer.

- The source can be a Construct 2 folder (the one containing `exporters/`): a
  Windows install copied over, or one inside a Wine or Bottles prefix. It can
  also be a `.zip` of that folder, for example a backup from another PC.
- When Linstruct finds a Construct 2 folder by itself on first launch, it
  offers the import.
- **File ▸ Preferences** shows the imported copy and can import again or
  remove it.
- From a terminal: `linstruct --import-construct2 "/path/to/Construct 2"`.
- On Nix, `programs.linstruct.c2ImportFrom` does it declaratively (see above).

**Or use a folder directly:** **File ▸ Construct 2 folder** (or Preferences)
points Linstruct at an install without copying it.

**Which one Linstruct uses**, first match wins:

1. `c2Install` / `$LINSTRUCT_C2_INSTALL`;
2. the folder chosen in Preferences (an import selects its copy here);
3. the imported copy;
4. the usual places: `~/Construct 2`, Wine and Bottles prefixes, `/opt`.

The status bar says which one is in use when Linstruct starts.

Minifying or obfuscating an export needs `java` on your PATH (the Nix package
includes it).

## Not yet supported

- Export platforms other than HTML5 website (Cordova, NW.js, …).
- Construct 3 projects (`.c3p`) — different format.

## Development

```sh
pip install --target .deps PySide6-Essentials
PYTHONPATH=.deps:. python3 -m unittest discover -s tests
```

GUI tests run headless (`QT_QPA_PLATFORM=offscreen`). Tests that compare with
Construct 2's own output run when a Construct 2 install is in `c2-reference/`
(git-ignored) or `$LINSTRUCT_C2`. Put real projects in
`samples/` (git-ignored) and every `samples/**/*.capx` is also tested: opened
in the full editor, edited, saved, re-opened, fully undone, and compared byte
for byte with the original. `tests/test_browser.py` runs a preview and HTML5
exports (plain, sprite-sheeted, and with Java also minified and obfuscated) of
an edited project in headless Chromium when Node.js and a Chromium
(`$LINSTRUCT_CHROME`, or Playwright's headless shell) are available; point
`$LINSTRUCT_JAVA` at a `java` binary that isn't on `PATH`.

Project layout:

```
linstruct/model/   project files, XML style, Construct 2 object model, plugin catalog
linstruct/build/   expression parser, project compiler (data.js), preview server, HTML5 export
linstruct/ui/      Qt windows: layout editor, event sheets, ACE wizard, properties, main window
tests/             unit, GUI and round-trip tests; synthetic fixtures
```

Contributions and bug reports are welcome. If a project doesn't round-trip
cleanly, an issue with the affected XML file (or a minimal project) helps most.

## Credits

- **Construct 2** — the editor, its project format, the HTML5 game runtime,
  plugins, behaviors, effects and export templates — is made by
  **[Scirra Ltd](https://www.scirra.com)**. All credit for Construct 2 and the
  games it runs goes to them; "Construct" is their trademark.
- Linstruct is only a native Linux editor for Construct 2 projects. Games still
  run on Scirra's runtime, which Linstruct loads from your own Construct 2
  installation; it is not part of Linstruct and is covered by Scirra's licence.
- Preview/export can also use, from your Construct 2 installation, Google's
  [Closure Compiler](https://github.com/google/closure-compiler) (Apache 2.0)
  and [jQuery](https://jquery.com) (MIT).
- Themes use the [Catppuccin](https://catppuccin.com) palette (MIT).

## License

[MIT](LICENSE) — for Linstruct's own code only.
