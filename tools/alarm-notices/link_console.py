from datetime import UTC, datetime, timedelta
from re import Match, sub
from urllib.parse import quote

_BEFORE_ALARM = timedelta(hours=1)
_AFTER_ALARM = timedelta(minutes=10)
_LOG_QUERY = (
    "fields @timestamp, @message"
    " | filter @message not like /^(START|END|REPORT|INIT_START)/"
    " | sort @timestamp desc | limit 1000"
)


def link_alarm(region: str, alarm: str) -> str:
    return _link(region, f"alarmsV2:alarm/{quote(alarm, safe='')}")


def link_logs(region: str, log_group: str, moment: datetime) -> str:
    search = (
        f"~(end~'{_instant(moment + _AFTER_ALARM)}~start~'{_instant(moment - _BEFORE_ALARM)}"
        f"~timeType~'ABSOLUTE~tz~'LOCAL~editorString~'{_encode(_LOG_QUERY)}"
        f"~source~(~'{_encode(log_group)}))"
    )
    return _link(region, f"logsV2:logs-insights$3FqueryDetail$3D{search}")


def _link(region: str, page: str) -> str:
    return f"https://{region}.console.aws.amazon.com/cloudwatch/home?region={region}#{page}"


def _instant(moment: datetime) -> str:
    return _encode(f"{moment.astimezone(UTC):%Y-%m-%dT%H:%M:%S}.000Z")


def _encode(text: str) -> str:
    return sub(r"[^A-Za-z0-9_.-]", _escape, text)


def _escape(symbol: Match[str]) -> str:
    return f"*{ord(symbol.group()):02x}"
