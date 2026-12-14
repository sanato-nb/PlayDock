"""Optional Windows tray lifecycle. Closing the window never cancels a task
when background mode is enabled; explicit exit waits for active operations."""
from PySide6.QtWidgets import QSystemTrayIcon, QMenu, QStyle, QApplication
from ui.dialogs.common import show_message

SETTING = "close_to_tray"
WORKERS = ("install_worker", "uninstall_worker", "catalog_worker",
           "work_lookup_worker", "identity_lookup_worker")


class BackgroundControllerMixin:
    def init_background_mode(self):
        self._tray = None
        self._tray_menu = None
        self._exit_requested = False
        self._hidden_catalog = None
        if self.library.settings.get(SETTING, False):
            self.ensure_tray()

    def ensure_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return False
        if self._tray is None:
            icon = self.windowIcon()
            if icon.isNull():
                icon = self.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)
            self._tray = QSystemTrayIcon(icon, self)
            self._tray.setToolTip("PlayDock")
            menu = QMenu(self)
            menu.addAction("PlayDock 열기", self.restore_from_tray)
            menu.addSeparator()
            menu.addAction("PlayDock 종료", self.exit_from_tray)
            self._tray_menu = menu
            self._tray.setContextMenu(menu)
            self._tray.activated.connect(self.tray_activated)
        self._tray.show()
        return self._tray.isVisible()

    def set_background_mode(self, enabled):
        enabled = bool(enabled)
        if enabled and not self.ensure_tray():
            show_message(self, "백그라운드 실행 불가", "Windows 알림 영역을 사용할 수 없습니다.")
            return False
        settings = self.library.settings
        old = settings.get(SETTING)
        settings[SETTING] = enabled
        try:
            self.library.save_settings()
        except OSError as exc:
            if old is None:
                settings.pop(SETTING, None)
            else:
                settings[SETTING] = old
            if not old and self._tray is not None:
                self._tray.hide()
            show_message(self, "설정 저장 실패", str(exc))
            return False
        if not enabled and self._tray is not None:
            self._tray.hide()
        return True

    def tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                      QSystemTrayIcon.ActivationReason.DoubleClick):
            self.restore_from_tray()

    def restore_from_tray(self):
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self.raise_()
        self.activateWindow()
        dialog, self._hidden_catalog = self._hidden_catalog, None
        if dialog is not None and dialog is getattr(self, "catalog_dialog", None):
            dialog.show()
            dialog.raise_()
            dialog.activateWindow()
        modal = QApplication.activeModalWidget()
        if modal is not None and self.isAncestorOf(modal):
            modal.raise_()
            modal.activateWindow()

    def background_tasks_active(self):
        if any(w is not None and w.isRunning()
               for w in (getattr(self, name, None) for name in WORKERS)):
            return True
        # Modal child dialogs can own independent threads (bulk artwork/title).
        # Do not exit through the tray while a modal operation is open.
        modal = QApplication.activeModalWidget()
        if modal is not None and self.isAncestorOf(modal):
            return True
        editor = getattr(self, "title_editor_window", None)
        return bool(editor is not None and editor.isVisible())

    def exit_from_tray(self):
        self._exit_requested = True
        try:
            self.close()
        finally:
            self._exit_requested = False

    def handle_background_close(self, event):
        if (not self._exit_requested and self.library.settings.get(SETTING, False)
                and self.ensure_tray()):
            event.ignore()
            # Never leave an active modal prompt inaccessible behind a tray icon.
            modal = QApplication.activeModalWidget()
            if modal is not None and self.isAncestorOf(modal):
                self.restore_from_tray()
                return True
            dialog = getattr(self, "catalog_dialog", None)
            if dialog is not None and dialog.isVisible():
                self._hidden_catalog = dialog
                dialog.hide()
            self.hide()
            return True
        if self.background_tasks_active():
            event.ignore()
            self.restore_from_tray()
            self.set_message("진행 중인 작업이나 이름 편집 창을 완료한 후 종료해 주세요.")
            return True
        if self._tray is not None:
            self._tray.hide()
        return False
