"""Learn from confirmed edits. The model proposes, this code keeps only what the edits prove, a person approves."""

import re
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel

from .terms import NAME_KINDS, TermIndex

LEARNED_LISTS = {"zh-HK": "Approved suggestions (Traditional)", "zh-CN": "Approved suggestions (Simplified)"}
MIN_EDITS = 2  # A name is a fact, so one correction is enough. Anything else must repeat.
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
    """What the model claims. Nothing in it is trusted until `verify` finds it in the edits."""

    kind: Literal["term", "style"]
    english: str = ""
    wrong: str = ""
    chinese: str = ""
    type: Literal["Horse", "Jockey", "Trainer", "Race", "Other"] = "Other"
    rule: str = ""


class Suggestion(Proposal):
    evidence: list[Edit]
    against: int = 0  # confirmed sentences that contradict it
    replaces: str = ""  # what the current lists require instead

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


def verify(proposals: list[Proposal], sentences: list[Edit], terms: TermIndex) -> list[Suggestion]:
    edits = corrections(sentences)
    kept: dict[tuple[str, str, str, str], Suggestion] = {}
    for p in proposals:
        english, wrong, chinese = p.english.strip(), _plain(p.wrong), _plain(p.chinese)
        if wrong == chinese or (p.kind == "term" and not (english and chinese)):
            continue

        def applies(e: Edit) -> bool:
            return not english or _mentions(e.source, english)

        def shows(e: Edit) -> bool:
            draft, final = _plain(e.draft), _plain(e.final)
            removed = not wrong or (wrong in draft and draft.count(wrong) > final.count(wrong))
            added = not chinese or final.count(chinese) > draft.count(chinese)
            return applies(e) and removed and added

        evidence = [e for e in edits if shows(e)]
        is_name = p.kind == "term" and p.type.lower() in NAME_KINDS
        if len(evidence) < (1 if is_name else MIN_EDITS):
            continue
        if p.kind == "term":
            against = [s for s in sentences if applies(s) and chinese not in _plain(s.final)]
            if against and not is_name:
                continue  # The English has more than one good translation, so it must not be enforced.
            current = [h for h in terms.find(english) if h.text.lower() == english.lower()]
            if any(chinese in h.allowed for h in current):
                continue
            replaces, rule = " / ".join(c.target for h in current for c in h.candidates), ""
        else:
            against = [s for s in sentences if wrong and applies(s) and wrong in _plain(s.final)]
            replaces, rule = "", " ".join(p.rule.split())
            if not rule:
                continue
        kept.setdefault((p.kind, english.lower(), wrong if p.kind == "style" else "", chinese), Suggestion(
            kind=p.kind, english=english, wrong=wrong if p.kind == "style" else "", chinese=chinese,
            type=p.type if p.kind == "term" else "Other", rule=rule,
            evidence=evidence[-MAX_EXAMPLES:], against=len(against), replaces=replaces,
        ))
    return list(kept.values())
