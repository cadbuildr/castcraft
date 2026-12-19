"""A second push deletes everything the first made, not only its sketches.

Fillets, shells and patterns refer to a body, not a sketch: deleting the
sketches alone left them in the timeline as errored features (seen in the
Assistant panel, 2026-12-16).
"""

from pathlib import Path

from cadbuildr.castcraft import compile
from cadbuildr.castcraft.live import METADATA_KEY, App

EXAMPLE = Path(__file__).parents[1] / "examples" / "enclosure.py"


class FakeApp(App):
    """The control channel as a timeline in memory."""

    def __init__(self):
        self.steps: list[dict] = []
        self.metadata: dict = {}
        self.deleted: list = []

    def execute(self, command, **params):
        assert command == "document.metadata"
        return {"metadata": self.metadata}

    def tree(self):
        return list(self.steps)

    def batch(self, commands, **_):
        for c in commands:
            if c["command"] == "timeline.delete":
                ids = set(c["params"]["features"])
                self.deleted += ids
                self.steps = [s for s in self.steps if s["id"] not in ids]
            elif c["command"] == "document.metadata.set":
                self.metadata[c["params"]["key"]] = c["params"]["value"]
        return {}


def test_second_push_deletes_every_feature_of_the_first():
    script = compile(str(EXAMPLE))
    app = FakeApp()
    app.metadata[METADATA_KEY] = {
        "sketches": script.sketch_names,
        "features": script.feature_names,
    }
    # The first push's steps, plus one the user added.
    app.steps = [{"id": i, "name": n} for i, n in enumerate(script.feature_names)]
    app.steps.append({"id": 99, "name": "my own chamfer"})
    stale = app._stale_features(script)
    assert stale == list(range(len(script.feature_names)))
    assert 99 not in stale
    assert any(n.endswith("Shell 3") for n in script.feature_names)


def test_old_metadata_with_sketches_only_still_clears_the_rest():
    script = compile(str(EXAMPLE))
    app = FakeApp()
    app.metadata[METADATA_KEY] = {"sketches": script.sketch_names}
    # A design an older castcraft pushed twice: every name appears twice.
    app.steps = [{"id": i, "name": n} for i, n in enumerate(script.feature_names * 2)]
    assert len(app._stale_features(script)) == 2 * len(script.feature_names)
