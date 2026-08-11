import re


KEY = re.compile(r"^[A-Z_][A-Z0-9_]*$")


def parse_assignment(text: str) -> tuple[str, str]:
    if not isinstance(text, str):
        raise TypeError("assignment must be text")
    if "=" not in text:
        raise ValueError("missing equals")
    key, value = text.split("=", 1)
    key = key.strip()
    value = value.strip()
    if not KEY.fullmatch(key):
        raise ValueError("invalid key")
    return key, value
