"""Email notifications to the administrators (TS 2.1 "Важно").

System administrators get an email when a dataset is created or changed and
when a user registers, so they can check new content (e.g. for GDPR) and
users. The emails are sent by a background job (the CKAN jobs worker), so
the request does not wait for the mail server.

Changes made by sysadmins themselves are not reported; these include
automatic ones such as XLoader updating resources with its sysadmin token.

Options:
- ckanext.sofia.notify_admins (default true): turn the emails off
- ckanext.sofia.notify_admins.emails: addresses to send to instead of the
  sysadmins' own (separated by spaces)
"""
import logging

import ckan.plugins.toolkit as tk
from ckan import authz, model

log = logging.getLogger(__name__)

ENABLED_OPTION = "ckanext.sofia.notify_admins"
EMAILS_OPTION = "ckanext.sofia.notify_admins.emails"


def enabled():
    return tk.asbool(tk.config.get(ENABLED_OPTION, True))


def recipients():
    """(name, email) pairs to notify."""
    configured = tk.aslist(tk.config.get(EMAILS_OPTION))
    if configured:
        return [(email, email) for email in configured]
    sysadmins = model.Session.query(model.User).filter(
        model.User.sysadmin == True,  # noqa: E712
        model.User.state == "active")
    return [(user.display_name, user.email) for user in sysadmins if user.email]


def send_to_admins(subject, body):
    """Background job: email the administrators."""
    from ckan.lib import mailer
    for name, email in recipients():
        try:
            mailer.mail_recipient(name, email, subject, body)
        except mailer.MailerException as e:
            log.error("Could not email %s: %s", email, e)


def _actor(context):
    return context.get("user") or ""


def _notify(subject, body):
    if not enabled():
        return
    tk.enqueue_job(send_to_admins, [subject, body], title=subject)


def _site_url(path):
    return tk.config.get("ckan.site_url", "").rstrip("/") + path


def dataset_changed(context, pkg_dict, created):
    actor = _actor(context)
    if not actor or authz.is_sysadmin(actor):
        return
    if pkg_dict.get("state", "active") != "active" and not created:
        return
    title = pkg_dict.get("title") or pkg_dict.get("name")
    url = _site_url("/dataset/" + pkg_dict.get("name", pkg_dict.get("id", "")))
    if created:
        subject = tk._("New dataset: {}").format(title)
        body = tk._("{user} created the dataset \"{title}\".\n\n{url}").format(
            user=actor, title=title, url=url)
    else:
        subject = tk._("Dataset changed: {}").format(title)
        body = tk._("{user} changed the dataset \"{title}\".\n\n{url}").format(
            user=actor, title=title, url=url)
    _notify(subject, body)


def after_dataset_create(context, pkg_dict):
    dataset_changed(context, pkg_dict, created=True)


def after_dataset_update(context, pkg_dict):
    dataset_changed(context, pkg_dict, created=False)


@tk.chained_action
def user_create(original_action, context, data_dict):
    user = original_action(context, data_dict)
    actor = _actor(context)
    # Users created by sysadmins (e.g. in the admin pages) are not reported
    if not (actor and authz.is_sysadmin(actor)):
        name = user.get("name")
        subject = tk._("New user: {}").format(name)
        body = tk._("The user {name} ({fullname}) registered.\n\n{url}").format(
            name=name, fullname=user.get("fullname") or "-",
            url=_site_url("/user/" + name))
        _notify(subject, body)
    return user


def get_actions():
    return {"user_create": user_create}
