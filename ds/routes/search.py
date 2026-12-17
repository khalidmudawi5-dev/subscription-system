"""صفحة البحث العام ونقطة الاقتراحات الفورية لصندوق البحث في الشريط العلوي."""
from flask import jsonify, render_template, request

from ds import search as gsearch
from ds.security import current_user, login_required
from ds.web import app


@app.get("/search")
@login_required
def global_search():
    q = (request.args.get("q") or "").strip()
    sections = gsearch.global_search(current_user(), q, limit=25)
    return render_template(
        "search.html", q=q, sections=sections,
        total=sum(len(s["results"]) for s in sections), min_length=gsearch.MIN_QUERY_LENGTH,
    )


@app.get("/search/suggest")
@login_required
def global_search_suggest():
    q = (request.args.get("q") or "").strip()
    sections = gsearch.global_search(current_user(), q, limit=5)
    return jsonify({"q": q, "sections": [
        {"label": s["label"], "items": s["results"]} for s in sections
    ]})
