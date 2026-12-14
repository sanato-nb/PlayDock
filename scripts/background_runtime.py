"""Isolated Windows background lifecycle evidence; no real games or network."""
import argparse
import gc
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src/playdock"), str(ROOT)]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    parser.add_argument("--activate-root", type=Path)
    args = parser.parse_args()
    from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QThread, QTimer, qVersion
    from PySide6.QtWidgets import QApplication, QDialog, QSystemTrayIcon
    from storage.launcher_instance import LauncherInstance

    if args.activate_root:
        qt = QCoreApplication([])
        instance = LauncherInstance(args.activate_root)
        try:
            state = instance.start()
            print(state)
            return 0 if state == "activated" else 1
        finally:
            instance.close()
    if args.output is None:
        parser.error("--output is required")
    import psutil
    import app as launcher
    from core import Library
    from controllers import background, game_actions
    from workers import game_tasks
    from ui.dialogs.catalog_collection import CatalogCollectionDialog

    qt = QApplication([])
    qt.setQuitOnLastWindowClosed(False)
    qt.setStyle("Fusion")
    qt.setStyleSheet(launcher.STYLESHEET)
    process = psutil.Process()
    out = args.output
    out.parent.mkdir(parents=True, exist_ok=True)
    report = {"qt": qVersion(), "platform": qt.platformName(),
              "commit": subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip(),
              "checks": {}, "measurements": {},
              "physical_shell_click": "not tested",
              "status": "failed"}
    checks = report["checks"]

    def wait_until(predicate, seconds=10):
        deadline = time.monotonic() + seconds
        while not predicate():
            qt.processEvents()
            if time.monotonic() >= deadline:
                raise AssertionError("Timed out waiting for background operation")
            time.sleep(.01)
        qt.processEvents()

    def idle(ms):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    def snapshot():
        t = process.cpu_times()
        return {"cpu_seconds": t.user + t.system, "rss_mb": process.memory_info().rss / 2**20,
                "threads": process.num_threads()}

    def digest(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    with tempfile.TemporaryDirectory(prefix="playdock-background-") as directory:
        root = Path(directory)
        archives = root / "archives"
        installed = root / "installed"
        archives.mkdir()
        installed.mkdir()
        archive = archives / "Fixture Game.zip"
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("README.txt", "synthetic fixture only")
        archive_sha = digest(archive)
        lib = Library(root / "data")
        lib.change_root(installed)
        lib.change_archive_root(archives)
        lib.settings["first_run_complete"] = True
        lib.save_settings()
        launcher.Library = lambda: lib
        messages = []
        background.show_message = lambda _parent, title, message: messages.append(title)
        game_actions.show_message = lambda _parent, title, message: messages.append(title)
        game_actions.ask_yes_no = lambda *args, **kwargs: True
        instance = LauncherInstance(lib.store)
        window = None
        release = threading.Event()
        install_thread = None
        catalog_thread = None
        catalog_release = threading.Event()
        try:
            assert instance.start() == "primary"
            window = launcher.MainWindow()
            window._owns_application_lifecycle = True
            instance.activationRequested.connect(window.restore_from_tray)
            window.show()
            qt.processEvents()
            assert len(window.games) == 1
            assert not lib.settings.get("close_to_tray", False)
            report["native_tray_available"] = QSystemTrayIcon.isSystemTrayAvailable()
            # Test unavailable branch deterministically before a simulated or real tray.
            real_ensure = window.ensure_tray
            window.ensure_tray = lambda: False
            assert window.set_background_mode(True) is False
            assert not lib.settings.get("close_to_tray", False)
            checks["unavailable_tray_setting_rejected"] = True
            window.ensure_tray = real_ensure
            if not report["native_tray_available"]:
                window.ensure_tray = lambda: True
            report["tray_mode"] = "native_qt" if report["native_tray_available"] else "simulated_availability"
            assert window.set_background_mode(True)
            assert Library(lib.store).settings["close_to_tray"] is True
            checks["settings_persisted"] = True
            if report["native_tray_available"]:
                assert window._tray.isVisible()
                assert [a.text() for a in window._tray_menu.actions() if not a.isSeparator()] == [
                    "PlayDock 열기", "PlayDock 종료"]
                checks["native_qt_tray_created"] = True
            else:
                checks["native_qt_tray_created"] = "not available on runner"
            settings_sha = digest(lib.config_path)
            selected = window.games[0].id
            window.populate_games(selected)
            window.search.setText("Fixture")
            window.close()
            assert not window.isVisible()
            # Real second OS process, same directory, no additional DB writer.
            child = subprocess.run([sys.executable, __file__, "--activate-root", str(lib.store)],
                                   capture_output=True, text=True, timeout=10)
            assert child.returncode == 0, child.stderr
            assert child.stdout.strip() == "activated", child.stdout
            wait_until(window.isVisible)
            assert window.current().id == selected and window.search.text() == "Fixture"
            checks["cross_process_activation_preserves_selection"] = True

            def restore():
                if report["native_tray_available"]:
                    window._tray.activated.emit(QSystemTrayIcon.ActivationReason.Trigger)
                else:
                    window.tray_activated(QSystemTrayIcon.ActivationReason.Trigger)

            # Warm-up before measurements; Qt caches can grow on first render.
            for _ in range(5):
                window.close()
                restore()
                qt.processEvents()
            before = snapshot()
            for _ in range(50):
                window.close()
                assert not window.isVisible()
                restore()
                assert window.isVisible()
                qt.processEvents()
            gc.collect()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            after = snapshot()
            report["measurements"]["50_hide_restore_cycles"] = {"before": before, "after": after,
                                                                "rss_delta_mb": after["rss_mb"] - before["rss_mb"]}
            checks["repeated_hide_restore"] = True
            window.close()
            # Closing a child must not end the application while launcher is hidden.
            child_dialog = QDialog(window)
            child_dialog.show()
            child_dialog.close()
            child_dialog.deleteLater()
            ticks = []
            QTimer.singleShot(20, lambda: ticks.append(True))
            start = time.monotonic()
            before = snapshot()
            idle(15000)
            after = snapshot()
            elapsed = time.monotonic() - start
            assert elapsed >= 14 and ticks and not window.isVisible()
            report["measurements"]["hidden_idle"] = {"seconds": elapsed, "before": before, "after": after,
                "cpu_percent_one_core": 100 * (after["cpu_seconds"] - before["cpu_seconds"]) / elapsed,
                "rss_delta_mb": after["rss_mb"] - before["rss_mb"]}
            checks["hidden_event_loop_alive"] = True
            assert digest(lib.config_path) == settings_sha
            restore()

            # Real ZIP extraction and actual InstallThread, with a gate to make
            # closing while the worker is running reproducible on fast machines.
            original_install = game_tasks.install
            def gated_install(*a, **kw):
                if not release.wait(10):
                    raise RuntimeError("test gate timeout")
                return original_install(*a, **kw)
            game_tasks.install = gated_install
            window.install_game()
            install_thread = window.install_worker
            assert install_thread is not None and install_thread.isRunning()
            window.close()
            assert not window.isVisible() and install_thread.isRunning()
            window.exit_from_tray()
            assert window.isVisible() and install_thread.isRunning()
            window.close()
            release.set()
            wait_until(lambda: window.install_worker is None)
            assert (installed / "Fixture Game" / "README.txt").read_text() == "synthetic fixture only"
            assert digest(archive) == archive_sha
            assert "설치 완료" in messages
            restore()
            checks["real_zip_install_while_hidden"] = True
            checks["explicit_exit_blocked_during_install"] = True

            # Real progress dialog, deterministic test thread, no store network.
            class CatalogProbe(QThread):
                def run(self):
                    catalog_release.wait(10)
            catalog_thread = CatalogProbe()
            dialog = CatalogCollectionDialog(1, parent=window)
            cancelled = []
            dialog.cancelRequested.connect(lambda: cancelled.append(True))
            window.catalog_dialog = dialog
            window.catalog_worker = catalog_thread
            dialog.show()
            catalog_thread.start()
            window.close()
            assert not window.isVisible() and not dialog.isVisible()
            assert catalog_thread.isRunning() and not cancelled
            restore()
            assert dialog.isVisible()
            catalog_release.set()
            assert catalog_thread.wait(3000)
            window.catalog_worker = None
            dialog.on_complete([], interrupted=True)
            dialog.close()
            checks["catalog_dialog_and_simulated_worker_survive"] = True
            assert digest(archive) == archive_sha
            checks["original_archive_preserved"] = True
            assert window.set_background_mode(False)
            assert Library(lib.store).settings["close_to_tray"] is False
            if window._tray is not None:
                assert not window._tray.isVisible()
            checks["setting_disabled_persisted"] = True
            assert window.set_background_mode(True)
            window.close()
            assert not window.isVisible()
            # Explicit exit must actually leave the top-level Qt loop.
            QTimer.singleShot(0, window.exit_from_tray)
            watchdog = QTimer()
            watchdog.setSingleShot(True)
            watchdog.timeout.connect(lambda: qt.exit(7))
            watchdog.start(3000)
            assert qt.exec() == 0
            watchdog.stop()
            checks["explicit_exit_closes_event_loop"] = True
            report["status"] = "passed"
        finally:
            release.set()
            catalog_release.set()
            for thread in (install_thread, catalog_thread):
                if thread is not None:
                    thread.wait(15000)
            qt.processEvents()
            if window is not None:
                if window._tray is not None:
                    window._tray.hide()
                window.hide()
                window.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            instance.close()
            out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("BACKGROUND_RUNTIME", json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
