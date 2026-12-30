"""Compare numbers across English and Chinese, where 1.2 million is 120萬."""

import re

_EN = re.compile(
    # A letter before a digit marks a code such as G1, which is not a number. Q3 is a quarter.
    r"(?<![A-PR-Z\d.,])(\d[\d,]*(?:\.\d+)?)(?:[\s-]?(thousand|million|billion|trillion|mn|bn|tn|[kmb])\b)?", re.I
)
_EN_UNIT = {
    "thousand": 1e3, "k": 1e3, "million": 1e6, "mn": 1e6, "m": 1e6,
    "billion": 1e9, "bn": 1e9, "b": 1e9, "trillion": 1e12, "tn": 1e12,
}
_DIGIT = {c: i for i, c in enumerate("零一二三四五六七八九")} | {"〇": 0, "两": 2, "兩": 2}
_SMALL = {"十": 10, "百": 100, "千": 1000}
_BIG = {"萬": 1e4, "万": 1e4, "億": 1e8, "亿": 1e8, "兆": 1e12}
_ZH = re.compile(rf"(?:\d[\d,]*(?:\.\d+)?|[{''.join([*_DIGIT, *_SMALL, *_BIG])}])+")
_ZH_TOKEN = re.compile(r"\d[\d,]*(?:\.\d+)?|.")


def _english(text: str) -> list[tuple[str, float, bool]]:
    """Each number as written, its value, and whether it carries a unit such as million."""
    found = []
    for m in _EN.finditer(text):
        written, unit = m[0], (m[2] or "").lower()
        if len(unit) == 1 and text[m.start() - 1:m.start()] not in tuple("$€£¥"):
            written, unit = m[1], ""  # "1200m" is metres, "$5m" is money.
        found.append((written, float(m[1].replace(",", "")) * _EN_UNIT.get(unit, 1), bool(unit)))
    return found


def _evaluate(run: str) -> float:
    total = section = 0.0
    current: float | None = None
    for token in _ZH_TOKEN.findall(run):
        if token in _DIGIT:
            current = (current or 0) * 10 + _DIGIT[token]
        elif token in _SMALL:
            section += (1 if current is None else current) * _SMALL[token]
            current = None
        elif token == "萬" or token == "万":
            total += ((section + (current or 0)) or 1) * 1e4
            section, current = 0.0, None
        elif token in _BIG:
            total = ((total + section + (current or 0)) or 1) * _BIG[token]
            section, current = 0.0, None
        else:
            current = float(token.replace(",", ""))
    return total + section + (current or 0)


def conversions(source: str, traditional: bool) -> dict[str, str]:
    """Work out large numbers in Chinese units, because models often misplace the zeros."""
    out = {}
    for written, value, has_unit in _english(source):
        if not has_unit or value < 1e4:
            continue
        for size, unit in ((1e12, "萬億" if traditional else "万亿"), (1e8, "億" if traditional else "亿"), (1e4, "萬" if traditional else "万")):
            if value >= size:
                out[written] = f"{value / size:.6f}".rstrip("0").rstrip(".") + unit
                break
    return out


# Racing and sports results are often written as places, so 1st may be 冠軍 or 首選.
_PLACES = {"冠": 1, "首": 1, "亞軍": 2, "亚军": 2, "次選": 2, "次选": 2, "季軍": 3, "季军": 3, "殿軍": 4, "殿军": 4}


def missing_numbers(source: str, target: str) -> list[str]:
    """Return source numbers whose value does not appear in the target."""
    values = [_evaluate(run) for run in _ZH.findall(target)]
    values += [v for _, v, _ in _english(target)]
    values += [v for word, v in _PLACES.items() if word in target]
    return [
        text
        for text, value, _ in _english(source)
        if not any(abs(value - v) <= 1e-6 * max(1.0, abs(value)) for v in values)
    ]
