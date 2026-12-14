"""Localize fixed server templates before inserting any request or account data."""
import re

from ..core.i18n import current_locale, tr


def language_links() -> str:
    return (
        '<nav aria-label="Language" style="text-align:right;margin:0 auto 12px;max-width:1100px">'
        '<a style="color:#93c5fd" lang="zh-TW" href="?lang=zh-TW">繁體中文</a> · '
        '<a style="color:#93c5fd" lang="en-US" href="?lang=en-US">English</a></nav>'
    )


def render_static(template: str) -> str:
    """For the simulator and admin pages, which embed static JS and CSS."""
    def substitute(match: re.Match) -> str:
        key = match[1]
        if key == "language":
            return current_locale()
        if key == "switcher":
            return language_links()
        return tr("web." + key)

    return re.sub(r"\[\[(\w+)\]\]", substitute, template)
