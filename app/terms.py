"""Termbases: parsing uploads and matching entries inside a source segment."""

import csv
import io
import re
from collections import defaultdict
from copy import copy
from dataclasses import dataclass, field

from openpyxl import load_workbook

LEVELS = ("project", "department", "company")  # most specific first; the first match wins
MAX_TERMS_PER_SEGMENT = 200
MAX_WARNINGS = 20
NAME_KINDS = {"horse", "jockey", "trainer", "race"}  # must be capitalised in the text to match

_HEADERS = {
    "english": "source", "source": "source", "en": "source",
    "chinese": "target", "target": "target", "zh": "target", "preferred": "target",
    "japanese": "japanese", "ja": "japanese",
    "aliases": "aliases", "english aliases": "aliases",
    "also accepted": "accepted", "accepted": "accepted",
    "type": "kind", "category": "kind",
    "do not translate": "dnt", "dnt": "dnt",
}


@dataclass(frozen=True)
class Term:
    source: str
    target: str
    aliases: tuple[str, ...] = ()
    accepted: tuple[str, ...] = ()
    kind: str = ""
    dnt: bool = False
    japanese: str = ""
    termbase: str = ""
    level: str = "company"
    soft: bool = False  # preferred wording: the models are told, but no check demands it
    mark: int = 0  # the id, when a person marked it in this project instead of a list naming it

    @property
    def allowed(self) -> tuple[str, ...]:
        """Empty when the lists know the name but have no Chinese for it."""
        return (self.target, *self.accepted) if self.target else ()


@dataclass(frozen=True)
class Hit:
    """One matched span. More than one candidate means the lists disagree at the same level."""

    text: str
    candidates: tuple[Term, ...]

    @property
    def term(self) -> Term:
        return self.candidates[0]

    @property
    def ambiguous(self) -> bool:
        return len({c.target for c in self.candidates}) > 1

    @property
    def allowed(self) -> tuple[str, ...]:
        if self.term.dnt:
            return tuple(dict.fromkeys((self.text, self.term.source)))
        return tuple(dict.fromkeys(t for c in self.candidates for t in c.allowed))

    @property
    def certain(self) -> bool:
        """Without a Chinese name, one capital may be an ordinary word, such as Sunday."""
        return bool(self.allowed) or len(re.findall(r"\b[A-Z]", self.text)) > 1

    @property
    def counts(self) -> bool:
        """Part of the entity score: a marked name, or a listed one that is not wording such as "settlement"."""
        return bool(self.term.mark) or (self.certain and not self.term.soft and any(c.isupper() for c in self.term.source))

    def right_in(self, target: str) -> bool:
        """A name with no Chinese stays in English."""
        return any(name in target for name in self.allowed or (self.text, self.term.source, *self.term.aliases))


def quote_horses(target: str, hits: list[Hit]) -> str:
    """Put 「」 around horse names, the Hong Kong convention, because models forget some of them."""
    names = sorted({n for h in hits if h.term.kind.lower() == "horse" and not h.term.dnt for n in h.allowed}, key=len, reverse=True)
    if not names:
        return target
    pattern = re.compile(rf"「[^」]*」|({'|'.join(map(re.escape, names))})")
    return pattern.sub(lambda m: f"「{m[1]}」" if m[1] else m[0], target)


@dataclass
class ParsedTermbase:
    terms: list[Term] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


class TermFileError(ValueError):
    pass


def _rows(filename: str, data: bytes) -> list[list[str]]:
    name = filename.lower()
    if name.endswith(".xlsx"):
        sheet = load_workbook(io.BytesIO(data), read_only=True, data_only=True).active
        return [["" if c is None else str(c) for c in row] for row in sheet.iter_rows(values_only=True)]
    if name.endswith(".csv"):
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise TermFileError("Save the CSV as UTF-8, or upload the Excel file instead.") from None
        return list(csv.reader(io.StringIO(text)))
    raise TermFileError("Upload a .csv or .xlsx file.")


def _split(cell: str) -> tuple[str, ...]:
    return tuple(p.strip() for p in re.split(r"[;|；]", cell) if p.strip())


