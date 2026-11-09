"""Access levels of datasets (TS 2.1-A).

The value comes from the scheming field ``access_level``. Datasets created
before the schema have none and are open.
"""
import ckan.plugins as plugins
import ckan.plugins.toolkit as tk

FIELD = "access_level"
OPEN = "open"
ON_REQUEST = "on_request"
PAID = "paid"
LEVELS = (OPEN, ON_REQUEST, PAID)
RESTRICTED = (ON_REQUEST, PAID)


def access_level(pkg_dict):
    """Access level of a dataset dict (package_show, search result or index dict)."""
    pkg_dict = pkg_dict or {}
    value = pkg_dict.get(FIELD) or pkg_dict.get("extras_" + FIELD)
    if not value:
        for extra in pkg_dict.get("extras") or []:
            if isinstance(extra, dict) and extra.get("key") == FIELD:
                value = extra.get("value")
                break
    return value if value in LEVELS else OPEN


def is_restricted(pkg_dict):
    return access_level(pkg_dict) in RESTRICTED


def level_label(level):
    """Short name of a level, as in the search filter."""
    return {
        OPEN: tk._("Access level: open"),
        ON_REQUEST: tk._("Access level: on request"),
        PAID: tk._("Access level: paid"),
    }.get(level, level)


def badge_label(level):
    """Text of the badge shown on restricted datasets, None for open ones."""
    return {
        ON_REQUEST: tk._("Access level: on request"),
        PAID: tk._("Paid data"),
    }.get(level)


def label_facet_items(search_results):
    """Readable names for the access_level filter (Solr returns the values)."""
    facet = (search_results.get("search_facets") or {}).get(FIELD)
    if facet:
        for item in facet.get("items", []):
            item["display_name"] = level_label(item["name"])
    return search_results


# Indexed with each dataset for sorting by access level: open, on request, paid
SORT_FIELD = "access_level_sort"


def sort_value(level):
    return "%d_%s" % (LEVELS.index(level) + 1 if level in LEVELS else 1, level)


def sort_param():
    """The search sort for "Ниво на достъп": open first, then on request, paid."""
    return "%s asc, metadata_modified desc" % SORT_FIELD


def get_helpers():
    return {
        "sofia_access_level": access_level,
        "sofia_access_level_label": level_label,
        "sofia_access_badge_label": badge_label,
        "sofia_access_level_sort": sort_param,
        "sofia_plugin_is_loaded": plugins.plugin_loaded,
    }
