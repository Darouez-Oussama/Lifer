"""Personal account tools: goals and sub tasks, the daily plan, the locked schedule, work logs, habits, inbox,
statistics and rewards. Every rule is the app's own (src/lifer); these functions only translate arguments and results."""
import json
import re
from datetime import date, timedelta
from typing import Annotated, Literal, Optional, Union

from mcp.server.mcpserver import MCPServer
from pydantic import BaseModel, Field

from lifer import achievements, coach, habits, notes, planner, search as searching, stats, tasks, tracking
from lifer.db import PERSONAL, Database, d2s
from lifer.i18n import stored
from lifer.planner import Capacity, Projection
from lifer.tasks import Task, Tree

from . import dryrun
from .common import AccountArg, ConfirmArg, Ctx, DateArg, need, pday, register, today_or

PRIORITY = ["urgent", "high", "medium", "low"]
PriorityArg = Literal["urgent", "high", "medium", "low"]
ModeArg = Literal["seq", "par"]
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MAX_DEPTH = 6


# ---- arguments -------------------------------------------------------------------------
class TaskSpec(BaseModel):
    """A task to create. A task with children is a container: its effort is the sum of its children's."""
    title: str = Field(description="Short title.")
    est_minutes: Optional[int] = Field(None, description="Effort in minutes, for a task without children "
                                                         "(default 60).", ge=1, le=100_000)
    description: str = ""
    priority: PriorityArg = "medium"
    mode: Optional[ModeArg] = Field(None, description="For a task with children: 'seq' = its children are phases done "
                                                      "one after another, 'par' = in any order (default for sub tasks).")
    start: Optional[str] = Field(None, description="YYYY-MM-DD. Only to pin dates by hand; otherwise the dates are "
                                                   "laid out automatically inside the parent's window.")
    due: Optional[str] = Field(None, description="YYYY-MM-DD, with start.")
    children: list["TaskSpec"] = Field(default_factory=list)


TaskSpec.model_rebuild()


class SlotSpec(BaseModel):
    weekday: Union[int, str] = Field(description="0 = Monday … 6 = Sunday, or the English day name.")
    start: str = Field(description="HH:MM")
    end: str = Field(description="HH:MM (24:00 for midnight)")
    label: str = ""


# ---- results ------------------------------------------------------------------------------
def _task(t: Task, proj: Optional[Projection] = None, deep: bool = True, depth: int = 0) -> dict:
    d = {"id": t.id, "title": t.title, "status": t.status,
         "priority": PRIORITY[t.priority] if 0 <= t.priority < 4 else t.priority,
         "start": t.eff_start, "due": t.eff_due, "remaining_min": t.remaining, "logged_min": t.total_logged,
         "progress": round(t.progress, 2)}
    if t.is_leaf:
        d["est_min"] = t.est_minutes
    else:
        d["total_est_min"] = t.total_est
        d["mode"] = t.mode
    if t.description:
        d["description"] = t.description
    if t.parent_id and t.manual:
        d["manual_dates"] = True
    if t.done:
        d["completed"] = t.completed_day
    if proj is not None and not t.done:
        state, slack = proj.health(t)
        d["health"] = state
        d["projected_finish"] = proj.finish_of(t)
        if slack != -999:
            d["slack_days"] = slack
    if t.children and deep and depth < MAX_DEPTH:
        d["children"] = [_task(c, proj, deep, depth + 1) for c in t.children]
    elif t.children:
        d["children_count"] = len(t.children)
    return d


def _slot_min(s: str) -> int:
    m = re.fullmatch(r"(\d{1,2})[:h.](\d{2})", s.strip())
    if not m or int(m.group(1)) > 24 or int(m.group(2)) > 59 or (int(m.group(1)) == 24 and int(m.group(2))):
        raise ValueError(f"Not a time: {s!r} (use HH:MM)")
    return int(m.group(1)) * 60 + int(m.group(2))


def _weekday(w: Union[int, str]) -> int:
    if isinstance(w, int) or str(w).isdigit():
        n = int(w)
        if 0 <= n <= 6:
            return n
    else:
        key = str(w).strip().casefold()
        for i, name in enumerate(WEEKDAYS):
            if name.startswith(key[:3]) and len(key) >= 3:
                return i
    raise ValueError(f"Not a weekday: {w!r} (0 = Monday … 6 = Sunday)")


def _slots(specs: list[SlotSpec]) -> list[tuple[int, int, int, str]]:
    if not specs:
        raise ValueError("A schedule needs at least one session.")
    return [(_weekday(s.weekday), _slot_min(s.start), _slot_min(s.end), s.label.strip()) for s in specs]


def _hhmm(m: int) -> str:
    return planner.time_of(m)


def _schedule(p, slots) -> dict:
    week = sum(s["end_min"] - s["start_min"] for s in slots)
    return {"id": p["id"], "start": p["start_date"], "end": p["end_date"], "note": p["note"],
            "locked": tracking.schedule_started(p), "minutes_per_week": week,
            "sessions": [{"weekday": WEEKDAYS[s["weekday"]], "start": _hhmm(s["start_min"]), "end": _hhmm(s["end_min"]),
                          "label": s["label"]} for s in slots]}


def _rewards_list(pairs) -> list:
    return [{"credits": c, "reason": stored(r)} for c, r in pairs]


def _report_summary(rep: dict) -> dict:
    keys = ("day", "score", "planned", "worked", "adherence", "attendance", "punctuality", "scheduled",
            "session_minutes", "exception", "other_minutes")
    out = {k: rep.get(k) for k in keys if rep.get(k) is not None}
    for k in ("adherence", "attendance", "punctuality"):
        if isinstance(out.get(k), float):
            out[k] = round(out[k], 2)
    out["verdict"] = tracking.verdict_text(rep)
    return out


