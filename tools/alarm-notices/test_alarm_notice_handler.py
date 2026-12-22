import logging
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

HANDLER_FOLDER = Path(__file__).parent
HANDLER_MODULES = (
    "alarm_notice_handler",
    "link_console",
    "notice",
    "read_alarm",
    "read_budget",
    "render_html",
    "render_text",
)
DESCRIPTION = "Falló un envío\nQué pasó: algo <raro>.\nQué hacer: revisa.\nUrgencia: crítica\nRegistros: /aws/lambda/sample"
ENVIRONMENT = {
    "ALARM_SYSTEM": "Facturación",
    "ALARM_ENVIRONMENT": "Producción",
    "ALARM_SENDER": "Facturación <alerts@example.org>",
    "ALARM_RECIPIENT": "team@example.com",
    "AWS_REGION": "us-east-2",
    "ALARM_TOPIC": "sample-topic",
}
CONSOLE = "https://us-east-2.console.aws.amazon.com/cloudwatch/home?region=us-east-2"

BUDGET_MESSAGE = """AWS Budget Notification December 22, 2026
AWS Account 111111111111

Budget Name: Sample Budget
Budget Type: Cost
Budgeted Amount: $1,035.00
Alert Type: {kind}
Alert Threshold: > $29.75
{kind} Amount: ${amount}
"""


class DeliveryError(Exception):
    pass


def _event(configuration: dict[str, object]) -> dict[str, object]:
    return {
        "alarmData": {
            "alarmName": "sample-alarm",
            "state": {"value": "ALARM", "timestamp": "2026-12-22T02:30:00.490+0000"},
            "configuration": configuration,
        }
    }


class AlarmNoticeHandlerTest(TestCase):
    def setUp(self) -> None:
        self.email, self.topic = Mock(), Mock()
        clients = {"sesv2": self.email, "sns": self.topic}
        exceptions = SimpleNamespace(BotoCoreError=DeliveryError, ClientError=DeliveryError)
        modules = {
            "boto3": SimpleNamespace(client=lambda name, config: clients[name]),
            "botocore": SimpleNamespace(exceptions=exceptions),
            "botocore.config": SimpleNamespace(Config=Mock()),
            "botocore.exceptions": exceptions,
        }
        self.enterContext(patch.dict(sys.modules, modules))
        self.enterContext(patch.dict("os.environ", ENVIRONMENT))
        self.enterContext(patch.object(sys, "path", [str(HANDLER_FOLDER), *sys.path]))
        cached = {name: module for name, module in sys.modules.items() if name not in HANDLER_MODULES}
        self.enterContext(patch.dict(sys.modules, cached, clear=True))
        from alarm_notice_handler import handler

        self.handler = handler

    def test_handler_alarm_with_description_sends_the_designed_email(self) -> None:
        self.handler(_event({"description": DESCRIPTION}), None)

        content = self.email.send_email.call_args.kwargs["Content"]["Simple"]
        html = content["Body"]["Html"]["Data"]
        self.assertEqual(content["Subject"]["Data"], "Facturación: Falló un envío")
        self.assertIn("Algo &lt;raro&gt;.", html)
        self.assertIn("21/12/2026, 21:30, hora de Ecuador", html)
        self.assertIn("Urgencia crítica. Atiéndelo ahora.", html)
        self.assertIn(f'href="{CONSOLE}#alarmsV2:alarm/sample-alarm"', html)
        self.assertIn("start~&#x27;2026-12-22T01*3a30*3a00.000Z", html)
        self.assertIn("source~(~&#x27;*2faws*2flambda*2fsample))", html)
        self.topic.publish.assert_not_called()

    def test_handler_email_delivery_fails_publishes_the_plain_notice(self) -> None:
        self.email.send_email.side_effect = DeliveryError
        with self.assertLogs(level=logging.ERROR):
            self.handler(_event({"description": DESCRIPTION}), None)

        self.topic.publish.assert_called_once_with(
            TopicArn="sample-topic",
            Subject="Facturacion: Fallo un envio",
            Message="Falló un envío\nFacturación, Producción\n\nQué pasó: algo <raro>.\n"
            "Cuándo: 21/12/2026, 21:30, hora de Ecuador\nQué hacer: revisa.\nUrgencia: crítica\n\n"
            f"Revisar en AWS: {CONSOLE}#alarmsV2:alarm/sample-alarm\nReferencia: sample-alarm",
        )

    def test_handler_alarm_without_description_fails_so_the_original_is_delivered(self) -> None:
        with self.assertRaisesRegex(ValueError, "alarm event"):
            self.handler(_event({}), None)

    def test_handler_budget_message_sends_the_spending_email(self) -> None:
        cases = (
            ("ACTUAL", "900.50", "se acerca al límite", "Este mes van $900,50 y el límite es $1.035,00."),
            ("ACTUAL", "1,035.00", "superó el límite", "Este mes van $1.035,00 y"),
            ("FORECASTED", "1,200.00", "puede pasarse", "AWS prevé cerrar el mes en $1.200,00 y"),
        )
        [self._check_budget(*case) for case in cases]

    def _check_budget(self, kind: str, amount: str, title: str, happened: str) -> None:
        with self.subTest(kind=kind, amount=amount):
            message = BUDGET_MESSAGE.format(kind=kind, amount=amount)
            record = {"Sns": {"Message": message, "Timestamp": "2026-12-22T02:30:00.490Z"}}
            self.handler({"Records": [record]}, None)

            content = self.email.send_email.call_args.kwargs["Content"]["Simple"]
            self.assertIn(title, content["Subject"]["Data"])
            self.assertIn(happened, content["Body"]["Html"]["Data"])
            self.assertIn("Ver gastos", content["Body"]["Html"]["Data"])
            self.assertIn("Toda la cuenta", content["Body"]["Html"]["Data"])
