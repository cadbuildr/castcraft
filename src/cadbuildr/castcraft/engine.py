"""Run SolidCraft's engine headless through ``solidcraft-cli``.

The engine is the one SolidCraft itself uses (MIT / Apache-2.0). This module
only finds the CLI and calls it; nothing here needs the desktop app running.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any


class EngineNotFound(RuntimeError):
    pass


class EngineError(RuntimeError):
    pass


def find_cli() -> list[str]:
    """The command that runs ``solidcraft-cli``.

    Order: ``SOLIDCRAFT_CLI``; ``solidcraft-cli`` on PATH (an installed
    SolidCraft); the ``solidcraft`` command of SolidCraft's own PyPI package
    (``pip install solidcraft``), which takes the same arguments and fetches a
    checked CLI on first use.
    """
    explicit = os.environ.get("SOLIDCRAFT_CLI")
    if explicit:
        return [explicit]
    # Also beside this Python: a venv's commands are there without being on PATH.
    path = os.pathsep.join(
        [os.environ.get("PATH", ""), str(Path(sys.executable).parent)]
    )
    for name in ("solidcraft-cli", "solidcraft"):
        found = shutil.which(name, path=path)
        if found:
            return [found]
    raise EngineNotFound(
        "solidcraft-cli not found. Install SolidCraft, set SOLIDCRAFT_CLI to its solidcraft-cli, "
        "or `pip install solidcraft` (SolidCraft's own client, which downloads the CLI once)."
    )


def _run(args: list[str]) -> str:
    done = subprocess.run([*find_cli(), *args], capture_output=True, text=True)
    if done.returncode != 0:
        raise EngineError(
            (done.stderr or done.stdout).strip()
            or f"solidcraft-cli exited {done.returncode}"
        )
    return done.stdout


def run_script(
    script: dict[str, Any],
    *,
    save: str | Path | None = None,
    base: str | Path | None = None,
) -> dict[str, Any]:
    """Run a command script, optionally on top of ``base`` and saving a ``.sc``.

    Returns the engine's measurement of the result (bodies, volumes, bounds).
    A step that fails raises ``EngineError`` and nothing is written.
    """
    from .staged import is_open

    if any(is_open(c) for c in script.get("commands", [])):
        return _build_staged(script["commands"], save, base, strict=True)[0]
    with tempfile.TemporaryDirectory() as tmp:
        script_path = Path(tmp) / "script.json"
        report_path = Path(tmp) / "report.json"
        script_path.write_text(json.dumps(script))
        args = ["run", str(script_path), "--quiet", "--json-out", str(report_path)]
        if base is not None:
            args += ["--in", str(base)]
        if save is not None:
            Path(save).parent.mkdir(parents=True, exist_ok=True)
            args += ["--save", str(save)]
        _run(args)
        return json.loads(report_path.read_text()) if report_path.exists() else {}


def measure(design: str | Path) -> dict[str, Any]:
    """Rebuild a design file and measure it (``solidcraft-cli eval``)."""
    with tempfile.TemporaryDirectory() as tmp:
        report_path = Path(tmp) / "report.json"
        _run(["eval", str(design), "--quiet", "--json-out", str(report_path)])
        return json.loads(report_path.read_text())


def exec_command(design: str | Path, command: str, params: dict[str, Any]) -> Any:
    """One engine command on a saved design, its reply as JSON (``solidcraft-cli exec``)."""
    return json.loads(_run(["exec", "--in", str(design), command, json.dumps(params)]))


def snapshot(design: str | Path, picture: str | Path, *, view: str = "iso") -> Path:
    """A PNG of a saved design from one of SolidCraft's standard views."""
    picture = Path(picture).resolve()
    picture.parent.mkdir(parents=True, exist_ok=True)
    _run(["snapshot", "--in", str(design), "--out", str(picture), "--view", view])
    return picture


class Session:
    """The engine kept running, for a script that asks about what it has built.

    One ``solidcraft-cli mcp --headless`` process holding one design. It takes
    the same calls as the running app (``live.App``): see ``staged``.
    """

    def __init__(self, base: str | Path | None = None):
        self._process = subprocess.Popen(
            [*find_cli(), "mcp", "--headless", "--allow-any-path"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
        )
        self._next_id = 0
        try:
            self._rpc(
                "initialize",
                protocolVersion="2024-11-05",
                capabilities={},
                clientInfo={"name": "castcraft", "version": "1"},
            )
            if base is not None:
                self.execute("doc.open", path=str(Path(base).resolve()))
        except BaseException:
            self.close()
            raise

    def __enter__(self) -> "Session":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def close(self) -> None:
        for pipe in (self._process.stdin, self._process.stdout):
            try:
                pipe.close()  # type: ignore[union-attr]
            except OSError:
                pass
        self._process.terminate()
        try:
            self._process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self._process.kill()
            self._process.wait()

    def _rpc(self, method: str, **params: Any) -> dict[str, Any]:
        self._next_id += 1
        request = {
            "jsonrpc": "2.0",
            "id": self._next_id,
            "method": method,
            "params": params,
        }
        try:
            self._process.stdin.write(json.dumps(request) + "\n")  # type: ignore[union-attr]
            self._process.stdin.flush()  # type: ignore[union-attr]
        except OSError as error:
            raise EngineError("solidcraft-cli mcp stopped") from error
        while True:
            line = self._process.stdout.readline()  # type: ignore[union-attr]
            if not line:
                raise EngineError(f"solidcraft-cli mcp stopped during {method}")
            reply = json.loads(line)
            if reply.get("id") != self._next_id:
                continue  # a notification
            if "error" in reply:
                raise EngineError(str(reply["error"].get("message", reply["error"])))
            return reply.get("result") or {}

    def _tool(self, name: str, **arguments: Any) -> Any:
        reply = self._rpc("tools/call", name=name, arguments=arguments)
        text = "\n".join(
            c["text"] for c in reply.get("content", []) if c.get("type") == "text"
        )
        if reply.get("isError"):
            raise EngineError(text or f"{name} failed")
        try:
            return json.loads(text)
        except ValueError:
            return text

    def execute(self, command: str, **params: Any) -> Any:
        return self._tool("call_command", id=command, params=params)

    def batch(self, commands: list[dict[str, Any]]) -> Any:
        return self._tool("batch", commands=commands)

    def bodies(self) -> list[str]:
        design = self._tool("inspect_design")
        return [b["name"] for b in design.get("bodies") or [] if b.get("name")]

    def save(self, path: str | Path) -> None:
        self.execute("file.save_as", path=str(Path(path).resolve()))


def _build_staged(
    commands: list[dict[str, Any]],
    save: str | Path | None,
    base: str | Path | None,
    *,
    strict: bool,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    from .staged import resolve

    with tempfile.TemporaryDirectory() as tmp:
        made = Path(tmp) / "design.sc"
        with Session(base) as session:
            resolved = resolve(commands, session, strict=strict)
            session.save(made)
        report = measure(made)
        if resolved.notes:
            report["castcraft_notes"] = resolved.notes
        if save is not None:
            Path(save).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(made, save)
        return report, resolved.commands


def build(
    commands: list[dict[str, Any]], save: str | Path, *, strict: bool = True
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Run a compiled script, open steps included, and save the design.

    Returns the engine's measurement and the commands as run (picks filled in).
    ``report["castcraft_notes"]`` lists the steps that had to be built another
    way, or, with ``strict=False``, left out because their rule picks nothing.
    """
    from .staged import is_open

    if not any(is_open(c) for c in commands):
        return run_script({"commands": commands}, save=save), commands
    return _build_staged(commands, save, None, strict=strict)
