"""How to request restricted data (TS 2.1-B).

Data of Sofia Municipality and its structures is requested through the Call
Sofia contact centre. Other organisations give a public page of their own
that explains how to get their data (organisation field access_request_url);
without one, the help page does.
"""
import ckan.plugins.toolkit as tk

CALL_SOFIA_URL_OPTION = "ckanext.sofia.call_sofia_url"
CALL_SOFIA_URL_DEFAULT = "https://call.sofia.bg/bg/InfoRequest/Create"


def call_sofia_url():
    return tk.config.get(CALL_SOFIA_URL_OPTION) or CALL_SOFIA_URL_DEFAULT


def _organization(pkg_dict):
    org_id = (pkg_dict or {}).get("owner_org")
    if not org_id:
        return None
    try:
        return tk.get_action("organization_show")(
            {"ignore_auth": True},
            {"id": org_id, "include_datasets": False, "include_users": False,
             "include_groups": False, "include_tags": False,
             "include_followers": False, "include_extras": True})
    except tk.ObjectNotFound:
        return None


def _org_value(org, field):
    value = org.get(field)
    if value is None:
        for extra in org.get("extras") or []:
            if extra.get("key") == field:
                return extra.get("value")
    return value


def is_municipal(org):
    return str(_org_value(org, "municipal") or "").lower() == "true"


def access_request(pkg_dict):
    """Where to request the data of a dataset.

    Returns {"url": ..., "call_sofia": bool}, or None for a dataset without
    an organisation; organisations without a page of their own lead to the
    help page.
    """
    org = _organization(pkg_dict)
    if not org:
        return None
    if is_municipal(org):
        return {"url": call_sofia_url(), "call_sofia": True}
    url = _org_value(org, "access_request_url")
    if url:
        return {"url": url, "call_sofia": False}
    # No page of its own: the help page explains how to get such data
    return {"url": tk.url_for("sofia_help.index", _anchor="get-restricted"), "call_sofia": False}


def get_helpers():
    return {"sofia_access_request": access_request}
