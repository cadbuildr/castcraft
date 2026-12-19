"""Run SolidCraft's engine headless through ``solidcraft-cli``.

The engine is the one SolidCraft itself uses (MIT / Apache-2.0). This module
only finds the CLI and calls it; nothing here needs the desktop app running.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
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
    for name in ("solidcraft-cli", "solidcraft"):
        found = shutil.which(name)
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


def build(
    commands: list[dict[str, Any]], save: str | Path
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Run a compiled script, rule-picked steps included, and save the design.

    Returns the engine's measurement and the commands as run (picks filled in).
    A script with no rule-picked step is one ``run``; otherwise the design is
    built in stages (see ``staged``), saving between them.
    """
    from .staged import resolve

    if not any("select" in c for c in commands):
        return run_script({"commands": commands}, save=save), commands
    with tempfile.TemporaryDirectory() as tmp:
        state: dict[str, Any] = {"design": None, "report": {}, "n": 0}

        def run(batch: list[dict[str, Any]]) -> None:
            state["n"] += 1
            nxt = Path(tmp) / f"stage{state['n']}.sc"
            state["report"] = run_script(
                {"commands": batch}, base=state["design"], save=nxt
            )
            state["design"] = nxt

        def query(command: str, body: str) -> Any:
            return exec_command(state["design"], command, {"body": body})

        resolved = resolve(commands, run, query)
        Path(save).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(state["design"], save)
        return state["report"], resolved
