"""حسابات عروض الأسعار (الضريبة) وفلاتر التقارير — لم تكن مغطاة باختبارات من قبل."""
from datetime import date
from decimal import Decimal

import pytest


@pytest.fixture
def qsvc(app_module):
    import quote_service
    return quote_service


def test_annual_prices_include_vat(qsvc):
    t = qsvc.calculate_totals(10, "115", "annual", 1, 15, True)
    assert (t["gross"], t["subtotal"], t["vat"], t["total"]) == (
        Decimal("1150.00"), Decimal("1000.00"), Decimal("150.00"), Decimal("1150.00"))


def test_prices_exclude_vat_multi_period(qsvc):
    t = qsvc.calculate_totals(10, 100, "annual", 2, "15", False)
    assert (t["subtotal"], t["vat"], t["total"]) == (Decimal("2000.00"), Decimal("300.00"), Decimal("2300.00"))


def test_monthly_cycle_multiplies_months(qsvc):
    t = qsvc.calculate_totals(5, 20, "monthly", 3, 15, False)
    assert t["subtotal"] == Decimal("300.00")


def test_manual_total_recomputes_vat(qsvc):
    t = qsvc.calculate_totals(10, 1, "annual", 1, 15, True, manual_total="5750")
    assert (t["subtotal"], t["vat"], t["total"]) == (Decimal("5000.00"), Decimal("750.00"), Decimal("5750.00"))


def test_zero_vat_rate(qsvc):
    t = qsvc.calculate_totals(1, 100, "annual", 1, 0, True)
    assert t["vat"] == Decimal("0.00") and t["subtotal"] == t["total"] == Decimal("100.00")


def test_rounding_subtotal_plus_vat_equals_total(qsvc):
    for price in ("33.33", "99.99", "1", "0.01", "12345.67"):
        t = qsvc.calculate_totals(7, price, "annual", 1, 15, True)
        assert t["subtotal"] + t["vat"] == t["total"]


def test_arabic_digits_in_inputs(qsvc):
    assert qsvc.to_decimal("١٬٢٠٠٫٥") == Decimal("1200.5")
    assert qsvc.to_int("١٢") == 12


def _filters(**kw):
    f = {"q": "", "owner": "", "product": "", "customer_type": "RASD", "report_type": "all",
         "from_date": date(2026, 1, 1), "to_date": date(2026, 1, 31)}
    f.update(kw)
    return f


def test_report_where_filters(app_module):
    from ds.routes import reports
    where, params = reports._report_where(_filters(q="شركة", owner="خالد", product="رصد التواجد"))
    assert "c.CustomerType=?" in where and "c.AccountOwner=?" in where and "s.Product=?" in where
    assert params[0] == "RASD" and params[1:5] == ["%شركة%"] * 4 and params[5:] == ["خالد", "رصد التواجد"]


def test_report_where_all_customer_types_has_no_type_filter(app_module):
    from ds.routes import reports
    where, params = reports._report_where(_filters(customer_type="ALL"))
    assert "CustomerType" not in where and params == []


@pytest.mark.parametrize("report_type,n_params", [
    ("active_now", 1), ("expired_period", 3), ("expiring_period", 3),
    ("started_period", 2), ("ending_period", 2), ("active_during_period", 2),
])
def test_report_types_add_date_conditions(app_module, report_type, n_params):
    from ds.routes import reports
    where, params = reports._report_where(_filters(customer_type="ALL", report_type=report_type))
    assert len(params) == n_params and where.count("?") == n_params


def test_report_filters_swap_reversed_dates(app_module):
    from ds.routes import reports
    with app_module.app.test_request_context("/reports?from_date=2026-03-01&to_date=2026-01-01&report_type=bad&customer_type=x"):
        f = reports._report_filters()
    assert f["from_date"] == date(2026, 1, 1) and f["to_date"] == date(2026, 3, 1)
    assert f["report_type"] == "all" and f["customer_type"] == "RASD"