def _report(rep: dict) -> dict:
    out = _report_summary(rep)
    out["items"] = [{k: i[k] for k in ("task_id", "title", "path", "planned", "worked", "status", "finished")}
                    for i in rep.get("items", [])]
    out["sessions_vs_schedule"] = [{"start": _hhmm(s["start"]), "end": _hhmm(s["end"]), "label": s["label"],
                                    "attended_min": s["attended"], "on_time": s["on_time"]} for s in rep.get("slots", [])]
    out["completed"] = rep.get("completed", [])
    out["credits"] = [{"credits": r["amount"], "reason": stored(r["reason"])} for r in rep.get("rewards", [])]
    return out


def setup(server: MCPServer, ctx: Ctx) -> None:
    hub = ctx.hub

    def open_(account: Optional[str], sync: bool = True) -> tuple[str, Database]:
        acc, db = hub.get(account, PERSONAL)
        if sync:
            hub.fresh(acc.id)
            today = date.today()
            plan = planner.ensure_plan(db, today)   # what the app does when it opens: today's plan, made once
            # and what its Today screen does: an empty plan is made again once there is work and nothing is logged
            if not plan and not tracking.logs_of(db, today) and Capacity(db).cap(today) > 0 and \
                    not db.one("SELECT 1 FROM daily_reports WHERE day=?", (d2s(today),)) and \
                    any(not t.done for t in Tree(db).leaves()):
                planner.replan_today(db)
                hub.changed(acc.id)
        return acc.id, db

    def task_of(db: Database, tid: int, tree: Optional[Tree] = None) -> Task:
        return need((tree or Tree(db)).get(tid), f"Task {tid}")

    # ================================================================ overview and days
    @register(server, read=True, title="Today's overview")
    def get_overview(account: AccountArg = None) -> dict:
        """Today at a glance: the frozen plan and its time blocks, check-in and timer state, today's score so far,
        credits, streak and level, schedule warnings, goals at risk, habits still to do, inbox count. Start here."""
        aid, db = open_(account)
        today = date.today()
        tree, cap = Tree(db), Capacity(db)
        plan = planner.get_plan(db, today) or {}
        proj = planner.project(db, tree)
        blocks = coach.time_blocks(db, today, tree, cap, from_now=False)
        sess = tracking.open_session(db)
        timer = coach.timer_state(db)
        rep = tracking.build_report(db, today, Tree(db, include_deleted=True), cap)
        earned = tracking.earned_total(db)
        at_risk = []
        for r in tree.roots:
            info = coach.risk_info(db, r, proj, cap) if not r.done else None
            if info:
                at_risk.append({"goal_id": r.id, "title": r.title, "state": info["state"], "due": r.due,
                                "projected_finish": info["finish"], "late_days": info["late_days"],
                                "extra_min_per_day_needed": info["extra_per_day"], "suggested_due": info["suggested_due"],
                                "deadline_extensions_so_far": info["extensions"]})
        exc = coach.exception_of(db, today)
        return {
            "today": today, "weekday": WEEKDAYS[today.weekday()],
            "exception_day": exc,
            "capacity_today_min": cap.cap(today), "has_locked_schedule_today": cap.has_plan(today),
            "plan": [{"task_id": tid, "title": tree.get(tid).title if tree.get(tid) else f"#{tid}",
                      "goal": tree.get(tid).root.title if tree.get(tid) else "", "minutes": m} for tid, m in plan.items()],
            "time_blocks": [{"task_id": b.task.id, "title": b.task.title, "start": _hhmm(b.start), "end": _hhmm(b.end)}
                            for b in blocks],
            "checked_in_since": sess["started_at"] if sess else None,
            "timer": {"task_id": timer[0], "started": timer[1]} if timer else None,
            "unlogged_checked_in_min": tracking.unlogged_minutes(db, today),
            "logs_open_from": tracking.log_open_day(),
            "score_so_far": _report_summary(rep),
            "credits": tracking.balance(db), "streak_days": tracking.streak(db, today - timedelta(days=1)),
            "level": achievements.level_of(earned),
            "schedule": coach.schedule_status(db),
            "goals_at_risk": at_risk,
            "habits_due_today": [{"id": h["id"], "title": h["title"]} for h in habits.due_today(db)],
            "inbox_items": notes.inbox_count(db),
            "weekly_review_due": coach.review_due(db),
            "savings_goal": coach.savings(db),
            **hub.cloud_info(aid),
        }

    @register(server, read=True, title="One day")
    def get_day(day: DateArg = None, account: AccountArg = None) -> dict:
        """One day in detail. A past or current day: plan, work logs, check-in sessions and its report (score
        60% plan + 25% attendance + 15% punctuality). A future day: the projected plan and the schedule's sessions."""
        _aid, db = open_(account)
        d = today_or(day)
        today = date.today()
        tree, cap = Tree(db, include_deleted=True), Capacity(db)
        out: dict = {"day": d, "weekday": WEEKDAYS[d.weekday()], "capacity_min": cap.cap(d),
                     "sessions_planned": [{"start": _hhmm(s.start), "end": _hhmm(s.end), "label": s.label}
                                          for s in cap.slots(d)],
                     "exception_day": coach.exception_of(db, d)}
        if d > today:
            proj = planner.project(db, Tree(db), horizon=max(1, (d - today).days + 1))
            out["projected_plan"] = [{"task_id": tid, "title": tree.get(tid).title if tree.get(tid) else f"#{tid}",
                                      "minutes": m} for tid, m in proj.daily.get(d, {}).items()]
            return out
        out["logs"] = [{"id": r["id"], "task_id": r["task_id"], "title": r["title"], "minutes": r["minutes"],
                        "note": r["note"]} for r in tracking.logs_of(db, d)]
        out["checkins"] = [{"id": s["id"], "start": s["started_at"], "end": s["ended_at"], "energy": s["energy"]}
                           for s in tracking.sessions_of(db, d)]
        out["logs_locked"] = d < tracking.log_open_day()
        if d == today:
            out["time_blocks"] = [{"task_id": b.task.id, "title": b.task.title, "start": _hhmm(b.start),
                                   "end": _hhmm(b.end)} for b in coach.time_blocks(db, d, Tree(db), cap, from_now=False)]
        out["report"] = _report(tracking.get_report(db, d))
        return out

    @register(server, read=True, title="Daily reports")
    def get_reports(start: DateArg = None, end: DateArg = None, account: AccountArg = None) -> dict:
        """Scores of finished days between two dates (default: the last 30 days), at most 120 days."""
        _aid, db = open_(account)
        e = today_or(end)
        s = pday(start, e - timedelta(days=29))
        if (e - s).days > 120:
            raise ValueError("Ask for at most 120 days at a time.")
        rows = db.q("SELECT data FROM daily_reports WHERE day BETWEEN ? AND ? ORDER BY day", (d2s(s), d2s(e)))
        reps = [_report_summary(json.loads(r["data"])) for r in rows]
        scored = [r["score"] for r in reps if r.get("score") is not None]
        return {"from": s, "to": e, "days": reps, "average_score": round(sum(scored) / len(scored)) if scored else None}

    # ================================================================ tasks
    @register(server, read=True, title="Goals and tasks")
    def list_tasks(include_done: Annotated[bool, Field(description="Also list finished goals.")] = False,
                   goal_id: Annotated[Optional[int], Field(description="Only this goal.")] = None,
                   account: AccountArg = None) -> dict:
        """The task tree: grand tasks (goals) and their sub tasks with effort, logged and remaining minutes,
        progress, dates, and the projected finish and health (on_track, at_risk, overdue) from the planner."""
        _aid, db = open_(account)
        tree = Tree(db)
        proj = planner.project(db, tree)
        roots = [task_of(db, goal_id, tree)] if goal_id else [r for r in tree.roots if include_done or not r.done]
        return {"today": date.today(), "goals": [_task(r, proj) for r in roots]}

    @register(server, read=True, title="One task")
    def get_task(task_id: int, account: AccountArg = None) -> dict:
        """A task with its sub tasks, notes and links, recent work logs, deadline changes, the minutes per working
        day it needs, and for a goal at risk what would fix it."""
        _aid, db = open_(account)
        tree = Tree(db)
        t = task_of(db, task_id, tree)
        proj, cap = planner.project(db, tree), Capacity(db)
        ids = [x.id for x in t.walk()]
        marks = ",".join("?" * len(ids))
        out = _task(t, proj)
        out["path"] = t.path
        out["notes"] = [{"id": n["id"], "text": n["text"], "url": n["url"]} for n in notes.notes_of(db, task_id)]
        out["recent_logs"] = [dict(r) for r in db.q(
            f"SELECT l.id, l.day, l.minutes, l.note, t.title FROM work_logs l JOIN tasks t ON t.id=l.task_id "
            f"WHERE l.task_id IN ({marks}) ORDER BY l.day DESC, l.id DESC LIMIT 20", ids)]
        out["deadline_changes"] = [dict(r) for r in db.q(
            "SELECT old_due, new_due, reason, created_at FROM deadline_changes WHERE task_id=? ORDER BY id", (task_id,))]
        out["needs_min_per_workday"] = planner.required_daily(t, cap)
        blocker = tasks.phase_blocker(t)
        if blocker:
            out["waits_for_phase"] = {"id": blocker.id, "title": blocker.title}
        if t.is_root:
            info = coach.risk_info(db, t, proj, cap)
            if info:
                info["drop_candidates"] = [{"id": x.id, "title": x.title, "remaining_min": x.remaining}
                                           for x in info.pop("drop")]
                out["risk"] = info
        return out

    def _create(db: Database, spec: TaskSpec, parent_id: Optional[int], depth: int = 0) -> list[int]:
        if depth > MAX_DEPTH:
            raise ValueError("Too many levels of sub tasks.")
        title = spec.title.strip()
        if not title:
            raise ValueError("Every task needs a title.")
        kw: dict = {"description": spec.description, "priority": PRIORITY.index(spec.priority),
                    "est_minutes": spec.est_minutes or 60}
        if spec.mode:
            kw["mode"] = spec.mode
        if parent_id is not None and (spec.start or spec.due):
            s, e = pday(spec.start), pday(spec.due)
            if not s or not e:
                raise ValueError(f"“{title}”: give both start and due to pin its dates, or neither.")
            if e < s:
                raise ValueError(f"“{title}”: the deadline is before the start.")
            kw.update(start=s, due=e, manual=True)
        tid = tasks.create_task(db, title, parent_id, **kw)
        ids = [tid]
        for c in spec.children:
            ids += _create(db, c, tid, depth + 1)
        return ids

    def _total(spec: TaskSpec) -> int:
        return sum(_total(c) for c in spec.children) if spec.children else (spec.est_minutes or 60)

    @register(server, title="Create a goal")
    def create_goal(title: str,
                    start: Annotated[Optional[str], Field(description="YYYY-MM-DD, default today.")] = None,
                    due: Annotated[Optional[str], Field(description="Deadline YYYY-MM-DD. Left out: the earliest "
                                                                    "realistic deadline for the current workload "
                                                                    "(+15% buffer).")] = None,
                    children: Annotated[list[TaskSpec], Field(description="Sub tasks (nested as deep as needed).")] = [],
                    est_minutes: Annotated[Optional[int], Field(description="Effort when the goal has no sub tasks.",
                                                                ge=1)] = None,
                    mode: Annotated[ModeArg, Field(description="'seq': the sub tasks are phases done in order "
                                                               "(default for goals); 'par': any order.")] = "seq",
                    priority: PriorityArg = "medium", description: str = "",
                    account: AccountArg = None) -> dict:
        """Create a grand task (goal) with its whole tree of sub tasks in one call. Sub task dates are laid out
        automatically inside the goal's window, in proportion to their effort. Returns the goal with its projection,
        so you can check right away whether it fits the schedule."""
        aid, db = open_(account)
        s = pday(start, date.today())
        spec = TaskSpec(title=title, est_minutes=est_minutes, description=description, priority=priority, mode=mode,
                        children=children)
        e = pday(due) or planner.suggest_due(db, s, _total(spec))
        if e < s:
            raise ValueError("The deadline is before the start.")
        kw = {"description": description, "priority": PRIORITY.index(priority), "est_minutes": est_minutes or 60,
              "start": s, "due": e, "mode": mode}
        with_root = tasks.create_task(db, title.strip(), None, **kw)
        try:
            for c in children:
                _create(db, c, with_root, 1)
        except Exception:
            tasks.delete_task(db, with_root)   # nothing half made stays behind
            raise
        hub.changed(aid)
        tree = Tree(db)
        return {"created": _task(task_of(db, with_root, tree), planner.project(db, tree)),
                "deadline_was_suggested": due is None}

    @register(server, title="Add sub tasks")
    def add_tasks(parent_id: Annotated[int, Field(description="The goal or task to add them under.")],
                  children: list[TaskSpec], account: AccountArg = None) -> dict:
        """Add sub tasks (with their own sub tasks) under an existing goal or task."""
        aid, db = open_(account)
        task_of(db, parent_id)
        if not children:
            raise ValueError("Give at least one task.")
        ids: list[int] = []
        for c in children:
            ids += _create(db, c, parent_id, 1)
        hub.changed(aid)
        tree = Tree(db)
        return {"created_ids": ids, "parent": _task(task_of(db, parent_id, tree), planner.project(db, tree))}

    @register(server, idempotent=True, title="Change a task")
    def update_task(task_id: int, title: Optional[str] = None, description: Optional[str] = None,
                    est_minutes: Annotated[Optional[int], Field(description="Only for a task without sub tasks.",
                                                                ge=1)] = None,
                    priority: Optional[PriorityArg] = None, mode: Optional[ModeArg] = None,
                    start: Annotated[Optional[str], Field(description="YYYY-MM-DD. On a sub task this pins its "
                                                                      "dates by hand (give due too).")] = None,
                    due: Annotated[Optional[str], Field(description="YYYY-MM-DD. To push a goal's deadline, "
                                                                    "prefer extend_deadline (it keeps a "
                                                                    "record).")] = None,
                    automatic_dates: Annotated[Optional[bool], Field(description="true: a sub task's dates go back "
                                                                                 "to automatic.")] = None,
                    account: AccountArg = None) -> dict:
        """Change a task's title, description, effort, priority, mode or dates."""
        aid, db = open_(account)
        t = task_of(db, task_id)
        kw: dict = {}
        if title is not None:
            if not title.strip():
                raise ValueError("Give it a title.")
            kw["title"] = title.strip()
        if description is not None:
            kw["description"] = description.strip()
        if est_minutes is not None:
            if not t.is_leaf:
                raise ValueError("This task has sub tasks: its effort is the sum of theirs. Change those instead.")
            kw["est_minutes"] = est_minutes
        if priority is not None:
            kw["priority"] = PRIORITY.index(priority)
        if mode is not None:
            kw["mode"] = mode
        if start is not None or due is not None:
            s, e = pday(start) or t.eff_start, pday(due) or t.eff_due
            if not s or not e:
                raise ValueError("Give both a start and a deadline.")
            if e < s:
                raise ValueError("The deadline is before the start.")
            kw.update(start=s, due=e)
            if not t.is_root:
                kw["manual"] = True
        if automatic_dates and not t.is_root:
            kw.update(manual=False, start=None, due=None)
        if not kw:
            raise ValueError("Nothing to change.")
        tasks.update_task(db, task_id, **kw)
        hub.changed(aid)
        tree = Tree(db)
        return {"updated": _task(task_of(db, task_id, tree), planner.project(db, tree), deep=False)}

    @register(server, destructive=True, title="Delete a task")
    def delete_task(task_id: int, confirm: ConfirmArg = False, account: AccountArg = None) -> dict:
        """Delete a task with all its sub tasks (their logged work stays in the history). Preview first."""
        aid, db = open_(account)
        t = task_of(db, task_id)
        what = {"task": t.title, "sub_tasks": [x.title for x in t.walk()][1:], "logged_min": t.total_logged}
        if not confirm:
            return {"preview": what, "note": "Nothing was deleted. Call again with confirm=true to delete."}
        tasks.delete_task(db, task_id)
        hub.changed(aid)
        return {"deleted": what}

    @register(server, title="Move a task")
    def move_task(task_id: int,
                  new_parent_id: Annotated[Optional[int], Field(description="Move it under this goal or task.")] = None,
                  position: Annotated[Optional[int], Field(description="0-based place among its siblings "
                                                                       "(goals: their order of priority).",
                                                           ge=0)] = None,
                  account: AccountArg = None) -> dict:
        """Move a sub task under another parent and/or change its place among its siblings. In a 'seq' goal the
        order of the phases is the order they must be done in."""
        aid, db = open_(account)
        task_of(db, task_id)
        if new_parent_id is not None:
            tasks.reparent(db, task_id, new_parent_id)
        if position is not None:
            parent = db.scalar("SELECT parent_id FROM tasks WHERE id=?", (task_id,))
            sibs = [r["id"] for r in db.q("SELECT id FROM tasks WHERE parent_id IS ? AND deleted=0 "
                                          "ORDER BY position, id", (parent,))]
            tasks.reorder(db, parent, tasks.move_item(sibs, sibs.index(task_id), position))
        hub.changed(aid)
        tree = Tree(db)
        t = task_of(db, task_id, tree)
        return {"moved": _task(t.parent or t, planner.project(db, tree), deep=True)}

    @register(server, title="Finish a task")
    def complete_task(task_id: int, account: AccountArg = None) -> dict:
        """Mark a task done (and everything inside it). Parents whose parts are all done finish too. Returns the
        credits earned. In a 'seq' goal, earlier phases must be finished first."""
        aid, db = open_(account)
        task_of(db, task_id)
        earned = tracking.complete_task(db, task_id)
        hub.changed(aid)
        return {"done": task_id, "credits_earned": _rewards_list(earned)}

    @register(server, title="Reopen a task")
    def reopen_task(task_id: int, account: AccountArg = None) -> dict:
        """Undo "done" on a task (its parents reopen too; its completion credits are withdrawn)."""
        aid, db = open_(account)
        n = tracking.reopen_task(db, task_id)
        hub.changed(aid)
        return {"reopened_tasks": n}

    @register(server, title="Extend a deadline")
    def extend_deadline(task_id: int, new_due: str,
                        reason: Annotated[str, Field(description="Why (kept in the task's history).")] = "",
                        account: AccountArg = None) -> dict:
        """Move a goal's (or task's) deadline, keeping a record of the change."""
        aid, db = open_(account)
        t = task_of(db, task_id)
        d = need(pday(new_due), "new_due")
        if t.eff_start and d < t.eff_start:
            raise ValueError("The deadline is before the start.")
        coach.extend_deadline(db, task_id, d, reason.strip())
        hub.changed(aid)
        tree = Tree(db)
        return {"updated": _task(task_of(db, task_id, tree), planner.project(db, tree), deep=False)}

    @register(server, read=True, title="Suggest a deadline")
    def suggest_deadline(est_minutes: Annotated[int, Field(ge=1)], start: DateArg = None,
                         account: AccountArg = None) -> dict:
        """The earliest realistic deadline for new work of this size, given the schedule and everything already
        planned (+15% buffer)."""
        _aid, db = open_(account)
        s = today_or(start)
        return {"start": s, "suggested_due": planner.suggest_due(db, s, est_minutes)}

    # ================================================================ planning and analysis
    @register(server, read=True, title="Projection")
    def get_projection(days: Annotated[int, Field(ge=1, le=180, description="How far ahead to show the daily "
                                                                            "load.")] = 21,
                       account: AccountArg = None) -> dict:
        """The planner's forecast: for each goal its projected finish date, deadline and health; the planned load
        of each coming day against its capacity; and the app's insights."""
        _aid, db = open_(account)
        tree = Tree(db)
        proj = planner.project(db, tree)
        cap = proj.capacity
        today = date.today()
        goals = []
        for r in tree.roots:
            if r.done:
                continue
            state, slack = proj.health(r)
            goals.append({"id": r.id, "title": r.title, "due": r.due, "projected_finish": proj.finish_of(r),
                          "health": state, "slack_days": None if slack == -999 else slack,
                          "remaining_min": r.remaining, "needs_min_per_workday": planner.required_daily(r, cap)})
        load = [{"day": d, "planned_min": proj.load(d), "capacity_min": cap.cap(d)}
                for d in (today + timedelta(days=i) for i in range(days))]
        return {"goals": goals, "daily_load": load,
                "insights": [{"kind": k, "text": text} for k, _icon, text in stats.insights(db, tree, proj)]}

    @register(server, title="Re-plan today")
    def replan_today(account: AccountArg = None) -> dict:
        """Make today's plan again from now on (after changes to tasks). Not possible once today is scored."""
        aid, db = open_(account)
        plan = planner.replan_today(db)
        hub.changed(aid)
        tree = Tree(db)
        return {"plan": [{"task_id": k, "title": tree.get(k).title if tree.get(k) else f"#{k}", "minutes": v}
                         for k, v in plan.items()]}

    @register(server, read=True, title="Statistics")
    def get_stats(days: Annotated[int, Field(ge=7, le=120)] = 14, account: AccountArg = None) -> dict:
        """Work statistics: KPIs (this week vs last, average score, streak, tasks done, estimate accuracy), the
        daily series (planned, worked, score), minutes per goal, average minutes per weekday, energy by time of day,
        and a suggestion to rescale estimates when they are consistently off."""
        _aid, db = open_(account)
        tree = Tree(db)
        today = date.today()
        k = stats.kpis(db)
        if k.get("estimate_ratio"):
            k["estimate_ratio"] = round(k["estimate_ratio"], 2)
        sug = coach.estimate_suggestion(db, tree)
        return {
            "kpis": k,
            "daily": stats.daily_series(db, days),
            "minutes_by_goal_30d": [{k2: g[k2] for k2 in ("id", "title", "minutes", "archived")}
                                    for g in stats.minutes_by_goal(db, today - timedelta(days=30))],
            "avg_min_per_weekday_8w": {WEEKDAYS[i]: round(v) for i, v in enumerate(stats.weekday_profile(db))},
            "energy": coach.energy_profile(db),
            "estimate_suggestion": {"actual_vs_estimate": round(sug["ratio"], 2), "tasks": len(sug["changes"]),
                                    "before_min": sug["before"], "after_min": sug["after"]} if sug else None,
        }

    @register(server, destructive=True, title="Rescale estimates")
    def apply_estimate_suggestion(confirm: ConfirmArg = False, account: AccountArg = None) -> dict:
        """Scale the estimates of open tasks by how much longer (or shorter) finished tasks really took."""
        aid, db = open_(account)
        sug = coach.estimate_suggestion(db)
        if not sug:
            return {"note": "Estimates are accurate enough (or there is not enough finished work yet)."}
        changes = [{"task_id": t.id, "title": t.title, "from_min": a, "to_min": b} for t, a, b in sug["changes"]]
        if not confirm:
            return {"preview": changes, "ratio": round(sug["ratio"], 2), "note": "Call again with confirm=true."}
        coach.apply_estimates(db, sug["changes"])
        hub.changed(aid)
        return {"applied": changes}

    @register(server, read=True, title="Weekly review")
    def week_review(week_start: Annotated[Optional[str], Field(description="Monday of the week, YYYY-MM-DD. "
                                                                           "Default: the week due for review, "
                                                                           "else this week.")] = None,
                    account: AccountArg = None) -> dict:
        """A week's review: scores per day, planned vs worked, time per goal, tasks finished, credits earned and
        spent, habits, and whether next week's schedule is locked."""
        _aid, db = open_(account)
        ws = coach.week_start(pday(week_start) or coach.review_due(db) or date.today())
        r = coach.week_review(db, ws)
        r["goals"] = [{"id": g["task"].id, "title": g["task"].title, "minutes": g["minutes"], "finished": g["finished"]}
                      for g in r["goals"]]
        return r

    @register(server, title="Finish the weekly review")
    def complete_week_review(week_start: str, account: AccountArg = None) -> dict:
        """Mark a week's review as done (15 credits, once per week)."""
        aid, db = open_(account)
        n = coach.complete_review(db, coach.week_start(need(pday(week_start), "week_start")))
        hub.changed(aid)
        return {"credits_earned": n}

    # ================================================================ schedule and days off
    @register(server, read=True, title="Schedules")
    def list_schedules(account: AccountArg = None) -> dict:
        """The locked weekly work schedules (sessions per weekday), which are locked from their first day on, the
        earliest start of a new one, and exception days (sick, holiday...) with this month's allowance."""
        _aid, db = open_(account)
        today = date.today()
        return {"schedules": [_schedule(p, s) for p, s in tracking.schedule_plans(db)],
                "status": coach.schedule_status(db), "next_schedule_can_start": tracking.next_plan_start(db),
                "default_capacity_without_schedule_min": Capacity(db).default,
                "exception_days": coach.list_exceptions(db, today - timedelta(days=30)),
                "exception_days_per_month": coach.exception_limit(db),
                "exception_days_used_this_month": coach.exceptions_used(db, today)}

    def _schedule_preview(db: Database, fn) -> dict:
        result, changes = dryrun.preview(db, fn, dryrun.SCHEDULE)
        return {"changes": changes}

    @register(server, destructive=True, title="Create a schedule")
    def create_schedule(start: str, weeks: Annotated[int, Field(ge=1, le=52)], sessions: list[SlotSpec],
                        note: str = "", confirm: ConfirmArg = False, account: AccountArg = None) -> dict:
        """Lock a weekly work schedule: the sessions of each weekday, repeated for `weeks` weeks from `start`.
        Capacity and attendance come from it. It can't change or be deleted once its first day has come, so preview
        and get the user's agreement first."""
        aid, db = open_(account)
        s, slots = need(pday(start), "start"), _slots(sessions)
        fn = lambda d: tracking.create_schedule(d, s, weeks, slots, note.strip())  # noqa: E731
        week = sum(b - a for _w, a, b, _l in slots)
        if not confirm:
            out = _schedule_preview(db, fn)
            out.update(minutes_per_week=week, end=s + timedelta(days=7 * weeks - 1), locked_from=s,
                       note="Nothing was saved. Call again with confirm=true.")
            return {"preview": out}
        pid = fn(db)
        hub.changed(aid)
        p, sl = next((p, sl) for p, sl in tracking.schedule_plans(db) if p["id"] == pid)
        return {"created": _schedule(p, sl)}

    @register(server, destructive=True, title="Change a schedule")
    def update_schedule(schedule_id: int, start: str, weeks: Annotated[int, Field(ge=1, le=52)],
                        sessions: list[SlotSpec], note: str = "", confirm: ConfirmArg = False,
                        account: AccountArg = None) -> dict:
        """Replace a schedule that has not started yet."""
        aid, db = open_(account)
        s, slots = need(pday(start), "start"), _slots(sessions)
        fn = lambda d: tracking.update_schedule(d, schedule_id, s, weeks, slots, note.strip())  # noqa: E731
        if not confirm:
            out = _schedule_preview(db, fn)
            out["note"] = "Nothing was saved. Call again with confirm=true."
            return {"preview": out}
        fn(db)
        hub.changed(aid)
        return {"updated": [_schedule(p, sl) for p, sl in tracking.schedule_plans(db) if p["id"] == schedule_id]}

    @register(server, destructive=True, title="Delete a schedule")
    def delete_schedule(schedule_id: int, confirm: ConfirmArg = False, account: AccountArg = None) -> dict:
        """Delete a schedule that has not started yet."""
        aid, db = open_(account)
        p = next(((p, sl) for p, sl in tracking.schedule_plans(db) if p["id"] == schedule_id), None)
        p = need(p, f"Schedule {schedule_id}")
        if tracking.schedule_started(p[0]):
            raise ValueError("This schedule has started: it is locked.")
        if not confirm:
            return {"preview": _schedule(*p), "note": "Call again with confirm=true to delete it."}
        tracking.delete_schedule(db, schedule_id)
        hub.changed(aid)
        return {"deleted": schedule_id}

    @register(server, title="Day off")
    def add_day_off(day: Annotated[str, Field(description="YYYY-MM-DD, today or later.")],
                    kind: Literal["sick", "holiday", "exam", "other"] = "other", note: str = "",
                    account: AccountArg = None) -> dict:
        """Mark a day as an exception (sick, holiday, exam, other): nothing is planned and it is not scored (the
        streak is kept). Limited per month."""
        aid, db = open_(account)
        coach.add_exception(db, need(pday(day), "day"), kind, note)
        hub.changed(aid)
        return {"exception_days": coach.list_exceptions(db)}

    @register(server, title="Cancel a day off")
    def remove_day_off(day: str, account: AccountArg = None) -> dict:
        """Remove an exception day (today or later)."""
        aid, db = open_(account)
        coach.remove_exception(db, need(pday(day), "day"))
        hub.changed(aid)
        return {"exception_days": coach.list_exceptions(db)}

    # ================================================================ work
    @register(server, title="Check in")
    def check_in(account: AccountArg = None) -> dict:
        """Start a work session now (attendance and punctuality are measured against the schedule). Only when the
        user says they are starting to work."""
        aid, db = open_(account)
        tracking.check_in(db)
        hub.changed(aid)
        return {"checked_in_since": tracking.open_session(db)["started_at"]}

    @register(server, title="Check out")
    def check_out(energy: Annotated[Optional[int], Field(ge=1, le=5, description="How the user felt, 1-5.")] = None,
                  account: AccountArg = None) -> dict:
        """End the current work session."""
        aid, db = open_(account)
        mins = tracking.check_out(db)
        if mins is None:
            raise ValueError("Not checked in.")
        if energy:
            s = coach.last_closed_session(db)
            if s:
                coach.set_energy(db, s["id"], energy)
        hub.changed(aid)
        return {"session_minutes": mins, "not_yet_logged_today_min": tracking.unlogged_minutes(db)}

    @register(server, title="Log work")
    def log_work(task_id: int, minutes: Annotated[int, Field(ge=1, le=16 * 60)],
                 day: Annotated[DateArg, Field(description="Today (default), or yesterday until noon.")] = None,
                 note: str = "", account: AccountArg = None) -> dict:
        """Record time spent on a task. Past days lock at noon the next day."""
        aid, db = open_(account)
        t = task_of(db, task_id)
        if not t.is_leaf:
            raise ValueError("Log work on a sub task without sub tasks of its own.")
        tracking.log_work(db, task_id, minutes, today_or(day), note.strip())
        hub.changed(aid)
        t = task_of(db, task_id)
        return {"logged": minutes, "task": t.title, "task_remaining_min": t.remaining,
                "still_planned_today": tracking.today_reminder(db) or None}

    @register(server, destructive=True, title="Delete a work log")
    def delete_work_log(log_id: int, account: AccountArg = None) -> dict:
        """Delete a work log entry (only on days still open: yesterday until noon, and today)."""
        aid, db = open_(account)
        row = need(db.one("SELECT * FROM work_logs WHERE id=?", (log_id,)), f"Log {log_id}")
        tracking.delete_log(db, log_id)
        hub.changed(aid)
        return {"deleted": dict(row)}

    @register(server, title="Start the timer")
    def start_timer(task_id: int, account: AccountArg = None) -> dict:
        """Start the focus timer on a task (checks in if needed). The app shows it running."""
        aid, db = open_(account)
        task_of(db, task_id)
        checked_in = coach.start_timer(db, task_id)
        hub.changed(aid)
        return {"timer_started": task_id, "checked_in_now": checked_in}

    @register(server, title="Stop the timer")
    def stop_timer(account: AccountArg = None) -> dict:
        """Stop the focus timer and log its minutes on the task."""
        aid, db = open_(account)
        st = coach.stop_timer(db)
        if not st:
            raise ValueError("The timer is not running.")
        tid, mins = st
        if mins > 0:
            tracking.log_work(db, tid, mins)
        hub.changed(aid)
        return {"task_id": tid, "logged_min": mins}

    # ================================================================ habits
    @register(server, read=True, title="Habits")
    def list_habits(include_archived: bool = False, account: AccountArg = None) -> dict:
        """Habits with their weekly target, this week's count, streak and the last 7 days."""
        _aid, db = open_(account, sync=False)
        hub.fresh(_aid)
        out = []
        for h in habits.habits(db, include_archived):
            st = habits.status(db, h)
            out.append({"id": h["id"], "title": h["title"], "per_week": h["per_week"], "active": bool(h["active"]),
                        "done_today": st["today"], "done_yesterday": st["yesterday"], "this_week": st["week"],
                        "streak": st["streak"], "streak_unit": st["unit"], "last_7_days": st["last7"]})
        return {"habits": out}

    @register(server, title="Save a habit")
    def save_habit(title: Optional[str] = None,
                   per_week: Annotated[Optional[int], Field(ge=1, le=7, description="Target days per week.")] = None,
                   habit_id: Annotated[Optional[int], Field(description="Change this habit; leave out to create "
                                                                        "one.")] = None,
                   archived: Optional[bool] = None, account: AccountArg = None) -> dict:
        """Create a habit, or change / archive one. Reaching the weekly target pays credits."""
        aid, db = open_(account, sync=False)
        if habit_id is None:
            hid = habits.create_habit(db, title or "", per_week or 7)
        else:
            hid = habit_id
            f = {}
            if title is not None:
                if not title.strip():
                    raise ValueError("Give the habit a name.")
                f["title"] = title.strip()
            if per_week is not None:
                f["per_week"] = per_week
            if archived is not None:
                f["active"] = 0 if archived else 1
            habits.update_habit(db, hid, **f)
        hub.changed(aid)
        return {"habit": dict(need(db.one("SELECT id, title, per_week, active FROM habits WHERE id=?", (hid,)),
                                   f"Habit {hid}"))}

    @register(server, destructive=True, title="Delete a habit")
    def delete_habit(habit_id: int, confirm: ConfirmArg = False, account: AccountArg = None) -> dict:
        """Delete a habit and its whole history (archiving keeps the history)."""
        aid, db = open_(account, sync=False)
        h = need(db.one("SELECT * FROM habits WHERE id=?", (habit_id,)), f"Habit {habit_id}")
        if not confirm:
            n = db.scalar("SELECT count(*) FROM habit_checks WHERE habit_id=?", (habit_id,), 0)
            return {"preview": {"habit": h["title"], "checks_deleted": n},
                    "note": "Archiving (save_habit archived=true) keeps the history. Call again with confirm=true "
                            "to delete."}
        habits.delete_habit(db, habit_id)
        hub.changed(aid)
        return {"deleted": h["title"]}

    @register(server, idempotent=True, title="Tick a habit")
    def check_habit(habit_id: int, done: bool = True,
                    day: Annotated[DateArg, Field(description="Today (default) or yesterday.")] = None,
                    account: AccountArg = None) -> dict:
        """Mark a habit done (or not done) for today or yesterday."""
        aid, db = open_(account, sync=False)
        d = today_or(day)
        is_on = d in habits.checked_days(db, habit_id, d)
        earned = 0
        if is_on != done:
            _on, earned = habits.toggle(db, habit_id, d)
        hub.changed(aid)
        h = need(db.one("SELECT * FROM habits WHERE id=?", (habit_id,)), f"Habit {habit_id}")
        st = habits.status(db, dict(h))
        return {"habit": h["title"], "done": done, "this_week": st["week"], "per_week": h["per_week"],
                "credits_earned": earned}

    # ================================================================ inbox, notes, search
    @register(server, read=True, title="Inbox")
    def list_inbox(account: AccountArg = None) -> dict:
        """Ideas captured quickly, not yet turned into tasks."""
        _aid, db = open_(account, sync=False)
        hub.fresh(_aid)
        return {"inbox": [{"id": r["id"], "text": r["text"], "created": r.get("created_at")} for r in notes.inbox(db)]}

    @register(server, title="Capture an idea")
    def capture(text: str, account: AccountArg = None) -> dict:
        """Put a thought in the inbox to sort later."""
        aid, db = open_(account, sync=False)
        iid = notes.capture(db, text)
        hub.changed(aid)
        return {"inbox_id": iid}

    @register(server, title="Clear an inbox item")
    def discard_inbox(item_id: int, account: AccountArg = None) -> dict:
        """Remove an inbox item (for example after making it a task)."""
        aid, db = open_(account, sync=False)
        row = notes.discard(db, item_id)
        hub.changed(aid)
        return {"removed": row["text"] if row else None}

    @register(server, title="Add a note")
    def add_note(task_id: int, text: str = "", url: str = "", account: AccountArg = None) -> dict:
        """Attach a note and/or a link to a task."""
        aid, db = open_(account, sync=False)
        task_of(db, task_id)
        nid = notes.add_note(db, task_id, text, url)
        hub.changed(aid)
        return {"note_id": nid}

    @register(server, title="Delete a note")
    def delete_note(note_id: int, account: AccountArg = None) -> dict:
        """Delete a note or link from a task."""
        aid, db = open_(account, sync=False)
        notes.delete_note(db, note_id)
        hub.changed(aid)
        return {"deleted": note_id}

    @register(server, read=True, title="Search")
    def search(query: str, account: AccountArg = None) -> dict:
        """Find goals, tasks, notes and inbox items (accents and case don't matter)."""
        _aid, db = open_(account, sync=False)
        return {"hits": [{"kind": h.kind, "title": h.title, "path": h.path, "task_id": h.task_id,
                          "goal_id": h.goal_id, "id": h.item_id, "done": h.done} for h in searching.search(db, query)]}

    # ================================================================ rewards
    @register(server, read=True, title="Rewards")
    def get_rewards(account: AccountArg = None) -> dict:
        """Credits balance, level, the rewards catalog, the savings goal, recent credit history and badges."""
        _aid, db = open_(account, sync=False)
        hub.fresh(_aid)
        earned = tracking.earned_total(db)
        return {"balance": tracking.balance(db), "earned_total": earned, "level": achievements.level_of(earned),
                "catalog": [{"id": r["id"], "title": r["title"], "cost": r["cost"]} for r in tracking.catalog(db)],
                "savings_goal": coach.savings(db),
                "history": [{"day": r["day"], "credits": r["amount"], "reason": stored(r["reason"])}
                            for r in tracking.ledger(db, 30)],
                "badges": [{"title": stored(b["badge"].title), "hint": stored(b["badge"].hint), "unlocked": b["on"],
                            "progress": round(b["pct"], 2)} for b in achievements.progress(db)]}

    @register(server, title="Add a reward")
    def add_reward(title: str, cost: Annotated[int, Field(ge=1, le=1_000_000)], account: AccountArg = None) -> dict:
        """Add a reward the user can buy with credits."""
        aid, db = open_(account, sync=False)
        if not title.strip():
            raise ValueError("Give it a name.")
        tracking.add_reward(db, title.strip(), cost, "CARD_GIFTCARD_ROUNDED")
        hub.changed(aid)
        return {"catalog": [dict(r) for r in tracking.catalog(db)]}

    @register(server, title="Remove a reward")
    def remove_reward(reward_id: int, account: AccountArg = None) -> dict:
        """Take a reward off the catalog."""
        aid, db = open_(account, sync=False)
        tracking.remove_reward(db, reward_id)
        hub.changed(aid)
        return {"removed": reward_id}

    @register(server, destructive=True, title="Redeem a reward")
    def redeem_reward(reward_id: int, confirm: ConfirmArg = False, account: AccountArg = None) -> dict:
        """Spend credits on a reward from the catalog."""
        aid, db = open_(account, sync=False)
        r = need(db.one("SELECT * FROM reward_catalog WHERE id=? AND active=1", (reward_id,)), f"Reward {reward_id}")
        bal = tracking.balance(db)
        if bal < r["cost"]:
            raise ValueError(f"Not enough credits: {r['cost']} needed, {bal} available.")
        if not confirm:
            return {"preview": {"reward": r["title"], "cost": r["cost"], "balance_after": bal - r["cost"]},
                    "note": "Call again with confirm=true."}
        tracking.redeem(db, reward_id)
        hub.changed(aid)
        return {"redeemed": r["title"], "balance": tracking.balance(db)}

    @register(server, idempotent=True, title="Savings goal")
    def set_savings_goal(reward_id: Annotated[Optional[int], Field(description="Leave out to clear.")] = None,
                         account: AccountArg = None) -> dict:
        """Choose the reward the user is saving credits for (shown on the dashboard)."""
        aid, db = open_(account, sync=False)
        coach.set_savings(db, reward_id)
        hub.changed(aid)
        return {"savings_goal": coach.savings(db)}
