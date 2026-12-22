from datetime import datetime
from decimal import Decimal
from re import MULTILINE, search

from notice import Notice

_COSTS = "https://us-east-1.console.aws.amazon.com/costmanagement/home#"
_ACTION = "revisa qué servicio subió. Este aviso solo informa: AWS no apaga nada."
_ENVIRONMENT = "Toda la cuenta"
_SEPARATORS = str.maketrans(",.", ".,")


def read_budget(message: str, timestamp: str) -> Notice:
    kind = _field(message, "Alert Type")
    limit = _amount(_field(message, "Budgeted Amount"))
    spent = _amount(_field(message, f"{kind} Amount"))
    title, happened, urgency = _describe(kind, spent, limit)
    return Notice(
        environment=_ENVIRONMENT,
        title=title,
        happened=happened,
        action=_ACTION,
        urgency=urgency,
        moment=datetime.fromisoformat(timestamp),
        reference=_field(message, "Budget Name"),
        review_url=f"{_COSTS}/budgets",
        details_label="Ver gastos",
        details_url=f"{_COSTS}/cost-explorer",
    )


def _describe(kind: str, spent: Decimal, limit: Decimal) -> tuple[str, str, str]:
    match kind:
        case "FORECASTED":
            return (
                "El gasto de AWS puede pasarse del límite",
                f"AWS prevé cerrar el mes en {_money(spent)} y el límite es {_money(limit)}.",
                "media",
            )
        case "ACTUAL" if spent >= limit:
            return (
                "El gasto de AWS superó el límite del mes",
                f"este mes van {_money(spent)} y el límite es {_money(limit)}.",
                "alta",
            )
        case "ACTUAL":
            return (
                "El gasto de AWS se acerca al límite del mes",
                f"este mes van {_money(spent)} y el límite es {_money(limit)}.",
                "media",
            )
        case _:
            raise ValueError("Unexpected budget alert type")


def _field(message: str, name: str) -> str:
    found = search(rf"^\s*{name}:\s*(.+?)\s*$", message, MULTILINE)
    if found is None:
        raise ValueError(f"Budget message without {name}")
    return found.group(1)


def _amount(text: str) -> Decimal:
    return Decimal(text.removeprefix("$").replace(",", ""))


def _money(amount: Decimal) -> str:
    return f"${amount:,.2f}".translate(_SEPARATORS)
