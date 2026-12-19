"""Task tree (grand task -> sub tasks -> sub-sub tasks ...) and automatic deadlines."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Iterator, Optional

from .db import Database, d2s, now_s, s2d
from .i18n import N_, _

PRIORITIES = [N_("Urgent"), N_("High"), N_("Medium"), N_("Low")]


@dataclass
class Task:
    id: int
    parent_id: Optional[int]
    title: str
    description: str
    color: int
    priority: int
    est_minutes: int
    start: Optional[date]
    due: Optional[date]
    manual: bool
    mode: str
    status: str
    completed_at: Optional[str]
    position: int
    created_at: str
    deleted: bool = False
    children: list["Task"] = field(default_factory=list)
    parent: Optional["Task"] = None
    own_logged: int = 0

    # ---- structure ----------------------------------------------------------
    @property
    def is_leaf(self) -> bool:
        return not self.children

    @property
    def is_root(self) -> bool:
        return self.parent is None

    @property
    def root(self) -> "Task":
        t = self
        while t.parent:
            t = t.parent
        return t

    @property
    def depth(self) -> int:
        d, t = 0, self
        while t.parent:
            d, t = d + 1, t.parent
        return d

    @property
    def path(self) -> list[str]:
        out, t = [], self.parent
        while t:
            out.append(t.title)
            t = t.parent
        return list(reversed(out))

    def walk(self) -> Iterator["Task"]:
        yield self
        for c in self.children:
            yield from c.walk()

    def leaves(self) -> Iterator["Task"]:
        for t in self.walk():
            if t.is_leaf:
                yield t

    # ---- effective values ---------------------------------------------------
    @property
    def done(self) -> bool:
        return self.status == "done"

    @property
    def total_est(self) -> int:
        if self.is_leaf:
            return max(0, self.est_minutes)
        return sum(c.total_est for c in self.children)

    @property
    def total_logged(self) -> int:
        return self.own_logged + sum(c.total_logged for c in self.children)

    @property
    def remaining(self) -> int:
        """Work left in minutes: 0 once finished (unused estimate is not still "to do")."""
        if self.done:
            return 0
        if self.is_leaf:
            return max(0, self.est_minutes - self.own_logged)
        return sum(c.remaining for c in self.children)

    @property
    def progress(self) -> float:
        if self.done:  # finished = 100%, whatever time it took
            return 1.0
        if self.is_leaf:
            if self.est_minutes <= 0:
                return 0.0
            return min(0.95, self.own_logged / self.est_minutes)
        tot = self.total_est
        if tot <= 0:
            done = sum(1 for c in self.children if c.done)
            return done / len(self.children)
        return sum(c.progress * c.total_est for c in self.children) / tot

    @property
    def eff_start(self) -> Optional[date]:
        t = self
        while t:
            if t.start:
                return t.start
            t = t.parent
        return None

    @property
    def eff_due(self) -> Optional[date]:
        t = self
        while t:
            if t.due:
                return t.due
            t = t.parent
        return None

    @property
    def completed_day(self) -> Optional[date]:
        return s2d(self.completed_at)


class Tree:
    """All live tasks loaded once, with logged minutes attached."""

    def __init__(self, db: Database, include_deleted: bool = False):
        rows = db.q("SELECT * FROM tasks %s ORDER BY position, id"
                    % ("" if include_deleted else "WHERE deleted=0"))
        logged = {r["task_id"]: r["m"] for r in
                  db.q("SELECT task_id, SUM(minutes) m FROM work_logs GROUP BY task_id")}
        self.by_id: dict[int, Task] = {}
        for r in rows:
            self.by_id[r["id"]] = Task(
                id=r["id"], parent_id=r["parent_id"], title=r["title"],
                description=r["description"], color=r["color"], priority=r["priority"],
                est_minutes=r["est_minutes"], start=s2d(r["start_date"]), due=s2d(r["due_date"]),
                manual=bool(r["manual_dates"]), mode=r["mode"], status=r["status"],
                completed_at=r["completed_at"], position=r["position"], created_at=r["created_at"],
                deleted=bool(r["deleted"]), own_logged=logged.get(r["id"], 0) or 0,
            )
        self.roots: list[Task] = []
        for t in self.by_id.values():
            p = self.by_id.get(t.parent_id) if t.parent_id else None
            if p:
                t.parent = p
                p.children.append(t)
            elif t.parent_id is None:
                self.roots.append(t)

    def get(self, tid: int) -> Optional[Task]:
        return self.by_id.get(tid)

    def leaves(self) -> Iterator[Task]:
        for r in self.roots:
            yield from r.leaves()


# ---------------------------------------------------------------------------
# automatic deadline layout
# ---------------------------------------------------------------------------
def layout_dates(node: Task) -> dict[int, tuple[date, date]]:
    """Compute start/due for every non-manual descendant of `node`.

    seq: children are phases one after the other, each getting a share of the
         parent window proportional to its estimated effort.
    par: children share the whole parent window.
    Manual children keep their own dates (clamped into the parent window).
    """
    out: dict[int, tuple[date, date]] = {}
    S, E = node.eff_start, node.eff_due
    if not S or not E or not node.children:
        return out
    if E < S:
        E = S
    kids = sorted(node.children, key=lambda c: (c.position, c.id))
    if node.mode == "par":
        for c in kids:
            if not c.manual:
                out[c.id] = (S, E)
    else:
        total_days = (E - S).days + 1
        weights = [max(c.total_est, 15) for c in kids]
        tot = float(sum(weights))
        cum = 0.0
        for c, w in zip(kids, weights):
            a = S + timedelta(days=int(total_days * cum / tot))
            cum += w
            b = S + timedelta(days=max(0, int(round(total_days * cum / tot)) - 1))
            if b < a:
                b = a
            if not c.manual:
                out[c.id] = (a, min(b, E))
    for c in kids:
        if c.id in out:
            c.start, c.due = out[c.id]
        else:  # manual: clamp into parent window
            if c.start and c.start < S:
                c.start = S
            if c.due and c.due > E:
                c.due = E
            out[c.id] = (c.start or S, c.due or E)
        out.update(layout_dates(c))
    return out


def phase_blocker(t: Task) -> Optional[Task]:
    """In a "phases one after another" parent, the earlier sibling that must be finished first."""
    p = t.parent
    if not p or p.mode != "seq":
        return None
    for s in p.children:
        if s.id == t.id:
            return None
        if not s.done:
            return s
    return None


def migrate_subtask_modes(db: Database) -> int:
    """One time: sub tasks used to default to "phases"; their parts may now be done in any order."""
    if db.get_setting("mig_subtask_par") == "1":
        return 0
    ids = [r["id"] for r in db.q("SELECT id FROM tasks WHERE parent_id IS NOT NULL AND mode='seq' AND deleted=0")]
    with db.tx() as c:
        c.execute("UPDATE tasks SET mode='par' WHERE parent_id IS NOT NULL AND mode='seq'")
    for r in db.q("SELECT id FROM tasks WHERE parent_id IS NULL AND deleted=0"):
        recompute_dates(db, r["id"])
    db.set_setting("mig_subtask_par", "1")
    return len(ids)


def recompute_dates(db: Database, root_id: int) -> None:
    tree = Tree(db)
    root = tree.get(root_id)
    if not root:
        return
    while root.parent:
        root = root.parent
    layout = layout_dates(root)
    with db.tx() as c:
        for tid, (a, b) in layout.items():
            c.execute("UPDATE tasks SET start_date=?, due_date=? WHERE id=?", (d2s(a), d2s(b), tid))


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------
def create_task(db: Database, title: str, parent_id: Optional[int] = None, *, description: str = "",
                color: int = 0, priority: int = 2, est_minutes: int = 60,
                start: Optional[date] = None, due: Optional[date] = None,
                manual: bool = False, mode: Optional[str] = None) -> int:
    if mode is None:  # grand tasks: phases in order; sub tasks: their parts in any order
        mode = "seq" if parent_id is None else "par"
    pos = db.scalar("SELECT COALESCE(MAX(position),0)+1 FROM tasks WHERE parent_id IS ? AND deleted=0",
                    (parent_id,), 1)
    if parent_id is not None:
        color = db.scalar("SELECT color FROM tasks WHERE id=?", (parent_id,), color)
        # a parent that receives its first child becomes "in progress"-able container
    tid = db.x(
        "INSERT INTO tasks(parent_id,title,description,color,priority,est_minutes,start_date,due_date,"
        "manual_dates,mode,position) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (parent_id, title.strip(), description.strip(), color, priority, int(est_minutes),
         d2s(start) if start else None, d2s(due) if due else None,
         1 if (manual or parent_id is None) else 0, mode, pos))
    if parent_id is not None:
        # a parent that was done gets reopened when it receives new work
        db.x("UPDATE tasks SET status='todo', completed_at=NULL WHERE id=? AND status='done'", (parent_id,))
    recompute_dates(db, tid)
    return tid


def update_task(db: Database, tid: int, **f) -> None:
    cols = {"title": "title", "description": "description", "color": "color", "priority": "priority",
            "est_minutes": "est_minutes", "start": "start_date", "due": "due_date",
            "manual": "manual_dates", "mode": "mode", "position": "position"}
    sets, vals = [], []
    for k, v in f.items():
        if k not in cols:
            continue
        if isinstance(v, date):
            v = d2s(v)
        if isinstance(v, bool):
            v = int(v)
        sets.append(f"{cols[k]}=?")
        vals.append(v)
    if not sets:
        return
    db.x(f"UPDATE tasks SET {', '.join(sets)} WHERE id=?", (*vals, tid))
    if "color" in f:  # colour follows the whole grand task
        tree = Tree(db)
        t = tree.get(tid)
        if t:
            db.many("UPDATE tasks SET color=? WHERE id=?", [(f["color"], x.id) for x in t.walk()])
    recompute_dates(db, tid)


def delete_task(db: Database, tid: int) -> Optional[dict]:
    """Soft delete (history of logged work is kept).

    Returns what is needed to undo it with restore_task."""
    tree = Tree(db)
    t = tree.get(tid)
    if not t:
        return None
    ids = [x.id for x in t.walk()]
    today = d2s(date.today())
    marks = ",".join("?" * len(ids))
    keys = [k for i in ids for k in (f"task:{i}", f"goal:{i}")]
    undo = {
        "ids": ids, "parent": t.parent_id,
        "plans": [dict(r) for r in db.q(f"SELECT * FROM daily_plans WHERE task_id IN ({marks}) AND day>=?",
                                        (*ids, today))],
        "ledger": [dict(r) for r in db.q(f"SELECT * FROM reward_ledger WHERE key IN ({','.join('?' * len(keys))})",
                                         keys)],
    }
    with db.tx() as c:
        c.executemany("UPDATE tasks SET deleted=1 WHERE id=?", [(i,) for i in ids])
        c.executemany("DELETE FROM daily_plans WHERE task_id=? AND day>=?", [(i, today) for i in ids])
        c.executemany("DELETE FROM reward_ledger WHERE key IN (?,?)", [(f"task:{i}", f"goal:{i}") for i in ids])
    if t.parent_id:
        recompute_dates(db, t.parent_id)
    return undo


def _reinsert(c, table: str, rows: list[dict]) -> None:
    for r in rows:
        cols = list(r)
        c.execute(f"INSERT OR IGNORE INTO {table}({','.join(cols)}) VALUES({','.join('?' * len(cols))})",
                  [r[k] for k in cols])


def restore_task(db: Database, undo: Optional[dict]) -> None:
    """Undo delete_task: the task, its sub tasks, today's plan rows and rewards come back."""
    if not undo:
        return
    with db.tx() as c:
        c.executemany("UPDATE tasks SET deleted=0 WHERE id=?", [(i,) for i in undo["ids"]])
        _reinsert(c, "daily_plans", undo["plans"])
        _reinsert(c, "reward_ledger", undo["ledger"])
    if undo["parent"]:
        recompute_dates(db, undo["parent"])


