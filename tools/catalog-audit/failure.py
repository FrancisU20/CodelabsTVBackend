import re

CODE = re.compile(r"[a-z_0-9]{1,32}")


def code(failure: Exception, fallback: str | None = None) -> str:
    text = str(failure)
    if isinstance(failure, (ValueError, RuntimeError, TimeoutError)) and CODE.fullmatch(text):
        return text
    return fallback or type(failure).__name__
