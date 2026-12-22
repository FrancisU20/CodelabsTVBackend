from collections.abc import Mapping

from notice import Notice


def render_text(notice: Notice, context: Mapping[str, str]) -> str:
    return "\n".join(
        (
            notice.title,
            f"{context['system']}, {notice.environment}",
            "",
            f"Qué pasó: {notice.happened}",
            f"Cuándo: {notice.local_time}, hora de Ecuador",
            f"Qué hacer: {notice.action}",
            f"Urgencia: {notice.urgency}",
            "",
            f"Revisar en AWS: {notice.review_url}",
            f"Referencia: {notice.reference}",
        )
    )
