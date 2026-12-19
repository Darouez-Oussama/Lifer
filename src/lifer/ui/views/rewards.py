"""Rewards screen: credit balance, level, badges, the reward catalogue, the savings goal and the ledger."""
from __future__ import annotations

import flet as ft

from ... import achievements, coach, tracking
from ..components import bar, card, field, icon_btn, muted, pill, primary_btn, reveal, section
from ..features import savings_card
from ...i18n import _, N_, dt, stored

ICONS = ["SPORTS_ESPORTS_ROUNDED", "MOVIE_ROUNDED", "LIVE_TV_ROUNDED", "LOCAL_PIZZA_ROUNDED", "BEDTIME_ROUNDED",
         "BEACH_ACCESS_ROUNDED", "ICECREAM_ROUNDED", "MUSIC_NOTE_ROUNDED", "SHOPPING_BAG_ROUNDED",
         "SPORTS_SOCCER_ROUNDED", "LOCAL_CAFE_ROUNDED", "DIRECTIONS_BIKE_ROUNDED", "PHONE_IPHONE_ROUNDED",
         "GROUP_ROUNDED", "REDEEM_ROUNDED"]

RULES = [
    ("TASK_ALT_ROUNDED", N_("Finish a sub task before its deadline"), N_("+10 per day early (+ size bonus, max 120)")),
    ("BOLT_ROUNDED", N_("Finish faster than estimated"), N_("+¼ of the time saved (max 60)")),
    ("EMOJI_EVENTS_ROUNDED", N_("Finish a grand task early"), N_("+30 and +30 per day early (max 480)")),
    ("STAR_ROUNDED", N_("Day score ≥ 90 / ≥ 75"), "+30 / +15"),
    ("ADD_TASK_ROUNDED", N_("Work beyond the plan (plan ≥ 90% done)"), N_("+½ of the extra minutes (max 60)")),
    ("LOCAL_FIRE_DEPARTMENT_ROUNDED", N_("Streak of 3 / 7 / 14 / 30 days ≥ 75"), "+30 / +90 / +180 / +400"),
]