def move_task(db: Database, tid: int, direction: int) -> None:
    """Move up (-1) / down (+1) among siblings."""
    r = db.one("SELECT parent_id FROM tasks WHERE id=?", (tid,))
    if not r:
        return
    sibs = [x["id"] for x in db.q("SELECT id FROM tasks WHERE parent_id IS ? AND deleted=0 ORDER BY position,id",
                                  (r["parent_id"],))]
    i = sibs.index(tid)
    j = i + direction
    if not 0 <= j < len(sibs):
        return
    sibs[i], sibs[j] = sibs[j], sibs[i]
    db.many("UPDATE tasks SET position=? WHERE id=?", [(k, s) for k, s in enumerate(sibs)])
    recompute_dates(db, tid)


def reorder(db: Database, parent_id: Optional[int], ordered_ids: list[int]) -> None:
    """Put siblings in a new order (drag and drop). `ordered_ids` may be only the visible ones
    (e.g. the active goals): they take the places they had among all siblings, the others stay put."""
    sibs = [x["id"] for x in db.q("SELECT id FROM tasks WHERE parent_id IS ? AND deleted=0 ORDER BY position,id",
                                  (parent_id,))]
    moved = [i for i in ordered_ids if i in sibs]
    if sorted(moved) != sorted(set(moved)):
        raise ValueError("duplicate ids")
    slots = [k for k, i in enumerate(sibs) if i in set(moved)]
    for k, i in zip(slots, moved):
        sibs[k] = i
    db.many("UPDATE tasks SET position=? WHERE id=?", [(k, i) for k, i in enumerate(sibs)])
    if sibs:
        recompute_dates(db, sibs[0])


