"""Settings screen: language, theme, cloud sync, notifications, focus and Pomodoro, bottom-bar tabs, limits, data and backups."""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

import flet as ft

from ... import backup as backups
from ... import coach, reminders
from ...sync import CloudError
from ..components import card, dropdown, field, ghost_btn, muted, pill, primary_btn, reveal, section
from ... import i18n
from ...i18n import _, dt, plural
from ..theme import AR_FONT


def _ago(t) -> str:
    if not t:
        return "never"
    secs = (datetime.now() - t).total_seconds()
    if secs < 45:
        return _("just now")
    if secs < 3600:
        return _('{0} min ago', int(secs // 60) or 1)
    if t.date() == datetime.now().date():
        return _('today at {0:%H:%M}', t)
    return '{0}'.format(dt(t, '%d %b, %H:%M'))


def _backup(db) -> Path:
    dst_dir = Path(db.path).parent / "backups"
    dst_dir.mkdir(exist_ok=True)
    dst = dst_dir / f"lifer-{datetime.now():%Y%m%d-%H%M%S}.db"
    db.backup_to(dst)
    return dst


def cloud_card(app) -> ft.Control:
    P, db, cloud = app.P, app.db, app.cloud
    head = section(P, _("Cloud sync"), icon=ft.Icons.CLOUD_ROUNDED)

    if cloud.configured:
        icon, color, label = app.cloud_label()
        status = pill(P, label, color, icon)
        detail = muted(P, "", 12.5)
        err = ft.Text("", size=12.5, color=P.bad, visible=False)

        def tick():
            ic, col, lab = app.cloud_label()
            status.content.controls[0].icon = ic
            status.content.controls[0].color = col
            status.content.controls[1].value = lab
            status.content.controls[1].color = col
            status.bgcolor = P.soft(col, 0.14)
            n = cloud.pending()
            detail.value = _('Last synced {0}', _ago(cloud.last_sync())) + (' · ' + plural(n, '{0} change waiting', '{0} changes waiting') if n else "")
            err.value, err.visible = cloud.error, bool(cloud.error) and cloud.status in ("error", "offline")

        tick()
        app.add_ticker(tick)

        def sync_now(e):
            e.control.disabled = True
            app.update()
            ok = cloud.sync_once()
            e.control.disabled = False
            app.toast(_("Everything is synced") if ok else cloud.error, "good" if ok else "warn")
            app.refresh()

        def disconnect(e):
            def go():
                cloud.disconnect()
                app.refresh()
                app.toast(_("Cloud sync turned off. Your data stays on this device."), "info")
            app.confirm(_("Turn off cloud sync?"),
                        _("This device stops exchanging changes with the cloud. Nothing is deleted, here or in the "
                        "cloud. To turn it on again you will need the token."), go, yes=_("Turn off"), danger=True)

        body = [
            section(P, _("Cloud sync"), icon=ft.Icons.CLOUD_ROUNDED, action=status),
            ft.Text(cloud.url, size=12.5, color=P.text, selectable=True),
            detail, err,
            muted(P, _("Your changes upload within about 15 seconds. Changes from your other devices arrive "
                     "within a minute. Without internet, everything keeps working and uploads later."), 12.5),
            ft.Row([primary_btn(P, _("Sync now"), sync_now, ft.Icons.SYNC_ROUNDED),
                    ghost_btn(P, _("Turn off"), disconnect, ft.Icons.CLOUD_OFF_ROUNDED, color=P.bad)],
                   spacing=10, wrap=True),
        ]
        return card(P, ft.Column(body, spacing=12), hover=False)

    url = field(P, _("Database URL"), db.get_setting("cloud_url"), hint_text="libsql://your-database-yourname.turso.io",
                hint_style=ft.TextStyle(color=P.muted))
    token = field(P, _("Token"), "", password=True, can_reveal_password=True)
    err = ft.Text("", size=12.5, color=P.bad, visible=False)
    busy = ft.ProgressRing(width=18, height=18, stroke_width=2.5, color=P.accent, visible=False)
    btn = primary_btn(P, _("Connect"), None, ft.Icons.CLOUD_UPLOAD_ROUNDED)

    def set_busy(on: bool, message: str = ""):
        btn.disabled, busy.visible = on, on
        err.value, err.visible = message, bool(message)
        app.update()

    def finish(u, t, mode):
        set_busy(True)
        try:
            if mode == "download" and cloud.local_has_data():
                _backup(db)
            cloud.connect(u, t, mode)
        except CloudError as ex:
            set_busy(False, str(ex))
            return
        app.refresh()
        app.toast(_("Downloaded your data from the cloud") if mode == "download" else
                  _("Cloud sync is on: your data is uploaded"), "good")

    def choose(u, t):
        def option(icon, title, sub, mode, color):
            def pick(e):
                app.close_dialog()
                finish(u, t, mode)
            return ft.Container(ft.Row([
                ft.Icon(icon, color=color, size=26),
                ft.Column([ft.Text(title, size=14, weight=ft.FontWeight.W_600, color=P.text), muted(P, sub, 12.5)],
                          spacing=2, expand=True)], spacing=14),
                padding=14, border_radius=12, border=ft.Border.all(1, P.border), bgcolor=P.surface2, on_click=pick,
                ink=True)

        app.dialog(_("Which data should I keep?"), ft.Column([
            muted(P, _("This device and the cloud database both already contain data. Pick the copy to keep; "
                     "the other one is replaced."), 13),
            option(ft.Icons.CLOUD_DOWNLOAD_ROUNDED, _("Keep the cloud data"),
                   _("Replaces the data on this device (a backup of it is saved first)."), "download", P.accent),
            option(ft.Icons.CLOUD_UPLOAD_ROUNDED, _("Keep this device's data"),
                   _("Replaces everything in the cloud database."), "upload", P.warn),
        ], spacing=12, tight=True), [ft.TextButton(_("Cancel"), on_click=app.close_dialog)],
            icon=ft.Icons.CLOUD_SYNC_ROUNDED, width=460)

    def connect(e):
        u, t = (url.value or "").strip(), (token.value or "").strip()
        if not u or not t:
            set_busy(False, _("Paste both the database URL and the token."))
            return
        set_busy(True)
        try:
            info = cloud.inspect(u, t)
        except CloudError as ex:
            set_busy(False, str(ex))
            return
        set_busy(False)
        if info["remote_has_data"] and info["local_has_data"]:
            choose(u, t)
        else:
            finish(u, t, "download" if info["remote_has_data"] else "upload")

    btn.on_click = connect

    def step(n, text):
        return ft.Row([ft.Container(ft.Text(str(n), size=11, weight=ft.FontWeight.W_700, color=P.accent),
                                    width=22, height=22, border_radius=11, bgcolor=P.soft(P.accent, 0.14),
                                    alignment=ft.Alignment.CENTER),
                       ft.Text(text, size=12.5, color=P.muted, expand=True)], spacing=10,
                      vertical_alignment=ft.CrossAxisAlignment.START)

    return card(P, ft.Column([
        head,
        muted(P, _("Keep a copy of everything in your own free cloud database (Turso). Your data is safe even if "
                 "this device is lost, and you can use Lifer on several devices."), 12.5),
        step(1, _("Create a free account at turso.tech and create a database.")),
        step(2, _("Copy the database URL (it starts with libsql://) and create a token for it.")),
        step(3, _("Paste both here and press Connect.")),
        url, token,
        ft.Row([ft.Icon(ft.Icons.LOCK_ROUNDED, size=14, color=P.muted),
                muted(P, _("The token is saved on this device only. It is never uploaded or shared."), 12)], spacing=6),
        err,
        ft.Row([btn, busy], spacing=12),
    ], spacing=12), hover=False)


def switch_row(P, label: str, value: bool, on_change, disabled=False, sub: str = "", icon=None) -> ft.Control:
    """Label on the left, switch on the right: the same layout for every switch in Settings."""
    text = ft.Column([ft.Text(label, size=13.5, color=P.text if not disabled else P.muted,
                              weight=ft.FontWeight.W_600 if sub else None)]
                     + ([muted(P, sub, 12)] if sub else []), spacing=1, expand=True, tight=True)
    return ft.Row(([ft.Icon(icon, color=P.muted, size=20)] if icon else []) + [
        text, ft.Switch(value=value, on_change=on_change, active_color=P.accent, disabled=disabled)], spacing=10)


def parse_hours(text: str):
    """'4', '3.5', '3,5', '3h30', '90m' → minutes (None if unreadable)."""
    from ...tasks import parse_duration
    t = (text or "").strip().lower().replace(",", ".")
    try:
        return round(float(t) * 60)
    except ValueError:
        return parse_duration(t)


def hours_text(minutes: int) -> str:
    h = minutes / 60
    return str(int(h)) if h == int(h) else f"{h:g}"


def notifications_card(app) -> ft.Control:
    P, db = app.P, app.db
    pref = lambda k: reminders.pref(db, k)  # noqa: E731
    master_on = pref("notif_enabled") == "1"
    status = muted(P, "", 12.5)

    def set_pref(key, value):
        db.set_setting(key, value)
        app._notif_dirty = True

    def toggle(key):
        def h(e):
            set_pref(key, "1" if e.control.value else "0")
            if key == "notif_enabled":
                app.refresh()
            else:
                app.toast(_("Saved"), "good")
        return h

    switches = [switch_row(P, _(label), pref(k) == "1", toggle(k), disabled=not master_on)
                for k, label in (reminders.BUSINESS_LABELS if db.business else reminders.PREF_LABELS)]
    times = [(f"{h:02d}:00", f"{h:02d}:00") for h in range(17, 24)]

    def pick(key, e):
        set_pref(key, e.control.value)
        app.toast(_("Saved"), "good")
    timing = ft.Row([
        dropdown(P, _("Before a session"), [(str(m), _('{0} min', m)) for m in (0, 5, 10, 15, 30)], pref("notif_lead"),
                 on_select=lambda e: pick("notif_lead", e), width=170, disabled=not master_on),
        dropdown(P, _("Evening reminder"), times, pref("notif_evening_at"),
                 on_select=lambda e: pick("notif_evening_at", e), width=170,
                 disabled=not master_on),
        dropdown(P, _("Habits reminder"), times, pref("notif_habits_at"),
                 on_select=lambda e: pick("notif_habits_at", e), width=170,
                 disabled=not master_on),
    ], spacing=10, wrap=True, run_spacing=10)
    nxt = reminders.upcoming(db, days=2)[:1]
    if nxt:
        status.value = _('Next: {0} — {1}', nxt[0].title, dt(nxt[0].when, '%a %H:%M'))

    body = [section(P, _("Notifications"), icon=ft.Icons.NOTIFICATIONS_ROUNDED,
                    action=ft.Switch(value=master_on, on_change=toggle("notif_enabled"), active_color=P.accent)),
            muted(P, _("Reminders about your invoices and bills, also when Lifer is closed.") if db.business else
                  _("Reminders for your sessions, today's plan, deadlines, habits and the weekly review — also "
                     "when Lifer is closed."), 12.5)]

    if app.android:
        async def ask(e):
            n = app.notifications
            if n is None:
                app.toast(_("Notifications are not available in this build"), "warn")
                return
            ok = await n.request_permissions()
            cnt = await app.schedule_notifications()
            app.toast(_('Notifications on · {0} reminders scheduled for the next 7 days', cnt or 0) if ok else
                      _("Notifications are blocked — allow them in Android settings"), "good" if ok else "warn")

        async def exact(e):
            n = app.notifications
            if n is None:
                return
            if await n.can_schedule_exact_alarms():
                app.toast(_("Exact timing is already allowed"), "good")
            else:
                await n.request_exact_alarm_permission()
            await app.schedule_notifications()

        async def test(e):
            n = app.notifications
            if n is None:
                return
            await n.show(1, title=_("Lifer"), body=_("Notifications work. You'll be reminded before each session."))

        async def system(e):
            if app.notifications is not None:
                await app.notifications.open_settings()

        body += [
            ft.Row([primary_btn(P, _("Allow notifications"), ask, ft.Icons.NOTIFICATIONS_ACTIVE_ROUNDED),
                    ghost_btn(P, _("Exact timing"), exact, ft.Icons.ALARM_ON_ROUNDED),
                    ghost_btn(P, _("Test"), test, ft.Icons.SEND_ROUNDED)], spacing=8, wrap=True, run_spacing=8),
            ft.Container(ft.Row([ft.Icon(ft.Icons.BATTERY_ALERT_ROUNDED, color=P.warn, size=20),
                                 ft.Column([ft.Text(_("Huawei / Honor tablets and phones"), size=13, color=P.text,
                                                    weight=ft.FontWeight.W_600),
                                            muted(P, _("Settings → Battery → App launch → Lifer: turn off “Manage "
                                                     "automatically” and allow all three options. Otherwise the "
                                                     "system may silence reminders while the app is closed."), 12)],
                                           spacing=2, expand=True)], spacing=10,
                                vertical_alignment=ft.CrossAxisAlignment.START),
                         padding=12, border_radius=10, bgcolor=P.soft(P.warn, 0.08)),
            ft.TextButton(_("Open system notification settings"), icon=ft.Icons.OPEN_IN_NEW_ROUNDED, on_click=system),
        ]
    elif app.desktop:
        from ... import desktop
        if desktop.supported():
            run = desktop.running()

            def helper(e):
                if e.control.value:
                    desktop.enable()
                    app.toast(_("Background reminders on — they start with your computer"), "good")
                else:
                    desktop.disable()
                    app.toast(_("Background reminders off"), "info")
                app.refresh()

            def test(e):
                ok = reminders.notify_desktop(_("Lifer"), _("Notifications work. You'll be reminded before each "
                                              "session."), str(Path(__file__).resolve().parents[3] / "assets" /
                                                          "icon.png"))
                app.toast(_("Test notification sent") if ok else _("Could not send (is notify-send installed?)"),
                          "good" if ok else "warn")

            body += [
                switch_row(P, _("Background reminders"), desktop.enabled(), helper,
                           sub=_("Start with the computer and notify even when the app is closed.")),
                ft.Row([pill(P, _("Helper running") if run else _("Helper not running"), P.good if run else P.muted,
                             ft.Icons.CHECK_CIRCLE_ROUNDED if run else ft.Icons.PAUSE_CIRCLE_ROUNDED),
                        ghost_btn(P, _("Test"), test, ft.Icons.SEND_ROUNDED)], spacing=10, wrap=True),
            ]
    body += [ft.Divider(height=6, color=P.border)] + switches + ([] if db.business else [timing]) + [status]
    return card(P, ft.Column(body, spacing=10), hover=False)


def focus_card(app) -> ft.Control:
    """Focus timer rhythm and, on a phone, which 4 screens sit in the bottom bar."""
    P, db = app.P, app.db

    def pomodoro(e):
        db.set_setting("pomodoro", "1" if e.control.value else "0")
        app.toast(_("Saved") + (" · " + _("applies from the next focus timer") if coach.timer_state(db) else ""),
                  "good")

    body = [section(P, _("Focus"), icon=ft.Icons.CENTER_FOCUS_STRONG_ROUNDED),
            switch_row(P, _("Pomodoro rhythm"), coach.pomodoro_enabled(db), pomodoro,
                       sub=_('{0} min focus, {1} min break, with a reminder at each switch. Breaks are not logged.',
                             coach.POMO_WORK, coach.POMO_BREAK))]
    if app.mobile or app.android:
        chosen = list(app.mobile_tabs())
        chips = ft.Row(wrap=True, spacing=6, run_spacing=6)

        def draw():
            chips.controls = []
            for key, label, _ic, ic_sel in app.nav:
                if key == "settings":
                    continue
                on = key in chosen
                chips.controls.append(ft.Container(
                    ft.Row([ft.Icon(getattr(ft.Icons, ic_sel), size=16, color=P.accent if on else P.muted),
                            ft.Text(_(label), size=12.5, color=P.text if on else P.muted)]
                           + ([ft.Text(str(chosen.index(key) + 1), size=11, color=P.accent,
                                       weight=ft.FontWeight.W_700)] if on else []), spacing=6, tight=True),
                    padding=ft.Padding.symmetric(horizontal=10, vertical=7), border_radius=10,
                    bgcolor=P.soft(P.accent, 0.16) if on else P.surface2,
                    border=ft.Border.all(1, P.accent if on else P.border), on_click=lambda e, k=key: pick(k)))

        def pick(k):
            if k in chosen:
                chosen.remove(k)
            elif len(chosen) < 4:
                chosen.append(k)
            else:
                app.toast(_("Four tabs at most: tap one to remove it first"), "warn")
                return
            if len(chosen) == 4:
                db.set_setting("device_tabs", ",".join(chosen))
                app._refresh_nav()
                app.toast(_("Saved"), "good")
            draw()
            app.update()

        draw()
        body += [ft.Divider(height=6, color=P.border),
                 ft.Text(_("Bottom bar tabs"), size=13.5, color=P.text, weight=ft.FontWeight.W_600),
                 muted(P, _("Pick the 4 screens you use most; the rest stay under More."), 12), chips]
    return card(P, ft.Column(body, spacing=10), hover=False)


def calendar_card(app) -> ft.Control:
    P, db = app.P, app.db

    async def export(e):
        data = reminders.export_ics(db).encode()
        try:
            if not app.desktop:
                await app.share.share_files([ft.ShareFile.from_bytes(data, mime_type="text/calendar",
                                                                     name="lifer.ics")],
                                            text=_("Lifer: work sessions and deadlines"))
                return
            import shutil
            if any(shutil.which(x) for x in ("zenity", "kdialog", "qarma")) or not sys.platform.startswith("linux"):
                path = await app.file_picker.save_file(dialog_title=_("Save calendar"), file_name="lifer.ics",
                                                       allowed_extensions=["ics"], src_bytes=data)
            else:  # no file dialog available: save to Downloads
                folder = Path.home() / "Downloads"
                path = str((folder if folder.is_dir() else Path.home()) / "lifer.ics")
            if path:
                p = Path(path if path.endswith(".ics") else path + ".ics")
                p.write_bytes(data)
                app.toast(_("Saved {0} — import it in Google Calendar, Outlook or your phone's calendar", p.name), "good")
        except Exception as ex:  # noqa: BLE001
            app.toast(_('Export failed: {0}', ex), "bad")

    return card(P, ft.Column([
        section(P, _("Calendar export"), icon=ft.Icons.EVENT_ROUNDED),
        muted(P, _("Your locked sessions (with alarms) and upcoming deadlines as an .ics file for Google Calendar, "
                 "Outlook or the phone's calendar. Export again after changing your schedule."), 12.5),
        ft.Row([ghost_btn(P, _("Export .ics"), export, ft.Icons.IOS_SHARE_ROUNDED)]),
    ], spacing=12), hover=False)


def language_picker(app, after_change=None) -> ft.SegmentedButton:
    """English / Français / العربية — each name written in its own language."""
    P = app.P

    def pick(e):
        sel = e.control.selected
        if sel and next(iter(sel)) != i18n.lang():
            app.set_language(next(iter(sel)))
            if after_change:
                after_change()

    return ft.SegmentedButton(
        segments=[ft.Segment(value=k, label=ft.Text(name, size=13, font_family=AR_FONT if k == "ar" else None))
                  for k, name in i18n.LANGS.items()],
        selected=[i18n.lang()], allow_empty_selection=False, allow_multiple_selection=False,
        show_selected_icon=False, on_change=pick,
        style=ft.ButtonStyle(shape=ft.RoundedRectangleBorder(radius=10), side=ft.BorderSide(1, P.border),
                             bgcolor={ft.ControlState.SELECTED: P.soft(P.accent, 0.22),
                                      ft.ControlState.DEFAULT: P.surface2},
                             color={ft.ControlState.SELECTED: P.text, ft.ControlState.DEFAULT: P.muted}))


def view(app) -> ft.Control:
    P, db = app.P, app.db
    helper = ft.TextStyle(color=P.muted, size=11.5)
    name = field(P, _("Your name"), db.get_setting("user_name"))
    cap = field(P, _("Hours per day"), hours_text(int(db.get_setting("default_capacity") or 240)),
                keyboard_type=ft.KeyboardType.NUMBER,
                helper=_("Planned work when no schedule is locked"), helper_style=helper, helper_max_lines=2)
    exc = field(P, _("Exception days / month"), str(coach.exception_limit(db)), keyboard_type=ft.KeyboardType.NUMBER,
                helper=_("Sick, holiday or exam days that are not scored"), helper_style=helper, helper_max_lines=2)
    saved = {"user_name": name.value, "default_capacity": cap.value, "exception_per_month": exc.value}

    def commit(key, ctl, value):  # every field saves on its own, when you leave it or press Enter
        if ctl.value == saved[key]:
            return
        if value is None:  # unreadable: put the stored value back
            ctl.value = saved[key]
            ctl.update()
            app.toast(_("Not a valid number"), "warn")
            return
        db.set_setting(key, value)
        saved[key] = ctl.value
        app.toast(_("Saved"), "good")

    def save_name(e):
        commit("user_name", name, (name.value or "").strip())

    def save_cap(e):
        m = parse_hours(cap.value)
        commit("default_capacity", cap, None if m is None or m < 0 else min(16 * 60, m))

    def save_exc(e):
        try:
            v = max(0, min(10, int(exc.value)))
        except (TypeError, ValueError):
            v = None
        commit("exception_per_month", exc, v)

    for ctl, fn in ((name, save_name), (cap, save_cap), (exc, save_exc)):
        ctl.on_blur = ctl.on_submit = fn

    def backup(e):
        app.toast(_('Backup saved to {0}', _backup(db)), "good")

    general = card(P, ft.Column([
        section(P, _("General"), icon=ft.Icons.PERSON_ROUNDED), name, cap, exc,
        muted(P, _("Changes save as soon as you leave a field or press Enter."), 12),
    ], spacing=14), hover=False)
    language = card(P, ft.Column([
        section(P, _("Language"), icon=ft.Icons.TRANSLATE_ROUNDED),
        language_picker(app),
        muted(P, _("The app restarts its screens in the chosen language. Each device keeps its own choice."), 12.5),
    ], spacing=14), hover=False)
    appearance = card(P, ft.Column([
        section(P, _("Appearance"), icon=ft.Icons.PALETTE_ROUNDED),
        switch_row(P, _("Dark mode"), P.dark, app.toggle_theme, icon=ft.Icons.DARK_MODE_ROUNDED),
    ], spacing=14), hover=False)
    autos = [b for b in backups.list_backups(db) if b.name.startswith(backups.PREFIX)]
    auto_txt = (_('Automatic daily backup: {0} kept (last {1} days), latest {2}. Folder: {3}', len(autos), backups.KEEP, autos[0].stem.removeprefix(backups.PREFIX), backups.backup_dir(db)) if autos else
                _('A backup is made automatically every day (the last {0} are kept).', backups.KEEP))
    data = card(P, ft.Column([
        section(P, _("Data"), icon=ft.Icons.STORAGE_ROUNDED),
        muted(P, _("Everything is stored on this device in a SQLite database")
                 + (_(" and copied to your cloud database:") if app.cloud.configured else ":"), 12.5),
        ft.Text(db.path, size=12.5, color=P.text, selectable=True),
        muted(P, auto_txt, 12.5),
        ft.Row([ghost_btn(P, _("Back up now"), backup, ft.Icons.BACKUP_ROUNDED)]),
    ], spacing=12), hover=False)
    about = card(P, ft.Column([
        section(P, _("About"), icon=ft.Icons.INFO_OUTLINE_ROUNDED),
        muted(P, _("Lifer — plan grand tasks, lock your work sessions, track real work, get daily reports and "
                 "earn rewards for moving faster than planned."), 12.5),
    ], spacing=10), hover=False)
    header = app.header(_("Settings"))
    from ..accounts_ui import accounts_card
    if app.business:
        from ..business.setup import settings_cards
        return app.scaffold(header, [ft.ResponsiveRow([
            ft.Column([*(reveal(c, 0) for c in settings_cards(app)), reveal(accounts_card(app), 1), reveal(language, 1), reveal(appearance, 1)], spacing=16,
                      col={"xs": 12, "lg": 6}),
            ft.Column([reveal(cloud_card(app), 2), reveal(data, 3), reveal(about, 4)], spacing=16,
                      col={"xs": 12, "lg": 6}),
        ], spacing=16, run_spacing=16, vertical_alignment=ft.CrossAxisAlignment.START)])
    return app.scaffold(header, [ft.ResponsiveRow([
        ft.Column([reveal(accounts_card(app), 0), reveal(language, 0), reveal(general, 0), reveal(focus_card(app), 1),
                   reveal(notifications_card(app), 1), reveal(appearance, 1)], spacing=16,
                  col={"xs": 12, "lg": 6}),
        ft.Column([reveal(cloud_card(app), 2), reveal(calendar_card(app), 3), reveal(data, 3), reveal(about, 4)],
                  spacing=16,
                  col={"xs": 12, "lg": 6}),
    ], spacing=16, run_spacing=16, vertical_alignment=ft.CrossAxisAlignment.START)])
