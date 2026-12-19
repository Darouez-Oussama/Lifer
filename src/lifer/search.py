"""Search across goals, tasks, notes and the inbox."""
from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Optional

from .db import Database
from .tasks import Tree


@dataclass
class Hit:
    kind: str                # "goal" | "task" | "note" | "inbox"
    title: str
    path: list[str]          # where it lives (goal › sub task …)
    task_id: Optional[int]   # task to open (the note's task for a note)
    goal_id: Optional[int]
    item_id: int
    done: bool = False


def _fold(s: str) -> str:
    """Lower case without accents, so 'etude' finds 'Étude'."""
    return "".join(c for c in unicodedata.normalize("NFKD", s.casefold()) if not unicodedata.combining(c))


def search(db: Database, query: str, limit: int = 40) -> list[Hit]:
    words = [_fold(w) for w in query.split() if w.strip()]
    if not words:
        return []

    def match(*texts: str) -> bool:
        hay = _fold(" ".join(t or "" for t in texts))
        return all(w in hay for w in words)

    tree = Tree(db)
    hits: list[Hit] = []
    for t in tree.by_id.values():
        if match(t.title, t.description):
            root = t
            while root.parent:
                root = root.parent
            hits.append(Hit("goal" if t.is_root else "task", t.title, t.path, t.id, root.id, t.id, t.done))
    for n in db.q("SELECT id, task_id, text, url FROM task_notes ORDER BY id DESC"):
        t = tree.get(n["task_id"])
        if t and match(n["text"], n["url"]):
            root = t
            while root.parent:
                root = root.parent
            hits.append(Hit("note", (n["text"] or n["url"]).strip().splitlines()[0][:120], t.path + [t.title],
                            t.id, root.id, n["id"]))
    for i in db.q("SELECT id, text FROM inbox ORDER BY id DESC"):
        if match(i["text"]):
            hits.append(Hit("inbox", i["text"].strip().splitlines()[0][:120], [], None, None, i["id"]))
    # open things first, then titles that start with the query, then shorter titles
    first = words[0]
    hits.sort(key=lambda h: (h.done, not _fold(h.title).startswith(first), {"goal": 0, "task": 1, "note": 2,
                                                                             "inbox": 3}[h.kind], len(h.title)))
    return hits[:limit]
