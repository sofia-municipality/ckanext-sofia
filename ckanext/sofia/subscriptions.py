"""Email subscriptions to a group, organisation, tag or access level (TS 2.2-B).

Registered users subscribe from the dataset search (with a group,
organisation, tag or access level filter) or from a group or organisation
page. When a public dataset matching a subscription is created or changed, a
background job emails the subscriber. A subscriber gets at most one email
per dataset in NOTIFY_INTERVAL seconds, so bursts of automatic updates (e.g.
XLoader updating resources) do not flood them.

Table sofia_subscription: created by the plugin's migration (ckan db upgrade).
Users manage their subscriptions at /user/subscriptions.
"""
import datetime
import logging
import uuid

from flask import Blueprint
from sqlalchemy import Column, DateTime, ForeignKey, UnicodeText

import ckan.plugins.toolkit as tk
from ckan import authz, model

from ckanext.sofia import access

log = logging.getLogger(__name__)

FILTER_TYPES = ("groups", "organization", "tags", access.FIELD)
NOTIFY_INTERVAL = 6 * 60 * 60


class Subscription(tk.BaseModel):
    __tablename__ = "sofia_subscription"

    id = Column(UnicodeText, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(UnicodeText, ForeignKey("user.id", ondelete="CASCADE"), nullable=False)
    filter_type = Column(UnicodeText, nullable=False)
    filter_value = Column(UnicodeText, nullable=False)
    created = Column(DateTime, nullable=False, default=datetime.datetime.utcnow)

    def as_dict(self):
        return {"id": self.id, "user_id": self.user_id,
                "filter_type": self.filter_type, "filter_value": self.filter_value,
                "created": self.created.isoformat()}


# --- labels ------------------------------------------------------------------

def filter_type_label(filter_type):
    return {
        "groups": tk._("Group"),
        "organization": tk._("Organization"),
        "tags": tk._("Tag"),
        access.FIELD: tk._("Access level"),
    }.get(filter_type, filter_type)


def filter_value_label(filter_type, value):
    if filter_type == access.FIELD:
        return access.level_label(value)
    if filter_type in ("groups", "organization"):
        group = model.Group.get(value)
        return group.display_name if group else value
    return value


# --- actions and auth ----------------------------------------------------------

def _user(context):
    user = model.User.get(context.get("user") or "")
    if not user:
        raise tk.NotAuthorized(tk._("You must be logged in to subscribe."))
    return user


def _validate_filter(data_dict):
    filter_type = data_dict.get("filter_type")
    value = (data_dict.get("filter_value") or "").strip()
    errors = {}
    if filter_type not in FILTER_TYPES:
        errors["filter_type"] = [tk._("Unknown subscription type")]
    elif not value:
        errors["filter_value"] = [tk._("Missing value")]
    elif filter_type == access.FIELD and value not in access.LEVELS:
        errors["filter_value"] = [tk._("Unknown access level")]
    elif filter_type in ("groups", "organization"):
        group = model.Group.get(value)
        if not group or group.state != "active" or (
                group.is_organization != (filter_type == "organization")):
            errors["filter_value"] = [tk._("Not found")]
        else:
            value = group.name
    if errors:
        raise tk.ValidationError(errors)
    return filter_type, value


def subscription_create(context, data_dict):
    """Subscribe the current user to datasets matching a filter."""
    tk.check_access("sofia_subscription_create", context, data_dict)
    user = _user(context)
    filter_type, value = _validate_filter(data_dict)
    existing = model.Session.query(Subscription).filter_by(
        user_id=user.id, filter_type=filter_type, filter_value=value).first()
    if existing:
        return existing.as_dict()
    sub = Subscription(user_id=user.id, filter_type=filter_type, filter_value=value)
    model.Session.add(sub)
    model.Session.commit()
    return sub.as_dict()


def subscription_delete(context, data_dict):
    tk.check_access("sofia_subscription_delete", context, data_dict)
    sub = model.Session.get(Subscription, data_dict.get("id"))
    if not sub:
        raise tk.ObjectNotFound(tk._("Subscription not found"))
    model.Session.delete(sub)
    model.Session.commit()


@tk.side_effect_free
def subscription_list(context, data_dict):
    """The current user's subscriptions (sysadmins: anyone's, with user_id)."""
    tk.check_access("sofia_subscription_list", context, data_dict)
    user = _user(context)
    user_id = data_dict.get("user_id") if authz.is_sysadmin(user.name) else None
    query = model.Session.query(Subscription).filter_by(user_id=user_id or user.id)
    return [s.as_dict() for s in query.order_by(Subscription.created)]


def subscription_create_auth(context, data_dict):
    return {"success": bool(context.get("user"))}


def subscription_list_auth(context, data_dict):
    return {"success": bool(context.get("user"))}


def subscription_delete_auth(context, data_dict):
    user = model.User.get(context.get("user") or "")
    sub = model.Session.get(Subscription, data_dict.get("id")) if user else None
    if user and (authz.is_sysadmin(user.name) or (sub and sub.user_id == user.id)):
        return {"success": True}
    return {"success": False, "msg": tk._("Not authorized to delete this subscription")}


def get_actions():
    return {
        "sofia_subscription_create": subscription_create,
        "sofia_subscription_delete": subscription_delete,
        "sofia_subscription_list": subscription_list,
    }


def get_auth_functions():
    return {
        "sofia_subscription_create": subscription_create_auth,
        "sofia_subscription_delete": subscription_delete_auth,
        "sofia_subscription_list": subscription_list_auth,
    }


# --- notifying the subscribers -------------------------------------------------

def _dataset_filters(pkg_dict):
    filters = [("organization", (pkg_dict.get("organization") or {}).get("name")),
               (access.FIELD, access.access_level(pkg_dict))]
    filters += [("groups", g.get("name")) for g in pkg_dict.get("groups") or []]
    filters += [("tags", t.get("name")) for t in pkg_dict.get("tags") or []]
    return [(t, v) for t, v in filters if v]


def _recently_notified(user_id, package_id):
    """True when the user was emailed about the dataset in NOTIFY_INTERVAL."""
    try:
        from ckan.lib.redis import connect_to_redis
        key = "sofia:subscription-notified:%s:%s" % (user_id, package_id)
        return not connect_to_redis().set(key, "1", nx=True, ex=NOTIFY_INTERVAL)
    except Exception:  # Redis down: send rather than lose the notification
        log.warning("Could not reach Redis for subscription throttling", exc_info=True)
        return False


def email_texts(created):
    """The email texts, translated in the current request.

    Background jobs run without a request, so CKAN cannot pick a language
    for them: the job gets the texts already translated.
    """
    return {
        "subject": tk._("New dataset: {}") if created else tk._("Dataset changed: {}"),
        "body": tk._(
            "The dataset \"{title}\" matches your subscription to {type} \"{value}\".\n\n"
            "{url}\n\nManage your subscriptions: {manage_url}"),
        "types": {t: filter_type_label(t).lower() for t in FILTER_TYPES},
        "levels": {level: access.level_label(level) for level in access.LEVELS},
    }


def notify_subscribers(package_id, texts, actor_id=None):
    """Background job: email the subscribers matching a dataset."""
    from ckan.lib import mailer
    try:
        pkg = tk.get_action("package_show")({"ignore_auth": True}, {"id": package_id})
    except tk.ObjectNotFound:
        return
    if pkg.get("private") or pkg.get("state") != "active":
        return
    filters = _dataset_filters(pkg)
    matches = {}
    for filter_type, value in filters:
        for sub in model.Session.query(Subscription).filter_by(
                filter_type=filter_type, filter_value=value):
            matches.setdefault(sub.user_id, (filter_type, value))
    site_url = tk.config.get("ckan.site_url", "").rstrip("/")
    url = site_url + "/dataset/" + pkg["name"]
    manage_url = site_url + "/user/subscriptions"
    title = pkg.get("title") or pkg["name"]
    sent = 0
    for user_id, (filter_type, value) in matches.items():
        if user_id == actor_id:
            continue
        user = model.User.get(user_id)
        if not user or user.state != "active" or not user.email:
            continue
        if _recently_notified(user_id, pkg["id"]):
            continue
        if filter_type == access.FIELD:
            value_label = texts["levels"].get(value, value)
        else:
            value_label = filter_value_label(filter_type, value)
        body = texts["body"].format(
            title=title, type=texts["types"].get(filter_type, filter_type),
            value=value_label, url=url, manage_url=manage_url)
        try:
            mailer.mail_user(user, texts["subject"].format(title), body)
            sent += 1
        except mailer.MailerException as e:
            log.error("Could not email subscriber %s: %s", user.name, e)
    log.info("Dataset %s: %d subscriber emails", pkg["name"], sent)


def dataset_changed(context, pkg_dict, created):
    if pkg_dict.get("private"):
        return
    actor = model.User.get(context.get("user") or "")
    tk.enqueue_job(notify_subscribers,
                   [pkg_dict.get("id"), email_texts(created), actor.id if actor else None],
                   title="Subscriptions: " + (pkg_dict.get("name") or ""))


# --- pages ---------------------------------------------------------------------

blueprint = Blueprint("sofia_subscriptions", __name__)


def _context():
    return {"user": tk.current_user.name if not tk.current_user.is_anonymous else None}


def subscribe():
    came_from = tk.request.form.get("came_from") or tk.h.url_for("dataset.search")
    if not came_from.startswith("/"):
        came_from = tk.h.url_for("dataset.search")
    if tk.current_user.is_anonymous:
        tk.h.flash_error(tk._("You must be logged in to subscribe."))
        return tk.redirect_to("user.login", came_from=came_from)
    try:
        tk.get_action("sofia_subscription_create")(_context(), {
            "filter_type": tk.request.form.get("filter_type"),
            "filter_value": tk.request.form.get("filter_value")})
        tk.h.flash_success(tk._(
            "Subscribed. You will get an email when a matching dataset is published or changed."))
    except tk.ValidationError as e:
        tk.h.flash_error(tk._("Could not subscribe: {}").format(e.error_summary))
    return tk.h.redirect_to(came_from)


def unsubscribe(id):
    try:
        tk.get_action("sofia_subscription_delete")(_context(), {"id": id})
        tk.h.flash_success(tk._("Subscription removed."))
    except (tk.NotAuthorized, tk.ObjectNotFound):
        tk.h.flash_error(tk._("Subscription not found"))
    return tk.redirect_to("sofia_subscriptions.manage")


def manage():
    if tk.current_user.is_anonymous:
        return tk.redirect_to("user.login", came_from=tk.h.url_for("sofia_subscriptions.manage"))
    subs = tk.get_action("sofia_subscription_list")(_context(), {})
    for sub in subs:
        sub["type_label"] = filter_type_label(sub["filter_type"])
        sub["value_label"] = filter_value_label(sub["filter_type"], sub["filter_value"])
    return tk.render("sofia/subscriptions.html", {"subscriptions": subs})


blueprint.add_url_rule("/subscriptions/subscribe", view_func=subscribe, methods=["POST"])
blueprint.add_url_rule("/subscriptions/<id>/delete", view_func=unsubscribe, methods=["POST"])
blueprint.add_url_rule("/user/subscriptions", view_func=manage)


def get_blueprints():
    return [blueprint]


# --- templates -------------------------------------------------------------------

def search_subscription_options():
    """Filters of the current dataset search a user can subscribe to."""
    options = []
    for filter_type in FILTER_TYPES:
        for value in tk.request.args.getlist(filter_type):
            options.append({"filter_type": filter_type, "filter_value": value,
                            "label": filter_value_label(filter_type, value)})
    return options


def user_subscription(filter_type, value):
    """The current user's subscription to a filter, or None."""
    if tk.current_user.is_anonymous:
        return None
    sub = model.Session.query(Subscription).filter_by(
        user_id=tk.current_user.id, filter_type=filter_type, filter_value=value).first()
    return sub.as_dict() if sub else None


def get_helpers():
    return {
        "sofia_search_subscription_options": search_subscription_options,
        "sofia_user_subscription": user_subscription,
    }
