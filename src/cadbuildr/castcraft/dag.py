"""Get a foundation DAG from whatever the caller has: an object, a file, a dict."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any


def dag_of(source: Any) -> dict[str, Any]:
    """The compiler-input DAG of ``source``.

    ``source`` is a foundation Part or Assembly, a DAG dict, a ``.json`` DAG
    file, or a ``.py`` file that calls ``show()`` (or just defines a Part or
    Assembly subclass, which is then instantiated).
    """
    if isinstance(source, dict):
        return source
    if isinstance(source, (str, os.PathLike)):
        path = Path(source)
        if path.suffix == ".json":
            return json.loads(path.read_text())
        if path.suffix == ".py":
            return _dag_of_script(path)
        raise ValueError(f"expected a .py or .json file, got {path}")
    from cadbuildr.foundation import dag_utils

    return dag_utils.show_dag(source)


def _dag_of_script(path: Path) -> dict[str, Any]:
    import cadbuildr.foundation as foundation
    from cadbuildr.foundation import Assembly, Part, dag_utils

    captured: list[dict[str, Any]] = []

    def capture(obj: Any, valid_types: Any = None, *_: Any, **__: Any) -> None:
        captured.append(dag_utils.show_dag(obj, valid_types))

    saved = (dag_utils.show, foundation.show)
    dag_utils.show = capture  # type: ignore[assignment]
    foundation.show = capture  # type: ignore[assignment]
    folder = str(path.resolve().parent)
    sys.path.insert(0, folder)
    namespace: dict[str, Any] = {"__name__": "__main__", "__file__": str(path)}
    try:
        exec(compile(path.read_bytes(), str(path), "exec"), namespace)
    finally:
        dag_utils.show, foundation.show = saved  # type: ignore[assignment]
        if folder in sys.path:
            sys.path.remove(folder)
    if captured:
        return captured[-1]
    # No show(): instantiate the most-derived Part / Assembly the file defines.
    classes = [
        obj
        for obj in namespace.values()
        if isinstance(obj, type)
        and issubclass(obj, (Part, Assembly))
        and obj not in (Part, Assembly)
        and obj.__module__ == "__main__"
    ]
    classes.sort(key=lambda cls: len(cls.__mro__), reverse=True)
    if not classes:
        raise ValueError(f"{path} neither calls show() nor defines a Part or Assembly")
    return dag_utils.show_dag(classes[0]())
