"""Drive a running SolidCraft through its control channel.

The desktop app listens on loopback and writes its port and token to a control
folder (``SOLIDCRAFT_CONTROL_DIR`` moves it). ``App`` sends the same commands
the UI does, so what it builds shows up in the History bar as the user watches.
"""

from __future__ import annotations

import json
import os
import socket
import sys
from pathlib import Path
from typing import Any

from .compiler import Script

#: Design-property key recording which sketches the last push made.
METADATA_KEY = "com.cadbuildr.castcraft"


class AppError(RuntimeError):
    pass


def default_control_dir() -> Path:
    explicit = os.environ.get("SOLIDCRAFT_CONTROL_DIR")
    if explicit:
        return Path(explicit)
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/SolidCraft/control"
    if sys.platform == "win32":
        return (
            Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
            / "SolidCraft/control"
        )
    data = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local/share")
    return Path(data) / "solidcraft/control"


class App:
    """A connection to the running app."""

    def __init__(self, control_dir: str | Path | None = None, port: int | None = None):
        folder = Path(control_dir) if control_dir else default_control_dir()
        try:
            self.port = port or int((folder / "current.port").read_text().strip())
            self._token = (folder / f"{self.port}.token").read_text().strip()
        except (OSError, ValueError) as error:
            raise AppError(
                f"No running SolidCraft found in {folder}. Start the app (Preferences > AI turns the control channel on) "
                "or pass control_dir."
            ) from error
        self._socket = socket.create_connection(("127.0.0.1", self.port))
        self._file = self._socket.makefile("rwb")
        self._next_id = 0

    def close(self) -> None:
        self._file.close()
        self._socket.close()

    def __enter__(self) -> "App":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def call(self, method: str, **params: Any) -> Any:
        self._next_id += 1
        request: dict[str, Any] = {
            "id": self._next_id,
            "method": method,
            "params": params,
        }
        if self._next_id == 1:
            request["token"] = self._token
        self._file.write((json.dumps(request) + "\n").encode())
        self._file.flush()
        while True:
            line = self._file.readline()
            if not line:
                raise AppError("SolidCraft closed the control connection")
            reply = json.loads(line)
            if reply.get("id") != request["id"]:
                continue  # an event, not our reply
            if reply.get("error"):
                raise AppError(f"{method}: {json.dumps(reply['error'])}")
            return reply.get("result", reply)

    def execute(self, command: str, **params: Any) -> Any:
        return self.call("engine.execute", command=command, params=params)

    def batch(self, commands: list[dict[str, Any]], rollback: bool = True) -> Any:
        """Run commands in order; with ``rollback`` a failing step undoes them all."""
        result = self.call("engine.batch", commands=commands, rollback=rollback)
        if isinstance(result, dict) and result.get("failed"):
            raise AppError(f"engine.batch: {json.dumps(result['failed'])}")
        return result

    def tree(self) -> list[dict[str, Any]]:
        """The open design's timeline: each step's id, name and type."""
        result = self.call("document.inspect", timeline="summary", bodies="names")
        timeline = result.get("timeline", []) if isinstance(result, dict) else []
        return timeline.get("features", []) if isinstance(timeline, dict) else timeline

    def inspect(self, **params: Any) -> Any:
        """``document.inspect`` as SolidCraft returns it (bodies, measures, timeline)."""
        return self.call("document.inspect", **params)

    def screenshot(
        self,
        path: str | Path,
        *,
        window: bool = False,
        width: int = 1280,
        height: int = 800,
    ) -> Path:
        """A picture of the model, or of the whole window with ``window=True``."""
        path = Path(path).resolve()
        if window:
            self.call("ui.screenshot", path=str(path))
        else:
            self.call("ui.render", path=str(path), width=width, height=height)
        return path

    def bodies(self) -> list[str]:
        """The names of the open design's bodies."""
        result = self.inspect(timeline=False, bodies="names")
        bodies = result.get("bodies", []) if isinstance(result, dict) else []
        return [b["name"] if isinstance(b, dict) else str(b) for b in bodies]

    def push(self, script: Script, *, replace: bool = True, strict: bool = True) -> Any:
        """Build ``script`` in the open design, all or nothing.

        With ``replace`` every feature an earlier push made is deleted first
        (sketches, the features built on them, and the fillets, shells and
        patterns that only refer to its bodies), so pushing an edited part
        updates the design instead of stacking a second copy or leaving
        errored leftovers.
        """
        commands: list[dict[str, Any]] = []
        if replace:
            stale = self._stale_features(script)
            if stale:
                commands.append(
                    {"command": "timeline.delete", "params": {"features": stale}}
                )
        if not script.needs_topology:
            record = self._record(script.sketch_names, script.feature_names)
            return self.batch([*commands, *script.commands, record])
        # Some steps need the body built first (see ``staged``): run in stages,
        # going back to the design as it was when one of them fails.
        from .staged import resolve

        before = self.execute("edit.checkpoint")["checkpoint"]
        try:
            if commands:
                self.batch(commands)
            done = resolve(script.commands, self, strict=strict)
            names = list(dict.fromkeys([*script.feature_names, *done.names]))
            self.batch([self._record(script.sketch_names, names)])
        except BaseException:
            self.execute("edit.restore_checkpoint", checkpoint=before)
            raise
        self.execute("edit.restore_checkpoint", checkpoint=before, forget=True)
        return {"commands": done.commands, "notes": done.notes}

    @staticmethod
    def _record(sketches: list[str], features: list[str]) -> dict[str, Any]:
        """The step that notes in the design what this push made."""
        return {
            "command": "document.metadata.set",
            "params": {
                "key": METADATA_KEY,
                "value": {"sketches": sketches, "features": features},
            },
        }

    def _stale_features(self, script: Script) -> list[Any]:
        """Ids of the timeline steps an earlier push (or this script) made.

        By id, not name: a design left with duplicates by an older castcraft
        (which recorded only sketches) loses every copy.
        """
        recorded: list[str] = []
        try:
            reply = self.execute("document.metadata")
            metadata = reply.get("metadata", reply) if isinstance(reply, dict) else {}
            mine = metadata.get(METADATA_KEY) or {}
            recorded = [*mine.get("sketches", []), *mine.get("features", [])]
        except AppError:
            pass
        wanted = {*recorded, *script.feature_names}
        return [
            step.get("id") for step in self.tree() if str(step.get("name")) in wanted
        ]
