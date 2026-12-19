"""The business's own settings: the first-launch guide and the cards in Settings."""
from __future__ import annotations

import base64

import flet as ft

from ...business import core, money
from ...i18n import _
from ..components import card, dropdown, field, ghost_btn, icon_btn, muted, pill, section, segmented
from .common import form, line, need, number, pair

LOGO_MAX = 300_000


def currency_fields(app):
    """Currency code (list or typed) and its decimals."""
    P, cur = app.P, core.currency(app.db)
    codes = list(money.CURRENCIES)
    if cur.code not in codes:
        codes.insert(0, cur.code)
    code = dropdown(P, _("Currency"), [(c, c) for c in codes], cur.code, editable=True, enable_filter=True)
    dec = dropdown(P, _("Decimals"), [(str(n), str(n)) for n in range(4)], str(cur.decimals))

    def pick(e):
        c = (code.value or "").upper()
        if c in money.CURRENCIES:
            dec.value = str(money.CURRENCIES[c])
            app.update()
    code.on_select = pick
    return code, dec


def maybe_setup(app) -> None:
    """First opening of a business account: name, currency, usual tax, first cash and bank accounts."""
    db = app.db
    if core.get(db, "biz_ready") == "1":
        return
    P = app.P
    name = field(P, _("Business name"), core.get(db, "biz_name") or app.book.title(app.account), autofocus=True)
    code, dec = currency_fields(app)
    tax_name = field(P, _("Usual tax (VAT…)"), "")
    tax_rate = number(P, _("Rate in %"), "")
    bank = ft.Checkbox(label=_("I also use a bank account"), value=True)
    week = dropdown(P, _("Working week"), [("mon_fri", _("Monday to Friday")), ("sun_thu", _("Sunday to Thursday")),
                                          ("mon_sat", _("Monday to Saturday"))], "mon_fri")

    def save():
        rate = None
        if (tax_name.value or "").strip() or (tax_rate.value or "").strip():
            rate = need(money.parse(tax_rate.value, money.RATE), _("Type the tax rate, like 19."))
        if not (name.value or "").strip():
            raise ValueError(_("Give it a name."))
        core.set_currency(db, code.value, int(dec.value))
        core.put(db, "biz_name", name.value.strip())
        core.set_workdays(db, core.WEEKS[week.value or "mon_fri"])
        if rate is not None and not core.taxes(db, active=False):
            core.save_tax(db, (tax_name.value or "").strip() or _("Tax {0}", money.fmt_rate(rate)), rate)
        if not core.cash_accounts(db, active=False):
            core.save_cash_account(db, _("Cash"), "cash")
            if bank.value:
                core.save_cash_account(db, _("Bank"), "bank")
        core.put(db, "biz_ready", 1)
        return _("Your business is ready")

    def have_cloud(e):
        app.close_dialog()
        app.navigate("settings")
        app.toast(_("Paste your cloud database URL and token under Cloud sync to get your data."), "info")

    form(app, _("Set up your business"), [
        muted(P, _("You can change all of this later in Settings. Only the currency stays once amounts are recorded."), 13),
        name, pair(code, dec), pair(tax_name, tax_rate), week, bank], save, ok=_("Start"), icon=ft.Icons.STOREFRONT_ROUNDED,
        extra=[ft.TextButton(_("I already use the cloud"), icon=ft.Icons.CLOUD_DOWNLOAD_ROUNDED, on_click=have_cloud)])


