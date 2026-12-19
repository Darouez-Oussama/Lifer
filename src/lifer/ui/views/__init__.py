"""The screens of the app. Each module exposes view(app) -> ft.Control."""
from . import (calendar_view, dashboard, habits_view, inbox_view, reports, review, rewards, schedule, settings,
               stats_view, tasks_view, today)

from ..business import accounting, cash, contacts, products, purchases, sales, staff, work
from ..business import dashboard as business_dashboard

REGISTRY = {
    "dashboard": dashboard.view,
    "today": today.view,
    "tasks": tasks_view.view,
    "habits": habits_view.view,
    "inbox": inbox_view.view,
    "calendar": calendar_view.view,
    "schedule": schedule.view,
    "review": review.view,
    "reports": reports.view,
    "stats": stats_view.view,
    "rewards": rewards.view,
    "settings": settings.view,
}
BUSINESS = {  # the screens of a business account
    "dashboard": business_dashboard.view,
    "sales": sales.view,
    "purchases": purchases.view,
    "products": products.view,
    "contacts": contacts.view,
    "cash": cash.view,
    "accounting": accounting.view,
    "work": work.view,
    "staff": staff.view,
    "settings": settings.view,
}
