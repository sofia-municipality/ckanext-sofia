"""Restricted data (TS 2.1-B).

The metadata of datasets "Със заявка" and "Платени" stays public; their data
(resource URLs, uploaded files, DataStore tables, previews) is available only
to sysadmins, members of the dataset's organisation and the dataset's
collaborators.

The data can leak through many places, and each one is closed here:

- package_show / resource_show (also used by the dataset pages and DCAT):
  resource URLs are removed (after_dataset_show)
- package_search (search results, DCAT catalogue, current_package_list...):
  resource URLs are removed, and non-sysadmins cannot request the stored
  index fields that contain them (fl=res_url, data_dict, ...)
- resource_search: matching resources of restricted datasets are left out
- uploaded files, resource proxy and DataStore dumps: the routes answer 403
- datastore_search, datastore_search_sql, datastore_info: not authorised
- resource views: not listed and not shown
- activity streams: the dataset copies they hold have no resource URLs, and
  their diffs are not shown
"""
import logging
import re

import ckan.plugins as plugins
import ckan.plugins.toolkit as tk
from ckan import authz, model

from ckanext.sofia import access

log = logging.getLogger(__name__)

# Index fields that hold resource URLs or whole dataset dicts
PROTECTED_INDEX_FIELDS = ("res_url", "urls", "data_dict", "validated_data_dict")

_RESOURCE_ROUTE = re.compile(r"^/[^/]+/([^/]+)/resource/([^/]+)/(download|proxy)(/|$)")
_DUMP_ROUTE = re.compile(r"^/datastore/dump/([^/]+)")


# --- who may access the data ----------------------------------------------

def _current_user_name():
    try:
        user = tk.current_user
        return None if user.is_anonymous else user.name
    except (AttributeError, RuntimeError, TypeError):
        # Outside a request (CLI, background jobs)
        return None


def can_access_data(pkg_dict, user_name):
    """True when user_name may access the data of the dataset pkg_dict."""
    if not access.is_restricted(pkg_dict):
        return True
    if not user_name:
        return False
    if authz.is_sysadmin(user_name):
        return True
    user = model.User.get(user_name)
    if not user:
        return False
    owner_org = pkg_dict.get("owner_org")
    if owner_org and authz.has_user_permission_for_group_or_org(
            owner_org, user_name, "read"):
        return True
    if (authz.check_config_permission("allow_dataset_collaborators")
            and pkg_dict.get("id")
            and authz.user_is_collaborator_on_dataset(user.id, pkg_dict["id"])):
        return True
    return False


def _package_dict(package_id):
    """The dataset of package_id (name or id), without auth checks."""
    try:
        return tk.get_action("package_show")(
            {"ignore_auth": True, "for_view": False}, {"id": package_id})
    except tk.ObjectNotFound:
        return None


def _resource_package(resource_id):
    resource = model.Resource.get(resource_id) if resource_id else None
    if not resource:
        return None
    return _package_dict(resource.package_id)


def can_access_resource(context, resource_id):
    pkg_dict = _resource_package(resource_id)
    if pkg_dict is None:
        return True  # unknown resource: the original action reports it
    return can_access_data(pkg_dict, context.get("user") or _current_user_name())


# --- removing the data from dataset dicts ----------------------------------

def strip_data(pkg_dict):
    """Remove what gives access to the data from a dataset dict, in place."""
    pkg_dict["sofia_data_restricted"] = True
    for resource in pkg_dict.get("resources") or []:
        if isinstance(resource, dict):
            resource["url"] = ""
            resource["sofia_data_restricted"] = True
    for field in PROTECTED_INDEX_FIELDS:
        pkg_dict.pop(field, None)
    return pkg_dict


def after_dataset_show(context, pkg_dict):
    # Internal reads (search indexing, background jobs) see everything; what
    # they produce is filtered where it is shown (e.g. after_dataset_search)
    if context.get("ignore_auth"):
        return pkg_dict
    if not can_access_data(pkg_dict, context.get("user") or _current_user_name()):
        strip_data(pkg_dict)
    return pkg_dict


def _is_sysadmin(user_name):
    return bool(user_name) and authz.is_sysadmin(user_name)


def before_dataset_search(search_params):
    """Non-sysadmins cannot ask Solr for the stored fields with URLs."""
    fl = search_params.get("fl")
    if fl and not _is_sysadmin(_current_user_name()):
        # The API passes "a,b" or "a b"; actions may pass a list
        if isinstance(fl, str):
            fields = re.split(r"[\s,]+", fl.strip())
        else:
            fields = [f for item in fl for f in re.split(r"[\s,]+", str(item).strip())]
        fields = [f for f in fields if f and f not in PROTECTED_INDEX_FIELDS
                  and not f.startswith("res_")]
        # package_search joins the list itself
        search_params["fl"] = fields or ["id", "name"]
    return search_params


def _has_access_info(pkg_dict):
    return any(key in pkg_dict for key in (
        access.FIELD, "extras_" + access.FIELD, "extras"))


def after_dataset_search(search_results, search_params):
    user_name = _current_user_name()
    for pkg_dict in search_results.get("results") or []:
        if not isinstance(pkg_dict, dict):
            continue
        # Results limited with fl may not say the access level: look it up
        full = pkg_dict
        if not _has_access_info(pkg_dict) and (pkg_dict.get("id") or pkg_dict.get("name")):
            full = _package_dict(pkg_dict.get("id") or pkg_dict.get("name")) or pkg_dict
        if not can_access_data(full, user_name):
            strip_data(pkg_dict)
    return search_results


