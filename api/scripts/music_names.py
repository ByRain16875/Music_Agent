"""Cross-platform matching keys only. Keep source metadata untouched."""
from functools import lru_cache
import re
import unicodedata

from opencc import OpenCC

_converter = OpenCC("t2s")
_han = re.compile(r"[\u3400-\u9fff]")


@lru_cache(maxsize=8192)
def simplified(text):
    if not _han.search(text) or re.search(r"[\u3040-\u30ff]", text):
        return text
    return _converter.convert(text)


def match_key(text):
    value = simplified(unicodedata.normalize("NFKC", text)).lower().replace("’", "'")
    # Keep the version label, tolerate formatting like "畫 (重生版)" vs "画（重生版）".
    return re.sub(r"\s+\(", "(", " ".join(value.split()))


def local_names(credit):
    """Derive a Chinese alias only if the Latin prefix is the actual credited name."""
    name = credit["artist"]["name"]
    prefix, _, suffix = name.rpartition(" ")
    if not re.search("[A-Za-z]", prefix) or not re.fullmatch(r"[\u3400-\u9fff]{2,}", suffix):
        return set()
    aliases = {prefix + suffix, prefix + simplified(suffix)}
    if match_key(prefix) == match_key(credit.get("name") or ""):
        aliases.update((suffix, simplified(suffix)))
    return aliases
