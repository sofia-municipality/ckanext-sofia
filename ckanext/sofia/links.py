"""Links from the portal to Call Sofia (TS 2.2-B).

Reports of problems with a dataset go to the Call Sofia contact centre,
requests for missing data to the help page (help_page.py); no separate data
request module (ckanext-datarequests) is needed.
"""
from urllib.parse import urlencode

import ckan.plugins.toolkit as tk

from ckanext.sofia import request_link

DATA_REQUEST_URL_OPTION = "ckanext.sofia.data_request_url"
REPORT_ISSUE_URL_OPTION = "ckanext.sofia.report_issue_url"
# Name of a query parameter of the report form that takes the page address,
# if Call Sofia supports one; without it the address is not passed
REPORT_ISSUE_PARAM_OPTION = "ckanext.sofia.report_issue_url_param"


def data_request_url():
    """Where to ask for a dataset that the portal does not have: the help
    page's section about data requests, unless configured otherwise."""
    return tk.config.get(DATA_REQUEST_URL_OPTION) or tk.url_for("sofia_help.index", _anchor="request-data")


def report_issue_url(page_url=None):
    """Where to report a problem with a dataset or resource."""
    url = tk.config.get(REPORT_ISSUE_URL_OPTION) or request_link.call_sofia_url()
    param = tk.config.get(REPORT_ISSUE_PARAM_OPTION)
    if param and page_url:
        url += ("&" if "?" in url else "?") + urlencode({param: page_url})
    return url


def get_helpers():
    return {
        "sofia_data_request_url": data_request_url,
        "sofia_report_issue_url": report_issue_url,
    }