# --- routes that serve the data directly ------------------------------------

def block_restricted_routes():
    """Flask before_request hook: 403 for downloads, proxy and dumps."""
    path = tk.request.path
    match = _RESOURCE_ROUTE.match(path)
    if match:
        resource_id = match.group(2)
    else:
        match = _DUMP_ROUTE.match(path)
        if not match:
            return None
        resource_id = match.group(1)
    pkg_dict = _resource_package(resource_id)
    if pkg_dict and not can_access_data(pkg_dict, _current_user_name()):
        return tk.abort(403, tk._(
            "The data of this dataset is available on request."))
    return None


# --- auth functions ----------------------------------------------------------

def _deny():
    return {"success": False,
            "msg": tk._("The data of this dataset is available on request.")}


@tk.chained_auth_function
@tk.auth_allow_anonymous_access
def datastore_search(next_auth, context, data_dict):
    result = next_auth(context, data_dict)
    if result.get("success") and not can_access_resource(
            context, data_dict.get("resource_id") or data_dict.get("id")):
        return _deny()
    return result


@tk.chained_auth_function
@tk.auth_allow_anonymous_access
def datastore_info(next_auth, context, data_dict):
    result = next_auth(context, data_dict)
    if result.get("success") and not can_access_resource(
            context, data_dict.get("resource_id") or data_dict.get("id")):
        return _deny()
    return result


@tk.chained_auth_function
@tk.auth_allow_anonymous_access
def datastore_search_sql(next_auth, context, data_dict):
    # The datastore puts the tables the query reads in the context, as a
    # generator: read it once, before the original check consumes it
    tables = list(context.get("table_names") or data_dict.get("table_names") or [])
    context["table_names"] = list(tables)
    result = next_auth(context, data_dict)
    if result.get("success"):
        for table in tables:
            if not can_access_resource(context, table):
                return _deny()
    return result


@tk.chained_auth_function
@tk.auth_allow_anonymous_access
def resource_view_show(next_auth, context, data_dict):
    result = next_auth(context, data_dict)
    if result.get("success"):
        view = model.ResourceView.get(data_dict.get("id"))
        if view and not can_access_resource(context, view.resource_id):
            return _deny()
    return result


def get_auth_functions():
    functions = {"resource_view_show": resource_view_show}
    if plugins.plugin_loaded("datastore"):
        functions.update({
            "datastore_search": datastore_search,
            "datastore_info": datastore_info,
            "datastore_search_sql": datastore_search_sql,
        })
    return functions


# --- actions -----------------------------------------------------------------

def filter_resource_views(context, resource, views):
    """resource_view_list: no views of restricted resources."""
    if views and not can_access_resource(context, resource.id):
        return []
    return views


@tk.chained_action
@tk.side_effect_free
def resource_search(original_action, context, data_dict):
    result = original_action(context, data_dict)
    user_name = context.get("user") or _current_user_name()
    allowed = {}
    kept = []
    for res in result.get("results", []):
        package_id = res.get("package_id")
        if package_id not in allowed:
            pkg_dict = _package_dict(package_id)
            allowed[package_id] = pkg_dict is None or can_access_data(pkg_dict, user_name)
        if allowed[package_id]:
            kept.append(res)
    result["count"] = result.get("count", 0) - (len(result.get("results", [])) - len(kept))
    result["results"] = kept
    return result


def _strip_activity(activity, user_name):
    package = (activity.get("data") or {}).get("package")
    if isinstance(package, dict) and not can_access_data(package, user_name):
        strip_data(package)
    return activity


def _activity_list_action(name):
    @tk.chained_action
    @tk.side_effect_free
    def action(original_action, context, data_dict):
        activities = original_action(context, data_dict)
        user_name = context.get("user") or _current_user_name()
        for activity in activities or []:
            if isinstance(activity, dict):
                _strip_activity(activity, user_name)
        return activities
    action.__name__ = name
    return action


@tk.chained_action
@tk.side_effect_free
def activity_show(original_action, context, data_dict):
    activity = original_action(context, data_dict)
    if isinstance(activity, dict):
        _strip_activity(activity, context.get("user") or _current_user_name())
    return activity


@tk.chained_action
@tk.side_effect_free
def activity_data_show(original_action, context, data_dict):
    data = original_action(context, data_dict)
    package = data.get("package") if isinstance(data, dict) else None
    if isinstance(package, dict) and not can_access_data(
            package, context.get("user") or _current_user_name()):
        strip_data(package)
    return data


@tk.chained_action
@tk.side_effect_free
def activity_diff(original_action, context, data_dict):
    result = original_action(context, data_dict)
    user_name = context.get("user") or _current_user_name()
    for activity in result.get("activities") or []:
        package = (activity.get("data") or {}).get("package") or {}
        if not can_access_data(package, user_name):
            raise tk.NotAuthorized(tk._(
                "The data of this dataset is available on request."))
    return result


ACTIVITY_LIST_ACTIONS = (
    "package_activity_list",
    "organization_activity_list",
    "group_activity_list",
    "user_activity_list",
    "dashboard_activity_list",
    "recently_changed_packages_activity_list",
)


def get_actions():
    actions = {"resource_search": resource_search}
    if plugins.plugin_loaded("activity"):
        for name in ACTIVITY_LIST_ACTIONS:
            actions[name] = _activity_list_action(name)
        actions.update({
            "activity_show": activity_show,
            "activity_data_show": activity_data_show,
            "activity_diff": activity_diff,
        })
    return actions
