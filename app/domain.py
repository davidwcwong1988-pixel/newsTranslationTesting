"""Core types. A segment moves through Stage under the worker, then Decision under a person."""

from enum import StrEnum

from pydantic import BaseModel


class TargetLang(StrEnum):
    TRADITIONAL_HK = "zh-HK"
    SIMPLIFIED = "zh-CN"


LANG_PROMPT = {
    TargetLang.TRADITIONAL_HK: "Traditional Chinese, the standard written Chinese of Hong Kong newspapers, not spoken Cantonese",
    TargetLang.SIMPLIFIED: "Simplified Chinese, the standard written Chinese of mainland China",
}


class Stage(StrEnum):
    """Machine progress. Only the worker moves a segment before DONE, only a person edits it after."""

    NEW = "new"
    TRANSLATED = "translated"
    TO_FIX = "to_fix"
    FIXED = "fixed"
    DONE = "done"


class Decision(StrEnum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"


class Lesson(StrEnum):
    """Whether the model has compared a confirmed sentence with its own draft yet."""

    NONE = ""
    QUEUED = "queued"
    READING = "reading"
    DONE = "done"
    FAILED = "failed"


class Origin(StrEnum):
    TM = "tm"
    REPEAT = "repeat"
    LLM = "llm"
    SAVED = "saved"  # the model's earlier answer to the same request
    LLM_FIXED = "llm_fixed"
    HUMAN = "human"


class Severity(StrEnum):
    CRITICAL = "critical"
    MAJOR = "major"
    MINOR = "minor"
    INFO = "info"


PENALTY = {Severity.CRITICAL: 25, Severity.MAJOR: 10, Severity.MINOR: 2, Severity.INFO: 0}
BLOCKING = {Severity.CRITICAL, Severity.MAJOR}


class Issue(BaseModel):
    category: str
    severity: Severity
    message: str
    by: str = "check"
    needs_human: bool = False


def score(issues: list[Issue]) -> int:
    return max(0, 100 - sum(PENALTY[i.severity] for i in issues))


def fixable(issues: list[Issue]) -> list[Issue]:
    return [i for i in issues if i.severity in BLOCKING]


def needs_human(issues: list[Issue]) -> bool:
    return any(i.needs_human or i.severity in BLOCKING for i in issues)