def reparent(db: Database, tid: int, new_parent_id: int) -> None:
    """Move a task (with its sub tasks) under another goal or task, at the end of its sub tasks."""
    tree = Tree(db)
    t, dest = tree.get(tid), tree.get(new_parent_id)
    if not t or not dest:
        raise ValueError(_("This task no longer exists."))
    if t.parent_id is None:
        raise ValueError(_("A grand task can't be moved inside another one."))
    if any(x.id == dest.id for x in t.walk()):
        raise ValueError(_("A task can't be moved inside itself."))
    if not t.done and any(a.done for a in [dest] + _ancestors(dest)):
        raise ValueError(_('“{0}” is finished: reopen it first to add open work to it.', dest.title))
    if dest.id == t.parent_id:
        return
    old_root = t.parent_id
    pos = db.scalar("SELECT COALESCE(MAX(position),0)+1 FROM tasks WHERE parent_id=? AND deleted=0", (dest.id,))
    root = dest
    while root.parent:
        root = root.parent
    with db.tx() as c:
        c.execute("UPDATE tasks SET parent_id=?, position=? WHERE id=?", (dest.id, pos, tid))
        c.executemany("UPDATE tasks SET color=? WHERE id=?", [(root.color, x.id) for x in t.walk()])
    recompute_dates(db, old_root)
    recompute_dates(db, dest.id)