def view(app) -> ft.Control:
    P, db = app.P, app.db
    bal = tracking.balance(db)
    earned = tracking.earned_total(db)
    items = tracking.catalog(db)
    sv = coach.savings(db)
    saving_id = sv["reward"]["id"] if sv else None

    def save_for(r):
        coach.set_savings(db, None if saving_id == r["id"] else r["id"])
        app.refresh()
        if saving_id != r["id"]:
            app.toast(_('Saving for “{0}” — it shows on your Dashboard', stored(r['title'])), "good")

    def redeem(r):
        def go():
            if tracking.redeem(db, r["id"]):
                app.refresh()
                app.celebrate(_("Enjoy!"), _('{0} — you earned it.', stored(r['title'])),
                              getattr(ft.Icons, r["icon"], ft.Icons.REDEEM_ROUNDED))
            else:
                app.toast(_("Not enough credits yet"), "warn")
        app.confirm(_("Redeem reward?"), _('Spend {0} credits on “{1}”?', r['cost'], stored(r['title'])), go, _("Redeem"))

    def remove(r):
        tracking.remove_reward(db, r["id"])
        app.refresh()

        def undo():
            tracking.restore_reward(db, r["id"])
            app.refresh()
        app.toast(_('Removed “{0}”', stored(r['title'])), "info", undo=undo)

    def add_dialog(e):
        title = field(P, _("Reward"), "", autofocus=True)
        cost = field(P, _("Cost (credits ≈ minutes of fun)"), "60", keyboard_type=ft.KeyboardType.NUMBER)
        st = {"icon": ICONS[0]}
        grid = ft.Row(wrap=True, spacing=6)

        def draw():
            grid.controls = [ft.Container(ft.Icon(getattr(ft.Icons, ic), color=P.accent if st["icon"] == ic else P.muted),
                                          width=40, height=40, border_radius=10, alignment=ft.Alignment.CENTER,
                                          bgcolor=P.soft(P.accent, 0.18) if st["icon"] == ic else P.surface2,
                                          on_click=lambda e, ic=ic: (st.update(icon=ic), draw(), grid.update()))
                             for ic in ICONS]
        draw()

        def save(e):
            try:
                c = int(cost.value)
            except ValueError:
                c = 0
            if not title.value.strip() or c <= 0:
                return
            tracking.add_reward(db, title.value.strip(), c, st["icon"])
            app.close_dialog()
            app.refresh()

        app.dialog(_("New reward"), ft.Column([title, cost, muted(P, _("Icon"), 12), grid], spacing=12, tight=True), [
            ft.TextButton(_("Cancel"), on_click=app.close_dialog),
            ft.Button(content=_("Add"), on_click=save, style=ft.ButtonStyle(bgcolor=P.accent, color="#ffffff",
                                                                         shape=ft.RoundedRectangleBorder(radius=10))),
        ], icon=ft.Icons.REDEEM_ROUNDED)

    wallet = ft.Container(ft.Row([
        ft.Column([
            ft.Text(_("Reward credits"), size=14, color=ft.Colors.with_opacity(0.85, "#ffffff")),
            ft.Text(str(bal), size=54, weight=ft.FontWeight.W_800, color="#ffffff"),
            ft.Text(_('1 credit ≈ 1 minute of guilt-free fun · {0} earned in total', earned),
                    size=13, color=ft.Colors.with_opacity(0.85, "#ffffff")),
        ], spacing=0, expand=True),
        ft.Icon(ft.Icons.SAVINGS_ROUNDED, size=86, color=ft.Colors.with_opacity(0.25, "#ffffff")),
    ]), padding=26, border_radius=20,
        gradient=ft.LinearGradient(begin=ft.Alignment.TOP_LEFT, end=ft.Alignment.BOTTOM_RIGHT,
                                   colors=["#0f9f6e", "#2563eb"]),
        shadow=ft.BoxShadow(blur_radius=40, color=P.soft("#0f9f6e", 0.25), offset=ft.Offset(0, 10)))

    cards = []
    for i, r in enumerate(items):
        ok = bal >= r["cost"]
        saving = saving_id == r["id"]
        tint = P.c(ICONS.index(r["icon"]) if r["icon"] in ICONS else r["id"])  # each reward its own colour
        # the bar only says something while you're still collecting (or saving) for it
        progress = [bar(P, min(1, bal / r["cost"]) if r["cost"] else 1, P.good if ok else tint, 5)] \
            if (not ok or saving) else []
        cards.append(reveal(card(P, ft.Column([
            ft.Row([ft.Container(ft.Icon(getattr(ft.Icons, r["icon"], ft.Icons.REDEEM_ROUNDED), size=26,
                                         color=tint if ok else P.soft(tint, 0.7)),
                                 width=52, height=52, border_radius=14, alignment=ft.Alignment.CENTER,
                                 bgcolor=P.soft(tint, 0.16 if ok else 0.08)),
                    ft.Container(expand=True),
                    icon_btn(P, ft.Icons.STAR_ROUNDED if saving else ft.Icons.STAR_BORDER_ROUNDED,
                             lambda e, r=r: save_for(r),
                             _("Stop saving for this") if saving else _("Save for this"),
                             color=P.warn if saving else P.muted, size=18),
                    ft.PopupMenuButton(icon=ft.Icons.MORE_HORIZ_ROUNDED, icon_color=P.muted, icon_size=18,
                                       tooltip=_("More"), items=[
                        ft.PopupMenuItem(content=_("Remove"), icon=ft.Icons.DELETE_OUTLINE_ROUNDED,
                                         on_click=lambda e, r=r: remove(r))])]),
            ft.Text(stored(r["title"]), size=15, weight=ft.FontWeight.W_600, color=P.text, max_lines=2),
            ft.Row([pill(P, _('{0} credits', r['cost']), P.good if ok else P.muted, ft.Icons.TOLL_ROUNDED)]),
            *progress,
            ft.Button(content=_("Redeem") if ok else _('{0} to go', r['cost'] - bal), disabled=not ok,
                      on_click=lambda e, r=r: redeem(r), icon=ft.Icons.REDEEM_ROUNDED if ok else ft.Icons.LOCK_ROUNDED,
                      style=ft.ButtonStyle(bgcolor=P.good if ok else P.surface2, color="#ffffff" if ok else P.muted,
                                           shape=ft.RoundedRectangleBorder(radius=10), elevation=0)),
        ], spacing=10), padding=16, col={"xs": 12, "sm": 6, "lg": 4, "xl": 3}), i + 1))

    lvl = achievements.level_of(earned)
    badges = []
    for b in achievements.progress(db):
        bd, on = b["badge"], b["on"]
        col = P.warn if on else P.muted
        badges.append(ft.Container(ft.Column([
            ft.Container(ft.Icon(getattr(ft.Icons, bd.icon, ft.Icons.STAR_ROUNDED), size=24,
                                 color=col if on else P.soft(P.muted, 0.6)),
                         width=48, height=48, border_radius=24, alignment=ft.Alignment.CENTER,
                         bgcolor=P.soft(P.warn, 0.16) if on else P.surface2,
                         border=ft.Border.all(1.5, P.soft(P.warn, 0.7)) if on else ft.Border.all(1, P.border)),
            ft.Text(_(bd.title), size=12, color=P.text if on else P.muted, weight=ft.FontWeight.W_600,
                    text_align=ft.TextAlign.CENTER, max_lines=2),
            muted(P, dt(on, "%b %d") if on else f"{round(b['pct'] * 100)}%", 10.5),
        ], spacing=4, horizontal_alignment=ft.CrossAxisAlignment.CENTER, tight=True),
            width=92, padding=ft.Padding.symmetric(vertical=6), tooltip=_(bd.hint)))
    n_on = sum(1 for b in achievements.progress(db) if b["on"])
    level_card = card(P, ft.Column([
        section(P, _("Level & badges"), icon=ft.Icons.MILITARY_TECH_ROUNDED,
                action=muted(P, _('{0} of {1} badges', n_on, len(achievements.BADGES)), 12)),
        ft.Row([ft.Container(ft.Text(str(lvl["level"]), size=22, weight=ft.FontWeight.W_800, color="#ffffff"),
                             width=52, height=52, border_radius=26, alignment=ft.Alignment.CENTER,
                             gradient=ft.LinearGradient(colors=[P.accent, P.accent2])),
                ft.Column([ft.Text(_('Level {0}', lvl["level"]), size=15, weight=ft.FontWeight.W_700, color=P.text),
                           bar(P, lvl["pct"], P.accent, 6),
                           muted(P, _('{0} credits earned · {1} more for level {2} (spending never lowers it)',
                                      earned, lvl["left"], lvl["level"] + 1), 11.5)], spacing=5, expand=True)],
               spacing=14),
        ft.Row(badges, wrap=True, spacing=4, run_spacing=6),
    ], spacing=14), hover=False)

    rules = card(P, ft.Column([section(P, _("How to earn"), icon=ft.Icons.TIPS_AND_UPDATES_ROUNDED)] + [
        ft.Row([ft.Icon(getattr(ft.Icons, ic), size=18, color=P.warn),
                ft.Column([ft.Text(_(t), size=13, color=P.text), muted(P, _(v), 12)], spacing=0, expand=True)], spacing=12)
        for ic, t, v in RULES], spacing=12), hover=False)

    led = tracking.ledger(db, 40)
    ledger = card(P, ft.Column([section(P, _("History"), icon=ft.Icons.RECEIPT_LONG_ROUNDED)] + ([
        ft.Row([ft.Text(f"{'+' if l['amount'] > 0 else ''}{l['amount']}", width=50, size=13.5,
                        weight=ft.FontWeight.W_700, color=P.good if l["amount"] > 0 else P.bad),
                ft.Text(stored(l["reason"]), size=12.5, color=P.text, expand=True),
                muted(P, l["day"][5:], 11.5)], spacing=8) for l in led] or [
        muted(P, _("Earn credits by finishing work early and keeping your schedule."), 12.5)]),
        spacing=10, scroll=ft.ScrollMode.AUTO), hover=False, height=420)

    header = app.header(_("Rewards"), _("Move faster than planned, get rewarded."), [
        primary_btn(P, _("New reward"), add_dialog, ft.Icons.ADD_ROUNDED)])
    return app.scaffold(header, [
        reveal(wallet, 0)] + ([reveal(savings_card(app), 0)] if sv else []) + [
        ft.ResponsiveRow(cards, spacing=14, run_spacing=14),
        reveal(level_card, 19),
        ft.ResponsiveRow([ft.Container(reveal(rules, 20), col={"xs": 12, "lg": 6}),
                          ft.Container(reveal(ledger, 21), col={"xs": 12, "lg": 6})], spacing=16, run_spacing=16,
                         vertical_alignment=ft.CrossAxisAlignment.START),
    ])
