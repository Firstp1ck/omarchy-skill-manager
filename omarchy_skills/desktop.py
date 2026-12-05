"""Optional Qt desktop host. The application exposes no management commands."""
from __future__ import annotations

from pathlib import Path
import sys


def qml_directory() -> Path:
    return Path(__file__).resolve().parent / "qml"


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser(description="Open the SyncAgentSkills desktop window")
    parser.add_argument("--demo", action="store_true", help="use isolated temporary sample skills")
    args = parser.parse_args()
    try:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QGuiApplication, QIcon
        from PySide6.QtQml import QQmlApplicationEngine
        from .desktop_transport import DesktopBackend
    except ModuleNotFoundError as exc:
        if exc.name and exc.name.startswith("PySide6"):
            print("SyncAgentSkills requires the optional GUI dependency PySide6 (Arch: pyside6 and qt6-declarative).", file=sys.stderr)
            return 1
        raise
    app = QGuiApplication([sys.argv[0]])
    app.setApplicationName("sync-agent-skills")
    app.setApplicationDisplayName("SyncAgentSkills")
    app.setOrganizationName("Firstpick")
    app.setWindowIcon(QIcon(str(qml_directory() / "sync-agent-skills.svg")))
    backend = DesktopBackend(demo=args.demo)
    engine = QQmlApplicationEngine()
    engine.setInitialProperties({"backend": backend, "demo": args.demo})
    engine.load(QUrl.fromLocalFile(str(qml_directory() / "Desktop.qml")))
    if not engine.rootObjects():
        backend.shutdown()
        return 1
    app.aboutToQuit.connect(backend.shutdown)
    return app.exec()
