"""اتفاقية مستوى الخدمة (SLA) لتذاكر الدعم: وقت أول رد ووقت الحل حسب الأولوية.

- لكل أولوية هدفان بالساعات (ساعات تقويمية): أول رد، والحل (الإغلاق).
- موعد الاستحقاق يُحسب ويُحفظ عند فتح التذكرة، فتغيير الإعدادات لاحقًا لا يغيّر تاريخ التذاكر القديمة.
- التذاكر القديمة (قبل الإصدار 7.11) يُحسب موعدها من وقت الفتح والإعداد الحالي.
"""
from datetime import datetime, timedelta

# الأولوية بالعربي كما هي في النظام ← مفتاح الإعداد
PRIORITY_KEYS = {"حرج": "critical", "عالي": "high", "متوسط": "medium", "منخفض": "low"}
PRIORITIES = tuple(PRIORITY_KEYS)

DEFAULT_RESPONSE_HOURS = {"critical": 1, "high": 4, "medium": 8, "low": 24}
DEFAULT_RESOLVE_HOURS = {"critical": 8, "high": 24, "medium": 72, "low": 168}

AT_RISK_SHARE = 0.25  # آخر 25% من المدة = قريب من التجاوز

STATE_LABELS = {
    "met": ("ضمن الوقت", "active"),
    "late": ("متأخر", "expired"),
    "breached": ("تجاوز", "expired"),
    "at_risk": ("قريب من التجاوز", "warning"),
    "ok": ("ضمن الوقت", "pending"),
}


def default_settings():
    values = {}
    for key, hours in DEFAULT_RESPONSE_HOURS.items():
        values[f"sla_response_{key}"] = str(hours)
    for key, hours in DEFAULT_RESOLVE_HOURS.items():
        values[f"sla_resolve_{key}"] = str(hours)
    return values


def _hours(get_setting, name, default):
    try:
        return max(1, min(24 * 90, int(str(get_setting(name, str(default)) or default).strip())))
    except (TypeError, ValueError):
        return default


def targets(get_setting):
    """{"حرج": (ساعات الرد، ساعات الحل), ...}"""
    result = {}
    for priority, key in PRIORITY_KEYS.items():
        result[priority] = (
            _hours(get_setting, f"sla_response_{key}", DEFAULT_RESPONSE_HOURS[key]),
            _hours(get_setting, f"sla_resolve_{key}", DEFAULT_RESOLVE_HOURS[key]),
        )
    return result


def target_for(priority, tgt):
    return tgt.get(priority) or tgt["متوسط"]


def as_datetime(value):
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value
    text = str(value).strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(text[:26], fmt)
        except ValueError:
            continue
    return None


def due_dates(opened_at, priority, tgt):
    opened = as_datetime(opened_at)
    if opened is None:
        return None, None
    response_h, resolve_h = target_for(priority, tgt)
    return opened + timedelta(hours=response_h), opened + timedelta(hours=resolve_h)


def _metric_state(opened, due, done_at, now):
    if due is None:
        return None
    if done_at is not None:
        return "met" if done_at <= due else "late"
    if now > due:
        return "breached"
    window = (due - opened).total_seconds() if opened else 0
    if window > 0 and (due - now).total_seconds() <= window * AT_RISK_SHARE:
        return "at_risk"
    return "ok"


