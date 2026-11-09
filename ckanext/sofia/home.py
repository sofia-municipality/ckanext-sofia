"""Home page sections (TS 2.2-A).

The home page is the search banner followed by sections, in the order given
by ``ckanext.sofia.home.sections`` (names separated by spaces). Each section
is the template ``home/sections/<name>.html``; unknown names are skipped.
"""
import time

import ckan.plugins as plugins
import ckan.plugins.toolkit as tk

from ckanext.sofia import access

SECTIONS_OPTION = "ckanext.sofia.home.sections"
# Sections that exist, in the default order
AVAILABLE_SECTIONS = ["counters", "groups", "datasets", "intro"]
DEFAULT_SECTIONS = list(AVAILABLE_SECTIONS)

CACHE_SECONDS = 300
_cache = {}


def _cached(key, load):
    """Keep a value for CACHE_SECONDS (per web worker); counts change slowly."""
    now = time.time()
    hit = _cache.get(key)
    if hit and now - hit[0] < CACHE_SECONDS:
        return hit[1]
    value = load()
    _cache[key] = (now, value)
    return value


def available_sections():
    return list(AVAILABLE_SECTIONS)


def home_sections():
    """Names of the sections to show, in order."""
    configured = tk.config.get(SECTIONS_OPTION)
    names = configured.split() if configured else DEFAULT_SECTIONS
    return [name for name in names if name in AVAILABLE_SECTIONS]


def dataset_counts():
    """Public datasets: total and per access level (TS 2.2-A counters)."""
    def load():
        result = tk.get_action("package_search")(
            {"ignore_auth": True},
            {"rows": 0, "facet.field": [access.FIELD], "facet.limit": -1})
        items = {item["name"]: item["count"] for item in
                 result["search_facets"].get(access.FIELD, {}).get("items", [])}
        counts = {"total": result["count"]}
        for level in access.LEVELS:
            counts[level] = items.get(level, 0)
        return counts
    return _cached("dataset_counts", load)


def _search(sort, rows=5, group=None):
    data_dict = {"rows": rows, "sort": sort}
    if group:
        data_dict["fq"] = 'groups:"{}"'.format(group.replace('"', ""))
    try:
        return tk.get_action("package_search")({}, data_dict)["results"]
    except (tk.ValidationError, tk.ObjectNotFound):
        return []


def newest_datasets(group=None, rows=5):
    """Newest public datasets, optionally of one group (TS 2.2-A)."""
    return _search("metadata_created desc", rows, group)


def popular_datasets(rows=5):
    """Most viewed recently (needs the tracking plugin); newest otherwise."""
    if not plugins.plugin_loaded("tracking"):
        return newest_datasets(rows=rows)
    return _search("views_recent desc, metadata_modified desc", rows)


def recently_updated_datasets(rows=5):
    return _search("metadata_modified desc", rows)


def section_labels():
    """Names of the sections for the admin form."""
    return {
        "counters": tk._("Dataset counters"),
        "groups": tk._("Groups"),
        "datasets": tk._("Datasets: newest, popular, recently updated"),
        "intro": tk._("Intro Text"),
    }


def sections_validator(value, context):
    """Runtime config: known section names separated by spaces, in order."""
    if value is tk.missing or value is None:
        return value
    names = value if isinstance(value, list) else str(value).replace(",", " ").split()
    unknown = [n for n in names if n not in AVAILABLE_SECTIONS]
    if unknown:
        raise tk.Invalid(tk._("Unknown sections: {}. Available: {}").format(
            ", ".join(unknown), ", ".join(AVAILABLE_SECTIONS)))
    seen = []
    for name in names:
        if name not in seen:
            seen.append(name)
    return " ".join(seen)


def update_config_schema(schema):
    """Sysadmins choose and order the sections in /ckan-admin/config."""
    ignore_missing = tk.get_validator("ignore_missing")
    unicode_safe = tk.get_validator("unicode_safe")
    schema[SECTIONS_OPTION] = [ignore_missing, unicode_safe, sections_validator]
    return schema


def group_count():
    """Number of groups, for "И n други групи" after the top 10."""
    return _cached("group_count", lambda: len(tk.get_action("group_list")({}, {})))


def get_helpers():
    return {
        "sofia_home_section_labels": section_labels,
        "sofia_newest_datasets": newest_datasets,
        "sofia_popular_datasets": popular_datasets,
        "sofia_recently_updated_datasets": recently_updated_datasets,
        "sofia_home_sections": home_sections,
        "sofia_home_available_sections": available_sections,
        "sofia_dataset_counts": dataset_counts,
        "sofia_group_count": group_count,
    }
