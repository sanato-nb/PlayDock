"""Lock and activation smoke tests with disposable data directories."""
import pytest
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication
from storage.launcher_instance import LauncherInstance


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    return QApplication.instance() or QApplication([])


def test_exclusive_lock_and_local_activation(app, tmp_path):
    first = LauncherInstance(tmp_path / "data")
    second = LauncherInstance(tmp_path / "data")
    calls = []
    first.activationRequested.connect(lambda: calls.append(True))
    try:
        assert first.start() == "primary"
        assert second.start() == "activated"
        loop = QEventLoop()
        first.activationRequested.connect(loop.quit)
        QTimer.singleShot(1500, loop.quit)
        if not calls:
            loop.exec()
        assert calls
        assert not second.owned
        second.close()
        assert first.owned
    finally:
        second.close()
        first.close()
    third = LauncherInstance(tmp_path / "data")
    try:
        assert third.start() == "primary"
    finally:
        third.close()


def test_independent_data_roots_and_busy_lock(app, tmp_path):
    first = LauncherInstance(tmp_path / "one")
    other = LauncherInstance(tmp_path / "two")
    duplicate = LauncherInstance(tmp_path / "one")
    try:
        assert first.start() == other.start() == "primary"
        assert first.name != other.name
        first.server.close()
        assert duplicate.start() == "busy"
        assert not duplicate.owned
        assert first.owned
    finally:
        duplicate.close()
        other.close()
        first.close()
