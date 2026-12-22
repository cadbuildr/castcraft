"""Pushing an edited part twice, on the real engine: no copies, nothing broken."""

import copy

import pytest

from cadbuildr.castcraft import compile_dag, engine
from cadbuildr.castcraft.live import App

from test_doc_examples import EXAMPLES


class HeadlessApp(App):
    """``live.App`` on the headless engine instead of the running app."""

    def __init__(self, session: engine.Session):
        self.session = session

    def call(self, method, **params):
        if method == "engine.batch":
            return self.session.batch(params["commands"])
        if method == "engine.execute":
            return self.session.execute(params["command"], **params["params"])
        return self.session.execute(method, **params)


# One part for each way a step is finished on the engine.
@pytest.mark.parametrize(
    "name",
    [
        "cut_features",
        "direct_edit_faces",
        "emboss_wrap",
        "enclose_box",
        "import_step",
        "patterns_solid",
        "rip_example",
        "sheet_metal_l_bracket",
        "split_full_round",
        "surfaces",
        "variable_fillet_points",
    ],
)
def test_second_push_replaces_the_first(name):
    script = compile_dag(copy.deepcopy(EXAMPLES[name]["dag"]), strict=True)
    with engine.Session() as session:
        app = HeadlessApp(session)
        session.batch(
            [{"command": "solid.box", "params": dict(length=1, width=1, height=1, name="mine", body_name="mine")}]
        )  # fmt: skip
        app.push(script)
        first = [s["name"] for s in app.tree()]
        bodies = sorted(session.bodies())
        app.push(script)
        assert [s["name"] for s in app.tree()] == first
        assert sorted(session.bodies()) == bodies
        assert "mine" in bodies and "mine" in first


def test_a_push_that_fails_leaves_the_design_as_it_was():
    script = compile_dag(
        copy.deepcopy(EXAMPLES["split_full_round"]["dag"]), strict=True
    )
    with engine.Session() as session:
        app = HeadlessApp(session)
        app.push(script)
        first = app.tree()
        broken = copy.deepcopy(script)
        broken.commands.append(
            {"command": "solid.fillet", "params": {"body": "no such body", "radius": 1}}
        )
        assert broken.needs_topology
        with pytest.raises(engine.EngineError):
            app.push(broken)
        assert app.tree() == first
