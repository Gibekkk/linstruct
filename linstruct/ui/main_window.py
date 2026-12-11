"""Main window."""
from __future__ import annotations

import glob
import os
from pathlib import Path

import shiboken6

from PySide6.QtCore import QMimeData, QSettings, Qt
from PySide6.QtGui import QAction, QIcon, QImage, QKeySequence, QPixmap
from PySide6.QtWidgets import (QApplication, QDockWidget, QFileDialog, QLabel,
                               QListWidget, QListWidgetItem, QMainWindow, QMessageBox,
                               QTabWidget, QTreeWidget, QTreeWidgetItem, QWidget)

from ..model.aces import Catalog
from ..model.c2 import EventSheet, Family, Layout, ObjectType, TreeFolder
from ..model.project import Project, ProjectError
from .context import Context
from .event_view import EventSheetView
from .layout_view import OBJTYPE_MIME, LayoutView
from .properties import PropertiesView

ROLE = Qt.UserRole
APP = "Linstruct"


def guess_c2_install() -> str:
    home = Path.home()
    cands = [home / "Documents/Projects/Construct/game-archives/Construct 2"]
    cands += [Path(p) for p in glob.glob(str(home / ".var/app/com.usebottles.bottles/data/bottles/bottles/*/drive_c/Program Files/Construct 2"))]
    cands += [Path(p) for p in glob.glob(str(home / ".wine*/drive_c/Program Files*/Construct 2"))]
    for c in cands:
        if (c / "exporters" / "html5" / "plugins").is_dir():
            return str(c)
    return ""


