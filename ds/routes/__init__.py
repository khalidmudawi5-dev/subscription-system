"""أقسام النظام: كل وحدة تسجّل روابطها على نفس كائن app (ds.web)، فأسماء الروابط
(endpoints) في القوالب لم تتغير. استيراد هذه الحزمة يسجّل كل الروابط."""
from ds.routes import (
    auth, dashboard, clients, support, leads, system, settings, users, reports, webhook, requirements, quotes, broadcasts,
    invoices, revenue, account, search, surveys, portal,
)

ALL = (auth, dashboard, clients, support, leads, system, settings, users, reports, webhook, requirements, quotes, broadcasts, invoices, revenue, account, search, surveys, portal)