def parse_termbase(filename: str, data: bytes) -> ParsedTermbase:
    try:
        rows = _rows(filename, data)
    except TermFileError:
        raise
    except Exception as e:
        raise TermFileError(f"Could not read {filename}: {e}") from e
    if not rows:
        raise TermFileError("The file is empty.")
    columns = [_HEADERS.get(h.strip().lower()) for h in rows[0]]
    if "source" not in columns:
        raise TermFileError("The first row needs an English column and a Chinese column.")

    out = ParsedTermbase()
    seen: dict[str, Term] = {}
    without_chinese = 0
    for n, row in enumerate(rows[1:], start=2):
        cell: dict[str, str] = {c: v.strip() for c, v in zip(columns, row) if c}
        source, target = cell.get("source", ""), cell.get("target", "")
        dnt = cell.get("dnt", "").lower() in {"y", "yes", "true", "1", "x"}
        if not source and not target:
            continue
        if not source:
            out.warnings.append(f"Row {n} skipped: it has no English name.")
            continue
        term = Term(
            source, source if dnt else target, _split(cell.get("aliases", "")),
            _split(cell.get("accepted", "")), cell.get("kind", ""), dnt,
            cell.get("japanese", ""),
        )
        without_chinese += not term.target
        previous = seen.get(source.lower())
        if previous and previous.target == term.target:
            out.warnings.append(f"Row {n} skipped: duplicate of {source!r}.")
            continue
        if previous and previous.target and term.target:
            out.warnings.append(
                f"Row {n} conflicts: {source!r} is both {previous.target} and {term.target}. "
                "Segments that use it will go to a person."
            )
        seen[source.lower()] = term
        out.terms.append(term)
    if len(out.warnings) > MAX_WARNINGS:
        out.warnings[MAX_WARNINGS:] = [f"{len(out.warnings) - MAX_WARNINGS} more rows have the same kinds of problem."]
    if without_chinese:
        out.warnings.append(f"{without_chinese} names have no Chinese. They stay in English in translations.")
    if not out.terms:
        raise TermFileError("No usable rows found.")
    return out


_TOKEN = re.compile(r"\w+|[^\w\s]")


def _tokens(text: str) -> tuple[str, ...]:
    return tuple(_TOKEN.findall(text.lower()))


def _initials_match(name: str, text: str) -> bool:
    """True when every capitalised word of the name is also capitalised in the text."""
    return all(t[0].isupper() for n, t in zip(_TOKEN.findall(name), _TOKEN.findall(text)) if n[0].isupper())


class TermIndex:
    """Preferred wording is looked up apart, so a phrase never hides a name inside it."""

    def __init__(self, terms: list[Term]):
        self._required = _Names([t for t in terms if not t.soft])
        self._preferred = _Names([t for t in terms if t.soft])

    def marked(self, marks: list[Term]) -> "TermIndex":
        """The same lists with a person's marks, which replace what the lists say about the same words."""
        if not marks:
            return self
        index = copy(self)
        index._required = self._required.replacing(marks)
        return index

    def find(self, text: str) -> list[Hit]:
        return self._required.find(text) + self._preferred.find(text)


class _Names:
    """Looks names up by their first word, so lists with 100,000 names stay fast."""

    def __init__(self, terms: list[Term]):
        self._names: dict[tuple[str, ...], list[tuple[str, Term]]] = defaultdict(list)
        for term in terms:
            for name in (term.source, *term.aliases):
                if tokens := _tokens(name):
                    self._names[tokens].append((name, term))
        self._lengths: dict[str, set[int]] = defaultdict(set)
        for tokens in self._names:
            self._lengths[tokens[0]].add(len(tokens))

    def replacing(self, terms: list[Term]) -> "_Names":
        names = _Names(terms)
        lengths = {first: self._lengths.get(first, set()) | found for first, found in names._lengths.items()}
        names._names, names._lengths = {**self._names, **names._names}, {**self._lengths, **lengths}
        return names

    def _candidates(self, tokens: tuple[str, ...], text: str) -> tuple[Term, ...]:
        found = []
        for name, term in self._names.get(tokens, ()):
            # "US" is not "us", and a horse called Time Warp is not the words "time warp".
            strict = name.isupper() or term.kind.lower() in NAME_KINDS
            if not strict or _initials_match(name, text):
                found.append(term)
        if not found:
            return ()
        found = [t for t in found if t.target] or found  # A Chinese name in any list beats having none.
        top = min(LEVELS.index(t.level) for t in found)
        return tuple(dict.fromkeys(t for t in found if LEVELS.index(t.level) == top))

    def _match(self, tokens: list[str], spans: list[tuple[int, int]], i: int, text: str) -> tuple[int, Hit] | None:
        singular = [t for t in dict.fromkeys((tokens[i], tokens[i].removesuffix("s"), tokens[i].removesuffix("es")))]
        for length in sorted({n for t in singular for n in self._lengths.get(t, ())}, reverse=True):
            if i + length > len(tokens):
                continue
            written = text[spans[i][0]:spans[i + length - 1][1]]
            head, last = tuple(tokens[i:i + length - 1]), tokens[i + length - 1]
            for ending in dict.fromkeys((last, last.removesuffix("s"), last.removesuffix("es"))):
                if candidates := self._candidates((*head, ending), written):
                    return length, Hit(written, candidates)
        return None

    def find(self, text: str) -> list[Hit]:
        """Longest match wins, so "Harbour Point Tower" is not read as "Harbour Point", even if it has no Chinese."""
        matches = list(_TOKEN.finditer(text))
        tokens, spans = [m[0].lower() for m in matches], [m.span() for m in matches]
        hits: dict[str, Hit] = {}
        i = 0
        while i < len(tokens):
            if match := self._match(tokens, spans, i, text):
                length, hit = match
                hits.setdefault(hit.text.lower(), hit)
                i += length
            else:
                i += 1
        return list(hits.values())[:MAX_TERMS_PER_SEGMENT]
