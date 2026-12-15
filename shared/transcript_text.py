"""Canonical Unicode spelling for caller text and configured workflow words."""

import unicodedata


def caller_text(text: str | None) -> str | None:
    if not text or unicodedata.is_normalized("NFC", text):
        return text
    return unicodedata.normalize("NFC", text)


def normalize_config_text(value):
    """Normalize strings in JSON-like data, sharing unchanged keys and subtrees."""
    if isinstance(value, str):
        return caller_text(value)
    if isinstance(value, dict):
        result = {}
        changed = False
        for key, item in value.items():
            new_key = normalize_config_text(key)
            new_item = normalize_config_text(item)
            result[new_key] = new_item
            if new_key is not key or new_item is not item:
                changed = True
        return result if changed else value
    if isinstance(value, list):
        result = value
        for index, item in enumerate(value):
            new_item = normalize_config_text(item)
            if new_item is not item:
                if result is value:
                    result = value.copy()
                result[index] = new_item
        return result
    return value
