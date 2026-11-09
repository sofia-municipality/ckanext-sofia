"""News in the "Актуално" section (TS 2.2-A, 2.2-B).

News are ckanext-pages blog posts with a category (Новина, Анализ, Доклад,
Съобщение), added to the pages schema through IPagesSchema and chosen in the
post's form. The home page section "news" shows the latest posts.
"""
import ckan.plugins.toolkit as tk

CATEGORIES = ("news", "analysis", "report", "announcement")


def category_label(category):
    return {
        "news": tk._("News category: news"),
        "analysis": tk._("News category: analysis"),
        "report": tk._("News category: report"),
        "announcement": tk._("News category: announcement"),
    }.get(category, category or "")


def update_pages_schema(schema):
    ignore_missing = tk.get_validator("ignore_missing")
    unicode_safe = tk.get_validator("unicode_safe")
    one_of = tk.get_validator("OneOf")
    schema["category"] = [ignore_missing, unicode_safe, one_of(("",) + CATEGORIES)]
    return schema


def latest_news(limit=4):
    """The latest public blog posts, newest first."""
    try:
        posts = tk.get_action("ckanext_pages_list")(
            {}, {"order_publish_date": True, "private": False, "page_type": "blog"})
    except (KeyError, tk.ObjectNotFound):
        return []
    return posts[:limit]


def get_helpers():
    return {
        "sofia_news_categories": lambda: [(c, category_label(c)) for c in CATEGORIES],
        "sofia_news_category_label": category_label,
        "sofia_latest_news": latest_news,
    }
