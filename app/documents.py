"""File import and export. A document is a list of text units, and each unit splits into sentences."""

import io
import re
from collections.abc import Iterator
from xml.etree import ElementTree as ET

from docx import Document
from docx.oxml.ns import qn

SUPPORTED = (".docx", ".txt", ".md")
_BREAKS = {qn("w:tab"), qn("w:br"), qn("w:cr")}
_ABBREVIATIONS = (
    "mr|mrs|ms|dr|prof|sr|jr|st|vs|etc|inc|ltd|co|corp|no|fig|gen|sen|rep|gov|"
    "jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec|e.g|i.e|a.m|p.m"
)
_BOUNDARY = re.compile(r"(?<=[.!?])[\"'”’)\]]*\s+(?=[\"'“‘(\[]*[A-Z0-9])")
_NO_BREAK = re.compile(rf"(?:\b(?:{_ABBREVIATIONS})|\b[A-Z](?:\.[A-Z])*)\.$", re.I)


class DocumentError(ValueError):
    pass


def split_sentences(text: str) -> list[str]:
    parts, start = [], 0
    for m in _BOUNDARY.finditer(text):
        sentence = text[start:m.end()].rstrip()
        last_word = sentence.split()[-1] if sentence.split() else ""
        # A single initial must be upper case, so "vitamin a. The" still splits.
        if _NO_BREAK.search(last_word) and not re.fullmatch(r"[a-z]\.", last_word):
            continue
        parts.append(sentence.strip())
        start = m.end()
    parts.append(text[start:].strip())
    return [p for p in parts if p]


def join_sentences(parts: list[str]) -> str:
    out = ""
    for part in parts:
        gap = " " if out and out[-1].isascii() and part[:1].isascii() else ""
        out += gap + part
    return out


def _docx_roots(doc) -> Iterator:
    yield doc.element.body
    seen = set()
    for section in doc.sections:
        for part in (
            section.header, section.footer, section.first_page_header, section.first_page_footer,
            section.even_page_header, section.even_page_footer,
        ):
            if not part.is_linked_to_previous and id(part._element) not in seen:
                seen.add(id(part._element))
                yield part._element


def _docx_units(doc) -> Iterator[list]:
    """Yield the text nodes of each paragraph, divided at tabs and line breaks."""
    for root in _docx_roots(doc):
        for paragraph in root.iter(qn("w:p")):
            group = []
            for node in paragraph.iter():
                if next(node.iterancestors(qn("w:p")), None) is not paragraph:
                    continue
                if node.tag == qn("w:t"):
                    group.append(node)
                elif node.tag in _BREAKS and group:
                    yield group
                    group = []
            if group:
                yield group


def _open_docx(data: bytes):
    try:
        return Document(io.BytesIO(data))
    except Exception as e:
        raise DocumentError("This is not a readable .docx file.") from e


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise DocumentError("Save the text file as UTF-8 and upload it again.") from None


def read_units(filename: str, data: bytes) -> list[str]:
    name = filename.lower()
    if name.endswith(".docx"):
        return ["".join(n.text or "" for n in g) for g in _docx_units(_open_docx(data))]
    if name.endswith((".txt", ".md")):
        return _decode(data).splitlines()
    raise DocumentError(f"Upload one of these: {', '.join(SUPPORTED)}")


def write_units(filename: str, data: bytes, translated: dict[int, str]) -> bytes:
    """Return the original file with the given units replaced."""
    if filename.lower().endswith(".docx"):
        doc = _open_docx(data)
        for i, group in enumerate(_docx_units(doc)):
            if i in translated:
                group[0].text = translated[i]
                for node in group[1:]:
                    node.text = ""
        out = io.BytesIO()
        doc.save(out)
        return out.getvalue()
    lines = _decode(data).splitlines()
    return "\n".join(translated.get(i, line) for i, line in enumerate(lines)).encode()


def export_xliff(filename: str, lang: str, segments: list[dict]) -> bytes:
    """XLIFF 1.2, which Trados Studio and other CAT tools open."""
    ns = "urn:oasis:names:tc:xliff:document:1.2"
    ET.register_namespace("", ns)
    root = ET.Element(f"{{{ns}}}xliff", version="1.2")
    file = ET.SubElement(root, f"{{{ns}}}file", {
        "original": filename, "source-language": "en", "target-language": lang, "datatype": "plaintext",
    })
    body = ET.SubElement(file, f"{{{ns}}}body")
    for s in segments:
        confirmed = s["decision"] == "confirmed"
        unit = ET.SubElement(body, f"{{{ns}}}trans-unit", id=str(s["ord"] + 1), approved="yes" if confirmed else "no")
        ET.SubElement(unit, f"{{{ns}}}source").text = s["source"]
        state = "final" if confirmed else "needs-review-translation"
        ET.SubElement(unit, f"{{{ns}}}target", state=state).text = s["target"]
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)
