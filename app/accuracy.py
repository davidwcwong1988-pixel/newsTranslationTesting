"""Measures that need no model: the names a translation got right, and its likeness to a person's version."""

from collections import Counter

from .terms import Hit, TermIndex

ORDERS = range(1, 7)
BETA2 = 4  # recall counts more than precision, the chrF2 standard


def chrf(output: str, reference: str) -> float:
    """chrF2: how much of the text's character sequences agree, 0 to 100. Works without word breaks."""
    output, reference = "".join(output.split()), "".join(reference.split())
    precisions, recalls = [], []
    for n in ORDERS:
        ours = Counter(output[i:i + n] for i in range(len(output) - n + 1))
        theirs = Counter(reference[i:i + n] for i in range(len(reference) - n + 1))
        if not ours or not theirs:
            continue
        shared = (ours & theirs).total()
        precisions.append(shared / ours.total())
        recalls.append(shared / theirs.total())
    if not precisions:
        return 0.0
    p, r = sum(precisions) / len(precisions), sum(recalls) / len(recalls)
    return 100 * (1 + BETA2) * p * r / (BETA2 * p + r) if p + r else 0.0


def compare(output: str, reference: str, sources: list[str], terms: TermIndex) -> dict:
    """Whole documents, because people merge and split sentences when they translate."""
    names = {h.term.source: h.allowed for s in sources for h in terms.find(s) if not h.term.soft}
    expected = {source: allowed for source, allowed in names.items() if any(a in reference for a in allowed)}
    missing = [source for source, allowed in expected.items() if not any(a in output for a in allowed)]
    return {"similarity": round(chrf(output, reference), 1), "names": len(expected), "missing_names": missing}


def entity_score(sentences: list[tuple[list[Hit], str, str]]) -> dict:
    """Names right in the current text, and in the app's own text before a person edited it.

    A sentence is (names in the English, current text, app's text). A score is rounded down, so 100 means all of them.
    """
    names = [(hit, target, draft) for hits, target, draft in sentences for hit in hits if hit.counts]
    right = sum(hit.right_in(target) for hit, target, _ in names)
    before = sum(hit.right_in(draft) for hit, _, draft in names)
    return {
        "names": len(names),
        "right": right, "score": 100 * right // len(names) if names else None,
        "right_before": before, "score_before": 100 * before // len(names) if names else None,
    }
