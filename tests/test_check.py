"""Holes are counted by measuring, in a build that never touches the open design."""

import json
from pathlib import Path

import pytest

from cadbuildr.castcraft import check, cli, compile, engine, measure
from cadbuildr.castcraft.staged import resolve

from test_rebuild import HeadlessApp

EXAMPLE = Path(__file__).parents[1] / "examples" / "enclosure.py"


@pytest.fixture(autouse=True)
def no_app(monkeypatch):
    def refuse(*_):
        raise AssertionError("a check of a file must not reach the running app")

    monkeypatch.setattr(cli, "App", refuse)


def _holes(bodies):
    return [c for b in bodies for c in b["cylinders"] if c["closed"]]


def test_check_finds_every_patterned_hole(tmp_path, capsys):
    png = tmp_path / "top.png"
    args = ["check", str(EXAMPLE), "--json", "--png", str(png), "--view", "top"]
    assert cli.main(args) == 0
    report = json.loads(capsys.readouterr().out)
    (hole,) = _holes(report["bodies"])
    assert (hole["diameter"], hole["count"]) == (3.2, 4)
    assert sorted(at[:2] for at in hole["at"]) == [
        [-40, -20],
        [-40, 20],
        [40, -20],
        [40, 20],
    ]
    assert png.read_bytes().startswith(b"\x89PNG")


def test_check_prints_the_holes(capsys):
    assert cli.main(["check", str(EXAMPLE)]) == 0
    out = capsys.readouterr().out
    assert "100 x 60 x 30 mm" in out
    assert "4 x round (hole or boss), diameter 3.2" in out


def test_the_open_design_measures_the_same_and_is_left_alone():
    script = compile(str(EXAMPLE))
    with engine.Session() as session:
        resolve(script.commands, session)
        app = HeadlessApp(session)
        before = app.tree()
        assert measure(app) == check(str(EXAMPLE))["bodies"]
        assert app.tree() == before


def test_an_engine_error_is_one_line(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SOLIDCRAFT_CLI", "")
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr("sys.executable", str(tmp_path / "python"))
    assert cli.main(["check", str(EXAMPLE)]) == 1
    err = capsys.readouterr().err
    assert err.startswith("error: ") and "Traceback" not in err
