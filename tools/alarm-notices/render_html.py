from collections.abc import Mapping
from html import escape
from pathlib import Path
from string import Template

from notice import Notice

_TEMPLATE = Template((Path(__file__).parent / "alarm_notice.html").read_text(encoding="utf-8"))
_RESPONSES = {
    "media": ("#F5C400", "Atiéndelo esta semana"),
    "alta": ("#F2700D", "Atiéndelo hoy"),
    "crítica": ("#D92D20", "Atiéndelo ahora"),
}


def _sentence(text: str) -> str:
    return text[:1].upper() + text[1:]


def render_html(notice: Notice, context: Mapping[str, str]) -> str:
    accent, response = _RESPONSES[notice.urgency]
    values = {
        "environment": notice.environment,
        "accent": accent,
        "response": response,
        "urgency": notice.urgency,
        "title": notice.title,
        "happened": _sentence(notice.happened),
        "action": _sentence(notice.action),
        "moment": notice.local_time,
        "reference": notice.reference,
        "review_url": notice.review_url,
        "details_label": notice.details_label,
        "details_url": notice.details_url,
        **context,
    }
    return _TEMPLATE.substitute({name: escape(value) for name, value in values.items()})