class ProjectTree(QTreeWidget):
    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win = win
        self.setHeaderHidden(True)
        self.setDragEnabled(True)
        self.itemDoubleClicked.connect(self._open)
        self.currentItemChanged.connect(self._select)

    def rebuild(self) -> None:
        self.clear()
        c2 = self.win.ctx.c2
        if c2 is None:
            return
        top = QTreeWidgetItem([c2.name])
        top.setData(0, ROLE, "project")
        self.addTopLevelItem(top)
        for folder in c2.tree():
            self._add_folder(top, folder)
        self.expandToDepth(1)

    def _add_folder(self, parent: QTreeWidgetItem, f: TreeFolder) -> None:
        it = QTreeWidgetItem([f.name])
        parent.addChild(it)
        for c in f.children:
            if isinstance(c, TreeFolder):
                self._add_folder(it, c)
                continue
            if isinstance(c, ObjectType):
                ci = QTreeWidgetItem([c.name])
                ci.setToolTip(0, c.plugin)
                img = c.preview_image()
                if img:
                    q = QImage.fromData(img)
                    if not q.isNull():
                        ci.setIcon(0, QIcon(QPixmap.fromImage(q.scaled(32, 32, Qt.KeepAspectRatio, Qt.SmoothTransformation))))
            elif isinstance(c, (Layout, EventSheet)):
                ci = QTreeWidgetItem([Path(c.rel).stem])
            elif isinstance(c, Family):
                ci = QTreeWidgetItem([f"{c.name}  ({', '.join(c.members)})"])
            else:
                ci = QTreeWidgetItem([str(c)])
            ci.setData(0, ROLE, c)
            it.addChild(ci)

    def mimeData(self, items) -> QMimeData:
        md = QMimeData()
        for it in items:
            obj = it.data(0, ROLE)
            if isinstance(obj, ObjectType):
                md.setData(OBJTYPE_MIME, obj.name.encode())
        return md

    def _open(self, it: QTreeWidgetItem, col: int) -> None:
        obj = it.data(0, ROLE)
        if isinstance(obj, Layout):
            self.win.open_layout(obj)
        elif isinstance(obj, EventSheet):
            self.win.open_sheet(obj)

    def _select(self, it: QTreeWidgetItem | None, _prev) -> None:
        if it is None:
            return
        obj = it.data(0, ROLE)
        if isinstance(obj, (ObjectType, Layout)) or obj == "project":
            self.win.props.show_target(obj)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.ctx = Context()
        self.settings = QSettings(APP, APP)
        self.ctx.c2_install = self.settings.value("c2_install", "") or guess_c2_install()
        self.catalog = Catalog.load(self.ctx.c2_install) if self.ctx.c2_install else Catalog()
        self.resize(1400, 860)

        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.setDocumentMode(True)
        self.tabs.tabCloseRequested.connect(self._close_tab)
        empty = QLabel("Open a Construct 2 project (.capx or .caproj) with File ▸ Open.")
        empty.setAlignment(Qt.AlignCenter)
        self.setCentralWidget(self.tabs)
        self.tabs.addTab(empty, "Start")

        self.tree = ProjectTree(self)
        self.props = PropertiesView(self.ctx)
        self.layers = QListWidget()
        self.layers.itemChanged.connect(self._layer_toggled)
        self.layers.currentItemChanged.connect(self._layer_selected)
        self.layers.setContextMenuPolicy(Qt.CustomContextMenu)
        self.layers.customContextMenuRequested.connect(self._layer_menu)
        self.layers.setToolTip("Tick: show in editor (not saved).  Right-click: lock/unlock.")
        for widget, title, area in ((self.tree, "Project", Qt.LeftDockWidgetArea),
                                    (self.props, "Properties", Qt.RightDockWidgetArea),
                                    (self.layers, "Layers", Qt.RightDockWidgetArea)):
            d = QDockWidget(title, self)
            d.setObjectName(title)
            d.setWidget(widget)
            self.addDockWidget(area, d)

        self.tabs.currentChanged.connect(self._tab_changed)
        self._menus()
        self.ctx.project_loaded.connect(self._loaded)
        self.ctx.undo.cleanChanged.connect(lambda _c: self._title())
        self.ctx.changed.connect(self._structure_changed)
        self._title()
        self.statusBar().showMessage(
            f"Construct 2 install: {self.ctx.c2_install}" if self.catalog else
            "No Construct 2 install found: events show raw parameters (Settings ▸ Construct 2 folder)")

    # ---- menus ----
    def _menus(self) -> None:
        mb = self.menuBar()
        f = mb.addMenu("&File")
        self._act(f, "&Open…", self.open_dialog, QKeySequence.Open)
        self.recent_menu = f.addMenu("Open &recent")
        self._fill_recent()
        self._act(f, "&Save", self.save, QKeySequence.Save)
        self._act(f, "Save &as…", self.save_as, QKeySequence.SaveAs)
        f.addSeparator()
        self._act(f, "&Quit", self.close, QKeySequence.Quit)
        e = mb.addMenu("&Edit")
        u = self.ctx.undo.createUndoAction(self, "&Undo")
        u.setShortcut(QKeySequence.Undo)
        r = self.ctx.undo.createRedoAction(self, "&Redo")
        r.setShortcut(QKeySequence.Redo)
        e.addAction(u)
        e.addAction(r)
        e.addSeparator()
        self._act(e, "&Duplicate", lambda: self._layout_do("duplicate_selected"), "Ctrl+D")
        self._act(e, "De&lete", lambda: self._layout_do("delete_selected"), QKeySequence.Delete)
        v = mb.addMenu("&View")
        self._act(v, "Zoom &in", lambda: self._zoom(1.25), "Ctrl+=")
        self._act(v, "Zoom &out", lambda: self._zoom(0.8), "Ctrl+-")
        self._act(v, "Zoom to &fit", self._fit, "Ctrl+0")
        v.addSeparator()
        self.snap_act = self._act(v, "&Snap to grid", lambda on: self._view_set("set_snap", on))
        self.snap_act.setCheckable(True)
        self.grid_act = self._act(v, "Show &grid", lambda on: self._view_set("set_show_grid", on))
        self.grid_act.setCheckable(True)
        v.addSeparator()
        self._act(v, "Open layout's &event sheet", self._open_layout_sheet, "Ctrl+E")
        s = mb.addMenu("&Settings")
        self._act(s, "Construct 2 &folder…", self.pick_install)
        h = mb.addMenu("&Help")
        self._act(h, "&About", lambda: QMessageBox.about(self, APP,
            "<b>Linstruct</b><br>A native Linux editor for Construct 2 projects (.capx / .caproj).<br>"
            "Independent project; not affiliated with Scirra. Construct 2's own plugins/runtime are "
            "read from your installed copy."))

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
        start = self.settings.value("last_dir", str(Path.home()))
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
        d = QFileDialog.getExistingDirectory(self, "Construct 2 install folder (contains exporters/)",
                                             self.ctx.c2_install or str(Path.home()))
        if not d:
            return
        cat = Catalog.load(d)
        if not cat:
            QMessageBox.warning(self, APP, "No exporters/html5/plugins folder found there.")
            return
        self.settings.setValue("c2_install", d)
        self.ctx.c2_install, self.catalog = d, cat
        for i in range(self.tabs.count()):
            w = self.tabs.widget(i)
            if isinstance(w, EventSheetView):
                w.catalog = cat
                w.rebuild()
        self.statusBar().showMessage(f"Loaded {len(cat.plugins)} plugins, {len(cat.behaviors)} behaviors", 5000)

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
            i = self.tabs.addTab(v, f"{lay.name}")
        self.tabs.setCurrentIndex(i)

    def open_sheet(self, es: EventSheet) -> None:
        i = self._find_tab(EventSheetView, es.rel)
        if i < 0:
            try:
                v = EventSheetView(self.ctx, es, self.catalog)
            except Exception as e:
                QMessageBox.critical(self, "Open event sheet", f"Could not open {es.rel}: {e}")
                return
            i = self.tabs.addTab(v, f"{es.name} (events)")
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

    def _fill_layers(self) -> None:
        self.layers.blockSignals(True)
        self.layers.clear()
        v = self.current_layout_view()
        if v is not None:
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
        if v is None or it is None:
            return
        from PySide6.QtWidgets import QMenu
        name = it.data(ROLE)
        locked = name in v.locked_layers
        m = QMenu(self)
        m.addAction("Unlock layer" if locked else "Lock layer",
                    lambda: (v.set_layer_locked(name, not locked), self._fill_layers()))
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

    def _structure_changed(self, rel: str) -> None:
        if self.ctx.proj is not None and rel == self.ctx.proj.caproj_name:
            self.tree.rebuild()
        self._title()

    def _layout_do(self, name: str) -> None:
        v = self.current_layout_view()
        if v is not None:
            getattr(v, name)()

    def _zoom(self, f: float) -> None:
        v = self.current_layout_view()
        if v is not None:
            v.scale(f, f)

    def _fit(self) -> None:
        v = self.current_layout_view()
        if v is not None:
            w, h = v.layout.size
            from PySide6.QtCore import QRectF
            v.fitInView(QRectF(0, 0, w, h), Qt.KeepAspectRatio)

    def _open_layout_sheet(self) -> None:
        v = self.current_layout_view()
        if v is not None and v.layout.event_sheet:
            es = self.ctx.c2.event_sheet(v.layout.event_sheet)
            if es is not None:
                self.open_sheet(es)


def main(argv: list[str]) -> int:
    app = QApplication(argv)
    app.setApplicationName(APP)
    app.setOrganizationName(APP)
    # ties windows to linstruct.desktop (Wayland app id / taskbar icon)
    app.setDesktopFileName("linstruct")
    bundled = Path(__file__).resolve().parent.parent / "resources" / "linstruct.svg"
    app.setWindowIcon(QIcon.fromTheme("linstruct", QIcon(str(bundled))))
    w = MainWindow()
    w.show()
    if len(argv) > 1 and os.path.exists(argv[1]):
        w.open_path(argv[1])
    return app.exec()


def run() -> None:
    """Console entry point (pyproject [project.scripts])."""
    import sys
    sys.exit(main(sys.argv))
