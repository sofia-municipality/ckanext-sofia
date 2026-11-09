"""Search datasets by the type of their organisation (TS 2.2-B).

The organisation field org_type (Публична, Частна, Физическо лице) is
indexed with each dataset as ``organization_type`` and offered as a search
filter. When an organisation changes, its datasets are re-indexed in a
background job.
"""
import logging

import ckan.plugins.toolkit as tk
from ckan import model

log = logging.getLogger(__name__)

ORG_FIELD = "org_type"
INDEX_FIELD = "organization_type"


def type_label(value):
    return {
        "public": tk._("Public organisation"),
        "private": tk._("Private organisation"),
        "individual": tk._("Individual"),
    }.get(value, value)


def before_dataset_index(pkg_dict):
    org = model.Group.get(pkg_dict.get("owner_org")) if pkg_dict.get("owner_org") else None
    value = org.extras.get(ORG_FIELD) if org else None
    if value:
        pkg_dict[INDEX_FIELD] = value
    return pkg_dict


def label_facet_items(search_results):
    facet = (search_results.get("search_facets") or {}).get(INDEX_FIELD)
    if facet:
        for item in facet.get("items", []):
            item["display_name"] = type_label(item["name"])
    return search_results


def reindex_organization_datasets(org_id):
    """Background job: index the datasets of an organisation again."""
    from ckan.lib import search
    ids = [row[0] for row in model.Session.query(model.Package.id).filter(
        model.Package.owner_org == org_id, model.Package.state != "deleted")]
    for package_id in ids:
        search.rebuild(package_id, defer_commit=True)
    search.commit()
    log.info("Re-indexed %d datasets of organisation %s", len(ids), org_id)


def organization_changed(entity):
    if getattr(entity, "is_organization", False):
        tk.enqueue_job(reindex_organization_datasets, [entity.id],
                       title="Re-index datasets of organisation " + entity.name)
