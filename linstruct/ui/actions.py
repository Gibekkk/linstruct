"""Project editing commands shared by the Projects bar, the Properties bar, the Layers bar, the
layout view and the ribbon. Each asks what it needs, then runs one undoable model edit."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QMessageBox, QWidget

from ..model import edit as E
from .context import Context
from .editors import (AnimationEditor, BehaviorsDialog, ContainerDialog, EffectsDialog, ExternalEdits, FamilyDialog,
                      InsertObjectDialog, InstanceVariablesDialog, ask_text, do_edit, pick_images)

FILE_FILTERS = {"sounds": "Audio (*.ogg *.m4a *.wav *.mp3 *.webm)", "music": "Audio (*.ogg *.m4a *.wav *.mp3 *.webm)",
                "files": "All files (*)"}


class Actions:
    def __init__(self, ctx: Context, parent: QWidget):
        self.ctx, self.parent = ctx, parent
        self.external = ExternalEdits(ctx, parent)
        self._dialogs: list = []

    @property
    def c2(self):
        return self.ctx.c2

    @property
    def cat(self):
        return self.ctx.catalog

    def _edit(self, label: str, fn):
        return do_edit(self.ctx, self.parent, label, fn)

    def _confirm(self, title: str, text: str) -> bool:
        return QMessageBox.question(self.parent, title, text) == QMessageBox.Yes

    def _keep(self, dlg) -> None:
        """Show a non-modal dialog and keep it alive until closed."""
        self._dialogs = [d for d in self._dialogs if d.isVisible()]
        self._dialogs.append(dlg)
        dlg.show()
        dlg.raise_()

    # ---- objects ----
    def insert_object(self, layout: str | None = None, layer: str | None = None, pos: tuple[float, float] | None = None,
                      folder: tuple[str, ...] = ()) -> str | None:
        """Insert New Object. Places an instance in `layout` (at `pos`, or the middle of the window)
        unless the object is a single global one (Keyboard, Mouse, ...)."""
        if self.c2 is None:
            return None
        d = InsertObjectDialog(self.ctx, self.parent)
        if not d.exec():
            return None
        pid, name, image = d.result_values()
        lay = layout or (self.c2.layouts()[0].name if self.c2.layouts() else None)
        x, y = pos if pos is not None else (self.c2.window_size[0] / 2, self.c2.window_size[1] / 2)

        def fn():
            n = E.insert_object(self.c2, self.cat, pid, name or None, folder, image)
            if lay and not E.is_singleglobal(self.cat, pid):
                E.place_instance(self.c2, self.cat, lay, layer, n, x, y)
            return n
        return self._edit(f"Insert {name or pid}", fn)

    def rename_object(self, name: str) -> str | None:
        new = ask_text(self.parent, "Rename", f"New name for '{name}':", name)
        if new and new != name:
            if self._edit(f"Rename {name}", lambda: E.rename_object(self.c2, self.cat, name, new) or True):
                return new
        return None

    def delete_object(self, name: str) -> None:
        n = E.references(self.c2, self.cat, name)
        is_fam = self.c2.family(name) is not None
        what = "family" if is_fam else "object type"
        extra = "" if is_fam else " All its instances are removed from every layout."
        if n:
            extra += f" {n} condition(s)/action(s) that use it are deleted too."
        if self._confirm(f"Delete {what}", f"Delete the {what} '{name}'?{extra}"):
            self._edit(f"Delete {name}", lambda: E.delete_object(self.c2, self.cat, name))

    def clone_object(self, name: str) -> None:
        new = ask_text(self.parent, "Clone object type", "Name of the copy:",
                       E.unique_name(E.type_names(self.c2), name))
        if new:
            self._edit(f"Clone {name}", lambda: E.clone_object(self.c2, self.cat, name, new))

    def set_global(self, name: str, on: bool) -> None:
        self._edit("Global" if on else "Not global", lambda: E.set_global(self.c2, name, on))

    def edit_variables(self, owner: str) -> None:
        InstanceVariablesDialog(self.ctx, owner, self.parent).exec()

    def edit_behaviors(self, owner: str) -> None:
        BehaviorsDialog(self.ctx, owner, self.parent).exec()

    def edit_animations(self, name: str) -> None:
        for d in self._dialogs:
            if isinstance(d, AnimationEditor) and d.type_name == name and d.isVisible():
                d.raise_()
                d.activateWindow()
                return
        self._keep(AnimationEditor(self.ctx, name, self.external, self.parent))

    def replace_texture(self, name: str) -> None:
        imgs = pick_images(self.parent)
        if imgs:
            self._edit("Replace image", lambda: E.set_texture(self.c2, name, imgs[0]))

    def edit_effects(self, owner: str) -> None:
        EffectsDialog(self.ctx, owner, self.parent).exec()

    def edit_container(self, name: str) -> None:
        ContainerDialog(self.ctx, name, self.parent).exec()

    def edit_texture(self, name: str) -> None:
        """The built-in image editor for a tiled background / texture image."""
        from .image_editor import ImageEditor
        data = self.ctx.proj.files.get(f"Textures/{name}.png") or b""
        ImageEditor(data, name, lambda d: self._edit("Edit image", lambda: E.set_texture(self.c2, name, d)),
                    self.parent).exec()

    def edit_texture_externally(self, name: str) -> None:
        data = self.ctx.proj.files.get(f"Textures/{name}.png")
        if data:
            self.external.open(f"{name}.png", data, "Edit image", lambda d: E.set_texture(self.c2, name, d))

    def edit_image(self, name: str) -> None:
        """Whatever "edit the image" means for this object: animations or its texture."""
        ot = self.c2.object_type(name)
        if ot is None:
            return
        if ot.animations():
            self.edit_animations(name)
        elif ot.el.find("texture") is not None or E.uses_texture(self.cat, ot.plugin):
            self.edit_texture(name)

    # ---- families ----
    def new_family(self, members: list[str] | None = None) -> None:
        FamilyDialog(self.ctx, None, members, self.parent).exec()

    def edit_family(self, name: str) -> None:
        FamilyDialog(self.ctx, name, None, self.parent).exec()

    def add_to_family(self, obj: str, family: str) -> None:
        fam = self.c2.family(family)
        if fam is not None and obj not in fam.members:
            self._edit(f"Add {obj} to {family}",
                       lambda: E.set_family_members(self.c2, self.cat, family, fam.members + [obj]))

    def remove_from_family(self, obj: str, family: str) -> None:
        fam = self.c2.family(family)
        if fam is None:
            return
        rest = [m for m in fam.members if m != obj]
        if not rest:
            self.delete_object(family)
        else:
            self._edit(f"Remove {obj} from {family}", lambda: E.set_family_members(self.c2, self.cat, family, rest))

    # ---- layouts and event sheets ----
    def new_layout(self, folder: tuple[str, ...] = ()) -> str | None:
        name = ask_text(self.parent, "Add layout", "Layout name:",
                        E.unique_name([l.name for l in self.c2.layouts()], "Layout 1"))
        if not name:
            return None
        sheet = QMessageBox.question(self.parent, "Add layout", "Add an event sheet for the new layout too?",
                                     QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel)
        if sheet == QMessageBox.Cancel:
            return None
        return self._edit("Add layout", lambda: E.new_layout(self.c2, name, folder, new_sheet=sheet == QMessageBox.Yes))

    def rename_layout(self, name: str) -> None:
        new = ask_text(self.parent, "Rename layout", "New name:", name)
        if new and new != name:
            self._edit("Rename layout", lambda: E.rename_layout(self.c2, self.cat, name, new))

    def delete_layout(self, name: str) -> None:
        if self._confirm("Delete layout", f"Delete the layout '{name}' and its instances? 'Go to layout' "
                                          "actions that use it are deleted too."):
            self._edit("Delete layout", lambda: E.delete_layout(self.c2, self.cat, name))

    def duplicate_layout(self, name: str) -> None:
        new = ask_text(self.parent, "Duplicate layout", "Name of the copy:",
                       E.unique_name([l.name for l in self.c2.layouts()], name + " 2"))
        if new:
            self._edit("Duplicate layout", lambda: E.duplicate_layout(self.c2, name, new))

    def set_first_layout(self, name: str) -> None:
        def fn():
            from ..model.xmlio import set_child_text
            set_child_text(self.c2.root, "first-layout", name)
            self.ctx.proj.mark_dirty(self.ctx.proj.caproj_name)
        self._edit("First layout", fn)

    def new_sheet(self, folder: tuple[str, ...] = ()) -> str | None:
        name = ask_text(self.parent, "Add event sheet", "Event sheet name:",
                        E.unique_name([e.name for e in self.c2.event_sheets()], "Event sheet 1"))
        if name:
            return self._edit("Add event sheet", lambda: E.new_event_sheet(self.c2, name, folder))
        return None

    def rename_sheet(self, name: str) -> None:
        new = ask_text(self.parent, "Rename event sheet", "New name:", name)
        if new and new != name:
            self._edit("Rename event sheet", lambda: E.rename_event_sheet(self.c2, name, new))

    def delete_sheet(self, name: str) -> None:
        if self._confirm("Delete event sheet", f"Delete the event sheet '{name}'? Layouts using it are left "
                                               "without one, and includes of it are removed."):
            self._edit("Delete event sheet", lambda: E.delete_event_sheet(self.c2, name))

    # ---- folders ----
    def new_folder(self, kind: str, path: tuple[str, ...]) -> None:
        name = ask_text(self.parent, "Add folder", "Folder name:", "New folder")
        if name:
            if kind in E.FILE_FOLDERS:
                self._edit("Add folder", lambda: self._new_file_folder(kind, path, name))
            else:
                self._edit("Add folder", lambda: E.new_folder(self.c2, kind, path, name))

    def _new_file_folder(self, kind: str, path: tuple[str, ...], name: str) -> None:
        import xml.etree.ElementTree as ET
        tag = E.FILE_FOLDERS[kind][0]
        f = E._child(self.c2.root, tag, E.CAPROJ_ORDER)
        for p in path:
            f = next(c for c in f if c.tag == "file-folder" and c.get("name") == p)
        if any(c.tag == "file-folder" and c.get("name") == name for c in f):
            raise E.EditError(f"There is already a folder called '{name}'.")
        ET.SubElement(f, "file-folder", {"name": name})
        self.ctx.proj.mark_dirty(self.ctx.proj.caproj_name)

    def rename_folder(self, kind: str, path: tuple[str, ...]) -> None:
        new = ask_text(self.parent, "Rename folder", "New name:", path[-1])
        if new and new != path[-1]:
            self._edit("Rename folder", lambda: E.rename_folder(self.c2, kind, path, new))

    def delete_folder(self, kind: str, path: tuple[str, ...]) -> None:
        if self._confirm("Delete folder", f"Delete the folder '{path[-1]}'? What it contains moves up a level."):
            self._edit("Delete folder", lambda: E.delete_folder(self.c2, kind, path))

    def move_to_folder(self, kind: str, item: str, path: tuple[str, ...]) -> None:
        self._edit("Move to folder", lambda: E.move_to_folder(self.c2, kind, item, path))

    # ---- sounds, music, files ----
    def import_files(self, kind: str, folder: tuple[str, ...] = ()) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self.parent, f"Import {kind}", str(Path.home()), FILE_FILTERS[kind])
        if not paths:
            return

        def fn():
            for p in paths:
                E.import_file(self.c2, kind, Path(p).name, Path(p).read_bytes(), folder)
        self._edit(f"Import {kind}", fn)

    def remove_file(self, kind: str, name: str) -> None:
        if self._confirm("Remove file", f"Remove '{name}' from the project?"):
            self._edit("Remove file", lambda: E.remove_project_file(self.c2, kind, name))

    def export_file(self, kind: str, name: str) -> None:
        rel = E.project_file_path(self.c2, kind, name)
        if not rel:
            return
        p, _ = QFileDialog.getSaveFileName(self.parent, "Save a copy", str(Path.home() / name))
        if p:
            Path(p).write_bytes(self.ctx.proj.files[rel])

    # ---- layers ----
    def add_layer(self, layout: str, above: str | None = None) -> None:
        lay = self.c2.layout(layout)
        if lay is None:
            return
        names = [l.name for l in lay.layers()]
        name = ask_text(self.parent, "Add layer", "Layer name:", E.unique_name(names, f"Layer {len(names)}"))
        if not name:
            return
        idx = names.index(above) + 1 if above in names else None
        self._edit("Add layer", lambda: E.add_layer(self.c2, layout, name, idx))

    def rename_layer(self, layout: str, name: str) -> None:
        new = ask_text(self.parent, "Rename layer", "New name:", name)
        if new and new != name:
            self._edit("Rename layer", lambda: E.rename_layer(self.c2, layout, name, new))

    def delete_layer(self, layout: str, name: str) -> None:
        lay = self.c2.layout(layout)
        layer = next((l for l in lay.layers() if l.name == name), None) if lay else None
        n = len(layer.instances()) if layer else 0
        if self._confirm("Delete layer", f"Delete the layer '{name}'" + (f" and its {n} instance(s)?" if n else "?")):
            self._edit("Delete layer", lambda: E.delete_layer(self.c2, layout, name))

    def move_layer(self, layout: str, name: str, delta: int) -> None:
        self._edit("Move layer", lambda: E.move_layer(self.c2, layout, name, delta))

    def move_to_layer(self, layout: str, uids: list[int], layer: str) -> None:
        self._edit("Move to layer", lambda: E.move_instances_to_layer(self.c2, layout, uids, layer))
