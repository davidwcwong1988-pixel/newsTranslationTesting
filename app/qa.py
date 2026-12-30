"""Deterministic checks. They run on every draft and again after every human edit."""

import re
from collections import defaultdict

from .domain import Issue, Severity, TargetLang
from .numbers import missing_numbers
from .terms import Hit

_CJK = re.compile(r"[\u3400-\u9fff]")
_KEEP = re.compile(r"\{\{?[\w.]+\}?\}|%\d*\$?[sd]\b|</?[A-Za-z][^<>]*>|https?://[^\s，。）)]+|[\w.+-]+@[\w-]+\.[\w.]+")
_HK_VARIANTS = set("着户温烟卧叙黄兖煳煺睃吡坂")


def _encodes(char: str, codec: str) -> bool:
    try:
        char.encode(codec)
        return True
    except UnicodeEncodeError:
        return False


def wrong_script(text: str, lang: TargetLang) -> str:
    """Characters that exist only in the other script. GB2312 holds Simplified, Big5 Traditional."""
    own, other = ("big5", "gb2312") if lang == TargetLang.TRADITIONAL_HK else ("gb2312", "big5")
    chars = {c for c in _CJK.findall(text) if not _encodes(c, own) and _encodes(c, other)}
    return "".join(sorted(chars - _HK_VARIANTS))


def check(source: str, target: str, lang: TargetLang, hits: list[Hit]) -> list[Issue]:
    if not target.strip():
        return [Issue(category="omission", severity=Severity.CRITICAL, message="The translation is empty.")]
    issues = []

    def add(category: str, severity: Severity, message: str, needs_human: bool = False) -> None:
        issues.append(Issue(category=category, severity=severity, message=message, needs_human=needs_human))

    kept = {k.rstrip(".") for k in _KEEP.findall(source)}
    for item in sorted(k for k in kept if k not in target):
        add("placeholder", Severity.MAJOR, f"{item} must stay unchanged.")

    plain = _KEEP.sub(" ", source)
    if missing := missing_numbers(plain, _KEEP.sub(" ", target)):
        add("number", Severity.MAJOR, f"Missing or changed: {', '.join(missing)}.")

    words = re.findall(r"[A-Za-z]+", plain)
    for hit in hits:
        if hit.term.soft:
            continue
        if not hit.allowed:
            japanese = f" ({hit.term.japanese})" if hit.term.japanese else ""
            unknown = f"The lists have no Chinese name for {hit.text}{japanese}"
            if any(name in target for name in (hit.text, hit.term.source, *hit.term.aliases)):
                add("terminology", Severity.INFO, f"{unknown}, so it stays in English.")
            elif len(re.findall(r"\b[A-Z]", hit.text)) > 1:  # One capital may be an ordinary word, such as Sunday.
                add("terminology", Severity.INFO, f"{unknown}, but it is not in English here. Check it.", True)
            continue
        words = [w for w in words if not (hit.term.dnt and w in hit.text)]
        if hit.ambiguous:
            names = " / ".join(c.target for c in hit.candidates)
            add("terminology", Severity.INFO, f"{hit.text} has conflicting entries: {names}. Choose one.", True)
        if not any(a in target for a in hit.allowed):
            rule = "keep it in English" if hit.term.dnt else f"use {hit.term.target}"
            add("terminology", Severity.MAJOR, f"{hit.text}: {rule} ({hit.term.termbase}).")

    cjk = len(_CJK.findall(target))
    if len(words) >= 3 and not cjk:
        add("untranslated", Severity.MAJOR, "The translation contains no Chinese.")
    elif len(words) >= 8 and cjk < 0.6 * sum(1 for w in words if w.islower() or w not in target):  # not names left in English
        add("omission", Severity.MAJOR, "The translation is much shorter than the source.")

    # Compared in lower case: "Jockey" is left over when the source says "jockey", but a name stays allowed.
    leftover = {w for w in re.findall(r"(?<![A-Za-z])[A-Za-z]{3,}(?![A-Za-z])", _KEEP.sub(" ", target)) if w.lower() in words}
    if cjk and leftover:
        add("untranslated", Severity.MAJOR, f"English words left in: {', '.join(sorted(leftover))}.")

    unlisted = target  # A listed name is right as it is written in the list.
    for name in sorted((a for hit in hits for a in hit.allowed), key=len, reverse=True):
        unlisted = unlisted.replace(name, " ")
    if wrong := wrong_script(unlisted, lang):
        script = "Simplified" if lang == TargetLang.TRADITIONAL_HK else "Traditional"
        add("script", Severity.MAJOR, f"{script} characters found: {wrong}")
    return issues


def mixed_terms(rows: list[tuple[int, str, list[Hit]]]) -> dict[int, list[Issue]]:
    """Flag a document that uses two accepted names for one term. Rows are (segment id, target, hits)."""
    used: dict[tuple[str, str], dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
    for segment_id, target, hits in rows:
        for hit in hits:
            if hit.term.dnt or hit.ambiguous:
                continue
            present = [a for a in hit.allowed if a in target]
            if present:
                used[hit.term.source, hit.term.target][max(present, key=len)].append(segment_id)
    issues: dict[int, list[Issue]] = defaultdict(list)
    for (source, preferred), by_name in used.items():
        if len(by_name) < 2:
            continue
        for name, ids in by_name.items():
            if name == preferred:
                continue
            for segment_id in ids:
                issues[segment_id].append(Issue(
                    category="consistency", severity=Severity.MINOR,
                    message=f"{source} is {name} here and {' / '.join(n for n in by_name if n != name)} elsewhere.",
                ))
    return issues
