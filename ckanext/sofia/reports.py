"""Administrative reports and dashboards (TS 2.2-B, "Сценарии").

/ckan-admin/sofia-reports, for sysadmins, with a tab per report; each can be
downloaded as CSV (?format=csv):

- publishing: datasets per organisation, by access level, new in 30 days
- overdue: datasets not updated as often as their update_frequency says
- integrations: DataStore loading (XLoader / DataPusher) errors and backlog
- recent: the latest changes and who made them
- usage: most viewed datasets and most downloaded resources (tracking)

Searches made on the site are not recorded by CKAN; they need a web
analytics tool (Matomo or Google Analytics), which is not set up.
"""
import csv
import datetime
import io

from flask import Blueprint, Response
from sqlalchemy import column, func, table

import ckan.plugins as plugins
import ckan.plugins.toolkit as tk
from ckan import authz, model

from ckanext.sofia import access

blueprint = Blueprint("sofia_reports", __name__, url_prefix="/ckan-admin/sofia-reports")

# How long after the last change a dataset counts as overdue
OVERDUE_AFTER = {
    "daily": datetime.timedelta(days=2),
    "weekly": datetime.timedelta(days=9),
    "monthly": datetime.timedelta(days=35),
    "quarterly": datetime.timedelta(days=100),
    "annually": datetime.timedelta(days=380),
}
USAGE_DAYS = 30


def _search(data_dict):
    data_dict = dict({"include_private": True, "include_drafts": False}, **data_dict)
    return tk.get_action("package_search")({"ignore_auth": True}, data_dict)


def _parse_date(value):
    if not value:
        return None
    return datetime.datetime.fromisoformat(value.replace("Z", "")[:26])


# --- the reports ---------------------------------------------------------------

def publishing_report():
    """Datasets per organisation: total, per access level, created in 30 days."""
    def counts(fq=None):
        params = {"rows": 0, "facet.field": ["organization"], "facet.limit": -1}
        if fq:
            params["fq"] = fq
        items = _search(params)["search_facets"].get("organization", {}).get("items", [])
        return {item["name"]: item["count"] for item in items}

    total = counts()
    per_level = {level: counts("%s:%s" % (access.FIELD, level)) for level in access.LEVELS}
    recent = counts("metadata_created:[NOW-30DAYS TO *]")
    private = counts("capacity:private")
    rows = []
    for org in model.Session.query(model.Group).filter(
            model.Group.is_organization == True,  # noqa: E712
            model.Group.state == "active").order_by(model.Group.title):
        rows.append({
            "organization": org.display_name, "name": org.name,
            "total": total.get(org.name, 0),
            "open": per_level[access.OPEN].get(org.name, 0),
            "on_request": per_level[access.ON_REQUEST].get(org.name, 0),
            "paid": per_level[access.PAID].get(org.name, 0),
            "private": private.get(org.name, 0),
            "new_30_days": recent.get(org.name, 0),
        })
    rows.sort(key=lambda r: -r["total"])
    columns = [("organization", tk._("Organization")), ("total", tk._("Datasets")),
               ("open", access.level_label(access.OPEN)),
               ("on_request", access.level_label(access.ON_REQUEST)),
               ("paid", access.level_label(access.PAID)),
               ("private", tk._("Private")), ("new_30_days", tk._("New in 30 days"))]
    return columns, rows


def overdue_report():
    """Datasets changed less often than their update_frequency promises."""
    now = datetime.datetime.utcnow()
    rows = []
    result = _search({"q": "update_frequency:*", "rows": 1000,
                      "sort": "metadata_modified asc"})
    for pkg in result["results"]:
        frequency = pkg.get("update_frequency")
        limit = OVERDUE_AFTER.get(frequency)
        modified = _parse_date(pkg.get("metadata_modified"))
        if not limit or not modified or now - modified <= limit:
            continue
        rows.append({
            "dataset": pkg.get("title") or pkg["name"], "name": pkg["name"],
            "organization": (pkg.get("organization") or {}).get("title", ""),
            "update_frequency": frequency,
            "last_modified": modified.strftime("%Y-%m-%d"),
            "days_overdue": (now - modified - limit).days,
        })
    rows.sort(key=lambda r: -r["days_overdue"])
    columns = [("dataset", tk._("Dataset")), ("organization", tk._("Organization")),
               ("update_frequency", tk._("Update frequency")),
               ("last_modified", tk._("Last Modified")), ("days_overdue", tk._("Days overdue"))]
    return columns, rows


def integrations_report():
    """DataStore loading problems: errors and jobs pending for over an hour."""
    an_hour_ago = datetime.datetime.utcnow() - datetime.timedelta(hours=1)
    query = model.Session.query(model.TaskStatus, model.Resource, model.Package).join(
        model.Resource, model.Resource.id == model.TaskStatus.entity_id).join(
        model.Package, model.Package.id == model.Resource.package_id).filter(
        model.TaskStatus.task_type.in_(["xloader", "datapusher"]),
        model.Resource.state == "active", model.Package.state == "active")
    rows = []
    for task, resource, package in query.order_by(model.TaskStatus.last_updated.desc()):
        stale_pending = task.state == "pending" and task.last_updated and task.last_updated < an_hour_ago
        if task.state != "error" and not stale_pending:
            continue
        rows.append({
            "dataset": package.title or package.name, "name": package.name,
            "resource": resource.name or resource.id, "resource_id": resource.id,
            "tool": task.task_type, "state": task.state,
            "last_updated": task.last_updated.strftime("%Y-%m-%d %H:%M") if task.last_updated else "",
            "error": (task.error or "")[:200],
        })
    columns = [("dataset", tk._("Dataset")), ("resource", tk._("Resource")),
               ("tool", tk._("Tool")), ("state", tk._("State")),
               ("last_updated", tk._("Last Modified")), ("error", tk._("Error"))]
    return columns, rows


