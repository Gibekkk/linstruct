"""Main window."""
from __future__ import annotations

import os
from pathlib import Path

import shiboken6

from PySide6.QtCore import QMimeData, QRectF, QSettings, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QIcon, QImage, QKeySequence, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QDialog, QDockWidget, QFileDialog, QLabel,
                               QListView, QListWidget, QListWidgetItem, QMainWindow, QMenu,
                               QMessageBox, QTabWidget, QTreeWidget, QTreeWidgetItem, QWidget)

from ..model.aces import Catalog
from ..model.c2 import EventSheet, Family, Layout, ObjectType, TreeFolder
from ..model.project import Project, ProjectError
from .actions import Actions
from .context import Context
from .event_view import EventSheetView
from .layout_view import OBJTYPE_MIME, LayoutView
from .properties import LayerRef, PropertiesView
from .ribbon import Ribbon, icon
from . import folders, icons, theme

ROLE = Qt.UserRole
APP = "Linstruct"
WIN_STATE_VERSION = 2   # bump when the default dock layout changes


FOLDER_ICONS = {"layouts": "view-preview", "events": "text-x-script", "objects": "folder",
                "families": "folder", "sounds": "audio-x-generic", "music": "audio-x-generic", "files": "folder"}


class ProjectTree(QTreeWidget):
    """The Projects bar. Folder items carry ("folder", kind, path); others their model object,
    plus ROLE+1 = (kind, folder path) of the folder they are in."""

    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win = win
        self.setHeaderHidden(True)
        self.setDragEnabled(True)
        self.setIconSize(QSize(20, 20))
        self.itemDoubleClicked.connect(self._open)
        self.currentItemChanged.connect(self._select)

    def _path_of(self, it: QTreeWidgetItem) -> tuple[str, ...]:
        out = []
        while it is not None:
            out.append(it.text(0))
            it = it.parent()
        return tuple(reversed(out))

    def rebuild(self) -> None:
        expanded = set()
        if self.topLevelItemCount():
            stack = [self.topLevelItem(i) for i in range(self.topLevelItemCount())]
            while stack:
                it = stack.pop()
                if it.isExpanded():
                    expanded.add(self._path_of(it))
                stack.extend(it.child(i) for i in range(it.childCount()))
        cur = self._path_of(self.currentItem()) if self.currentItem() else None
        self.blockSignals(True)
        self.clear()
        c2 = self.win.ctx.c2
        if c2 is None:
            self.blockSignals(False)
            return
        top = QTreeWidgetItem([c2.name])
        top.setIcon(0, icon("folder-documents", self))
        top.setData(0, ROLE, "project")
        self.addTopLevelItem(top)
        for folder in c2.tree():
            self._add_folder(top, folder, folder.kind, ())
        if expanded:
            stack = [top]
            while stack:
                it = stack.pop()
                p = self._path_of(it)
                it.setExpanded(p in expanded)
                if cur == p:
                    self.setCurrentItem(it)
                stack.extend(it.child(i) for i in range(it.childCount()))
        else:
            self.expandToDepth(1)
        self.blockSignals(False)

    def _add_folder(self, parent: QTreeWidgetItem, f: TreeFolder, kind: str, path: tuple[str, ...]) -> None:
        it = QTreeWidgetItem([f.name])
        it.setIcon(0, icon("folder", self))
        it.setData(0, ROLE, ("folder", kind, path))
        parent.addChild(it)
        c2 = self.win.ctx.c2
        for c in f.children:
            if isinstance(c, TreeFolder):
                self._add_folder(it, c, kind, path + (c.name,))
                continue
            if isinstance(c, ObjectType):
                ci = QTreeWidgetItem([c.name])
                ci.setToolTip(0, c.plugin)
                ci.setIcon(0, icons.type_icon(c2, c.name, 20))
            elif isinstance(c, (Layout, EventSheet)):
                ci = QTreeWidgetItem([Path(c.rel).stem])
                ci.setIcon(0, icon("view-preview" if isinstance(c, Layout) else "text-x-script", self))
            elif isinstance(c, Family):
                ci = QTreeWidgetItem([c.name])
                ci.setToolTip(0, f"{c.plugin} family: {', '.join(c.members)}")
                ci.setIcon(0, icons.type_icon(c2, c.name, 20))
                for m in c.members:          # members under the family, like Construct 2
                    mi = QTreeWidgetItem([m])
                    mi.setIcon(0, icons.type_icon(c2, m, 20))
                    mi.setData(0, ROLE, ("member", c.name, m))
                    ci.addChild(mi)
            else:
                ci = QTreeWidgetItem([str(c)])
                ci.setIcon(0, icon(FOLDER_ICONS.get(kind, "text-x-generic") if kind in ("sounds", "music")
                                   else "text-x-generic", self))
                c = ("file", kind, str(c))
            ci.setData(0, ROLE, c)
            ci.setData(0, ROLE + 1, (kind, path))
            it.addChild(ci)

    def mimeData(self, items) -> QMimeData:
        md = QMimeData()
        for it in items:
            obj = it.data(0, ROLE)
            if isinstance(obj, ObjectType):
                md.setData(OBJTYPE_MIME, obj.name.encode())
            elif isinstance(obj, tuple) and obj[0] == "member":
                md.setData(OBJTYPE_MIME, obj[2].encode())
        return md

    def _open(self, it: QTreeWidgetItem, col: int) -> None:
        obj = it.data(0, ROLE)
        if isinstance(obj, Layout):
            self.win.open_layout(obj)
        elif isinstance(obj, EventSheet):
            self.win.open_sheet(obj)
        elif isinstance(obj, ObjectType):
            self.win.actions.edit_image(obj.name)

    def _select(self, it: QTreeWidgetItem | None, _prev) -> None:
        if it is None:
            return
        obj = it.data(0, ROLE)
        if isinstance(obj, (ObjectType, Family, Layout, EventSheet)) or obj == "project":
            self.win.props.show_target(obj)
        elif isinstance(obj, tuple) and obj[0] == "member":
            ot = self.win.ctx.c2.object_type(obj[2])
            if ot is not None:
                self.win.props.show_target(ot)

    def keyPressEvent(self, e) -> None:
        it = self.currentItem()
        if it is not None and e.key() in (Qt.Key_F2, Qt.Key_Delete):
            self.win.tree_command(it, "rename" if e.key() == Qt.Key_F2 else "delete")
            return
        super().keyPressEvent(e)


