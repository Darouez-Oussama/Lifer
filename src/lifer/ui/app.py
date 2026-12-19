"""Application shell: navigation, theming, page transitions, dialogs, celebrations."""
from __future__ import annotations

import asyncio
import random
import threading
import time
import traceback
from datetime import date, datetime
from typing import Callable, Optional

import flet as ft

from .. import tracking
from ..accounts import AccountBook
from ..db import Database
from ..sync import CloudSync
from .accounts_ui import account_chip, accounts_dialog, avatar
from .components import banner, logo_mark, muted
from .theme import AR_FONT, DARK, EASE, FONT, LIGHT, Palette
from .. import i18n
from ..i18n import _, N_

NAV = [
    ("dashboard", N_("Dashboard"), "SPACE_DASHBOARD_OUTLINED", "SPACE_DASHBOARD_ROUNDED"),
    ("today", N_("Today"), "TODAY_OUTLINED", "TODAY_ROUNDED"),
    ("tasks", N_("Grand tasks"), "FLAG_OUTLINED", "FLAG_ROUNDED"),
    ("habits", N_("Habits"), "REPEAT_OUTLINED", "REPEAT_ROUNDED"),
    ("inbox", N_("Inbox"), "INBOX_OUTLINED", "INBOX_ROUNDED"),
    ("calendar", N_("Calendar"), "CALENDAR_MONTH_OUTLINED", "CALENDAR_MONTH_ROUNDED"),
    ("schedule", N_("Schedule"), "LOCK_CLOCK_OUTLINED", "LOCK_CLOCK_ROUNDED"),
    ("review", N_("Weekly review"), "AUTO_GRAPH_OUTLINED", "AUTO_GRAPH_ROUNDED"),
    ("reports", N_("Reports"), "SUMMARIZE_OUTLINED", "SUMMARIZE_ROUNDED"),
    ("stats", N_("Statistics"), "INSIGHTS_OUTLINED", "INSIGHTS_ROUNDED"),
    ("rewards", N_("Rewards"), "REDEEM_OUTLINED", "REDEEM_ROUNDED"),
    ("settings", N_("Settings"), "SETTINGS_OUTLINED", "SETTINGS_ROUNDED"),
]
BUSINESS_NAV = [
    ("dashboard", N_("Dashboard"), "SPACE_DASHBOARD_OUTLINED", "SPACE_DASHBOARD_ROUNDED"),
    ("sales", N_("Sales"), "SELL_OUTLINED", "SELL_ROUNDED"),
    ("purchases", N_("Purchases"), "SHOPPING_CART_OUTLINED", "SHOPPING_CART_ROUNDED"),
    ("products", N_("Products"), "INVENTORY_2_OUTLINED", "INVENTORY_2_ROUNDED"),
    ("contacts", N_("Contacts"), "CONTACTS_OUTLINED", "CONTACTS_ROUNDED"),
    ("cash", N_("Cash and bank"), "ACCOUNT_BALANCE_OUTLINED", "ACCOUNT_BALANCE_ROUNDED"),
    ("accounting", N_("Accounting"), "MENU_BOOK_OUTLINED", "MENU_BOOK_ROUNDED"),
    ("work", N_("Tasks"), "TASK_ALT_OUTLINED", "TASK_ALT_ROUNDED"),
    ("staff", N_("Staff"), "BADGE_OUTLINED", "BADGE_ROUNDED"),
    ("settings", N_("Settings"), "SETTINGS_OUTLINED", "SETTINGS_ROUNDED"),
]
MOBILE_MAIN = ["dashboard", "today", "tasks", "calendar"]  # default phone tabs (Settings lets you pick 4)


