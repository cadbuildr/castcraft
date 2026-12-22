"""``castcraft`` command line: the same calls as the Python API, for agents and shells."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import (
    App,
    AppError,
    UnsupportedError,
    check,
    compile,
    measure,
    read,
    to_foundation,
)
from .check import VIEWS, summary
from .engine import EngineError, EngineNotFound
from .staged import SelectionEmpty


def _report(script) -> None:
    for problem in script.unsupported:
        print(f"unsupported: {problem}", file=sys.stderr)
    for problem in script.warnings:
        print(f"warning: {problem}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    """Run one command; an engine or app error is one line and exit code 1."""
    try:
        return _main(argv)
    except (AppError, EngineError, EngineNotFound, SelectionEmpty) as error:
        print(f"error: {error}", file=sys.stderr)
    except UnsupportedError as error:
        print(f"unsupported: {error}", file=sys.stderr)
    return 1


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="castcraft", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser(
        "build",
        help="foundation .py (or DAG .json) -> SolidCraft .sc with native features",
    )
    p.add_argument("source")
    p.add_argument("-o", "--out", help="the .sc to write (default: beside the source)")
    p.add_argument("--script", help="also write the command script here")
    p.add_argument(
        "--partial",
        action="store_true",
        help="write what can be built when some operations are unsupported",
    )

    p = sub.add_parser("tree", help="print a .sc design's feature tree")
    p.add_argument("design")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("code", help="foundation code from a .sc design's feature tree")
    p.add_argument("design")
    p.add_argument("-o", "--out")

    live = argparse.ArgumentParser(add_help=False)
    live.add_argument(
        "--control-dir",
        help="the running app's control folder (default: SolidCraft's own)",
    )

    p = sub.add_parser(
        "push",
        parents=[live],
        help="build a foundation .py into the running SolidCraft",
    )
    p.add_argument("source")
    p.add_argument(
        "--keep", action="store_true", help="keep what an earlier push built"
    )
    p.add_argument("--partial", action="store_true")
    p.add_argument("--json", action="store_true", help="print the result as JSON")

    p = sub.add_parser(
        "check",
        parents=[live],
        help="measure a foundation .py, built away from the open design (or the open design itself)",
    )
    p.add_argument(
        "source",
        nargs="?",
        help="a foundation .py or DAG .json; left out, the running app's design",
    )
    p.add_argument("--png", help="also draw SOURCE here")
    p.add_argument("--view", choices=VIEWS, default="iso", help="the picture's view")
    p.add_argument("--partial", action="store_true")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser(
        "live-tree", parents=[live], help="the running app's feature tree"
    )
    p.add_argument("--json", action="store_true")

    p = sub.add_parser(
        "screenshot", parents=[live], help="a picture of the running app's model"
    )
    p.add_argument("out")
    p.add_argument(
        "--window", action="store_true", help="the whole window, panels included"
    )

    args = parser.parse_args(argv)

    if args.cmd == "build":
        from . import engine

        script = compile(args.source)
        _report(script)
        if script.unsupported and not args.partial:
            print("nothing written: pass --partial to build the rest", file=sys.stderr)
            return 1
        out = args.out or str(Path(args.source).with_suffix("").with_suffix(".sc"))
        report, commands = engine.build(script.commands, out, strict=not args.partial)
        for note in report.get("castcraft_notes", []):
            print(f"warning: {note}", file=sys.stderr)
        if args.script:
            Path(args.script).write_text(json.dumps({"commands": commands}, indent=1))
        total = report.get("total", {})
        print(
            f"{out}: {len(script.features)} timeline steps, {report.get('body_count')} bodies, {total.get('volume_mm3')} mm3"
        )
        return 0
    if args.cmd == "tree":
        tree = read(args.design)
        print(json.dumps(tree.to_json(), indent=1) if args.json else tree.summary())
        return 0
    if args.cmd == "code":
        code = to_foundation(read(args.design))
        for line in code.untranslated:
            print(f"untranslated: {line}", file=sys.stderr)
        if args.out:
            Path(args.out).write_text(code.source)
        else:
            print(code.source)
        return 0
    if args.cmd == "check" and args.source:
        report = check(
            args.source, picture=args.png, view=args.view, strict=not args.partial
        )
        for warning in report["warnings"]:
            print(f"warning: {warning}", file=sys.stderr)
        if args.png:
            report["png"] = args.png
        print(json.dumps(report) if args.json else summary(report["bodies"]))
        return 0
    if args.cmd == "check" and args.png:
        parser.error("--png needs a SOURCE; use `castcraft screenshot` for the app")
    with App(args.control_dir) as app:
        if args.cmd == "check":
            bodies = measure(app)
            print(json.dumps({"bodies": bodies}) if args.json else summary(bodies))
            return 0
        if args.cmd == "push":
            script = compile(args.source)
            _report(script)
            unsupported = [str(p) for p in script.unsupported]
            if script.unsupported and not args.partial:
                if args.json:
                    print(
                        json.dumps(
                            {
                                "ok": False,
                                "detail": "unsupported: " + "; ".join(unsupported),
                            }
                        )
                    )
                print(
                    "nothing pushed: pass --partial to build the rest", file=sys.stderr
                )
                return 1
            reply = app.push(script, replace=not args.keep, strict=not args.partial)
            notes = reply.get("notes", []) if isinstance(reply, dict) else []
            for note in notes:
                print(f"warning: {note}", file=sys.stderr)
            if args.json:
                result = {
                    "ok": True,
                    "feature_count": len(script.features),
                    "features": script.feature_names,
                }
                warnings = [*(str(p) for p in script.warnings), *notes]
                if warnings:
                    result["warnings"] = warnings
                if unsupported:
                    result["detail"] = "left out: " + "; ".join(unsupported)
                print(json.dumps(result))
            else:
                print(
                    f"pushed {len(script.features)} timeline steps: "
                    + ", ".join(script.feature_names)
                )
        elif args.cmd == "live-tree":
            steps = app.tree()
            if args.json:
                features = [
                    {
                        "id": str(s.get("id")),
                        "type": str(s.get("type")),
                        "label": str(s.get("name")),
                    }
                    for s in steps
                ]
                print(json.dumps({"features": features}))
            else:
                for step in steps:
                    print(
                        f"#{step.get('id')} {step.get('type')} \"{step.get('name')}\""
                    )
        elif args.cmd == "screenshot":
            print(app.screenshot(args.out, window=args.window))
    return 0


if __name__ == "__main__":
    sys.exit(main())
