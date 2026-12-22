from datetime import datetime

from link_console import link_alarm, link_logs
from notice import Notice


def read_alarm(event: dict[str, object], region: str, environment: str) -> Notice:
    match event:
        case {
            "alarmData": {
                "alarmName": str(alarm),
                "state": {"timestamp": str(timestamp)},
                "configuration": {"description": str(description)},
            }
        }:
            title, *details = description.splitlines()
            happened, action, urgency, log_group = (
                detail.partition(": ")[2] for detail in details
            )
            moment = datetime.fromisoformat(timestamp)
            return Notice(
                environment=environment,
                title=title,
                happened=happened,
                action=action,
                urgency=urgency,
                moment=moment,
                reference=alarm,
                review_url=link_alarm(region, alarm),
                details_label="Ver registros",
                details_url=link_logs(region, log_group, moment),
            )
        case _:
            raise ValueError("Unexpected alarm event")