class App:
    def __init__(self, page: ft.Page, book: AccountBook):
        self.page = page
        self.book = book
        self.collapsed = False
        self._switch_id = 0
        self._timer_text: Optional[ft.Text] = None
        self._timer_chip: Optional[ft.Container] = None
        self._tickers: list[Callable[[], None]] = []
        self._last_day = datetime.now().date()
        self._open_day = tracking.log_open_day()
        self._ulock = threading.RLock()
        self._switching = threading.Lock()
        self.notifications = None
        self._notif_dirty = True
        self._notif_last = 0.0
        self.notif_scheduled: Optional[int] = None
        self._use(book.open(book.active_id))

        page.padding = 0
        page.spacing = 0
        page.fonts = {FONT: "fonts/Inter.ttf", AR_FONT: "fonts/NotoSansArabic.ttf"}
        page.window.min_width = 380
        page.window.min_height = 600
        if not page.web and page.platform in (ft.PagePlatform.LINUX, ft.PagePlatform.WINDOWS, ft.PagePlatform.MACOS):
            page.window.width = 1380
            page.window.height = 880
        page.on_resize = self._on_resize
        page.on_keyboard_event = self._on_key
        self.width = page.width or 1280

        self._setup_services()
        self._daily_housekeeping()
        self._apply_lang()
        self._apply_theme()
        self.build()
        page.run_task(self._tick_loop)
        if self.cloud.configured:
            self.cloud.start()

    # ------------------------------------------------------------------ accounts
    def _use(self, db: Database):
        """Make `db` the account on screen: everything that belongs to one account starts afresh."""
        self.db = db
        self.route = "dashboard"
        self.state: dict = {}
        self.P: Palette = DARK if db.get_setting("theme") != "light" else LIGHT
        self._tickers.clear()
        self._undo = None          # (function, expiry) of the last undoable action
        self._scroll: dict = {}    # (route, key) -> scroll offset, kept across refreshes
        self._scrollers: list = []  # scrollable columns of the view on screen
        self._cloud_chip: Optional[ft.Container] = None
        self._cloud_sig = None
        i18n.load(db)
        self.cloud = CloudSync(db)
        self.cloud.url_taken = self._cloud_url_taken
        self.cloud.on_pulled = self._on_cloud_pulled
        self.cloud.on_first_sync = self._on_cloud_ready
        self.cloud.add_listener(self._on_cloud_status)
        if db.business:
            return
        try:
            from ..tasks import migrate_subtask_modes
            migrate_subtask_modes(db)
        except Exception:
            traceback.print_exc()
        if not self.cloud.configured:
            # With cloud sync, days are scored after the first sync so that work
            # done on another device counts.
            try:
                tracking.finalize_days(db)
            except Exception:
                traceback.print_exc()

    def _cloud_url_taken(self, url: str) -> Optional[str]:
        other = self.book.cloud_owner(url, skip=self.book.active_id)
        return self.book.title(other) if other else None

    @property
    def account(self):
        return self.book.active

    @property
    def business(self) -> bool:
        return self.db.business

    @property
    def nav(self) -> list[tuple]:
        """The screens of this kind of account, in menu order."""
        return BUSINESS_NAV if self.business else NAV

    def switch_account(self, aid: str) -> bool:
        """Open another account in this window."""
        if aid == self.book.active_id:
            return True
        if not self._switching.acquire(blocking=False):
            return False  # a second click while the first one is still opening the account
        try:
            db = None
            try:
                db = self.book.open(aid)
                self.book.set_active(aid)
            except Exception as ex:
                traceback.print_exc()
                if db is not None:
                    db.close()
                self.toast(str(ex), "bad")
                return False
            for _i in range(5):  # dialogs of the old account must not write into the new one
                if self.top_dialog() is None:
                    break
                self.close_dialog()
            old_db, old_cloud = self.db, self.cloud
            with self._ulock:
                self._use(db)
            self._notif_dirty = True

            def let_go():  # a sync may still be running: the file closes when it is done
                if old_cloud.retire():
                    old_db.close()
            threading.Thread(target=let_go, name="close-account", daemon=True).start()
            self._daily_housekeeping()
            self._apply_lang()
            self._apply_theme()
            self.build()
            if self.cloud.configured:
                self.cloud.start()
            self.welcome()
            return True
        finally:
            self._switching.release()

    def welcome(self):
        """What an account shows when it opens: the first-launch guide, the morning recap, new badges."""
        if self.business:
            from .business.setup import maybe_setup
            maybe_setup(self)
            return
        from .onboarding import maybe_onboard
        from .recap import maybe_recap
        maybe_onboard(self)
        if not maybe_recap(self):
            self.first_badges()

    # ------------------------------------------------------------------ services
    @property
    def android(self) -> bool:
        return self.page.platform == ft.PagePlatform.ANDROID

    @property
    def desktop(self) -> bool:
        return not self.page.web and self.page.platform in (ft.PagePlatform.LINUX, ft.PagePlatform.WINDOWS,
                                                            ft.PagePlatform.MACOS)

    def _setup_services(self):
        """Platform services (they register with the page when created)."""
        self.haptics = None
        if self.page.platform in (ft.PagePlatform.ANDROID, ft.PagePlatform.IOS):
            try:
                self.haptics = ft.HapticFeedback()
            except Exception:
                traceback.print_exc()
        self.file_picker = ft.FilePicker()
        self.share = ft.Share()
        self.url_launcher = ft.UrlLauncher()
        if self.android:
            try:
                import flet_notifications as ftn
                self.notifications = ftn.Notifications()
            except Exception:
                traceback.print_exc()
        if self.desktop:
            try:
                from .. import desktop
                desktop.write_app_pid()
                if desktop.supported() and desktop.enabled():
                    desktop.start()  # make sure the reminder helper runs (it also starts at login)
            except Exception:
                traceback.print_exc()

    def haptic(self, kind: str = "light"):
        """A small vibration on phones (check in, Done, habit tick, reward, swipe); nothing on desktop."""
        h = self.haptics
        if h is None:
            return
        fn = {"light": h.light_impact, "medium": h.medium_impact, "heavy": h.heavy_impact,
              "click": h.selection_click}.get(kind, h.light_impact)

        async def go():
            try:
                await fn()
            except Exception:
                pass
        self.page.run_task(go)

    def _daily_housekeeping(self):
        try:
            from ..backup import auto_backup
            auto_backup(self.db)
        except Exception:
            traceback.print_exc()
        if self.business:
            return
        try:  # today's plan is made once here; the screens only read it
            from .. import coach, planner
            planner.ensure_plan(self.db, date.today())
            coach.forget_old_orders(self.db)
        except Exception:
            traceback.print_exc()

    async def schedule_notifications(self, ask: bool = False) -> Optional[int]:
        """Android: (re)schedule the next 7 days of reminders in the system."""
        n = self.notifications
        if n is None:
            return None
        from .. import reminders
        try:
            if ask or self.db.get_setting("device_notif_asked") != "1":
                self.db.set_setting("device_notif_asked", "1")
                await n.request_permissions()
            self.notif_scheduled = await reminders.schedule_android(n, self.db, book=self.book)
            return self.notif_scheduled
        except Exception:
            traceback.print_exc()
            return None

    # ------------------------------------------------------------------ theme
    def _apply_theme(self):
        P = self.P
        self.page.theme_mode = ft.ThemeMode.DARK if P.dark else ft.ThemeMode.LIGHT
        font = AR_FONT if i18n.lang() == "ar" else FONT
        self.page.theme = ft.Theme(color_scheme_seed=P.accent, font_family=font)
        self.page.dark_theme = ft.Theme(color_scheme_seed=P.accent, font_family=font)
        self.page.bgcolor = P.bg

    def _apply_lang(self):
        code = i18n.lang()
        self.page.rtl = i18n.is_rtl()
        self.page.locale_configuration = ft.LocaleConfiguration(
            supported_locales=[ft.Locale(c) for c in i18n.LANGS], current_locale=ft.Locale(code))
        self.page.title = (f"{self.book.title(self.account)} — Lifer" if self.business
                           else _("Lifer — Life planner"))

    def set_language(self, code: str):
        """Switch the interface language on this device (saved locally, not synced)."""
        if code not in i18n.LANGS or code == i18n.lang():
            return
        self.db.set_setting(i18n.SETTING, code)
        i18n.set_lang(code)
        self._apply_lang()
        self._apply_theme()
        self._tickers.clear()
        self._notif_dirty = True  # reminder texts are in the device language
        self.build()

    def toggle_theme(self, e=None):
        self.P = LIGHT if self.P.dark else DARK
        self.db.set_setting("theme", "dark" if self.P.dark else "light")
        self._apply_theme()
        self._tickers.clear()
        self.build()

    # ------------------------------------------------------------------ layout
    @property
    def mobile(self) -> bool:
        return self.width < 720

    @property
    def wide(self) -> bool:
        return self.width >= 1100

    def _on_resize(self, e):
        old = (self.mobile, self.wide)
        self.width = e.width
        if (self.mobile, self.wide) != old:
            self.build()

    def build(self):
        """Full rebuild of the window (theme / layout change)."""
        P = self.P
        self.state.pop("_quick_add", None)  # controls kept across refreshes belong to the old window
        self.page.controls.clear()
        self.switcher = ft.AnimatedSwitcher(
            content=ft.Container(), transition=ft.AnimatedSwitcherTransition.FADE, duration=260,
            reverse_duration=120, switch_in_curve=EASE, switch_out_curve=ft.AnimationCurve.EASE_IN, expand=True,
        )
        self.fab_slot = ft.Container(right=16, bottom=16)
        self.content_host = ft.Container(ft.Stack([ft.Container(self.switcher, left=0, right=0, top=0, bottom=0),
                                                   self.fab_slot], expand=True), expand=True, bgcolor=P.bg)
        self.nav_slot = ft.Container()
        self._refresh_nav()
        if self.mobile:
            self.page.add(ft.Column([self.content_host, self.nav_slot], spacing=0, expand=True))
        else:
            self.page.add(ft.Row([self.nav_slot, self.content_host], spacing=0, expand=True,
                                 vertical_alignment=ft.CrossAxisAlignment.STRETCH))
        self.show(self.route)

    def mobile_tabs(self) -> list[str]:
        """The 4 screens in the phone's bottom bar (a per-device choice)."""
        keys = {n[0] for n in self.nav}
        tabs = [k for k in self.db.get_setting("device_tabs").split(",") if k in keys]
        if self.business:
            return tabs if len(tabs) == 4 else [n[0] for n in self.nav][:4]
        return tabs if len(tabs) == 4 else list(MOBILE_MAIN)

    def _refresh_nav(self):
        self.nav_slot.content = self._bottom_nav() if self.mobile else self._sidebar()
        if getattr(self, "fab_slot", None) is not None:  # phone: a capture button always at hand
            if self.mobile and not self.business and self.route not in ("inbox", "settings"):
                from .features import capture_dialog
                self.fab_slot.content = ft.FloatingActionButton(
                    icon=ft.Icons.BOLT_ROUNDED, bgcolor=self.P.accent2, foreground_color="#ffffff", mini=True,
                    tooltip=_("Capture"), on_click=lambda e: capture_dialog(self))
            else:
                self.fab_slot.content = None

    def _sidebar(self) -> ft.Container:
        P = self.P
        compact = self.collapsed or not self.wide
        items = []
        for key, label, ic, ic_sel in self.nav:
            sel = key == self.route
            icon = ft.Icon(getattr(ft.Icons, ic_sel if sel else ic), size=20, color=P.accent if sel else P.muted)
            row = [icon]
            if not compact:
                row.append(ft.Text(_(label), size=14, weight=ft.FontWeight.W_600 if sel else ft.FontWeight.W_500,
                                   color=P.text if sel else P.muted))
            badge = None
            num, bcol = self._badge(key)
            if num and not compact:
                badge = ft.Container(ft.Text(str(num), size=11, weight=ft.FontWeight.W_700, color=bcol),
                                     bgcolor=P.soft(bcol, 0.14), border_radius=10,
                                     padding=ft.Padding.symmetric(horizontal=7, vertical=1))
            if badge:
                row += [ft.Container(expand=True), badge]

            def hover(e, sel=sel):
                if not sel:
                    e.control.bgcolor = P.surface2 if e.data else None
                    e.control.update()

            items.append(ft.Container(
                ft.Row(row, spacing=12, alignment=ft.MainAxisAlignment.CENTER if compact else ft.MainAxisAlignment.START),
                padding=ft.Padding.symmetric(horizontal=12, vertical=10), border_radius=10,
                bgcolor=P.soft(P.accent, 0.13) if sel else None, on_click=lambda e, k=key: self.navigate(k),
                on_hover=hover, tooltip=_(label) if compact else None, animate=ft.Animation(180, EASE),
            ))

        logo = ft.Row([
            ft.Container(logo_mark(34), border_radius=8, border=ft.Border.all(1, P.border)),
        ] + ([] if compact else [ft.Column([
            ft.Text(_("Lifer"), size=17, weight=ft.FontWeight.W_700, color=P.text),
            ft.Text(_("business manager") if self.business else _("life planner"), size=11, color=P.muted)], spacing=-2, tight=True)]),
            spacing=10, alignment=ft.MainAxisAlignment.CENTER if compact else ft.MainAxisAlignment.START)

        self._timer_text = ft.Text("", size=12, color=P.good, weight=ft.FontWeight.W_600)
        self._timer_dot = ft.Container(width=8, height=8, border_radius=4, bgcolor=P.good,
                                       animate_opacity=ft.Animation(900, ft.AnimationCurve.EASE_IN_OUT))
        self._timer_chip = ft.Container(
            ft.Row([self._timer_dot] + ([] if compact else [self._timer_text]), spacing=8, tight=True,
                   alignment=ft.MainAxisAlignment.CENTER),
            padding=ft.Padding.symmetric(horizontal=12, vertical=8), border_radius=10,
            bgcolor=P.soft(P.good, 0.12), visible=False, on_click=lambda e: self.navigate("today"),
            tooltip=_("Working — open Today"),
        )
        self._update_timer()

        bottom = ft.Row([
            ft.IconButton(icon=ft.Icons.LIGHT_MODE_ROUNDED if P.dark else ft.Icons.DARK_MODE_ROUNDED,
                          icon_color=P.muted, tooltip=_("Toggle light / dark"), on_click=self.toggle_theme),
        ] + ([] if not self.wide else [ft.IconButton(
            icon=ft.Icons.KEYBOARD_DOUBLE_ARROW_RIGHT_ROUNDED if compact else ft.Icons.KEYBOARD_DOUBLE_ARROW_LEFT_ROUNDED,
            icon_color=P.muted, tooltip=_("Collapse sidebar"), on_click=self._toggle_collapse)]),
            alignment=ft.MainAxisAlignment.CENTER if compact else ft.MainAxisAlignment.SPACE_BETWEEN)

        from .features import search_dialog
        search_btn = ft.Container(
            ft.Row([ft.Icon(ft.Icons.SEARCH_ROUNDED, size=18, color=P.muted)] + ([] if compact else [
                ft.Text(_("Search"), size=13, color=P.muted, expand=True),
                ft.Text("Ctrl K", size=11, color=P.faint)]), spacing=10,
                alignment=ft.MainAxisAlignment.CENTER if compact else ft.MainAxisAlignment.START),
            padding=ft.Padding.symmetric(horizontal=12, vertical=9), border_radius=10, bgcolor=P.surface2,
            border=ft.Border.all(1, P.border), on_click=lambda e: search_dialog(self), tooltip=_("Search"),
            margin=ft.Margin.only(bottom=8))

        return ft.Container(
            ft.Column([
                ft.Container(logo, padding=ft.Padding.only(left=4, top=6, bottom=6)),
                account_chip(self, compact),
                *([] if self.business else [search_btn]),
                ft.Column(items, spacing=3, scroll=ft.ScrollMode.AUTO, expand=True),
                self._timer_chip,
                self._make_cloud_chip(compact),
                ft.Divider(height=12, color=P.border),
                bottom,
            ], spacing=6, expand=True),
            width=78 if compact else 236, bgcolor=P.side, padding=ft.Padding.symmetric(horizontal=12, vertical=14),
            border=ft.Border.only(right=ft.BorderSide(1, P.border)), animate=ft.Animation(250, EASE),
        )

    def _badge(self, key: str) -> tuple[int, str]:
        P = self.P
        if self.business:
            return 0, P.muted
        try:
            if key == "rewards":  # only worth a badge when the reward you're saving for is within reach
                from ..coach import savings
                sv = savings(self.db)
                return ("✓" if sv and sv["left"] == 0 else 0), P.good
            if key == "inbox":
                from ..notes import inbox_count
                return inbox_count(self.db), P.accent2
            if key == "habits":
                from ..habits import due_today
                return len(due_today(self.db)), P.warn
            if key == "review":
                from ..coach import review_due
                return (1 if review_due(self.db) else 0), P.accent
        except Exception:
            traceback.print_exc()
        return 0, P.muted

    # ------------------------------------------------------------------ cloud sync
    def cloud_label(self) -> tuple[str, str, str]:
        """(icon, color, text) describing the sync state."""
        P, c = self.P, self.cloud
        st = c.status
        if st == "syncing" and self._cloud_sig and self._cloud_sig[0] == _("Synced"):
            st = "ok"  # don't flash "Syncing" on every routine check
        if st == "off":
            return ft.Icons.CLOUD_OFF_ROUNDED, P.muted, _("Not connected")
        if st in ("idle", "syncing"):
            return ft.Icons.CLOUD_SYNC_ROUNDED, P.accent, _("Syncing…")
        if st == "offline":
            n = c.pending()
            return ft.Icons.CLOUD_OFF_ROUNDED, P.warn, _('Offline · {0} waiting', n) if n else _("Offline")
        if st == "error":
            return ft.Icons.ERROR_OUTLINE_ROUNDED, P.bad, _("Sync problem")
        return ft.Icons.CLOUD_DONE_ROUNDED, P.good, _("Synced")

    def _make_cloud_chip(self, compact: bool) -> ft.Container:
        P = self.P
        icon, color, text = self.cloud_label()
        self._cloud_sig = (text, color)
        self._cloud_chip = ft.Container(
            ft.Row([ft.Icon(icon, size=16, color=color)] +
                   ([] if compact else [ft.Text(text, size=12, color=P.muted, weight=ft.FontWeight.W_500)]),
                   spacing=8, tight=True, alignment=ft.MainAxisAlignment.CENTER),
            padding=ft.Padding.symmetric(horizontal=12, vertical=6), border_radius=10,
            on_click=lambda e: self.navigate("settings"), visible=self.cloud.status != "off",
            tooltip=(self.cloud.error or text) + _(" — open Settings"), animate_opacity=ft.Animation(250, EASE),
        )
        return self._cloud_chip

    def _on_cloud_status(self):
        chip = self._cloud_chip
        if chip is None or self.mobile:
            return
        icon, color, text = self.cloud_label()
        sig = (text, color)
        if sig == self._cloud_sig:
            return
        self._cloud_sig = sig
        row = chip.content
        row.controls[0].icon, row.controls[0].color = icon, color
        if len(row.controls) > 1:
            row.controls[1].value = text
        chip.visible = self.cloud.status != "off"
        chip.tooltip = (self.cloud.error or text) + _(" — open Settings")
        self._try_update()

    def _on_cloud_pulled(self, n: int):
        """Another device changed data: show it."""
        try:
            self.refresh()
            if self.business:
                from ..business import ledger
                if ledger.problems(self.db):
                    self.toast(_("Two devices changed the same things. Look at “To check in your books” on the dashboard."),
                               "warn")
        except Exception:
            traceback.print_exc()

    def _on_cloud_ready(self):
        try:
            if not self.business:
                tracking.finalize_days(self.db)
            self.refresh()
        except Exception:
            traceback.print_exc()

    def _toggle_collapse(self, e):
        self.collapsed = not self.collapsed
        self.build()

    def _bottom_nav(self) -> ft.Container:
        P = self.P
        items = []
        tabs = self.mobile_tabs()
        keys = tabs + ["more"]
        for key in keys:
            if key == "more":
                label, ic = _("More"), "MENU_ROUNDED"
                sel = self.route not in tabs
            else:
                _k, label, ic_o, ic = next(n for n in self.nav if n[0] == key)
                sel = key == self.route
            items.append(ft.Container(
                ft.Column([
                    ft.Container(ft.Icon(getattr(ft.Icons, ic), size=22, color=P.accent if sel else P.muted),
                                 padding=ft.Padding.symmetric(horizontal=16, vertical=4), border_radius=14,
                                 bgcolor=P.soft(P.accent, 0.15) if sel else None),
                    ft.Text(_(label) if key != "tasks" else _("Tasks"), size=11, color=P.text if sel else P.muted,
                            max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)],
                    spacing=2, horizontal_alignment=ft.CrossAxisAlignment.CENTER, tight=True),
                expand=True, on_click=(self._more_sheet if key == "more" else (lambda e, k=key: self.navigate(k))),
                padding=ft.Padding.symmetric(vertical=8),
            ))
        return ft.Container(ft.Row(items, spacing=0), bgcolor=P.side,
                            border=ft.Border.only(top=ft.BorderSide(1, P.border)))

    def _more_sheet(self, e):
        P = self.P

        def go(k):
            self.close_dialog()
            self.navigate(k)

        def trailing(k):
            num, col = self._badge(k)
            return ft.Container(ft.Text(str(num), size=12, weight=ft.FontWeight.W_700, color=col),
                                bgcolor=P.soft(col, 0.14), border_radius=10,
                                padding=ft.Padding.symmetric(horizontal=8, vertical=2)) if num else None

        from .features import search_dialog
        acc = self.account
        tiles = [ft.ListTile(leading=avatar(P, acc, 30), title=ft.Text(self.book.title(acc), color=P.text),
                             subtitle=muted(P, _("Switch account"), 12), dense=True,
                             on_click=lambda e: (self.close_dialog(), accounts_dialog(self)))]
        tiles += [] if self.business else [ft.ListTile(leading=ft.Icon(ft.Icons.SEARCH_ROUNDED, color=P.accent),
                             title=ft.Text(_("Search"), color=P.text), dense=True,
                             on_click=lambda e: (self.close_dialog(), search_dialog(self)))]
        tiles += [ft.ListTile(leading=ft.Icon(getattr(ft.Icons, n[3]), color=P.accent), title=ft.Text(_(n[1]), color=P.text),
                              trailing=trailing(n[0]), on_click=lambda e, k=n[0]: go(k), dense=True)
                  for n in self.nav if n[0] not in self.mobile_tabs()]
        tiles.append(ft.ListTile(leading=ft.Icon(ft.Icons.CONTRAST_ROUNDED, color=P.muted),
                                 title=ft.Text(_("Toggle light / dark"), color=P.text),
                                 on_click=lambda e: (self.close_dialog(), self.toggle_theme())))
        self.page.show_dialog(ft.BottomSheet(ft.Container(ft.Column(tiles, tight=True, scroll=ft.ScrollMode.AUTO),
                                                          padding=10), bgcolor=P.surface, scrollable=True))

    # ------------------------------------------------------------------ routing
    def update(self):
        """Serialized page.update() (event threads and the ticker loop must not diff concurrently)."""
        with self._ulock:
            self.page.update()

    def navigate(self, route: str):
        self.route = route
        if self.business:  # the menu shows the list again; a document being typed stays open
            doc = self.state.get("doc")
            if doc and not doc.pop("fresh", False) and doc["mode"] == "view":
                self.state.pop("doc")
            if not self.state.pop("contact_fresh", False):
                self.state.pop("contact", None)
        self._tickers.clear()
        self._refresh_nav()
        self.show(route)

    def keep_scroll(self, col, key: str = "main"):
        """Remember how far `col` is scrolled, so a refresh of the view does not jump back to the top."""
        k = (self.route, key)

        def on_scroll(e):
            self._scroll[k] = e.pixels
        col.on_scroll = on_scroll
        col.scroll_interval = 120
        self._scrollers.append((col, k))
        return col

    async def _restore_scroll(self, cols):
        await asyncio.sleep(0.03)
        for col, k in cols:
            off = self._scroll.get(k)
            if off:
                try:
                    await col.scroll_to(offset=off, duration=0)
                except Exception:
                    pass

    def show(self, route: str, animate=True):
        from . import views
        screens = views.BUSINESS if self.business else views.REGISTRY
        builder = screens.get(route, screens["dashboard"])
        if animate:
            self._tickers.clear()
            # a new screen (not a refresh of the same one) starts at the top
            self._scroll = {k: v for k, v in self._scroll.items() if k[0] != route}
        self._scrollers = []
        try:
            content = builder(self)
        except Exception as ex:  # never leave the user on a blank screen
            traceback.print_exc()
            content = ft.Container(ft.Text(_('Something went wrong: {0}', ex), color=self.P.bad), padding=30)
        if animate:
            self._switch_id += 1
        else:
            _finish_animations(content)
        with self._ulock:
            self.switcher.content = ft.Container(content, expand=True, key=f"{route}-{self._switch_id}")
            self.page.update()
        if animate:
            self.page.run_task(self._play_reveals)
        elif self._scrollers:
            self.page.run_task(self._restore_scroll, list(self._scrollers))

    def refresh(self, animate=False):
        """Data changed: rebuild the current view in place (and the nav badges)."""
        self._notif_dirty = True
        self._tickers.clear()
        self._refresh_nav()
        self.show(self.route, animate=animate)
        self.check_badges()

    def first_badges(self):
        """At start: badges earned before this version existed are unlocked quietly, with one note."""
        from .. import achievements
        if self.db.get_setting("badges_seeded") == "1":
            self.check_badges()
            return
        self.db.set_setting("badges_seeded", "1")
        try:
            n = len(achievements.check(self.db))
        except Exception:
            traceback.print_exc()
            return
        if n:
            self.toast(_("You already earned {0} badges — see them in Rewards", n), "good")

    def check_badges(self):
        """A milestone reached by the last change: celebrate it (a moment later, after any other burst)."""
        if self.business:
            return
        from .. import achievements
        try:
            new = achievements.check(self.db)
        except Exception:
            traceback.print_exc()
            return
        if not new:
            return
        b = new[0]
        more = _(" (+{0} more — see Rewards)", len(new) - 1) if len(new) > 1 else ""

        async def later():
            await asyncio.sleep(1.4)
            self.celebrate(_("Badge unlocked: {0}", _(b.title)), _(b.hint) + more, getattr(ft.Icons, b.icon))
        self.page.run_task(later)

    async def _play_reveals(self):
        await asyncio.sleep(0.06)
        reveals, grows = _collect(self.switcher.content)
        reveals.sort(key=lambda x: x[0])
        for i, (_o, c) in enumerate(reveals):
            c.opacity = 1
            c.offset = ft.Offset(0, 0)
            if i % 2 == 1 or i == len(reveals) - 1:
                self._try_update()
                await asyncio.sleep(0.045)
        await asyncio.sleep(0.12)
        for c in grows:
            c.height = c.data["grow"]
        if grows:
            self._try_update()

    def _try_update(self, attempts=4) -> bool:
        for _i in range(attempts):
            try:
                self.update()
                return True
            except Exception:
                traceback.print_exc()
        return False

    # ------------------------------------------------------------------ tickers
    def add_ticker(self, fn: Callable[[], None]):
        self._tickers.append(fn)

    def _update_timer(self):
        if not self._timer_text:
            return
        if self.business:
            self._timer_chip.visible = False
            return
        from ..coach import timer_state
        focus = timer_state(self.db)
        s = tracking.open_session(self.db)
        if focus:
            secs = max(0, int((datetime.now() - focus[1]).total_seconds()))
            self._timer_text.value = _('Focus · {0:d}:{1:02d}:{2:02d}', secs // 3600, secs % 3600 // 60, secs % 60)
            self._timer_chip.visible = True
            self._timer_dot.opacity = 0.35 if secs % 2 else 1
        elif s:
            start = datetime.fromisoformat(s["started_at"])
            secs = int((datetime.now() - start).total_seconds())
            self._timer_text.value = _('Working · {0:d}:{1:02d}:{2:02d}', secs // 3600, secs % 3600 // 60, secs % 60)
            self._timer_chip.visible = True
            self._timer_dot.opacity = 0.35 if secs % 2 else 1
        else:
            self._timer_chip.visible = False

    async def _tick_loop(self):
        while True:
            await asyncio.sleep(1)
            if self.db.closed:
                return  # the window was reopened: this shell belongs to the old one
            try:
                db, personal = self.db, not self.business
                if datetime.now().date() != self._last_day:  # midnight: a new day starts
                    self._last_day = datetime.now().date()
                    if personal:
                        tracking.finalize_days(db)
                    self._daily_housekeeping()
                    self.refresh()
                    continue
                if tracking.log_open_day() != self._open_day:  # noon: yesterday's logs lock, score it
                    self._open_day = tracking.log_open_day()
                    if personal and tracking.finalize_days(db):
                        self.refresh()
                    continue
                if self.notifications is not None and self._notif_dirty and \
                        time.monotonic() - self._notif_last > (60 if self._notif_last else 3):
                    self._notif_dirty = False
                    self._notif_last = time.monotonic()
                    await self.schedule_notifications()
                if not self._tickers and not (self._timer_chip and self._timer_chip.visible) and \
                        not (personal and tracking.open_session(db)):
                    continue
                with self._ulock:
                    self._update_timer()
                    for fn in list(self._tickers):
                        fn()
                    self.page.update()
            except Exception:
                traceback.print_exc()

    # ------------------------------------------------------------------ keyboard
    SHORTCUTS = [
        ("Ctrl+N", N_("New task (a sub task of the open grand task)")),
        ("Ctrl+L", N_("Log work")),
        ("Ctrl+I", N_("Check in / check out")),
        ("Ctrl+Z", N_("Undo the last delete or finish")),
        ("Ctrl+K", N_("Search goals, tasks, notes and the inbox")),
        ("Ctrl+1 … 9", N_("Go to a screen (in the order of the menu)")),
        ("Enter", N_("Save the open form")),
        ("Esc", N_("Close the open form")),
        (N_("Double-click"), N_("Rename a task in place")),
        ("F1", N_("This list")),
    ]

    def _on_key(self, e: ft.KeyboardEvent):
        try:
            self._handle_key(e)
        except Exception:
            traceback.print_exc()

    def _handle_key(self, e: ft.KeyboardEvent):
        key = e.key
        if key == "Escape":
            if self.top_dialog() is not None:
                self.close_dialog()
            elif self.state.pop("renaming", None) is not None:
                self.refresh()
            return
        if key == "F1" or (e.ctrl and key in ("/", "Slash")):
            if self.top_dialog() is None:
                self.shortcuts_dialog()
            return
        if not e.ctrl or e.alt or e.meta or self.top_dialog() is not None:
            return
        k = key.upper()
        if self.business and k in ("K", "F", "N", "L", "I"):
            return
        if k == "Z" and not e.shift:
            self.undo_last()
        elif k in ("K", "F"):
            from .features import search_dialog
            search_dialog(self)
        elif k == "N":
            from .dialogs import task_dialog
            goal = self.state.get("goal") if self.route == "tasks" else None
            if goal:
                self.state.setdefault("expanded", set()).add(goal)
                task_dialog(self, parent_id=goal)
            else:
                def opened(tid):
                    self.state["goal"] = tid
                    self.state["goal_open"] = True
                    self.navigate("tasks")
                task_dialog(self, on_saved=opened)
        elif k == "L":
            from .dialogs import log_dialog
            log_dialog(self)
        elif k == "I":
            if self.route != "today":
                self.navigate("today")
            fn = self.state.get("checkin_toggle")
            if fn:
                fn()
        elif k.isdigit() and k != "0" and int(k) <= len(self.nav):
            self.navigate(self.nav[int(k) - 1][0])

    def shortcuts_dialog(self, e=None):
        P = self.P
        rows = [ft.Row([ft.Container(ft.Text(_(k), size=12.5, weight=ft.FontWeight.W_600, color=P.text),
                                     bgcolor=P.surface2, border=ft.Border.all(1, P.border), border_radius=6,
                                     padding=ft.Padding.symmetric(horizontal=8, vertical=3), width=96),
                        ft.Text(_(what), size=13.5, color=P.text, expand=True)], spacing=12)
                for k, what in self.SHORTCUTS
                if not self.business or k in ("Ctrl+Z", "Ctrl+1 … 9", "Enter", "Esc", "F1")]
        self.dialog(_("Keyboard shortcuts"), ft.Column(rows, spacing=10, tight=True),
                    [ft.TextButton(_("Close"), on_click=self.close_dialog)], icon=ft.Icons.KEYBOARD_ROUNDED, width=440)

    # ------------------------------------------------------------------ feedback
    def toast(self, msg: str, kind: str = "info", undo: Optional[Callable[[], None]] = None):
        """Short message at the bottom. With `undo`, it carries an Undo button (and Ctrl+Z works)."""
        P = self.P
        self._undo = None
        action = None
        if undo is not None:
            self._undo = (undo, time.monotonic() + 8)
            action = ft.SnackBarAction(_("Undo"), text_color=P.accent, on_click=lambda e: self.undo_last())
        color = {"good": P.good, "warn": P.warn, "bad": P.bad}.get(kind, P.accent)
        icon = {"good": ft.Icons.CHECK_CIRCLE_ROUNDED, "warn": ft.Icons.WARNING_AMBER_ROUNDED,
                "bad": ft.Icons.ERROR_ROUNDED}.get(kind, ft.Icons.INFO_ROUNDED)
        self.page.show_dialog(ft.SnackBar(
            ft.Row([ft.Icon(icon, color=color, size=20), ft.Text(msg, color=P.text, expand=True)], spacing=10),
            bgcolor=P.surface3, behavior=ft.SnackBarBehavior.FLOATING, width=min(520, self.width - 32),
            shape=ft.RoundedRectangleBorder(radius=12), duration=8000 if action else 3500, action=action))

    def set_undo(self, fn: Callable[[], None], seconds: float = 20):
        """Make `fn` the target of Ctrl+Z without showing a snack bar."""
        self._undo = (fn, time.monotonic() + seconds)

    def undo_last(self) -> bool:
        """Run the undo of the last action, if its message is still recent."""
        u, self._undo = self._undo, None
        if not u or time.monotonic() > u[1]:
            return False
        try:
            u[0]()
        except Exception as ex:
            traceback.print_exc()
            self.refresh()
            self.toast(str(ex), "bad")
            return False
        self.refresh()
        self.toast(_("Undone"), "info")
        return True

    def dialog(self, title: str, content: ft.Control, actions: list[ft.Control], icon=None, width=480):
        P = self.P
        dlg = ft.AlertDialog(bgcolor=P.surface, shape=ft.RoundedRectangleBorder(radius=18),
                             actions_alignment=ft.MainAxisAlignment.END, scrollable=True)
        self.fill_dialog(dlg, title, content, actions, icon, width)
        self.page.show_dialog(dlg)
        return dlg

    def fill_dialog(self, dlg: ft.AlertDialog, title: str, content: ft.Control, actions: list[ft.Control], icon=None,
                    width=480):
        """Set (or replace, for an open dialog) a dialog's title, content and buttons."""
        P = self.P
        mark = icon if isinstance(icon, ft.Control) else ft.Icon(icon, color=P.accent) if icon else None
        dlg.title = ft.Row(([mark] if mark else []) +
                           [ft.Text(title, size=18, weight=ft.FontWeight.W_700, color=P.text)], spacing=10)
        dlg.content = ft.Container(content, width=min(width, self.width - 60))
        dlg.actions = actions

    def top_dialog(self):
        """The open dialog or sheet on top (snack bars don't count)."""
        stack = getattr(self.page, "_dialogs", None)
        for dlg in reversed(stack.controls if stack else []):
            if dlg.open and not isinstance(dlg, ft.SnackBar):
                return dlg
        return None

    def close_dialog(self, e=None):
        """Close the top dialog. A snack bar shown meanwhile must not be closed instead of it."""
        dlg = self.top_dialog()
        if dlg is not None:
            dlg.open = False
            dlg.update()

    def confirm(self, title: str, text: str, on_yes: Callable[[], None], yes=N_("Confirm"), danger=False):
        P = self.P

        def yes_(e):
            self.close_dialog()
            on_yes()

        self.dialog(title, ft.Text(text, color=P.muted, size=14), [
            ft.TextButton(_("Cancel"), on_click=self.close_dialog),
            ft.Button(content=_(yes), on_click=yes_, style=ft.ButtonStyle(
                bgcolor=P.bad if danger else P.accent, color="#ffffff",
                shape=ft.RoundedRectangleBorder(radius=10))),
        ], icon=ft.Icons.WARNING_AMBER_ROUNDED if danger else ft.Icons.HELP_OUTLINE_ROUNDED, width=420)

    def celebrate(self, title: str, subtitle: str = "", icon=ft.Icons.CELEBRATION_ROUNDED):
        """Animated reward burst overlay."""
        self.haptic("heavy")
        P = self.P
        w = self.width
        h = self.page.height or 800
        cx, cy = w / 2, h / 2
        dots = []
        for i in range(28):
            c = P.series[i % len(P.series)]
            s = random.randint(6, 12)
            dots.append(ft.Container(width=s, height=s, bgcolor=c, border_radius=s if i % 3 else 2,
                                     left=cx, top=cy, opacity=1, rotate=0,
                                     animate_position=ft.Animation(random.randint(800, 1300), EASE),
                                     animate_opacity=ft.Animation(1300, ft.AnimationCurve.EASE_IN),
                                     animate_rotation=ft.Animation(1300, EASE)))
        badge = ft.Container(
            ft.Column([
                ft.Container(ft.Icon(icon, size=46, color="#ffffff"), width=92, height=92, border_radius=46,
                             alignment=ft.Alignment.CENTER,
                             gradient=ft.LinearGradient(begin=ft.Alignment.TOP_LEFT, end=ft.Alignment.BOTTOM_RIGHT,
                                                        colors=[P.accent, P.accent2]),
                             shadow=ft.BoxShadow(blur_radius=40, color=P.soft(P.accent, 0.6))),
                ft.Text(title, size=22, weight=ft.FontWeight.W_700, color=P.text, text_align=ft.TextAlign.CENTER),
                ft.Text(subtitle, size=14, color=P.muted, text_align=ft.TextAlign.CENTER),
            ], horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=10, tight=True),
            padding=30, bgcolor=P.surface, border_radius=24, border=ft.Border.all(1, P.border),
            scale=0.3, opacity=0, animate_scale=ft.Animation(650, ft.AnimationCurve.ELASTIC_OUT),
            animate_opacity=ft.Animation(250, EASE), width=min(380, w - 40),
            shadow=ft.BoxShadow(blur_radius=60, color=ft.Colors.with_opacity(0.4, "#000000")),
        )
        layer = ft.Container(
            ft.Stack(dots + [ft.Container(badge, alignment=ft.Alignment.CENTER, width=w, height=h)], width=w, height=h),
            bgcolor=ft.Colors.with_opacity(0.35, "#000000"), width=w, height=h, opacity=1,
            animate_opacity=ft.Animation(300, EASE), on_click=lambda e: None,
        )

        async def run():
            self.page.overlay.append(layer)
            self._try_update()
            await asyncio.sleep(0.03)
            badge.scale, badge.opacity = 1, 1
            for d in dots:
                ang = random.uniform(0, 6.283)
                dist = random.uniform(120, max(200, min(w, h) * 0.45))
                import math
                d.left = cx + math.cos(ang) * dist
                d.top = cy + math.sin(ang) * dist
                d.rotate = random.uniform(-6, 6)
                d.opacity = 0
            self._try_update()
            await asyncio.sleep(1.9)
            layer.opacity = 0
            self._try_update()
            await asyncio.sleep(0.32)
            if layer in self.page.overlay:
                self.page.overlay.remove(layer)
            self._try_update()

        self.page.run_task(run)

    def rewards_feedback(self, earned: list[tuple[int, str]]):
        if not earned:
            return
        total = sum(a for a, _r in earned)
        self.celebrate(_('+{0} reward credits', total), i18n.stored(earned[0][1]) + (_('  (+{0} more)', len(earned) - 1) if len(earned) > 1 else ""))

    # ------------------------------------------------------------------ today reminders
    def today_banner(self, action: Optional[ft.Control] = None, compact: bool = False) -> Optional[ft.Control]:
        """Gentle reminder of today's unfinished plan, shown once it matters: after working on other
        tasks, after checking out, or once today's last session is over."""
        from datetime import date as _date
        from ..planner import Capacity, fmt_min
        db, P = self.db, self.P
        items = tracking.open_today(db)
        if not items:
            return None
        now = datetime.now()
        now_min = now.hour * 60 + now.minute
        slots = Capacity(db).slots(_date.today())
        late = now_min >= max(s.end for s in slots) if slots else now.hour >= 18
        rep_other = tracking.build_report(db, _date.today())["other_minutes"]
        checked_out = bool(tracking.sessions_of(db, _date.today())) and not tracking.open_session(db)
        if not (late or rep_other or checked_out):
            return None
        note = (_("Work on other tasks still counts, at half value. Finish these to keep your full score — "
                "anything left moves to the next days."))
        if compact:  # one line (Dashboard); the details live on Today
            left = sum(m for _t, m in items)
            return ft.Container(ft.Row([
                ft.Icon(ft.Icons.NOTIFICATIONS_ACTIVE_ROUNDED, color=P.warn, size=18),
                ft.Text(_('Still planned for today: {0} left', fmt_min(left)) + " · " +
                        ", ".join(t.title for t, _m in items[:2]) + (" …" if len(items) > 2 else ""),
                        size=13, color=P.text, expand=True, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                ft.Icon(ft.Icons.CHEVRON_RIGHT_ROUNDED, color=P.muted, size=18)], spacing=10),
                padding=ft.Padding.symmetric(horizontal=14, vertical=10), border_radius=12,
                bgcolor=P.soft(P.warn, 0.08), border=ft.Border.all(1, P.soft(P.warn, 0.35)), tooltip=note,
                on_click=lambda e: self.navigate("today"))
        lines = [_('{0} — {1} left', t.title, fmt_min(left)) for t, left in items[:4]]
        if len(items) > 4:
            lines.append(_('…and {0} more', len(items) - 4))
        b = banner(P, ft.Icons.NOTIFICATIONS_ACTIVE_ROUNDED, P.warn, _("Still planned for today"), lines, "", action)
        b.tooltip = note
        return b

    def remind_today(self, exclude: Optional[int] = None):
        msg = tracking.today_reminder(self.db, exclude=exclude)
        if msg:
            self.toast(msg, "warn")

    # ------------------------------------------------------------------ page header
    def header(self, title: str, subtitle: str = "", actions: Optional[list[ft.Control]] = None,
               back: Optional[Callable] = None) -> ft.Control:
        P = self.P
        left = []
        if back:
            left.append(ft.IconButton(icon=ft.Icons.ARROW_BACK_ROUNDED, icon_color=P.text, on_click=back))
        left.append(ft.Column([ft.Text(title, size=24 if not self.mobile else 21, weight=ft.FontWeight.W_700,
                                       color=P.text),
                               muted(P, subtitle, 13)] if subtitle else
                              [ft.Text(title, size=24, weight=ft.FontWeight.W_700, color=P.text)],
                              spacing=2, tight=True, expand=True))
        if self.mobile:
            items = [ft.Row(left, spacing=6)]
            if actions:
                items.append(ft.Row(actions, spacing=8, wrap=True))
            return ft.Column(items, spacing=10)
        return ft.Row([ft.Row(left, expand=True, spacing=6), ft.Row(actions or [], spacing=8)],
                      vertical_alignment=ft.CrossAxisAlignment.CENTER)

    def scaffold(self, header: ft.Control, body: list[ft.Control], scroll=True) -> ft.Control:
        pad = 16 if self.mobile else 28
        col = ft.Column([header] + body, spacing=18, scroll=ft.ScrollMode.AUTO if scroll else None, expand=True)
        if scroll:
            self.keep_scroll(col)
        if self.mobile and scroll:  # room so the floating capture button never covers the last row
            col.controls.append(ft.Container(height=48))
        return ft.Container(col, padding=ft.Padding.only(left=pad, right=pad, top=pad - 4, bottom=pad), expand=True)


def _collect(root):
    reveals, grows = [], []

    def walk(c, depth=0):
        if c is None or depth > 60:
            return
        d = getattr(c, "data", None)
        if isinstance(d, dict):
            if "reveal" in d:
                reveals.append((d["reveal"], c))
            if "grow" in d:
                grows.append(c)
        for attr in ("content", "controls"):
            v = getattr(c, attr, None)
            if isinstance(v, list):
                for x in v:
                    if isinstance(x, ft.Control):
                        walk(x, depth + 1)
            elif isinstance(v, ft.Control):
                walk(v, depth + 1)

    walk(root)
    return reveals, grows


def _finish_animations(root):
    reveals, grows = _collect(root)
    for _o, c in reveals:
        c.opacity = 1
        c.offset = ft.Offset(0, 0)
    for c in grows:
        c.height = c.data["grow"]