def recent_report():
    """The 50 latest dataset changes, with who made them when known."""
    rows = []
    if plugins.plugin_loaded("activity"):
        activities = tk.get_action("recently_changed_packages_activity_list")(
            {"ignore_auth": True}, {"limit": 50})
        for act in activities:
            package = (act.get("data") or {}).get("package") or {}
            user = model.User.get(act.get("user_id")) if act.get("user_id") else None
            rows.append({
                "dataset": package.get("title") or package.get("name", ""),
                "name": package.get("name", ""),
                "change": act.get("activity_type", ""),
                "user": user.name if user else "",
                "time": (_parse_date(act.get("timestamp")) or datetime.datetime.min).strftime("%Y-%m-%d %H:%M"),
            })
    else:
        for pkg in _search({"rows": 50, "sort": "metadata_modified desc"})["results"]:
            rows.append({"dataset": pkg.get("title") or pkg["name"], "name": pkg["name"],
                         "change": "", "user": "",
                         "time": _parse_date(pkg["metadata_modified"]).strftime("%Y-%m-%d %H:%M")})
    columns = [("time", tk._("Time")), ("dataset", tk._("Dataset")),
               ("change", tk._("Change")), ("user", tk._("User"))]
    return columns, rows


def _usage(tracking_type, limit=20, days=USAGE_DAYS):
    """Top pages (per dataset) or resource downloads (per URL) in tracking_summary."""
    since = datetime.date.today() - datetime.timedelta(days=days)
    ts = table("tracking_summary", column("url"), column("package_id"),
               column("tracking_type"), column("count"), column("tracking_date"))
    key = ts.c.package_id if tracking_type == "page" else ts.c.url
    return model.Session.query(key, func.sum(ts.c.count).label("views")).filter(
        ts.c.tracking_type == tracking_type, ts.c.tracking_date >= since,
        key.isnot(None), key != "~~not~found~~").group_by(key).order_by(
        func.sum(ts.c.count).desc()).limit(limit).all()


def usage_report():
    """Most viewed datasets and most downloaded resources in 30 days."""
    rows = []
    for package_id, views in _usage("page"):
        pkg = model.Package.get(package_id)
        if pkg and pkg.state == "active":
            rows.append({"kind": tk._("Dataset"), "item": pkg.title or pkg.name,
                         "name": pkg.name, "count": int(views)})
    for url, downloads in _usage("resource"):
        resource = model.Session.query(model.Resource).filter(
            model.Resource.url == url, model.Resource.state == "active").first()
        label = (resource.name or url) if resource else url
        rows.append({"kind": tk._("Resource"), "item": label,
                     "name": resource.package.name if resource else "",
                     "count": int(downloads)})
    columns = [("kind", tk._("Type")), ("item", tk._("Name")),
               ("count", tk._("Views or downloads in 30 days"))]
    return columns, rows


def report_titles():
    return [
        ("publishing", tk._("Publishing")),
        ("overdue", tk._("Overdue updates")),
        ("integrations", tk._("Integrations")),
        ("recent", tk._("Recent changes")),
        ("usage", tk._("Usage")),
    ]


def report_description(name):
    return {
        "publishing": tk._("Datasets per organisation, by access level, and new ones in the last 30 days."),
        "overdue": tk._("Datasets not updated as often as their update frequency says."),
        "integrations": tk._("Files that failed to load into the DataStore, or wait for over an hour."),
        "recent": tk._("The 50 latest dataset changes and who made them."),
        "usage": tk._("Most viewed datasets and most downloaded resources in the last 30 days. Searches on the site are not recorded: that needs a web analytics tool."),
    }.get(name, "")


REPORTS = {
    "publishing": publishing_report,
    "overdue": overdue_report,
    "integrations": integrations_report,
    "recent": recent_report,
    "usage": usage_report,
}


# --- pages ---------------------------------------------------------------------

def _require_sysadmin():
    user = tk.current_user
    if user.is_anonymous or not authz.is_sysadmin(user.name):
        tk.abort(403, tk._("Only system administrators can do this."))


def _csv(name, columns, rows):
    out = io.StringIO()
    # BOM so that Excel opens the Cyrillic text correctly
    out.write("﻿")
    writer = csv.writer(out)
    writer.writerow([label for _, label in columns])
    for row in rows:
        writer.writerow([row.get(key, "") for key, _ in columns])
    filename = "sofia-%s-%s.csv" % (name, datetime.date.today().isoformat())
    return Response(out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=" + filename})


def index(report="publishing"):
    _require_sysadmin()
    if report not in REPORTS:
        tk.abort(404, tk._("Report not found"))
    columns, rows = REPORTS[report]()
    if tk.request.args.get("format") == "csv":
        return _csv(report, columns, rows)
    return tk.render("sofia/reports.html", {
        "report": report, "reports": report_titles(), "columns": columns,
        "rows": rows, "description": report_description(report)})


blueprint.add_url_rule("/", view_func=index)
blueprint.add_url_rule("/<report>", view_func=index)


def get_blueprints():
    return [blueprint]