def _remaining_text(due, now):
    seconds = (due - now).total_seconds()
    sign = "" if seconds >= 0 else "متأخر "
    minutes = int(abs(seconds) // 60)
    if minutes < 60:
        span = f"{minutes} د"
    elif minutes < 48 * 60:
        span = f"{minutes // 60} س {minutes % 60} د" if minutes % 60 else f"{minutes // 60} س"
    else:
        span = f"{minutes // 1440} يوم"
    return f"{sign}{span}" if sign else f"باقي {span}"


def annotate(ticket, tgt, now=None):
    """يضيف للتذكرة: response_due, resolve_due, response_state, resolve_state, sla_state، ونصوص العرض."""
    now = now or datetime.now()
    opened = as_datetime(ticket.get("opened_dt") or ticket.get("opened_at"))
    response_due = as_datetime(ticket.get("response_due_at"))
    resolve_due = as_datetime(ticket.get("resolve_due_at"))
    if response_due is None or resolve_due is None:
        calc_response, calc_resolve = due_dates(opened, ticket.get("priority"), tgt)
        response_due = response_due or calc_response
        resolve_due = resolve_due or calc_resolve
    first_response = as_datetime(ticket.get("first_response_at"))
    closed = as_datetime(ticket.get("closed_dt") or ticket.get("closed_at"))
    # الإغلاق بدون رد مسجّل يُعتبر ردًا في وقت الإغلاق
    responded = first_response or closed

    response_state = _metric_state(opened, response_due, responded, now)
    resolve_state = _metric_state(opened, resolve_due, closed, now)
    ticket["response_due"] = response_due
    ticket["resolve_due"] = resolve_due
    ticket["response_state"] = response_state
    ticket["resolve_state"] = resolve_state
    ticket["response_hours"] = _hours_between(opened, responded)
    ticket["resolve_hours"] = _hours_between(opened, closed)

    for metric, state, due in (("response", response_state, response_due), ("resolve", resolve_state, resolve_due)):
        label, css = STATE_LABELS.get(state, ("—", "muted"))
        ticket[f"{metric}_label"] = label
        ticket[f"{metric}_class"] = css
        ticket[f"{metric}_remaining"] = _remaining_text(due, now) if due and state in ("ok", "at_risk", "breached") else ""

    states = {response_state, resolve_state}
    if "breached" in states:
        ticket["sla_state"] = "breached"
    elif "at_risk" in states:
        ticket["sla_state"] = "at_risk"
    elif "late" in states:
        ticket["sla_state"] = "late"
    else:
        ticket["sla_state"] = "ok"
    return ticket


def _hours_between(start, end):
    if not start or not end:
        return None
    return max((end - start).total_seconds() / 3600.0, 0.0)


def _pct(part, whole):
    return round(100.0 * part / whole) if whole else None


def report(tickets):
    """ملخص الأداء لكل أولوية: نسبة الالتزام بالرد والحل، ومتوسط الأوقات، والمتجاوز المفتوح.

    tickets: تذاكر مرّت على annotate().
    """
    rows = []
    totals = {"priority": "الإجمالي", "count": 0, "responded": 0, "response_met": 0, "resolved": 0, "resolve_met": 0,
              "open_breached": 0, "_resp_hours": [], "_res_hours": []}
    for priority in PRIORITIES:
        group = [t for t in tickets if (t.get("priority") or "متوسط") == priority]
        row = {"priority": priority, "count": len(group), "responded": 0, "response_met": 0, "resolved": 0,
               "resolve_met": 0, "open_breached": 0, "_resp_hours": [], "_res_hours": []}
        for t in group:
            if t.get("response_state") in ("met", "late"):
                row["responded"] += 1
                row["response_met"] += t["response_state"] == "met"
                if t.get("response_hours") is not None:
                    row["_resp_hours"].append(t["response_hours"])
            if t.get("resolve_state") in ("met", "late"):
                row["resolved"] += 1
                row["resolve_met"] += t["resolve_state"] == "met"
                if t.get("resolve_hours") is not None:
                    row["_res_hours"].append(t["resolve_hours"])
            if t.get("sla_state") == "breached":
                row["open_breached"] += 1
        for key in ("count", "responded", "response_met", "resolved", "resolve_met", "open_breached"):
            totals[key] += row[key]
        totals["_resp_hours"] += row["_resp_hours"]
        totals["_res_hours"] += row["_res_hours"]
        rows.append(row)
    for row in rows + [totals]:
        resp, res = row.pop("_resp_hours"), row.pop("_res_hours")
        row["response_pct"] = _pct(row["response_met"], row["responded"])
        row["resolve_pct"] = _pct(row["resolve_met"], row["resolved"])
        row["avg_response_hours"] = round(sum(resp) / len(resp), 1) if resp else None
        row["avg_resolve_hours"] = round(sum(res) / len(res), 1) if res else None
    return {"rows": rows, "totals": totals}
