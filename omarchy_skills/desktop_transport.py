"""Qt-only transport for the existing private JSON-lines bridge.

Timeouts warn without releasing the operation lock. A malformed stream closes
stdin and drains the worker; it never terminates a potentially active apply.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
import sys

from PySide6.QtCore import QObject, Property, QProcess, QProcessEnvironment, QTimer, Signal, Slot

MAX_REQUEST = 1024 * 1024
MAX_RESPONSE = 32 * 1024 * 1024
READ_CHUNK = 64 * 1024


def runtime_failure_details(value):
    """Retain refusal reasons only; runtime evidence never grants approval."""
    if not isinstance(value, dict) or value.get("ready") is not False:
        return None
    reasons = value.get("reasons")
    if not isinstance(reasons, list) or not 0 < len(reasons) <= 128 or not all(
        isinstance(reason, str) and 0 < len(reason) <= 4096 for reason in reasons
    ):
        return None
    return {"ready": False, "reasons": reasons[:]}


def native_failure_details(value):
    """Copy only the bounded, non-authorizing native refusal contract."""
    def environment_id(item):
        return isinstance(item, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,127}", item)

    if not isinstance(value, dict) or value.get("ready") is not False or value.get("selection") not in ("subset", "all-configured", "only"):
        return None
    membership, cells = value.get("configuredLocalSnapshot"), value.get("cells")
    if not isinstance(membership, list) or len(membership) > 128 or not all(environment_id(item) for item in membership) or len(set(membership)) != len(membership):
        return None
    if not isinstance(cells, list) or not 0 < len(cells) <= 4096:
        return None
    result, seen = [], set()
    for cell in cells:
        if not isinstance(cell, dict):
            return None
        source, environment, reasons = cell.get("sourceId"), cell.get("environmentId"), cell.get("reasons")
        if not isinstance(source, str) or not re.fullmatch(r"src_[0-9a-f]{32}", source) or not environment_id(environment):
            return None
        if (source, environment) in seen or cell.get("savedIntent") not in ("on", "off", "inherit") or cell.get("configured") is not False or cell.get("configuredState") != "blocked" or cell.get("runtimeVerification") != "not verified" or cell.get("freshness") != "not-applied":
            return None
        if not isinstance(reasons, list) or not 0 < len(reasons) <= 128 or not all(isinstance(reason, str) and 0 < len(reason) <= 4096 for reason in reasons):
            return None
        seen.add((source, environment))
        result.append({"sourceId": source, "environmentId": environment, "savedIntent": cell["savedIntent"],
            "configured": False, "configuredState": "blocked", "runtimeVerification": "not verified",
            "freshness": "not-applied", "reasons": reasons[:]})
    return {"ready": False, "selection": value["selection"], "configuredLocalSnapshot": membership[:], "cells": result}


class DesktopBackend(QObject):
    completed = Signal("QVariant")
    failed = Signal(str)
    busyChanged = Signal()
    failureDetailsChanged = Signal()
    stopped = Signal()

    def __init__(self, parent=None, *, demo=False, timeout_ms=60_000, command=None):
        super().__init__(parent)
        self._busy = False
        self._failure_details = {}
        self._serial = 0
        self._queued = b""
        self._buffer = bytearray()
        self._broken = False
        self._stopping = False
        self._resetting = False
        self._process = QProcess(self)
        self._process.setProgram(sys.executable if command is None else command[0])
        args = ["-c", "from omarchy_skills.gui import main; raise SystemExit(main())"]
        self._process.setArguments((args + (["--demo"] if demo else [])) if command is None else command[1:])
        environment = QProcessEnvironment.systemEnvironment()
        package_root = str(Path(__file__).resolve().parent.parent)
        environment.insert("PYTHONPATH", package_root + (":" + environment.value("PYTHONPATH") if environment.value("PYTHONPATH") else ""))
        environment.insert("PYTHONDONTWRITEBYTECODE", "1")
        self._process.setProcessEnvironment(environment)
        self._process.started.connect(self._flush)
        self._process.readyReadStandardOutput.connect(self._read)
        self._process.readyReadStandardError.connect(self._drain_errors)
        self._process.errorOccurred.connect(self._process_error)
        self._process.finished.connect(self._finished)
        self._deadline = QTimer(self, singleShot=True, interval=timeout_ms)
        self._deadline.timeout.connect(self._timed_out)
        self._stop_deadline = QTimer(self, singleShot=True, interval=1500)
        self._stop_deadline.timeout.connect(self._terminate_idle)
        self._kill_deadline = QTimer(self, singleShot=True, interval=500)
        self._kill_deadline.timeout.connect(self._kill_idle)

    @Property(bool, notify=busyChanged)
    def busy(self):
        return self._busy

    @Property("QVariant", notify=failureDetailsChanged)
    def failureDetails(self):
        return self._failure_details

    def _clear_failure_details(self):
        self._failure_details = {}
        self.failureDetailsChanged.emit()

    def _set_busy(self, value):
        if self._busy != value:
            self._busy = value
            self.busyChanged.emit()

    @Slot("QVariant", result=bool)
    def send(self, request):
        if self._busy or self._stopping or self._broken:
            return False
        self._clear_failure_details()
        if hasattr(request, "toVariant"):
            request = request.toVariant()
        if not isinstance(request, dict):
            self.failed.emit("Invalid request to the local backend.")
            return False
        self._serial = self._serial % (2**31 - 1) + 1
        try:
            payload = json.dumps({**request, "id": self._serial}, allow_nan=False).encode("utf-8") + b"\n"
        except (ValueError, TypeError, RecursionError):
            self.failed.emit("Invalid request to the local backend.")
            return False
        if len(payload) > MAX_REQUEST:
            self.failed.emit("The request exceeds the local backend's size limit.")
            return False
        self._queued = payload
        self._set_busy(True)
        self._deadline.start()
        if self._process.state() == QProcess.ProcessState.NotRunning:
            self._process.start()
        elif self._process.state() == QProcess.ProcessState.Running:
            self._flush()
        return True

    def _flush(self):
        if self._queued:
            payload, self._queued = self._queued, b""
            if self._process.write(payload) != len(payload):
                self._protocol_error("Could not send the complete request to the local backend.")

    def _read(self):
        while self._process.bytesAvailable():
            chunk = bytes(self._process.read(READ_CHUNK))
            if self._broken:
                continue
            self._buffer.extend(chunk)
            while b"\n" in self._buffer:
                line, _, remainder = self._buffer.partition(b"\n")
                self._buffer = bytearray(remainder)
                if len(line) > MAX_RESPONSE:
                    self._protocol_error("The local backend response exceeds the size limit.")
                    break
                self._reply(line)
                if self._broken:
                    break
            if len(self._buffer) > MAX_RESPONSE:
                self._protocol_error("The local backend response exceeds the size limit.")

    def _reply(self, line):
        try:
            reply = json.loads(line)
            if not isinstance(reply, dict) or type(reply.get("id")) is not int:
                raise ValueError
            if reply["id"] != self._serial or not self._busy:
                return
            if ("error" in reply) == ("result" in reply):
                raise ValueError
            if "result" in reply and not isinstance(reply["result"], dict):
                raise ValueError
            if "error" in reply and not isinstance(reply["error"], str):
                raise ValueError
        except (ValueError, UnicodeError, RecursionError):
            self._protocol_error("Invalid response from the local backend. Wait for it to stop before retrying.")
            return
        if "error" in reply:
            details = native_failure_details(reply.get("nativeActivation"))
            self._failure_details = {"nativeActivation": details} if details else {}
            runtime_details = runtime_failure_details(reply.get("runtimeProfile"))
            if runtime_details:
                self._failure_details["runtimeProfile"] = runtime_details
            self.failureDetailsChanged.emit()
        self._deadline.stop()
        self._set_busy(False)
        if "error" in reply:
            self.failed.emit(reply["error"][:4096])
        else:
            self.completed.emit(reply["result"])

    def _protocol_error(self, message):
        if self._broken:
            return
        self._broken = True
        self._buffer.clear()
        self._queued = b""
        self._deadline.stop()
        self._process.closeWriteChannel()
        self.failed.emit(message + " If a write was interrupted, review recovery before making changes.")

    def _drain_errors(self):
        # stderr is not a protocol response and must never unlock an apply.
        self._process.setReadChannel(QProcess.ProcessChannel.StandardError)
        while self._process.bytesAvailable():
            self._process.read(READ_CHUNK)
        self._process.setReadChannel(QProcess.ProcessChannel.StandardOutput)

    def _timed_out(self):
        self.failed.emit("The operation is still running. Waiting for its response; no second operation or close will interrupt it.")

    def _process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self._deadline.stop()
            self._queued = b""
            self._set_busy(False)
            self.failed.emit("Could not start the local backend. Check Python 3.11+ and python-yaml.")
            if self._stopping:
                self.stopped.emit()

    def _finished(self, code, _status):
        self._read()
        interrupted = self._busy
        self._deadline.stop()
        self._stop_deadline.stop()
        self._kill_deadline.stop()
        self._queued = b""
        self._buffer.clear()
        self._broken = False
        self._set_busy(False)
        if interrupted or (code != 0 and not self._stopping and not self._resetting):
            self.failed.emit("Backend stopped before a confirmed response. If an apply was interrupted, review recovery before making changes.")
        if self._stopping:
            self.stopped.emit()

    @Slot(result=bool)
    def reset(self):
        if self._busy or self._stopping:
            return False
        self._clear_failure_details()
        self._resetting = True
        try:
            if self._process.state() != QProcess.ProcessState.NotRunning:
                self._process.closeWriteChannel()
                if not self._process.waitForFinished(1500):
                    self._process.terminate()
                    if not self._process.waitForFinished(500):
                        self._process.kill()
                        self._process.waitForFinished(500)
            self._broken = False
            return self._process.state() == QProcess.ProcessState.NotRunning
        finally:
            self._resetting = False

    @Slot(result=bool)
    def shutdown(self):
        if self._busy:
            return False
        self._stopping = True
        if self._process.state() == QProcess.ProcessState.NotRunning:
            return True
        self._process.closeWriteChannel()
        self._stop_deadline.start()
        return False

    def _terminate_idle(self):
        if self._stopping and not self._busy:
            self._process.terminate()
            self._kill_deadline.start()

    def _kill_idle(self):
        if self._stopping and not self._busy:
            self._process.kill()
