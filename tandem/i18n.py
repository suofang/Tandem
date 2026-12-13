"""Translation resources shared by the desktop and terminal interfaces."""

from functools import lru_cache
import json
from pathlib import Path
import re

DEFAULT_LANGUAGE = "zh-CN"
LANGUAGES = {DEFAULT_LANGUAGE: "简体中文", "en": "English"}


@lru_cache(maxsize=len(LANGUAGES))
def messages(language):
    if language not in LANGUAGES:
        return messages(DEFAULT_LANGUAGE)
    path = Path(__file__).with_name("locales") / f"{language}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def translate(language, key, **values):
    template = messages(language).get(key, messages(DEFAULT_LANGUAGE).get(key, key))
    return re.sub(r"\{(\w+)\}", lambda match: str(values.get(match[1], match[0])), template)
