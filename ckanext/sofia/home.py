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
AVAILABLE_SECTIONS = ["counters", "groups", "news", "calendar", "datasets", "stories", "intro"]
# Sections that need another plugin
# (the "calendar" template comes with ckanext-sofia-calendar)
SECTION_PLUGINS = {"news": "pages", "calendar": "sofia_calendar", "stories": "showcase"}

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
    """The sections that can be shown, in the default order."""
    return [name for name in AVAILABLE_SECTIONS
            if name not in SECTION_PLUGINS or plugins.plugin_loaded(SECTION_PLUGINS[name])]


def home_sections():
    """Names of the sections to show, in order."""
    available = available_sections()
    configured = tk.config.get(SECTIONS_OPTION)
    names = configured.split() if configured else available
    return [name for name in names if name in available]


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
        "news": tk._("Blog"),
        "calendar": tk._("Calendar"),
        "stories": tk._("Data stories"),
        "intro": tk._("Intro Text"),
    }


def sections_validator(value, context):
    """Runtime config: known section names separated by spaces, in order."""
    if value is tk.missing or value is None:
        return value
    names = value if isinstance(value, list) else str(value).replace(",", " ").split()
    available = available_sections()
    unknown = [n for n in names if n not in available]
    if unknown:
        raise tk.Invalid(tk._("Unknown sections: {}. Available: {}").format(
            ", ".join(unknown), ", ".join(available)))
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


def data_stories(rows=3):
    """Newest showcases, shown as "Истории с данни" (TS 2.2-A)."""
    try:
        result = tk.get_action("package_search")({}, {
            "fq": "dataset_type:showcase", "rows": rows, "sort": "metadata_created desc"})
    except (tk.ValidationError, tk.ObjectNotFound):
        return []
    stories = []
    for story in result["results"]:
        image = story.get("image_display_url") or story.get("image_url") or ""
        if image and not image.startswith(("http://", "https://", "/")):
            image = "/uploads/showcase/" + image
        stories.append(dict(story, image_display_url=image))
    return stories


def group_count():
    """Number of groups, for "И n други групи" after the top 10."""
    return _cached("group_count", lambda: len(tk.get_action("group_list")({}, {})))


@tk.chained_helper
def build_nav_main(next_helper, *args):
    """No main menu tab for the data stories (ckanext-showcase adds one): the
    home page shows them, and the menu has the calendar instead."""
    return next_helper(*[item for item in args if item[0] != "showcase_blueprint.index"])


def get_helpers():
    return {
        "sofia_plugin_loaded": plugins.plugin_loaded,
        "sofia_data_stories": data_stories,
        "build_nav_main": build_nav_main,
        "sofia_home_section_labels": section_labels,
        "sofia_newest_datasets": newest_datasets,
        "sofia_popular_datasets": popular_datasets,
        "sofia_recently_updated_datasets": recently_updated_datasets,
        "sofia_home_sections": home_sections,
        "sofia_home_available_sections": available_sections,
        "sofia_dataset_counts": dataset_counts,
        "sofia_group_count": group_count,
    }
