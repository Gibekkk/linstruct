"""A small ribbon bar (tabs of grouped, large tool buttons), Construct 2 style."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QMenu, QStackedWidget,
                               QStyle, QTabBar, QToolButton, QVBoxLayout, QWidget)

# theme icon name -> QStyle fallback (for desktops without an icon theme)
_FALLBACK = {
    "layer-new": QStyle.SP_FileDialogNewFolder,
    "list-add": QStyle.SP_FileDialogNewFolder,
    "document-new": QStyle.SP_FileIcon,
    "document-open": QStyle.SP_DialogOpenButton,
    "document-save": QStyle.SP_DialogSaveButton,
    "document-save-as": QStyle.SP_DialogSaveButton,
    "media-playback-start": QStyle.SP_MediaPlay,
    "debug-run": QStyle.SP_MediaSeekForward,
    "document-export": QStyle.SP_DriveNetIcon,
    "edit-undo": QStyle.SP_ArrowBack,
    "edit-redo": QStyle.SP_ArrowForward,
    "edit-delete": QStyle.SP_TrashIcon,
    "edit-cut": QStyle.SP_DialogDiscardButton,
    "edit-copy": QStyle.SP_FileDialogDetailedView,
    "edit-paste": QStyle.SP_FileDialogContentsView,
    "list-add": QStyle.SP_FileDialogNewFolder,
    "view-grid": QStyle.SP_FileDialogListView,
    "zoom-in": QStyle.SP_ArrowUp,
    "zoom-out": QStyle.SP_ArrowDown,
    "zoom-original": QStyle.SP_BrowserReload,
    "zoom-fit-best": QStyle.SP_TitleBarMaxButton,
    "folder": QStyle.SP_DirIcon,
    "folder-documents": QStyle.SP_DirHomeIcon,
    "view-preview": QStyle.SP_DesktopIcon,
    "text-x-script": QStyle.SP_FileIcon,
    "help-about": QStyle.SP_MessageBoxInformation,
    "configure": QStyle.SP_ComputerIcon,
}


def icon(name: str, widget: QWidget | None = None) -> QIcon:
    ic = QIcon.fromTheme(name)
    if ic.isNull() and widget is not None and name in _FALLBACK:
        ic = widget.style().standardIcon(_FALLBACK[name])
    return ic


class RibbonGroup(QFrame):
    def __init__(self, title: str):
        super().__init__()
        self.setFrameShape(QFrame.NoFrame)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 2, 4, 0)
        outer.setSpacing(0)
        self.grid = QGridLayout()
        self.grid.setSpacing(1)
        outer.addLayout(self.grid, 1)
        lab = QLabel(title)
        lab.setAlignment(Qt.AlignHCenter)
        f = lab.font()
        f.setPointSizeF(max(6.5, f.pointSizeF() - 1.5))
        lab.setFont(f)
        lab.setEnabled(False)   # muted colour from the current style
        outer.addWidget(lab)
        self._col = 0
        self._small_row = 0

    def big(self, action: QAction) -> QToolButton:
        b = QToolButton()
        b.setDefaultAction(action)
        b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        b.setIconSize(QSize(32, 32))
        b.setAutoRaise(True)
        b.setMinimumWidth(58)
        if self._small_row:
            self._col += 1
            self._small_row = 0
        self.grid.addWidget(b, 0, self._col, 3, 1)
        self._col += 1
        return b

    def small(self, action: QAction) -> QToolButton:
        b = QToolButton()
        b.setDefaultAction(action)
        b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        b.setIconSize(QSize(16, 16))
        b.setAutoRaise(True)
        b.setSizePolicy(b.sizePolicy().horizontalPolicy(), b.sizePolicy().verticalPolicy())
        self.grid.addWidget(b, self._small_row, self._col, Qt.AlignLeft)
        self._small_row += 1
        if self._small_row == 3:
            self._small_row = 0
            self._col += 1
        return b


class RibbonPage(QWidget):
    def __init__(self):
        super().__init__()
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(2, 2, 2, 2)
        self.row.setSpacing(2)
        self.row.addStretch(1)

    def group(self, title: str) -> RibbonGroup:
        g = RibbonGroup(title)
        if self.row.count() > 1:
            sep = QFrame()
            sep.setFrameShape(QFrame.VLine)
            sep.setFrameShadow(QFrame.Sunken)
            self.row.insertWidget(self.row.count() - 1, sep)
        self.row.insertWidget(self.row.count() - 1, g)
        return g


class Ribbon(QWidget):
    """File button + tab bar + a page of tool groups per tab."""

    def _restyle(self, _name: str = "") -> None:
        from . import theme
        self.file_button.setStyleSheet(theme.file_button_style())

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        top = QHBoxLayout()
        top.setContentsMargins(2, 2, 2, 0)
        self.file_button = QToolButton()
        self.file_button.setText("  File  ")
        self.file_button.setPopupMode(QToolButton.InstantPopup)
        self.file_button.setToolButtonStyle(Qt.ToolButtonTextOnly)
        from . import theme
        self.file_button.setStyleSheet(theme.file_button_style() if theme.P else
            "QToolButton { background: #2f6db5; color: white; font-weight: bold; padding: 3px 10px;"
            " border: none; border-radius: 2px; } QToolButton::menu-indicator { image: none; }")
        theme.notifier.changed.connect(self._restyle)      # a method: disconnected when the ribbon goes
        self.file_menu = QMenu(self)
        self.file_button.setMenu(self.file_menu)
        top.addWidget(self.file_button)
        self.tabs = QTabBar()
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(False)
        top.addWidget(self.tabs, 1)
        v.addLayout(top)
        self.stack = QStackedWidget()
        self.stack.setFixedHeight(92)
        v.addWidget(self.stack)
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setFrameShadow(QFrame.Sunken)
        v.addWidget(line)
        self.tabs.currentChanged.connect(self.stack.setCurrentIndex)

    def page(self, title: str) -> RibbonPage:
        p = RibbonPage()
        self.stack.addWidget(p)
        self.tabs.addTab(title)
        return p
