"""Learn from confirmed sentences. The model proposes, this code keeps only what the text proves, a person approves."""

import re
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel

from .terms import NAME_KINDS, TermIndex

LEARNED_LISTS = {"zh-HK": "Approved suggestions (Traditional)", "zh-CN": "Approved suggestions (Simplified)"}
MIN_EDITS = 2  # before a word becomes a required term. Until then it is preferred wording, which nothing enforces.
MAX_EXAMPLES = 5


class SuggestionStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    DISMISSED = "dismissed"


class Edit(BaseModel):
    """One confirmed sentence. It is a correction when the person's text differs from the draft."""

    id: int
    project_id: int
    source: str
    draft: str
    final: str
    reason: str = ""


class Proposal(BaseModel):
    """What the model claims. Nothing in it is trusted until `verify` finds it in the text."""

    kind: Literal["term", "style"]
    english: str = ""
    wrong: str = ""
    chinese: str = ""
    type: Literal["Horse", "Jockey", "Trainer", "Race", "Other"] = "Other"
    rule: str = ""
    marked: bool = False  # a person marked this name, so the model did not have to find it


class Suggestion(Proposal):
    evidence: list[Edit]
    against: int = 0  # confirmed sentences that contradict it
    replaces: str = ""  # what the current lists require instead
    soft: bool = False  # preferred wording, not a required term

    @property
    def text(self) -> str:
        return self.chinese if self.kind == "term" else self.rule


def corrections(sentences: list[Edit]) -> list[Edit]:
    """Changed sentences, once per source, so a repeated sentence is not counted as repeated evidence."""
    return list({e.source: e for e in sentences if _plain(e.draft) != _plain(e.final)}.values())


def _plain(text: str) -> str:
    return re.sub(r"[「」\s]", "", text)


def _mentions(text: str, english: str) -> bool:
    return bool(re.search(rf"(?<!\w){re.escape(english)}(?!\w)", text, re.I))


_COUNT = re.compile(r"[0-9兩二三四五六七八九十百千](?=[度次場匹個倍成日周年歲名位])")
_NUMBER_WORD = re.compile(
    r"\d|\b(once|twice|double|triple|half|first|second|third|pair|couple|dozen|two|three|four|five|six|seven|eight|nine|ten|hundred|thousand)", re.I)


def _adds_a_count(english: str, chinese: str) -> bool:
    """"sold" is not 兩度出售. Learned that way, it would put "twice" where the source has none."""
    return bool(_COUNT.search(chinese)) and not _NUMBER_WORD.search(english)


def verify(proposals: list[Proposal], sentences: list[Edit], terms: TermIndex) -> list[Suggestion]:
    edits = corrections(sentences)
    kept: dict[tuple[str, str, str, str], Suggestion] = {}
    versions: dict[str, set[str]] = {}
    for p in proposals:
        if p.kind == "term":
            versions.setdefault(p.english.strip().lower(), set()).add(_plain(p.chinese))
    for p in proposals:
        # A style rule says in words when it applies, and the edits show where it did.
        english = p.english.strip() if p.kind == "term" else ""
        # The person's words prove a term. What they replaced is only the model's reading of the draft.
        wrong, chinese = _plain(p.wrong) if p.kind == "style" else "", _plain(p.chinese)
        if wrong == chinese or (p.kind == "term" and not (english and chinese)):
            continue

        def applies(e: Edit) -> bool:
            return not english or _mentions(e.source, english)

        def shows(e: Edit) -> bool:
            draft, final = _plain(e.draft), _plain(e.final)
            removed = not wrong or (wrong in draft and draft.count(wrong) > final.count(wrong))
            added = not chinese or final.count(chinese) > draft.count(chinese)
            return applies(e) and removed and added

        # A shorter version of a name is not used where a longer version of the same name stands.
        longer = [v for v in versions.get(english.lower(), ()) if chinese in v and v != chinese]

        def uses(s: Edit) -> bool:
            final = _plain(s.final)
            for name in longer:
                final = final.replace(name, " ")
            return chinese in final

        # "jockey" is a word and "Ann Lee" is a name, whatever type the model gives them.
        is_name = p.marked or (p.kind == "term" and p.type.lower() in NAME_KINDS and english[0].isupper())
        if p.kind == "term" and not re.search(r"[\u3400-\u9fff]", chinese):
            if not p.marked:
                continue
            text = english  # kept in English, spaces included
        else:
            text = chinese
        # A person who confirms a sentence has accepted its names, so an unedited one counts too.
        evidence = [s for s in sentences if applies(s) and uses(s)] if is_name else [e for e in edits if shows(e)]
        if len(evidence) < (MIN_EDITS if p.kind == "style" and not chinese else 1):
            continue  # Leaving a word out once says little.
        soft = False
        if p.kind == "term":
            against = [s for s in sentences if applies(s) and not uses(s)]
            if not is_name and (_adds_a_count(english, chinese) or (english.islower() and " " not in english and len(against) >= len(evidence))):
                continue
            # Other confirmed wording means that the English has more than one good translation.
            soft = not is_name and (len(evidence) < MIN_EDITS or bool(against))
            current = [h for h in terms.find(english) if h.text.lower() == english.lower()]
            if any(text in h.allowed for h in current):
                continue
            replaces, rule = " / ".join(c.target for h in current for c in h.candidates), ""
        else:
            against = [s for s in sentences if wrong and applies(s) and wrong in _plain(s.final)]
            replaces, rule = "", " ".join(p.rule.split())
            if not rule:
                continue
        kept.setdefault((p.kind, english.lower(), wrong, chinese), Suggestion(
            kind=p.kind, english=english, wrong=wrong, chinese=text,
            type=p.type if is_name else "Other", rule=rule,
            evidence=evidence[-MAX_EXAMPLES:], against=len(against), replaces=replaces, soft=soft,
        ))
    return list(kept.values())
