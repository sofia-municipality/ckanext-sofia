"""Help page, /help: questions and answers in accordions, by topic.

The content is kept in the database (system_info) as JSON; until a sysadmin
edits it at /help/edit, help_default.SECTIONS is shown. Answers are Markdown.
The "Заявете данни" links lead to the item "request-data"
(/help#request-data), unless ckanext.sofia.data_request_url is set.
"""
import copy
import json
import re
import uuid

from flask import Blueprint

import ckan.plugins.toolkit as tk
from ckan import model

from ckanext.sofia import help_default

blueprint = Blueprint("sofia_help", __name__)

CONTENT_KEY = "ckanext.sofia.help_content"
MAX_TEXT = 20000
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


def sections():
    """The help content: a list of {id, title, items: [{id, question, answer}]}."""
    stored = model.get_system_info(CONTENT_KEY)
    if stored:
        try:
            return json.loads(stored)
        except ValueError:
            pass
    return copy.deepcopy(help_default.SECTIONS)


_LATIN = dict(zip("абвгдежзийклмнопрстуфхцчшщъьюя",
                  ["a", "b", "v", "g", "d", "e", "zh", "z", "i", "y", "k", "l", "m", "n", "o", "p", "r",
                   "s", "t", "u", "f", "h", "ts", "ch", "sh", "sht", "a", "y", "yu", "ya"]))


def _new_id(text):
    """An address for a new topic or question, from its text (Latin letters)."""
    latin = "".join(_LATIN.get(ch, ch) for ch in (text or "").lower())
    slug = re.sub(r"[^a-z0-9]+", "-", latin).strip("-")[:40].strip("-")
    return slug or uuid.uuid4().hex[:8]


def clean(data):
    """Validated content from the edit form's JSON; tk.Invalid if it is not usable."""
    if not isinstance(data, list):
        raise tk.Invalid(tk._("The help content is not a list of sections."))
    seen, result = set(), []

    def unique(value, text):
        if not (isinstance(value, str) and _ID.match(value)):
            value = _new_id(text)
        base, n = value, 2
        while value in seen:
            value, n = "%s-%d" % (base, n), n + 1
        seen.add(value)
        return value

    for section in data:
        if not isinstance(section, dict):
            continue
        title = str(section.get("title") or "").strip()[:200]
        items = []
        for item in section.get("items") or []:
            if not isinstance(item, dict):
                continue
            question = str(item.get("question") or "").strip()[:500]
            answer = str(item.get("answer") or "").strip()[:MAX_TEXT]
            if question:
                items.append({"id": unique(item.get("id"), question), "question": question, "answer": answer})
        if title or items:
            result.append({"id": unique(section.get("id"), title),
                           "title": title or tk._("Other questions"), "items": items})
    return result


def _require_sysadmin():
    if not tk.current_user.is_authenticated or not tk.current_user.sysadmin:
        tk.abort(403, tk._("Only system administrators can do this."))


def index():
    return tk.render("sofia/help.html", {"sections": sections()})


def edit():
    _require_sysadmin()
    if tk.request.method == "POST":
        if tk.request.form.get("reset"):
            model.delete_system_info(CONTENT_KEY)
            tk.h.flash_success(tk._("The help page shows the default content again."))
            return tk.redirect_to("sofia_help.index")
        try:
            content = clean(json.loads(tk.request.form.get("content") or "null"))
        except (ValueError, tk.Invalid) as e:
            tk.h.flash_error(tk._("The help page was not saved: {}").format(getattr(e, "error", e)))
            return tk.redirect_to("sofia_help.edit")
        model.set_system_info(CONTENT_KEY, json.dumps(content, ensure_ascii=False))
        tk.h.flash_success(tk._("The help page is saved."))
        return tk.redirect_to("sofia_help.index")
    return tk.render("sofia/help_edit.html", {
        "sections": sections(),
        "customised": bool(model.get_system_info(CONTENT_KEY)),
    })


blueprint.add_url_rule("/help", view_func=index)
blueprint.add_url_rule("/help/edit", view_func=edit, methods=["GET", "POST"])


def get_blueprints():
    return [blueprint]
