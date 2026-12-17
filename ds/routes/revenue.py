"""صفحة الإيرادات: MRR و ARR، التجديدات القادمة وقيمتها، والمحصّل شهريًا."""
from flask import render_template

from ds import revenue as rev
from ds.security import login_required, require_permission
from ds.web import app


@app.get("/revenue")
@login_required
@require_permission("reports.view")
def revenue():
    return render_template(
        "revenue.html",
        summary=rev.revenue_summary(),
        renewals=rev.upcoming_renewals(days=90),
        months=rev.monthly_collections(months=12),
    )
