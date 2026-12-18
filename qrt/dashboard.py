"""dashboard.html: one self-contained page per run (data inside, opens offline, can be archived as evidence)."""

from __future__ import annotations

import html
import json
from pathlib import Path

from .results import jsonable

TEMPLATE = Path(__file__).resolve().parent / "web" / "dashboard.html"


def render(doc: dict, title: str) -> str:
    data = json.dumps(jsonable(doc), default=str).replace("</", "<\\/")
    return TEMPLATE.read_text(encoding="utf-8").replace("__TITLE__", html.escape(title)).replace("__DATA__", data)


def write(path: Path, doc: dict, title: str) -> None:
    path.write_text(render(doc, title), encoding="utf-8")
