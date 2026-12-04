"""URL slugs."""

import re


def slugify(text: str) -> str:
    lowered = text.lower()
    return re.sub(r"[^a-z0-9]+", "-", lowered)
