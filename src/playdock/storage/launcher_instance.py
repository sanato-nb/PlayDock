"""One running launcher per data directory, with local activation only.

The lock is authoritative; a failed IPC request never opens a second writer.
No commands, paths or game data are exchanged over the local socket.
"""
from hashlib import sha256
import os
from pathlib import Path

from PySide6.QtCore import QObject, QLockFile, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket


class LauncherInstance(QObject):
    activationRequested = Signal()

    def __init__(self, store, parent=None):
        super().__init__(parent)
        directory = Path(store).resolve()
        directory.mkdir(parents=True, exist_ok=True)
        self.name = "PlayDock-" + sha256(
            os.path.normcase(str(directory)).encode("utf-8")
        ).hexdigest()[:32]
        self.lock = QLockFile(str(directory / ".playdock-session.lock"))
        # A live process can legitimately hold the lock for many days.
        self.lock.setStaleLockTime(0)
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.server.newConnection.connect(self._activate)
        self.owned = False

    def start(self):
        """Return primary, activated, busy or unavailable; never steal a live lock."""
        if not self.lock.tryLock(0):
            if self.lock.error() != QLockFile.LockError.LockFailedError:
                return "unavailable"
            socket = QLocalSocket(self)
            try:
                socket.connectToServer(self.name)
                if (socket.state() == QLocalSocket.LocalSocketState.ConnectedState
                        or socket.waitForConnected(1200)):
                    socket.disconnectFromServer()
                    return "activated"
                return "busy"
            finally:
                socket.abort()
                socket.deleteLater()
        self.owned = True
        # Removing a stale endpoint is safe only after obtaining our lock.
        QLocalServer.removeServer(self.name)
        if not self.server.listen(self.name):
            self.close()
            return "unavailable"
        return "primary"

    def _activate(self):
        while self.server.hasPendingConnections():
            socket = self.server.nextPendingConnection()
            if socket is not None:
                socket.abort()
                socket.deleteLater()
                self.activationRequested.emit()

    def close(self):
        if self.owned:
            self.server.close()
            self.lock.unlock()
            self.owned = False
