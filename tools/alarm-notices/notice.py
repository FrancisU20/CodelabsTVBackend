from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

_ECUADOR = timezone(timedelta(hours=-5))


@dataclass(frozen=True)
class Notice:
    environment: str
    title: str
    happened: str
    action: str
    urgency: str
    moment: datetime
    reference: str
    review_url: str
    details_label: str
    details_url: str

    @property
    def local_time(self) -> str:
        return f"{self.moment.astimezone(_ECUADOR):%d/%m/%Y, %H:%M}"
