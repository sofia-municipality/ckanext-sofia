"""Public metrics page, /metrics (TS 2.2-B "публични показатели").

Counts by access level, the organisations publishing the most, the most
viewed datasets of the last 30 days and the newest datasets. Only public
datasets are counted or shown. The numbers are cached for 5 minutes.
"""
from flask import Blueprint

import ckan.plugins.toolkit as tk
from ckan import model

from ckanext.sofia import home, reports

blueprint = Blueprint("sofia_metrics", __name__)


def _public_search(data_dict):
    return tk.get_action("package_search")({"ignore_auth": True}, dict(
        {"include_private": False}, **data_dict))


def top_organizations(limit=10):
    items = _public_search({"rows": 0, "facet.field": ["organization"],
                            "facet.limit": limit})["search_facets"]
    # CKAN returns the facet items unordered: sort them, most datasets first
    orgs = [{"name": i["name"], "title": i["display_name"], "count": i["count"]}
            for i in items.get("organization", {}).get("items", [])]
    return sorted(orgs, key=lambda o: (-o["count"], o["title"]))


def most_viewed(limit=10):
    rows = []
    for package_id, views in reports._usage("page", limit=limit * 3):
        pkg = model.Package.get(package_id)
        if pkg and pkg.state == "active" and not pkg.private:
            rows.append({"name": pkg.name, "title": pkg.title or pkg.name, "views": int(views)})
        if len(rows) == limit:
            break
    return rows


def metrics_data():
    def load():
        return {
            "counts": home.dataset_counts(),
            "organizations": top_organizations(),
            "most_viewed": most_viewed(),
            "newest": _public_search({"rows": 10, "sort": "metadata_created desc"})["results"],
        }
    return home._cached("public_metrics", load)


def metrics():
    return tk.render("sofia/metrics.html", {"metrics": metrics_data(),
                                            "days": reports.USAGE_DAYS})


blueprint.add_url_rule("/metrics", view_func=metrics)


def get_blueprints():
    return [blueprint]
