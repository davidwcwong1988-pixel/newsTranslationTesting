"""Translation memory: fuzzy matching, word-count analysis, and TMX exchange."""

import re
from dataclasses import dataclass
from xml.etree import ElementTree as ET

from defusedxml.ElementTree import fromstring
from rapidfuzz import process
from rapidfuzz.distance import Levenshtein

FUZZY_MIN = 75
MAX_EXAMPLES = 3
_XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
_BANDS = ((100, "100% match"), (95, "95-99%"), (85, "85-94%"), (FUZZY_MIN, "75-84%"), (0, "New"))


@dataclass(frozen=True)
class Match:
    source: str
    target: str
    percent: int


def normalise(text: str) -> str:
    return " ".join(text.split())


def _words(text: str) -> tuple[str, ...]:
    return tuple(re.findall(r"\w+|[^\w\s]", text.lower()))


class Memory:
    def __init__(self, units: dict[str, str]):
        self._units = units
        self._sources = list(units)
        self._tokens = [_words(s) for s in units]

    def best(self, source: str) -> list[Match]:
        source = normalise(source)
        if source in self._units:
            return [Match(source, self._units[source], 100)]
        found = process.extract(
            _words(source), self._tokens, scorer=Levenshtein.normalized_similarity,
            processor=None, score_cutoff=FUZZY_MIN / 100, limit=MAX_EXAMPLES,
        )
        # Same words with different case or spacing is still not an exact match.
        return [
            Match(self._sources[i], self._units[self._sources[i]], min(99, int(ratio * 100)))
            for _, ratio, i in found
        ]


def analyse(sources: list[str], memory: Memory) -> list[dict]:
    names = ["Repetitions", *(name for _, name in _BANDS)]
    report = {n: {"band": n, "segments": 0, "words": 0} for n in names}
    seen = set()
    for source in sources:
        key = normalise(source)
        if key in seen:
            band = "Repetitions"
        else:
            matches = memory.best(source)
            percent = matches[0].percent if matches else 0
            band = next(name for floor, name in _BANDS if percent >= floor)
        seen.add(key)
        report[band]["segments"] += 1
        report[band]["words"] += len(source.split())
    return list(report.values())


def export_tmx(units: dict[str, str], lang: str) -> bytes:
    root = ET.Element("tmx", version="1.4")
    ET.SubElement(root, "header", {
        "creationtool": "translation-poc", "creationtoolversion": "1", "segtype": "sentence",
        "o-tmf": "sqlite", "adminlang": "en", "srclang": "en", "datatype": "plaintext",
    })
    body = ET.SubElement(root, "body")
    for source, target in units.items():
        tu = ET.SubElement(body, "tu")
        for code, text in (("en", source), (lang, target)):
            tuv = ET.SubElement(tu, "tuv", {_XML_LANG: code})
            ET.SubElement(tuv, "seg").text = text
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _is_target(code: str, lang: str) -> bool:
    code = code.lower()
    traditional = any(t in code for t in ("hant", "hk", "tw", "mo"))
    return code.startswith("zh") and (code == "zh" or traditional == (lang == "zh-HK"))


def parse_tmx(data: bytes, lang: str) -> dict[str, str]:
    units = {}
    for tu in fromstring(data).iter("tu"):
        source = target = None
        for tuv in tu.iter("tuv"):
            code = tuv.get(_XML_LANG) or tuv.get("lang") or ""
            seg = tuv.find("seg")
            text = normalise("".join(seg.itertext())) if seg is not None else ""
            if code.lower().startswith("en"):
                source = text
            elif _is_target(code, lang):
                target = text
        if source and target:
            units[source] = target
    return units
