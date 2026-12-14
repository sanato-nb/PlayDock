"""Tray lifecycle tests do not require a desktop shell or modify actual games."""
from types import SimpleNamespace
import pytest
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication, QWidget, QDialog
from controllers.background import BackgroundControllerMixin


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    return QApplication.instance() or QApplication([])


class Window(BackgroundControllerMixin, QWidget):
    def __init__(self):
        super().__init__()
        self.library = SimpleNamespace(settings={}, save_settings=lambda: None)
        self.messages = []
        self.init_background_mode()
    def set_message(self, message):
        self.messages.append(message)
    def closeEvent(self, event):
        if not self.handle_background_close(event):
            super().closeEvent(event)


def test_close_to_tray_preserves_running_worker(app, monkeypatch):
    window = Window()
    window.library.settings["close_to_tray"] = True
    monkeypatch.setattr(window, "ensure_tray", lambda: True)
    window.install_worker = SimpleNamespace(isRunning=lambda: True)
    window.show()
    event = QCloseEvent()
    window.closeEvent(event)
    assert not event.isAccepted() and not window.isVisible()
    window.restore_from_tray()
    assert window.isVisible()
    window._exit_requested = True
    event = QCloseEvent()
    window.closeEvent(event)
    assert not event.isAccepted() and window.isVisible()
    assert window.messages
    window.install_worker = None
    event = QCloseEvent()
    window.closeEvent(event)
    assert event.isAccepted()
    window.library.settings.clear()
    window.close()


def test_close_without_tray_remains_normal(app, monkeypatch):
    window = Window()
    window.library.settings["close_to_tray"] = True
    monkeypatch.setattr(window, "ensure_tray", lambda: False)
    event = QCloseEvent()
    window.closeEvent(event)
    assert event.isAccepted()
    window.close()


def test_background_setting_saved_only_if_tray_available(app, monkeypatch):
    window = Window()
    saved = []
    window.library.save_settings = lambda: saved.append(dict(window.library.settings))
    monkeypatch.setattr(window, "ensure_tray", lambda: True)
    window.set_background_mode(True)
    window.set_background_mode(False)
    assert saved == [{"close_to_tray": True}, {"close_to_tray": False}]
    window.close()


def test_catalog_window_hidden_and_restored_without_cancelling(app, monkeypatch):
    window = Window()
    window.library.settings["close_to_tray"] = True
    monkeypatch.setattr(window, "ensure_tray", lambda: True)
    window.catalog_dialog = QDialog(window)
    window.show()
    window.catalog_dialog.show()
    app.processEvents()
    event = QCloseEvent()
    window.closeEvent(event)
    assert not event.isAccepted() and not window.isVisible()
    assert not window.catalog_dialog.isVisible()
    window.restore_from_tray()
    assert window.isVisible() and window.catalog_dialog.isVisible()
    window.catalog_dialog.close()
    window.library.settings.clear()
    window.close()


def test_failed_setting_write_rolls_back(app, monkeypatch):
    from controllers import background as module
    window = Window()
    monkeypatch.setattr(window, "ensure_tray", lambda: True)
    monkeypatch.setattr(module, "show_message", lambda *args: None)
    def fail():
        raise OSError("test write failure")
    window.library.save_settings = fail
    assert window.set_background_mode(True) is False
    assert "close_to_tray" not in window.library.settings
    window.close()