class ObjectsBar(QListWidget):
    """All object types with thumbnails; drag one into a layout to add it."""

    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win = win
        self.setViewMode(QListView.IconMode)
        self.setIconSize(QSize(40, 40))
        self.setGridSize(QSize(84, 70))
        self.setResizeMode(QListView.Adjust)
        self.setMovement(QListView.Static)
        self.setWordWrap(True)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragOnly)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.itemDoubleClicked.connect(self._select_instances)
        self.currentItemChanged.connect(lambda it, _p: it and self.win.props.show_target(it.data(ROLE)))

    def rebuild(self) -> None:
        self.clear()
        c2 = self.win.ctx.c2
        if c2 is None:
            return
        for ot in sorted(c2.object_types(), key=lambda o: o.name.lower()):
            it = QListWidgetItem(icons.type_icon(c2, ot.name, 40), ot.name)
            it.setToolTip(f"{ot.name} ({ot.plugin})")
            it.setData(ROLE, ot)
            self.addItem(it)

    def mimeData(self, items) -> QMimeData:
        md = QMimeData()
        if items:
            md.setData(OBJTYPE_MIME, items[0].data(ROLE).name.encode())
        return md

    def _select_instances(self, it: QListWidgetItem) -> None:
        v = self.win.current_layout_view()
        if v is None:
            return
        v.scene_.clearSelection()
        for item in v.items_by_uid.values():
            if item.inst.type == it.data(ROLE).name and item.isVisible():
                item.setSelected(True)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.ctx = Context()
        self.settings = QSettings(APP, APP)
        self.ctx.c2_install = folders.c2_install(self.settings)
        self.catalog = Catalog.load(self.ctx.c2_install) if self.ctx.c2_install else Catalog()
        self.ctx.catalog = self.catalog
        icons.set_catalog(self.catalog)
        self.actions = Actions(self.ctx, self)
        self.resize(1400, 860)

        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setDocumentMode(True)
        self.tabs.tabCloseRequested.connect(self._close_tab)
        theme.notifier.changed.connect(self._theme_changed)
        empty = QLabel("Open a Construct 2 project (.capx or .caproj) from the File menu.")
        empty.setAlignment(Qt.AlignCenter)
        self.setCentralWidget(self.tabs)
        self.tabs.addTab(empty, "Start")

        self.tree = ProjectTree(self)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        self.props = PropertiesView(self.ctx, self.actions)
        self.layers = QListWidget()
        self.layers.itemChanged.connect(self._layer_toggled)
        self.layers.currentItemChanged.connect(self._layer_selected)
        self.layers.setContextMenuPolicy(Qt.CustomContextMenu)
        self.layers.customContextMenuRequested.connect(self._layer_menu)
        self.layers.setToolTip("Tick: show in editor (not saved).  Click: make active and show its properties.  "
                               "Right-click: add, rename, delete, reorder, lock.")
        self.objects = ObjectsBar(self)

        # Construct 2 arrangement: Properties left; Projects right; Layers/Objects below it
        self.docks: dict[str, QDockWidget] = {}
        for widget, title in ((self.props, "Properties"), (self.tree, "Projects"),
                              (self.layers, "Layers"), (self.objects, "Objects")):
            d = QDockWidget(title, self)
            d.setObjectName(title)
            d.setWidget(widget)
            d.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable
                          | QDockWidget.DockWidgetClosable)
            self.docks[title] = d
        self._default_docks()

        self.tabs.currentChanged.connect(self._tab_changed)
        self._build_ribbon()
        self._build_status()
        self.ctx.project_loaded.connect(self._loaded)
        self.ctx.undo.cleanChanged.connect(lambda _c: self._title())
        self.ctx.changed.connect(self._structure_changed)
        self.ctx.renamed.connect(self._file_renamed)
        self._title()
        st = self.settings.value("win_state")
        if st is not None and self.settings.value("win_state_version", 0, int) == WIN_STATE_VERSION:
            self.restoreState(st)
        geo = self.settings.value("win_geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        self.statusBar().showMessage(
            f"Construct 2 install: {self.ctx.c2_install}" if self.catalog else
            "No Construct 2 files found: plugin events show raw parameters "
            "(File ▸ Import Construct 2 files, or File ▸ Construct 2 folder)", 8000)

    def _default_docks(self) -> None:
        d = self.docks
        for w in d.values():
            self.removeDockWidget(w)
        self.addDockWidget(Qt.LeftDockWidgetArea, d["Properties"])
        self.addDockWidget(Qt.RightDockWidgetArea, d["Projects"])
        self.addDockWidget(Qt.RightDockWidgetArea, d["Layers"])
        self.splitDockWidget(d["Projects"], d["Layers"], Qt.Vertical)
        self.tabifyDockWidget(d["Layers"], d["Objects"])
        d["Layers"].raise_()
        for w in d.values():
            w.show()
        self.resizeDocks([d["Properties"], d["Projects"]], [300, 280], Qt.Horizontal)
        self.resizeDocks([d["Projects"], d["Layers"]], [420, 260], Qt.Vertical)

    def _build_status(self) -> None:
        sb = self.statusBar()
        self.st_layer = QLabel()
        self.st_mouse = QLabel()
        self.st_zoom = QLabel()
        for w in (self.st_layer, self.st_mouse, self.st_zoom):
            w.setMinimumWidth(110)
            sb.addPermanentWidget(w)

    def _on_mouse(self, x: float, y: float) -> None:
        self.st_mouse.setText(f"Mouse: {x:.0f}, {y:.0f}")

    def _on_zoom(self, z: float) -> None:
        self.st_zoom.setText(f"Zoom: {z * 100:.0f}%")

    # ---- ribbon ----
    def _a(self, text: str, fn, shortcut=None, icon_name: str | None = None, checkable=False, tip=None) -> QAction:
        a = QAction(text, self)
        if icon_name:
            a.setIcon(icon(icon_name, self))
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
            a.setShortcutContext(Qt.WindowShortcut)
        a.setCheckable(checkable)
        if tip or shortcut:
            a.setToolTip(f"{tip or text.replace('&', '')}" + (f"  ({QKeySequence(shortcut).toString()})" if shortcut else ""))
        a.triggered.connect(fn)
        self.addAction(a)   # shortcuts work wherever focus is
        return a

    def _build_ribbon(self) -> None:
        rb = Ribbon(self)
        self.setMenuWidget(rb)
        self.ribbon = rb
        A = self._a
        # File menu (the blue button)
        f = rb.file_menu
        f.addAction(A("&Open…", self.open_dialog, QKeySequence.Open, "document-open"))
        self.recent_menu = f.addMenu("Open &recent")
        self._fill_recent()
        f.addAction(A("&Save", self.save, QKeySequence.Save, "document-save"))
        f.addAction(A("Save &as…", self.save_as, QKeySequence.SaveAs, "document-save-as"))
        f.addSeparator()
        export = A("&Export project…", self.export_project, None, "document-export",
                   tip="Export the project as an HTML5 website")
        f.addAction(export)
        f.addAction(A("&Run project", lambda: self.preview(debug=False, first_layout=True), "Shift+F5",
                      "media-playback-start", tip="Preview from the first layout"))
        f.addSeparator()
        f.addAction(A("&Preferences…", self.preferences, "Ctrl+,", "configure", tip="Theme and folders"))
        f.addAction(A("&Import Construct 2 files…", self.import_construct2, None, "document-import",
                      tip="Copy Construct 2's runtime into Linstruct, so it no longer needs your Construct 2 folder"))
        f.addAction(A("Construct 2 &folder…", self.pick_install, None, "folder"))
        f.addAction(A("&About Linstruct", self._about, None, "help-about"))
        f.addSeparator()
        f.addAction(A("E&xit", self.close, QKeySequence.Quit))

        undo = self.ctx.undo.createUndoAction(self, "Undo")
        undo.setShortcut(QKeySequence.Undo)
        undo.setIcon(icon("edit-undo", self))
        redo = self.ctx.undo.createRedoAction(self, "Redo")
        redo.setShortcuts([QKeySequence.Redo, QKeySequence("Ctrl+Y")])
        redo.setIcon(icon("edit-redo", self))
        self.addAction(undo)
        self.addAction(redo)
        self.undo_act, self.redo_act = undo, redo

        # Home
        home = rb.page("Home")
        g = home.group("Clipboard")
        g.big(A("Paste", lambda: self._doc_do("paste"), QKeySequence.Paste, "edit-paste"))
        g.small(A("Cut", lambda: self._doc_do("cut"), QKeySequence.Cut, "edit-cut"))
        g.small(A("Copy", lambda: self._doc_do("copy"), QKeySequence.Copy, "edit-copy"))
        g.small(A("Delete", lambda: self._doc_do("delete_selected"), QKeySequence.Delete, "edit-delete"))
        g = home.group("History")
        g.small(undo)
        g.small(redo)
        g = home.group("Preview")
        self.run_act = A("Run layout", lambda: self.preview(debug=False), "F5", "media-playback-start",
                         tip="Preview the current layout in your browser")
        self.debug_act = A("Debug layout", lambda: self.preview(debug=True), "Ctrl+F5", "debug-run",
                           tip="Preview with the debugger")
        g.big(self.run_act)
        g.big(self.debug_act)
        g.big(export)
        g = home.group("Insert")
        g.big(A("New object", self._insert_object, "Ctrl+I", "list-add",
                tip="Insert a new object type (and place it in the current layout)"))
        g.big(A("Add layer", self._add_layer_here, None, "layer-new", tip="Add a layer above the current one"))
        g.small(A("New layout", lambda: self.actions.new_layout(), None, "view-preview"))
        g.small(A("New event sheet", lambda: self.actions.new_sheet(), None, "text-x-script"))
        g.small(A("New family", lambda: self.actions.new_family(), None, "folder"))
        g = home.group("Project")
        g.big(A("Save", self.save, None, "document-save"))
        g.big(A("Save as…", self.save_as, None, "document-save-as"))

        # View
        view = rb.page("View")
        g = view.group("Bars")
        for name in ("Properties", "Projects", "Layers", "Objects"):
            act = self.docks[name].toggleViewAction()
            g.small(act)
        g.small(A("Reset bars", self._default_docks, None, "view-restore"))
        g = view.group("Zoom")
        g.big(A("Zoom in", lambda: self._zoom(1.25), "Ctrl+=", "zoom-in"))
        g.big(A("Zoom out", lambda: self._zoom(0.8), "Ctrl+-", "zoom-out"))
        g.small(A("100%", lambda: self._zoom_to(1.0), "Ctrl+1", "zoom-original"))
        g.small(A("Fit layout", self._fit, "Ctrl+0", "zoom-fit-best"))
        g = view.group("Grid")
        self.snap_act = A("Snap to grid", lambda on: self._view_set("set_snap", on), None, "view-grid", True)
        self.grid_act = A("Show grid", lambda on: self._view_set("set_show_grid", on), None, "view-grid", True)
        g.small(self.snap_act)
        g.small(self.grid_act)
        g = view.group("Go to")
        g.big(A("Event sheet", self._open_layout_sheet, "Ctrl+E", "text-x-script",
                tip="Open the current layout's event sheet"))

        # Events
        ev = rb.page("Events")
        g = ev.group("Add")
        g.big(A("Add event", lambda: self._doc_do("add_event"), None, "list-add", tip="Add event (E in the event sheet)"))
        g.small(A("Sub-event", lambda: self._doc_do("add_sub_event"), None, None, tip="S in the event sheet"))
        g.small(A("Condition", lambda: self._doc_do("add_condition"), None, None, tip="C in the event sheet"))
        g.small(A("Action", lambda: self._doc_do("add_action"), None, None, tip="A in the event sheet"))
        g.small(A("Comment", lambda: self._doc_do("add_comment"), None, None, tip="Q in the event sheet"))
        g.small(A("Group", lambda: self._doc_do("add_group"), None, None, tip="G in the event sheet"))
        g.small(A("Variable", lambda: self._doc_do("add_variable"), None, None, tip="V in the event sheet"))
        g = ev.group("Edit")
        g.small(A("Toggle disabled", lambda: self._doc_do("toggle_disabled"), None, None, tip="D in the event sheet"))
        g.small(A("Invert condition", lambda: self._doc_do("invert_selected"), None, None, tip="I in the event sheet"))
        g.small(A("Toggle 'Or' block", lambda: self._doc_do("toggle_or"), None, None, tip="Y in the event sheet"))
        g = ev.group("View")
        g.small(A("Collapse all", lambda: self._doc_do("collapse_all")))
        g.small(A("Expand all", lambda: self._doc_do("expand_all")))
        rb.tabs.setCurrentIndex(0)

    def _about(self) -> None:
        QMessageBox.about(self, APP,
            "<b>Linstruct</b><br>A native Linux editor for Construct 2 projects (.capx / .caproj).<br>"
            "Independent project; not affiliated with Scirra. Construct 2's own plugins and runtime are "
            "read from your installed copy.")

    def _doc_do(self, name: str) -> None:
        w = self.tabs.currentWidget()
        fn = getattr(w, name, None)
        if callable(fn):
            fn()

    def _act(self, menu, text, fn, shortcut=None) -> QAction:
        a = QAction(text, self)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        a.triggered.connect(fn)
        menu.addAction(a)
        return a

    def _fill_recent(self) -> None:
        self.recent_menu.clear()
        for p in self.settings.value("recent", [], list) or []:
            self.recent_menu.addAction(p, lambda p=p: self.open_path(p))

    # ---- project ----
    def open_dialog(self) -> None:
        if not self._maybe_save():
            return
        start = folders.projects_dir(self.settings)
        path, _ = QFileDialog.getOpenFileName(self, "Open Construct 2 project", start,
                                              "Construct 2 projects (*.capx *.caproj)")
        if path:
            self.open_path(path)

    def open_path(self, path: str) -> None:
        try:
            proj = Project.open(path)
        except (ProjectError, OSError) as e:
            QMessageBox.critical(self, "Open project", str(e))
            return
        self.settings.setValue("last_dir", str(Path(path).parent))
        recent = [path] + [p for p in (self.settings.value("recent", [], list) or []) if p != path]
        self.settings.setValue("recent", recent[:10])
        self._fill_recent()
        while self.tabs.count():
            self.tabs.removeTab(0)
        self.ctx.load(proj)

    def _loaded(self) -> None:
        self.tree.rebuild()
        self.objects.rebuild()
        self.props.show_target("project")
        self._title()
        layouts = self.ctx.c2.layouts()
        if layouts:
            self.open_layout(layouts[0])

    def save(self) -> bool:
        if self.ctx.proj is None:
            return False
        try:
            self.ctx.proj.save()
        except Exception as e:  # never lose the in-memory project on a failed save
            QMessageBox.critical(self, "Save failed", f"The project was NOT saved:\n{e}")
            return False
        self.ctx.undo.setClean()
        self._title()
        self.statusBar().showMessage(f"Saved {self.ctx.proj.path}", 5000)
        return True

    def save_as(self) -> bool:
        if self.ctx.proj is None:
            return False
        path, filt = QFileDialog.getSaveFileName(self, "Save project as", str(self.ctx.proj.path),
                                                 "Single file (*.capx);;Folder project (*.caproj)")
        if not path:
            return False
        if "caproj" in filt and not path.endswith(".caproj"):
            path = str(Path(path) / self.ctx.proj.caproj_name)
        elif "capx" in filt and not path.endswith(".capx"):
            path += ".capx"
        try:
            self.ctx.proj.save(path)
        except Exception as e:
            QMessageBox.critical(self, "Save failed", f"The project was NOT saved:\n{e}")
            return False
        self.ctx.undo.setClean()
        self._title()
        return True

    def _maybe_save(self) -> bool:
        if self.ctx.proj is None or self.ctx.undo.isClean():
            return True
        r = QMessageBox.question(self, APP, "Save changes to the project?",
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if r == QMessageBox.Save:
            return self.save()
        return r == QMessageBox.Discard

    def closeEvent(self, e) -> None:
        if self._maybe_save():
            self.actions.external.cleanup()
            if getattr(self, "_preview", None) is not None:
                self._preview.close()
                self._preview = None
            self.settings.setValue("win_state", self.saveState())
            self.settings.setValue("win_state_version", WIN_STATE_VERSION)
            self.settings.setValue("win_geometry", self.saveGeometry())
            e.accept()
        else:
            e.ignore()

    def _title(self) -> None:
        if not shiboken6.isValid(self) or not shiboken6.isValid(self.ctx.undo):
            return   # signal delivered during shutdown
        if self.ctx.proj is None:
            self.setWindowTitle(APP)
            return
        mark = "" if self.ctx.undo.isClean() else " *"
        self.setWindowTitle(f"{self.ctx.c2.name}{mark} — {self.ctx.proj.path} — {APP}")

    def pick_install(self) -> None:
        if folders.c2_install_locked():
            QMessageBox.information(self, APP, "The Construct 2 folder is set by your Nix configuration:\n"
                                    + self.ctx.c2_install)
            return
        d = QFileDialog.getExistingDirectory(self, "Construct 2 install folder (contains exporters/)",
                                             self.ctx.c2_install or str(Path.home()))
        if d:
            self.set_install(d)

    def import_construct2(self) -> bool:
        from .c2files import ImportDialog
        from .. import c2import
        cur = self.ctx.c2_install
        suggested = "" if (not cur or Path(cur) == c2import.data_dir()) else cur
        d = ImportDialog(self, suggested)
        if not d.exec() or d.meta is None:
            return False
        if folders.c2_install_locked():
            QMessageBox.information(self, APP, "Imported. Your Nix configuration sets the Construct 2 folder "
                                    "(c2Install), so that folder stays in use.")
            return True
        ok = self.set_install(str(c2import.data_dir()))
        if ok:
            QMessageBox.information(self, APP, f"Imported {d.meta['files']} files. Linstruct now uses its own "
                                    "copy and no longer needs your Construct 2 folder.")
        return ok

    def offer_import(self) -> None:
        """First launch with a Construct 2 folder found but nothing imported: offer the import once."""
        from .. import c2import
        if (c2import.imported_dir() is not None or folders.c2_install_locked() or not self.ctx.c2_install
                or os.environ.get(c2import.ENV_IMPORT) or self.settings.value("import_offered", "") == "1"):
            return
        box = QMessageBox(self)
        box.setWindowTitle("Import Construct 2 files?")
        box.setText(f"Linstruct found Construct 2 in:\n{self.ctx.c2_install}\n\n"
                    "Copy the files Linstruct needs into Linstruct (about 15 MB), so it keeps working "
                    "without that folder (and without Wine / Bottles)?")
        yes = box.addButton("Import", QMessageBox.AcceptRole)
        box.addButton("Not now", QMessageBox.RejectRole)
        never = box.addButton("Don't ask again", QMessageBox.DestructiveRole)
        box.exec()
        if box.clickedButton() is never:
            self.settings.setValue("import_offered", "1")
        elif box.clickedButton() is yes:
            from .c2files import run_import
            meta = run_import(self, self.ctx.c2_install)
            if meta is not None:
                self.settings.setValue("import_offered", "1")
                self.set_install(str(c2import.data_dir()))

    def remove_imported_construct2(self) -> None:
        from .. import c2import
        if c2import.imported_dir() is None:
            return
        if QMessageBox.question(self, APP, f"Delete Linstruct's copy of the Construct 2 files?\n{c2import.data_dir()}") \
                != QMessageBox.Yes:
            return
        was = self.settings.value("c2_install", "") == str(c2import.data_dir())
        c2import.remove()
        if was:
            self.settings.remove("c2_install")
        self.refresh_install()

    def refresh_install(self) -> None:
        """Re-resolve the Construct 2 folder (after an import / removal)."""
        d = folders.c2_install(self.settings)
        if d and d != self.ctx.c2_install:
            self.set_install(d, remember=False)
        elif not d:
            self.ctx.c2_install, self.catalog = "", Catalog()
            self.ctx.catalog = self.catalog
            icons.set_catalog(self.catalog)

    def preferences(self) -> None:
        from .preferences import PreferencesDialog
        d = PreferencesDialog(self, self.ctx.c2_install)
        if d.exec() and not folders.c2_install_locked() and d.c2_install() and d.c2_install() != self.ctx.c2_install:
            self.set_install(d.c2_install())

    def _theme_changed(self, _name: str) -> None:
        for i in range(self.tabs.count()):
            w = self.tabs.widget(i)
            if isinstance(w, EventSheetView):
                w.rebuild()
            elif hasattr(w, "viewport"):
                w.scene().update() if hasattr(w, "scene") and w.scene() else None
                w.viewport().update()

    def set_install(self, d: str, remember: bool = True) -> bool:
        cat = Catalog.load(d)
        if not cat:
            QMessageBox.warning(self, APP, "No exporters/html5/plugins folder found there.")
            return False
        if remember:
            self.settings.setValue("c2_install", d)
        self.ctx.c2_install, self.catalog = d, cat
        self.ctx.catalog = cat
        icons.set_catalog(cat)
        for i in range(self.tabs.count()):
            w = self.tabs.widget(i)
            if isinstance(w, EventSheetView):
                w.catalog = cat
                w.rebuild()
        self.statusBar().showMessage(f"Loaded {len(cat.plugins)} plugins, {len(cat.behaviors)} behaviors", 5000)
        return True

    # ---- tabs ----
    def _find_tab(self, kind, rel) -> int:
        for i in range(self.tabs.count()):
            w = self.tabs.widget(i)
            if isinstance(w, kind) and getattr(w, "layout" if kind is LayoutView else "sheet").rel == rel:
                return i
        return -1

    def open_layout(self, lay: Layout) -> None:
        i = self._find_tab(LayoutView, lay.rel)
        if i < 0:
            try:
                v = LayoutView(self.ctx, lay)
            except Exception as e:
                QMessageBox.critical(self, "Open layout", f"Could not open {lay.rel}: {e}")
                return
            v.selection_changed.connect(self.props.show_target)
            v.menu_hook = self._layout_menu
            v.double_click_hook = self._layout_double_click
            v.mouse_moved.connect(self._on_mouse)
            v.zoom_changed.connect(self._on_zoom)
            i = self.tabs.addTab(v, icon("view-preview", self), f"{lay.name}")
        self.tabs.setCurrentIndex(i)

    def open_sheet(self, es: EventSheet) -> None:
        i = self._find_tab(EventSheetView, es.rel)
        if i < 0:
            try:
                v = EventSheetView(self.ctx, es, self.catalog)
            except Exception as e:
                QMessageBox.critical(self, "Open event sheet", f"Could not open {es.rel}: {e}")
                return
            i = self.tabs.addTab(v, icon("text-x-script", self), f"{es.name}")
            self.tabs.setTabToolTip(i, f"Event sheet: {es.name}")
        self.tabs.setCurrentIndex(i)

    def _close_tab(self, i: int) -> None:
        w = self.tabs.widget(i)
        self.tabs.removeTab(i)
        if w is not None:
            try:
                self.ctx.changed.disconnect(w._on_changed)
            except (RuntimeError, AttributeError, TypeError):
                pass
            w.deleteLater()

    def current_layout_view(self) -> LayoutView | None:
        w = self.tabs.currentWidget()
        return w if isinstance(w, LayoutView) else None

    def _tab_changed(self, _i: int) -> None:
        self._fill_layers()
        v = self.current_layout_view()
        for act, on in ((self.snap_act, v is not None and v.snap), (self.grid_act, v is not None and v.show_grid)):
            act.blockSignals(True)
            act.setChecked(on)
            act.setEnabled(v is not None)
            act.blockSignals(False)
        if v is not None:
            self.props.show_target(v.layout)
            self._on_zoom(v.zoom())
            self.st_layer.setText(f"Active layer: {v.current_layer or '-'}")
        else:
            self.st_zoom.setText("")
            self.st_mouse.setText("")
            self.st_layer.setText("")

    def _fill_layers(self) -> None:
        self.layers.blockSignals(True)
        self.layers.clear()
        v = self.current_layout_view()
        if v is not None and v.layout.rel in self.ctx.proj.files:
            for l in reversed(v.layout.layers()):   # top layer first, like C2
                it = QListWidgetItem(l.name + ("   🔒" if l.name in v.locked_layers else ""))
                it.setData(ROLE, l.name)
                it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                it.setCheckState(Qt.Unchecked if l.name in v.hidden_layers else Qt.Checked)
                self.layers.addItem(it)
                if l.name == v.current_layer:
                    self.layers.setCurrentItem(it)
        self.layers.blockSignals(False)

    def _layer_menu(self, pos) -> None:
        v, it = self.current_layout_view(), self.layers.itemAt(pos)
        if v is None:
            return
        a, lay = self.actions, v.layout.name
        m = QMenu(self)
        if it is None:
            m.addAction(icon("list-add", self), "Add layer at top…", lambda: a.add_layer(lay))
            m.exec(self.layers.mapToGlobal(pos))
            return
        name = it.data(ROLE)
        locked = name in v.locked_layers
        m.addAction(icon("list-add", self), "Add layer above…", lambda: a.add_layer(lay, name))
        m.addAction("Rename…", lambda: a.rename_layer(lay, name))
        m.addAction(icon("edit-delete", self), "Delete…", lambda: a.delete_layer(lay, name))
        m.addSeparator()
        m.addAction(icon("go-up", self), "Move up", lambda: a.move_layer(lay, name, 1))
        m.addAction(icon("go-down", self), "Move down", lambda: a.move_layer(lay, name, -1))
        m.addSeparator()
        sel = [i.uid for i in v.selected_instances()]
        act = m.addAction("Move selected instances here", lambda: a.move_to_layer(lay, sel, name))
        act.setEnabled(bool(sel))
        m.addAction("Unlock layer" if locked else "Lock layer",
                    lambda: (v.set_layer_locked(name, not locked), self._fill_layers()))
        m.addAction("Layer effects…", lambda: a.edit_effects(("layer", lay, name)))
        m.addAction("Properties", lambda: self.props.show_target(LayerRef(v.layout.rel, name)))
        m.exec(self.layers.mapToGlobal(pos))

    def _view_set(self, method: str, on: bool) -> None:
        v = self.current_layout_view()
        if v is not None:
            getattr(v, method)(on)

    def _layer_toggled(self, it: QListWidgetItem) -> None:
        v = self.current_layout_view()
        if v is not None:
            v.set_layer_hidden(it.data(ROLE), it.checkState() != Qt.Checked)

    def _layer_selected(self, it: QListWidgetItem | None, _prev) -> None:
        v = self.current_layout_view()
        if v is not None and it is not None:
            v.current_layer = it.data(ROLE)
            self.st_layer.setText(f"Active layer: {v.current_layer}")
            self.props.show_target(LayerRef(v.layout.rel, v.current_layer))

    def _structure_changed(self, rel: str) -> None:
        proj = self.ctx.proj
        if proj is None:
            return
        if rel in ("", proj.caproj_name) or rel.startswith(("Animations/", "Textures/")):
            self._pending_structure = True
            if not getattr(self, "_structure_timer", False):
                self._structure_timer = True
                from PySide6.QtCore import QTimer
                QTimer.singleShot(0, self._rebuild_structure)
        v = self.current_layout_view()
        if v is not None and rel in ("", v.layout.rel):
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, self._fill_layers)
        self._title()

    def _rebuild_structure(self) -> None:
        self._structure_timer = False
        if not shiboken6.isValid(self) or self.ctx.proj is None:
            return
        icons.forget_project(self.ctx.c2)
        self.tree.rebuild()
        self.objects.rebuild()
        # tabs whose layout / event sheet no longer exists (deleted, or a rename was undone elsewhere)
        for i in reversed(range(self.tabs.count())):
            w = self.tabs.widget(i)
            doc = getattr(w, "layout", None) if isinstance(w, LayoutView) else getattr(w, "sheet", None)
            if isinstance(w, (LayoutView, EventSheetView)):
                if doc.rel not in self.ctx.proj.files:
                    self._close_tab(i)
                else:
                    self.tabs.setTabText(i, doc.name)

    def _file_renamed(self, old: str, new: str) -> None:
        """A layout / event sheet was renamed (or the rename undone): keep its tab open."""
        for i in range(self.tabs.count()):
            w = self.tabs.widget(i)
            if isinstance(w, LayoutView) and w.layout.rel == old:
                w.layout = Layout(self.ctx.proj, new)
            elif isinstance(w, EventSheetView) and w.sheet.rel == old:
                w.sheet = EventSheet(self.ctx.proj, new)

    def _layout_do(self, name: str) -> None:
        v = self.current_layout_view()
        if v is not None:
            getattr(v, name)()

    def _zoom(self, f: float) -> None:
        v = self.current_layout_view()
        if v is not None:
            v.set_zoom(v.zoom() * f)

    def _zoom_to(self, z: float) -> None:
        v = self.current_layout_view()
        if v is not None:
            v.set_zoom(z)

    def _fit(self) -> None:
        v = self.current_layout_view()
        if v is not None:
            w, h = v.layout.size
            v.fitInView(QRectF(0, 0, w, h), Qt.KeepAspectRatio)
            v.zoom_changed.emit(v.zoom())

    def _tree_menu(self, pos) -> None:
        it = self.tree.itemAt(pos)
        if it is None or self.ctx.c2 is None:
            return
        m = self._tree_menu_for(it)
        if m is not None and not m.isEmpty():
            m.exec(self.tree.viewport().mapToGlobal(pos))

    def _folder_menu(self, m: QMenu, title: str, kind: str, item: str) -> None:
        """'Move to folder' submenu listing the folders of this kind."""
        tops = {"objects": 2, "layouts": 0, "events": 1}
        tree = self.ctx.c2.tree()[tops[kind]]
        sub = m.addMenu(title)

        def walk(f, path):
            sub.addAction(" / ".join(path) or "(top level)", lambda p=path: self.actions.move_to_folder(kind, item, p))
            for c in f.children:
                if isinstance(c, TreeFolder):
                    walk(c, path + (c.name,))
        walk(tree, ())

    def _tree_menu_for(self, it: QTreeWidgetItem) -> QMenu | None:
        obj = it.data(0, ROLE)
        a = self.actions
        m = QMenu(self)
        ico = lambda n: icon(n, self)
        if obj == "project":
            m.addAction(ico("list-add"), "Insert new object…", self._insert_object)
            m.addAction(ico("view-preview"), "Add layout…", lambda: a.new_layout())
            m.addAction(ico("text-x-script"), "Add event sheet…", lambda: a.new_sheet())
            m.addAction("Add family…", lambda: a.new_family())
            m.addSeparator()
            m.addAction("Project properties", lambda: self.props.show_target("project"))
        elif isinstance(obj, tuple) and obj[0] == "folder":
            _, kind, path = obj
            if kind == "layouts":
                m.addAction(ico("view-preview"), "Add layout…", lambda: a.new_layout(path))
            elif kind == "events":
                m.addAction(ico("text-x-script"), "Add event sheet…", lambda: a.new_sheet(path))
            elif kind == "objects":
                m.addAction(ico("list-add"), "Insert new object…", lambda: self._insert_object(path))
            elif kind == "families":
                m.addAction("Add family…", lambda: a.new_family())
            elif kind in ("sounds", "music", "files"):
                m.addAction(ico("document-import"), f"Import {kind}…", lambda: a.import_files(kind, path))
            if kind != "families":
                m.addAction(ico("folder-new"), "Add folder…", lambda: a.new_folder(kind, path))
            if path and kind in ("layouts", "events", "objects"):
                m.addAction("Rename folder…", lambda: a.rename_folder(kind, path))
                m.addAction(ico("edit-delete"), "Delete folder…", lambda: a.delete_folder(kind, path))
        elif isinstance(obj, Layout):
            name = obj.name
            m.addAction(ico("document-open"), "Open layout", lambda: self.open_layout(obj))
            if obj.event_sheet:
                es = self.ctx.c2.event_sheet(obj.event_sheet)
                if es is not None:
                    m.addAction(ico("text-x-script"), "Open event sheet", lambda: self.open_sheet(es))
            m.addAction(ico("media-playback-start"), "Run this layout",
                        lambda: (self.open_layout(obj), self.preview(debug=False)))
            m.addSeparator()
            m.addAction("Rename…", lambda: a.rename_layout(name))
            m.addAction(ico("edit-copy"), "Duplicate…", lambda: a.duplicate_layout(name))
            m.addAction(ico("edit-delete"), "Delete…", lambda: a.delete_layout(name))
            m.addAction("Set as first layout", lambda: a.set_first_layout(name))
            m.addAction("Layout effects…", lambda: a.edit_effects(("layout", name)))
            self._folder_menu(m, "Move to folder", "layouts", name)
            m.addSeparator()
            m.addAction("Properties", lambda: self.props.show_target(obj))
        elif isinstance(obj, EventSheet):
            name = obj.name
            m.addAction(ico("document-open"), "Open event sheet", lambda: self.open_sheet(obj))
            m.addSeparator()
            m.addAction("Rename…", lambda: a.rename_sheet(name))
            m.addAction(ico("edit-delete"), "Delete…", lambda: a.delete_sheet(name))
            self._folder_menu(m, "Move to folder", "events", name)
            m.addSeparator()
            m.addAction("Properties", lambda: self.props.show_target(obj))
        elif isinstance(obj, ObjectType) or (isinstance(obj, tuple) and obj[0] == "member"):
            name = obj.name if isinstance(obj, ObjectType) else obj[2]
            ot = self.ctx.c2.object_type(name)
            if ot is None:
                return None
            if ot.animations():
                m.addAction("Edit animations…", lambda: a.edit_animations(name))
            elif ot.el.find("texture") is not None:
                m.addAction("Edit image…", lambda: a.edit_texture(name))
                m.addAction("Replace image from file…", lambda: a.replace_texture(name))
                m.addAction("Edit image in external editor", lambda: a.edit_texture_externally(name))
            m.addAction("Instance variables…", lambda: a.edit_variables(name))
            m.addAction("Behaviors…", lambda: a.edit_behaviors(name))
            m.addAction("Effects…", lambda: a.edit_effects(name))
            m.addAction("Container…", lambda: a.edit_container(name))
            m.addSeparator()
            m.addAction("Rename…", lambda: a.rename_object(name))
            m.addAction(ico("edit-copy"), "Clone object type…", lambda: a.clone_object(name))
            m.addAction(ico("edit-delete"), "Delete…", lambda: a.delete_object(name))
            fams = self.ctx.c2.families()
            sub = m.addMenu("Add to family")
            sub.addAction("New family…", lambda: a.new_family([name]))
            for f in fams:
                if f.plugin == ot.plugin and name not in f.members:
                    sub.addAction(icons.type_icon(self.ctx.c2, f.name, 16), f.name,
                                  lambda fn=f.name: a.add_to_family(name, fn))
            if isinstance(obj, tuple):
                m.addAction(f"Remove from family '{obj[1]}'", lambda: a.remove_from_family(name, obj[1]))
            if isinstance(obj, ObjectType):
                self._folder_menu(m, "Move to folder", "objects", name)
            m.addSeparator()
            m.addAction("Properties", lambda: self.props.show_target(ot))
        elif isinstance(obj, Family):
            name = obj.name
            m.addAction("Edit members…", lambda: a.edit_family(name))
            m.addAction("Instance variables…", lambda: a.edit_variables(name))
            m.addAction("Behaviors…", lambda: a.edit_behaviors(name))
            m.addAction("Effects…", lambda: a.edit_effects(name))
            m.addSeparator()
            m.addAction("Rename…", lambda: a.rename_object(name))
            m.addAction(ico("edit-delete"), "Delete…", lambda: a.delete_object(name))
            m.addSeparator()
            m.addAction("Properties", lambda: self.props.show_target(obj))
        elif isinstance(obj, tuple) and obj[0] == "file":
            _, kind, name = obj
            m.addAction(ico("document-save-as"), "Save a copy…", lambda: a.export_file(kind, name))
            m.addAction(ico("edit-delete"), "Remove…", lambda: a.remove_file(kind, name))
        return m

    def tree_command(self, it: QTreeWidgetItem, cmd: str) -> None:
        """F2 / Delete in the Projects bar."""
        obj = it.data(0, ROLE)
        a = self.actions
        if isinstance(obj, Layout):
            (a.rename_layout if cmd == "rename" else a.delete_layout)(obj.name)
        elif isinstance(obj, EventSheet):
            (a.rename_sheet if cmd == "rename" else a.delete_sheet)(obj.name)
        elif isinstance(obj, (ObjectType, Family)):
            (a.rename_object if cmd == "rename" else a.delete_object)(obj.name)
        elif isinstance(obj, tuple) and obj[0] == "folder" and obj[2] and obj[1] in ("layouts", "events", "objects"):
            (a.rename_folder if cmd == "rename" else a.delete_folder)(obj[1], obj[2])
        elif isinstance(obj, tuple) and obj[0] == "file" and cmd == "delete":
            a.remove_file(obj[1], obj[2])

    def _insert_object(self, folder: tuple[str, ...] = ()) -> None:
        v = self.current_layout_view()
        if v is not None:
            c = v.mapToScene(v.viewport().rect().center())
            self.actions.insert_object(v.layout.name, v.current_layer, (c.x(), c.y()), folder or ())
        else:
            self.actions.insert_object(folder=folder or ())

    def _layout_double_click(self, v, inst, x: float, y: float) -> None:
        if inst is None:
            self.actions.insert_object(v.layout.name, v.current_layer, (x, y))
            return
        ot = self.ctx.c2.object_type(inst.type)
        if ot is not None and ot.animations():
            self.actions.edit_animations(inst.type)
        elif ot is not None and ot.el.find("texture") is not None:
            self.actions.edit_texture(inst.type)
        else:
            self.props.show_target(inst)

    def _add_layer_here(self) -> None:
        v = self.current_layout_view()
        if v is None:
            QMessageBox.information(self, APP, "Open a layout first.")
            return
        self.actions.add_layer(v.layout.name, v.current_layer)

    def _layout_menu(self, v: LayoutView, scene_pos, global_pos) -> None:
        a = self.actions
        m = QMenu(self)
        x, y = scene_pos.x(), scene_pos.y()
        m.addAction(icon("list-add", self), "Insert new object here…",
                    lambda: a.insert_object(v.layout.name, v.current_layer, (x, y)))
        sel = v.selected_instances()
        m.addAction(icon("edit-paste", self), "Paste", v.paste)
        if sel:
            m.addAction(icon("edit-copy", self), "Copy", v.copy)
            m.addAction(icon("edit-cut", self), "Cut", v.cut)
            m.addAction(icon("edit-delete", self), "Delete", v.delete_selected)
            sub = m.addMenu("Move to layer")
            for l in reversed(v.layout.layers()):
                sub.addAction(l.name, lambda ln=l.name: a.move_to_layer(v.layout.name, [i.uid for i in sel], ln))
            if len(sel) == 1:
                t = sel[0].type
                ot = self.ctx.c2.object_type(t)
                m.addSeparator()
                if ot is not None and ot.animations():
                    m.addAction(f"Edit animations of {t}…", lambda: a.edit_animations(t))
                elif ot is not None and ot.el.find("texture") is not None:
                    m.addAction(f"Edit image of {t}…", lambda: a.edit_texture(t))
                m.addAction(f"Instance variables of {t}…", lambda: a.edit_variables(t))
                m.addAction(f"Behaviors of {t}…", lambda: a.edit_behaviors(t))
                m.addAction(f"Effects of {t}…", lambda: a.edit_effects(t))
        m.addSeparator()
        if v.current_layer:
            m.addAction(f"Effects of layer {v.current_layer}…",
                        lambda: a.edit_effects(("layer", v.layout.name, v.current_layer)))
        m.addAction("Layout effects…", lambda: a.edit_effects(("layout", v.layout.name)))
        m.addAction("Layout properties", lambda: self.props.show_target(v.layout))
        m.exec(global_pos)

    # ---- preview / debug / export ----
    def _preview_layout_name(self, first_layout: bool) -> str | None:
        if first_layout:
            return None
        w = self.tabs.currentWidget()
        if isinstance(w, LayoutView):
            return w.layout.name
        if isinstance(w, EventSheetView):   # the layout using this sheet, like C2
            for lay in self.ctx.c2.layouts():
                if lay.event_sheet == w.sheet.name:
                    return lay.name
        return None

    def preview(self, debug: bool = False, first_layout: bool = False) -> None:
        if self.ctx.proj is None:
            return
        try:
            from ..build.preview import PreviewServer
        except ImportError as e:
            QMessageBox.information(self, "Preview", f"Preview is not available: {e}")
            return
        if not self.ctx.c2_install:
            QMessageBox.warning(self, "Preview", "Preview needs Construct 2's HTML5 runtime. "
                                "Set your Construct 2 folder in File ▸ Construct 2 folder.")
            return
        try:
            if getattr(self, "_preview", None) is None:
                self._preview = PreviewServer()
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                url = self._preview.publish(self.ctx.proj, self.ctx.c2_install,
                                            self._preview_layout_name(first_layout), debug, catalog=self.catalog)
            finally:
                QApplication.restoreOverrideCursor()
        except Exception as e:
            QMessageBox.critical(self, "Preview failed", str(e))
            return
        from PySide6.QtGui import QDesktopServices
        from PySide6.QtCore import QUrl
        QDesktopServices.openUrl(QUrl(url))
        self.statusBar().showMessage(f"Preview running at {url}", 8000)

    def export_project(self) -> None:
        if self.ctx.proj is None:
            return
        from ..build.export import BuildError, export_html5, find_java
        from .export_dialog import ExportDialog
        if not self.ctx.c2_install:
            QMessageBox.warning(self, "Export", "Export needs Construct 2's HTML5 runtime. "
                                "Set your Construct 2 folder in File ▸ Construct 2 folder.")
            return
        dlg = ExportDialog(self, str(self.ctx.proj.path), find_java() is not None)
        if dlg.exec() != QDialog.Accepted:
            return
        o = dlg.options()
        out = Path(o["out_dir"])
        if out.exists() and any(out.iterdir()) and not (out / "c2runtime.js").exists():
            if QMessageBox.question(self, "Export", f"{out} is not empty. Export into it anyway?") != QMessageBox.Yes:
                return
        from PySide6.QtWidgets import QProgressDialog
        prog = QProgressDialog("Exporting…", None, 0, 0, self)
        prog.setWindowTitle("Export project")
        prog.setWindowModality(Qt.WindowModal)
        prog.setMinimumDuration(0)
        prog.show()

        def step(msg):
            prog.setLabelText(msg + "…")
            QApplication.processEvents()
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            res = export_html5(self.ctx.proj, self.ctx.c2_install, out, minify=o["minify"], obfuscate=o["obfuscate"],
                               spritesheets=o.get("spritesheets", True), catalog=self.catalog, progress=step)
        except (BuildError, OSError) as e:
            QApplication.restoreOverrideCursor()
            prog.close()
            QMessageBox.critical(self, "Export failed", str(e))
            return
        QApplication.restoreOverrideCursor()
        prog.close()
        msg = f"Exported {len(set(res.files))} files to\n{out}\n\nUpload the folder to a web server to play."
        if res.warnings:
            msg += "\n\nWarnings:\n• " + "\n• ".join(res.warnings[:10])
        QMessageBox.information(self, "Export", msg)

    def _open_layout_sheet(self) -> None:
        v = self.current_layout_view()
        if v is not None and v.layout.event_sheet:
            es = self.ctx.c2.event_sheet(v.layout.event_sheet)
            if es is not None:
                self.open_sheet(es)