def company_card(app) -> ft.Control:
    P, db = app.P, app.db
    name = field(P, _("Business name"), core.get(db, "biz_name"))
    address = field(P, _("Address"), core.get(db, "biz_address"), multiline=True, min_lines=2, max_lines=4)
    phone, email = field(P, _("Phone"), core.get(db, "biz_phone")), field(P, _("Email"), core.get(db, "biz_email"))
    tax_no = field(P, _("Tax number"), core.get(db, "biz_tax_no"))
    logo = core.get(db, "biz_logo")

    def keep(key, ctl):
        def h(e):
            v = (ctl.value or "").strip()
            if v != core.get(db, key):
                core.put(db, key, v)
                app.toast(_("Saved"), "good")
        ctl.on_blur = h
        if not ctl.multiline:
            ctl.on_submit = h
    for k, c in (("biz_name", name), ("biz_address", address), ("biz_phone", phone), ("biz_email", email),
                 ("biz_tax_no", tax_no)):
        keep(k, c)

    async def pick_logo(e):
        try:
            files = await app.file_picker.pick_files(dialog_title=_("Choose a logo"), allow_multiple=False,
                                                     file_type=ft.FilePickerFileType.CUSTOM,
                                                     allowed_extensions=["png", "jpg", "jpeg"], with_data=True)
        except Exception as ex:  # noqa: BLE001
            app.toast(str(ex), "bad")
            return
        if not files:
            return
        data = files[0].bytes
        if not data and files[0].path:
            with open(files[0].path, "rb") as f:
                data = f.read(LOGO_MAX + 1)
        if not data or not data.startswith((b"\x89PNG", b"\xff\xd8")):
            app.toast(_("Choose a PNG or JPEG picture."), "warn")
        elif len(data) > LOGO_MAX:
            app.toast(_("This picture is too big. Choose one under 300 KB."), "warn")
        else:
            core.put(db, "biz_logo", base64.b64encode(data).decode())
            app.refresh()

    def drop_logo(e):
        core.put(db, "biz_logo", "")
        app.refresh()

    logo_row = ft.Row(([ft.Image(src=base64.b64decode(logo), width=72, height=48, fit=ft.BoxFit.CONTAIN)] if logo else []) + [
        ghost_btn(P, _("Change the logo") if logo else _("Add a logo"), pick_logo, ft.Icons.IMAGE_ROUNDED)] + (
        [icon_btn(P, ft.Icons.DELETE_OUTLINE_ROUNDED, drop_logo, _("Remove"))] if logo else []), spacing=10)
    return card(P, ft.Column([
        section(P, _("Business details"), icon=ft.Icons.STOREFRONT_ROUNDED),
        muted(P, _("They appear on your quotes and invoices."), 12.5), logo_row, name, address, pair(phone, email), tax_no,
        muted(P, _("Changes save as soon as you leave a field or press Enter."), 12)],
        spacing=12, horizontal_alignment=ft.CrossAxisAlignment.STRETCH), hover=False)


def tax_form(app, t: money.Tax | None = None):
    P, cur = app.P, core.currency(app.db)
    st = {"kind": t.kind if t else "percent"}
    name = field(P, _("Name on documents"), t.name if t else "", autofocus=True)
    rate = number(P, "", money.plain(t.rate, money.RATE) if t and t.kind == "percent" else cur.plain(t.rate) if t else "")
    included = ft.Switch(label=_("Already included in my prices"), value=bool(t and t.included), active_color=P.accent)
    compound = ft.Switch(label=_("Also charged on the taxes before it"), value=bool(t and t.compound),
                         active_color=P.accent)

    hint = muted(P, _("Charged once on each document that has it, like a stamp duty. No other tax is charged on it."), 12)

    def label():
        rate.label = {"percent": _("Rate in %"), "fixed": _("Amount per unit ({0})", cur.code),
                      "document": _("Amount per document ({0})", cur.code)}[st["kind"]]
        compound.visible = st["kind"] == "percent"
        included.visible = st["kind"] != "document"
        hint.visible = st["kind"] == "document"

    def pick(e):
        st["kind"] = next(iter(e.control.selected))
        label()
        app.update()
    label()

    def save():
        v = money.parse(rate.value, money.RATE) if st["kind"] == "percent" else cur.parse(rate.value)
        core.save_tax(app.db, name.value, v, st["kind"], included.value,
                      bool(compound.value) and st["kind"] == "percent", t.id if t else None)
    form(app, _("Edit tax") if t else _("New tax"), [
        segmented(P, [("percent", _("Percentage")), ("fixed", _("Per unit")), ("document", _("Per document"))], st["kind"],
                  pick), name, rate, hint, included, compound, muted(P, _("A change applies to new documents. What you already issued keeps its taxes."), 12)], save,
        icon=ft.Icons.PERCENT_ROUNDED, width=440)


