import ckan.plugins as plugins
import ckan.plugins.toolkit as toolkit
from ckan.lib import datapreview
from ckan.lib.helpers import url_for
from ckan.lib.plugins import DefaultTranslation
from ckanext.sofia.logic import action, auth

try:
    from ckanext.pages.interfaces import IPagesSchema
except ImportError:  # ckanext-pages is not installed
    IPagesSchema = None
from ckanext.sofia import access, datatables, geojson, help_page, home, links, metrics, news, notify, orgtype, reports, request_link, restricted, subscriptions, views

# Declares the ckanext.sofia.* options (config_declaration.yaml)
@toolkit.blanket.config_declarations
class SofiaPlugin(plugins.SingletonPlugin, DefaultTranslation):
    plugins.implements(plugins.ITranslation)
    plugins.implements(plugins.IConfigurer)
    plugins.implements(plugins.ITemplateHelpers)
    plugins.implements(plugins.IActions)
    plugins.implements(plugins.IAuthFunctions)
    plugins.implements(plugins.IBlueprint)
    plugins.implements(plugins.IResourceController, inherit=True)
    plugins.implements(plugins.IFacets, inherit=True)
    plugins.implements(plugins.IPackageController, inherit=True)
    plugins.implements(plugins.IMiddleware, inherit=True)
    plugins.implements(plugins.IOrganizationController, inherit=True)
    if IPagesSchema:
        plugins.implements(IPagesSchema, inherit=True)

    # IPagesSchema: category of news posts
    def update_pages_schema(self, schema):
        return news.update_pages_schema(schema)

    # IFacets
    def dataset_facets(self, facets_dict, package_type):
        facets_dict[access.FIELD] = toolkit._('Access level')
        facets_dict[orgtype.INDEX_FIELD] = toolkit._('Organisation type')
        return facets_dict

    def organization_facets(self, facets_dict, organization_type, package_type):
        return self.dataset_facets(facets_dict, package_type)

    def group_facets(self, facets_dict, group_type, package_type):
        return self.dataset_facets(facets_dict, package_type)

    # IPackageController
    def before_dataset_index(self, pkg_dict):
        # Datasets created before the schema have no access level: index them
        # as open, so they are counted and found with the filter
        pkg_dict[access.FIELD] = access.access_level(pkg_dict)
        pkg_dict[access.SORT_FIELD] = access.sort_value(pkg_dict[access.FIELD])
        return orgtype.before_dataset_index(pkg_dict)

    def after_dataset_create(self, context, pkg_dict):
        notify.after_dataset_create(context, pkg_dict)
        subscriptions.dataset_changed(context, pkg_dict, created=True)

    def after_dataset_update(self, context, pkg_dict):
        notify.after_dataset_update(context, pkg_dict)
        subscriptions.dataset_changed(context, pkg_dict, created=False)

    def after_dataset_show(self, context, pkg_dict):
        return restricted.after_dataset_show(context, pkg_dict)

    def before_dataset_search(self, search_params):
        return restricted.before_dataset_search(search_params)

    def after_dataset_search(self, search_results, search_params):
        search_results = restricted.after_dataset_search(search_results, search_params)
        search_results = access.label_facet_items(search_results)
        return orgtype.label_facet_items(search_results)

    # IOrganizationController (its edit() is also IPackageController's)
    def edit(self, entity):
        # An organisation's type is indexed with its datasets
        orgtype.organization_changed(entity)

    # IMiddleware
    def make_middleware(self, app, config):
        # Called for the Flask app: downloads, proxy and dumps of restricted data
        if hasattr(app, 'before_request'):
            app.before_request(restricted.block_restricted_routes)
        return app

    # IActions
    def get_actions(self):
        actions = action.get_actions()
        actions.update(restricted.get_actions())
        actions.update(notify.get_actions())
        actions.update(subscriptions.get_actions())
        return actions

    # IAuthFunctions
    def get_auth_functions(self):
        functions = auth.get_auth_functions()
        functions.update(restricted.get_auth_functions())
        functions.update(subscriptions.get_auth_functions())
        return functions

    # IBlueprint
    def get_blueprint(self):
        return (views.get_blueprints()
                + subscriptions.get_blueprints() + reports.get_blueprints()
                + metrics.get_blueprints() + help_page.get_blueprints())

    # IConfigurer
    def update_config_schema(self, schema):
        return home.update_config_schema(schema)

    def update_config(self, config_):
        toolkit.add_template_directory(config_, 'templates')
        toolkit.add_public_directory(config_, 'public')
        toolkit.add_resource('assets', 'sofia')
        geojson.patch_geojson_view()
        datatables.patch_datatables_search()

    # IResourceController
    def after_resource_update(self, context, resource):
        # CKAN adds default views on update only when the format changes, but
        # a new file can make a resource GeoJSON with the same format
        default_views = toolkit.aslist(
            toolkit.config.get('ckan.views.default_views'))
        if geojson.VIEW_TYPE in default_views:
            datapreview.add_views_to_resource(
                {'user': context.get('user'), 'ignore_auth': True},
                resource, view_types=[geojson.VIEW_TYPE])

    # ITemplateHelpers
    def get_helpers(self):
        helpers = dict(access.get_helpers())
        helpers.update(request_link.get_helpers())
        helpers.update(links.get_helpers())
        helpers.update(home.get_helpers())
        helpers.update(subscriptions.get_helpers())
        helpers.update(news.get_helpers())
        helpers.update({
            'popular_datasets': self.popular_datasets,
            'newest_datasets': self.newest_datasets,
            'recently_updated_datasets': self.recently_updated_datasets,
            'groups': self.groups
        })
        # A chained helper needs the helper it extends: CKAN won't start
        # when datatables_view isn't loaded (e.g. in the tests)
        if plugins.plugin_loaded('datatables_view'):
            helpers['datatablesview_get_language_file_path'] = \
                datatables.datatablesview_get_language_file_path
        return helpers

    def groups(self):
        """Return a list of popular datasets"""
        groups = toolkit.get_action('group_list')(
            data_dict={'sort': 'package_count desc', 'all_fields': True})
        groups = groups[:10]
        return groups
    def popular_datasets(self):
        """Return a list of popular datasets"""
        data_dict = {
            'rows': 5,
            'sort': 'views_recent desc'
        }
        try:
            result = toolkit.get_action('package_search')({}, data_dict)
            return result.get('results', [])
        except Exception:
            return []

    def newest_datasets(self):
        """Return a list of newest datasets"""
        data_dict = {
            'rows': 5,
            'sort': 'metadata_created desc'
        }
        try:
            result = toolkit.get_action('package_search')({}, data_dict)
            return result.get('results', [])
        except Exception:
            return []

    def recently_updated_datasets(self):
        """Return a list of recently updated datasets"""
        data_dict = {
            'rows': 5,
            'sort': 'metadata_modified desc'
        }
        try:
            result = toolkit.get_action('package_search')({}, data_dict)
            return result.get('results', [])
        except Exception:
            return []