OWN_CLIPBOARD_TYPES = ("application/x-linstruct-events", "application/x-linstruct-instances")


def release_clipboard() -> None:
    """Drop Linstruct's own data from the clipboard before Qt shuts down; otherwise the clipboard
    still owns it while Python tears Qt down, which crashes. (Other apps can't paste it anyway.)"""
    app = QApplication.instance()
    if app is None:
        return
    cb = app.clipboard()
    md = cb.mimeData()
    if md is not None and any(md.hasFormat(t) for t in OWN_CLIPBOARD_TYPES):
        cb.clear()


def main(argv: list[str]) -> int:
    if len(argv) > 1 and argv[1] == "--import-construct2":     # no window: linstruct --import-construct2 PATH
        from .. import c2import
        return c2import.main(argv[2:])
    app = QApplication(argv)
    app.setApplicationName(APP)
    app.setOrganizationName(APP)
    # ties windows to linstruct.desktop (Wayland app id / taskbar icon)
    app.setDesktopFileName("linstruct")
    from .theme import apply_theme
    apply_theme(app)
    bundled = Path(__file__).resolve().parent.parent / "resources" / "linstruct.svg"
    app.setWindowIcon(QIcon.fromTheme("linstruct", QIcon(str(bundled))))
    # Nix (programs.linstruct.c2ImportFrom) / $LINSTRUCT_C2_IMPORT: import or refresh before loading
    from .. import c2import
    status, msg = c2import.sync_declared()
    if status == "imported" and not folders.c2_install_locked():
        QSettings(APP, APP).setValue("c2_install", str(c2import.data_dir()))
    w = MainWindow()
    w.show()
    if msg:
        w.statusBar().showMessage(msg, 10000)
    else:
        QTimer.singleShot(0, w.offer_import)
    if len(argv) > 1 and os.path.exists(argv[1]):
        w.open_path(argv[1])
    app.aboutToQuit.connect(release_clipboard)
    return app.exec()


def run() -> None:
    """Console entry point (pyproject [project.scripts])."""
    import sys
    sys.exit(main(sys.argv))