def money_card(app) -> ft.Control:
    """Currency, taxes, payment terms and document numbers."""
    P, db = app.P, app.db
    cur = core.currency(db)

    def edit_currency(e):
        code, dec = currency_fields(app)
        form(app, _("Currency"), [pair(code, dec), muted(P, _("It can't change once amounts are recorded."), 12)],
             lambda: core.set_currency(db, code.value, int(dec.value)), width=420)

    def tax_row(t):
        what = money.fmt_rate(t.rate) if t.kind == "percent" else _("{0} per unit", cur.fmt(t.rate)) if t.kind == "fixed" \
            else _("{0} per document", cur.fmt(t.rate))
        return line(P, t.name, what + (" · " + _("included in prices") if t.included else ""), trailing=[
            icon_btn(P, ft.Icons.DELETE_OUTLINE_ROUNDED, lambda e: drop(t), _("Remove"))], on_click=lambda e: tax_form(app, t))

    def drop(t):
        core.set_tax_active(db, t.id, False)
        app.refresh()
        app.toast(_("Removed"), "info", lambda: core.set_tax_active(db, t.id, True))

    def edit_numbers(e):
        names = [("quote", _("Quotes")), ("invoice", _("Invoices")), ("credit", _("Credit notes")),
                 ("order", _("Purchase orders")), ("bill", _("Supplier bills")), ("refund", _("Supplier refunds"))]
        ctl = {k: field(P, n, core.get(db, f"biz_prefix_{k}")) for k, n in names}
        terms = number(P, _("Days to pay"), core.get(db, "biz_terms"))
        foot = field(P, _("Text at the bottom of invoices"), core.get(db, "biz_footer"), multiline=True, min_lines=2,
                     max_lines=5)

        def save():
            t = (terms.value or "").strip()
            days = need(int(t) if t.isdigit() and int(t) <= 365 else None)
            prefixes = {k: (c.value or "").strip() for k, c in ctl.items()}
            if not all(prefixes.values()) or len(set(prefixes.values())) < len(prefixes):
                raise ValueError(_("Each kind of document needs its own letters."))
            for k, v in prefixes.items():
                core.put(db, f"biz_prefix_{k}", v[:8])
            core.put(db, "biz_terms", days)
            core.put(db, "biz_footer", (foot.value or "").strip())
        cs = list(ctl.values())
        form(app, _("Documents"), [terms, foot, muted(P, _("Letters at the start of the numbers"), 12), pair(*cs[:2]),
                                   pair(*cs[2:4]), pair(*cs[4:])], save, icon=ft.Icons.DESCRIPTION_ROUNDED)

    tx = core.taxes(db)
    return card(P, ft.Column([
        section(P, _("Money and documents"), icon=ft.Icons.PAYMENTS_ROUNDED),
        line(P, _("Currency"), _("{0} with {1} decimals", cur.code, cur.decimals), trailing=[
            pill(P, _("Fixed"), P.muted, ft.Icons.LOCK_ROUNDED)] if core.has_amounts(db) else None,
             on_click=None if core.has_amounts(db) else edit_currency),
        line(P, _("Documents"), _("{0} days to pay · numbers like {1}", core.get(db, "biz_terms"),
                                  core.get(db, "biz_prefix_invoice") + "-2026-0001"), on_click=edit_numbers),
        section(P, _("Taxes"), action=ft.TextButton(_("New tax"), icon=ft.Icons.ADD_ROUNDED,
                                                    on_click=lambda e: tax_form(app))),
        *([tax_row(t) for t in tx] or [muted(P, _("No taxes: prices are used as they are."), 12.5)]),
    ], spacing=6), hover=False)


def settings_cards(app) -> list[ft.Control]:
    return [company_card(app), money_card(app)]