def _ancestors(t: "Task") -> list["Task"]:
    out = []
    while t.parent:
        t = t.parent
        out.append(t)
    return out


def move_item(ids: list[int], old: int, new: int) -> list[int]:
    """The order after dragging the item at `old` to `new` (indices as in the list before the move)."""
    out = list(ids)
    if not (0 <= old < len(out)):
        return out
    item = out.pop(old)
    out.insert(max(0, min(len(out), new)), item)
    return out


_DURATION = re.compile(r"^(?:(\d+(?:[.,]\d+)?)h(\d{1,2})?|(\d+)\s*(?:m|min|mn))$", re.I)
_BULLET = re.compile(r"^(?:[-*•+]|\d+[.)]|\[[ x]?\])\s+")


def parse_duration(tok: str) -> Optional[int]:
    """'2h' -> 120, '1.5h' -> 90, '1h30' -> 90, '45m' / '45min' -> 45; anything else -> None."""
    m = _DURATION.match(tok.strip())
    if not m:
        return None
    if m.group(3):
        return int(m.group(3))
    return int(round(float(m.group(1).replace(",", ".")) * 60)) + int(m.group(2) or 0)


def parse_quick(text: str) -> list[tuple[int, str, Optional[int]]]:
    """Lines typed or pasted into quick-add -> (depth, title, minutes or None).

    A trailing duration sets the effort; indenting a line (spaces or tabs) nests it under the line above."""
    out: list[tuple[int, str, Optional[int]]] = []
    widths: list[int] = []
    for raw in text.replace("\r", "").split("\n"):
        if not raw.strip():
            continue
        w = len(raw.expandtabs(4)) - len(raw.expandtabs(4).lstrip())
        while widths and w < widths[-1]:
            widths.pop()
        if not widths or w > widths[-1]:
            widths.append(w)
        depth = min(len(widths) - 1, (out[-1][0] + 1) if out else 0)
        title = _BULLET.sub("", raw.strip())
        minutes = None
        head, _sp, last = title.rpartition(" ")
        if head and parse_duration(last) is not None:
            title, minutes = head.strip(), parse_duration(last)
        if title:
            out.append((depth, title, minutes))
    return out


def quick_add(db: Database, parent_id: int, text: str, default_minutes: int = 60) -> list[int]:
    """Create the tasks of parse_quick under `parent_id`; returns the new ids."""
    ids: list[int] = []
    stack: list[int] = [parent_id]
    for depth, title, minutes in parse_quick(text):
        del stack[depth + 1:]
        tid = create_task(db, title, stack[-1], est_minutes=minutes or default_minutes)
        ids.append(tid)
        stack.append(tid)
    return ids


def set_status_raw(db: Database, tid: int, status: str) -> None:
    db.x("UPDATE tasks SET status=?, completed_at=? WHERE id=?",
         (status, now_s() if status == "done" else None, tid))
