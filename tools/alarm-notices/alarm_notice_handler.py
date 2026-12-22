import logging
import os
from unicodedata import normalize

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from notice import Notice
from read_alarm import read_alarm
from read_budget import read_budget
from render_html import render_html
from render_text import render_text

_SUBJECT_LIMIT = 99
_CLIENT = Config(connect_timeout=2, read_timeout=3, retries={"total_max_attempts": 1})


def _ascii(text: str) -> str:
    return normalize("NFKD", text).encode("ascii", "ignore").decode()


def _send_email(subject: str, html: str, text: str) -> None:
    boto3.client("sesv2", config=_CLIENT).send_email(
        FromEmailAddress=os.environ["ALARM_SENDER"],
        Destination={"ToAddresses": [os.environ["ALARM_RECIPIENT"]]},
        Content={
            "Simple": {
                "Subject": {"Data": subject, "Charset": "UTF-8"},
                "Body": {
                    "Html": {"Data": html, "Charset": "UTF-8"},
                    "Text": {"Data": text, "Charset": "UTF-8"},
                },
            }
        },
    )


def _read(event: dict[str, object]) -> Notice:
    match event:
        case {"Records": [{"Sns": {"Message": str(message), "Timestamp": str(timestamp)}}]}:
            return read_budget(message, timestamp)
        case _:
            return read_alarm(event, os.environ["AWS_REGION"], os.environ["ALARM_ENVIRONMENT"])


def handler(event: dict[str, object], _: object) -> None:
    notice = _read(event)
    context = {
        "system": os.environ["ALARM_SYSTEM"],
    }
    subject = f"{context['system']}: {notice.title}"
    text = render_text(notice, context)
    try:
        _send_email(subject, render_html(notice, context), text)
    except (BotoCoreError, ClientError):
        logging.exception("Email delivery failed, publishing the plain notice")
        boto3.client("sns", config=_CLIENT).publish(
            TopicArn=os.environ["ALARM_TOPIC"], Subject=_ascii(subject)[:_SUBJECT_LIMIT], Message=text
        )
