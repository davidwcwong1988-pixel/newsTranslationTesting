"""HTTP API and static UI."""

import csv
import io
import json
import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote

import httpx
from fastapi import FastAPI, File, Form, HTTPException, Response, UploadFile
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config as config_module
from .accuracy import compare, entity_score
from .db import Store, load_issues
from .documents import DocumentError, export_xliff, join_sentences, read_units, split_sentences, write_units
from .domain import Decision, Origin, Stage, TargetLang, needs_human
from .learn import LEARNED_LISTS, SuggestionStatus
from .llm import Client, LLMError
from .pipeline import Pipeline, Worker
from .qa import check, mixed_terms
from .terms import LEVELS, Hit, Term, TermFileError, parse_termbase
from .tm import Memory, analyse, export_tmx, parse_tmx

MAX_UPLOAD = 20 * 1024 * 1024
PAGE = 200


class DecisionIn(BaseModel):
    action: Literal["confirm", "reject", "reopen"]
    target: str
    reason: str = ""


class RetranslateIn(BaseModel):
    instruction: str = ""


class MarkIn(BaseModel):
    english: str
    chinese: str = ""  # empty means keep the English name
    type: Literal["Horse", "Jockey", "Trainer", "Race", "Other"] = "Other"


class SuggestionIn(BaseModel):
    status: SuggestionStatus
    text: str = ""


def _read(upload: UploadFile) -> bytes:
    data = upload.file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "The file is larger than 20 MB.")
    return data


def _download(data: bytes, filename: str, media_type: str) -> Response:
    return Response(data, media_type=media_type, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
    })


def create_app(config: config_module.Config | None = None, transport: httpx.BaseTransport | None = None) -> FastAPI:
    config = config or config_module.load()
    store = Store(config.db_path)
    client = Client(config, store, transport)
    worker = Worker(store, Pipeline(store, client))

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        worker.start()
        yield
        worker.stop()

    app = FastAPI(title="Translation PoC", lifespan=lifespan)

    def get_project(project_id: int) -> dict:
        project = store.one("SELECT * FROM project WHERE id=?", project_id)
        if project is None:
            raise HTTPException(404, "Project not found.")
        return project

    def get_segment(segment_id: int) -> tuple[dict, dict]:
        segment = store.one("SELECT * FROM segment WHERE id=?", segment_id)
        if segment is None:
            raise HTTPException(404, "Segment not found.")
        return segment, get_project(segment["project_id"])

    def entities(segments: list[dict], hits: dict[int, list[Hit]]) -> dict:
        return entity_score([(hits[s["id"]], s["target"], s["draft"] or s["target"]) for s in segments if s["stage"] == Stage.DONE])

    def requeue(project_id: int) -> None:
        # A running project keeps its status. The worker checks for leftovers when it finishes.
        store.run("UPDATE project SET status='queued', error='' WHERE id=? AND status<>'running'", project_id)
        worker.wake()

    @app.get("/api/status")
    def status():
        try:
            models, error = client.models(), ""
        except LLMError as e:
            models, error = [], str(e)
        return {
            "models": models, "error": error, "base_url": config.llm_base_url,
            "translator": config.translator_model, "reviewer": config.reviewer_model,
        }

    @app.get("/api/projects")
    def projects():
        rows = store.rows("""
            SELECT p.id, p.name, p.filename, p.lang, p.translator, p.reviewer, p.status, p.error, p.created_at,
              COUNT(s.id) AS segments, SUM(s.stage='done') AS processed, SUM(s.decision='confirmed') AS confirmed,
              ROUND(AVG(CASE WHEN s.stage='done' THEN s.score END)) AS average_score
            FROM project p LEFT JOIN segment s ON s.project_id=p.id GROUP BY p.id ORDER BY p.id DESC""")
        for p in rows:
            terms, segments = store.term_index(p["id"]), store.segments(p["id"], Stage.DONE)
            p["entities"] = entities(segments, {s["id"]: terms.find(s["source"]) for s in segments})
        return rows

    @app.post("/api/projects", status_code=201)
    def create_project(
        name: Annotated[str, Form()] = "", text: Annotated[str, Form()] = "",
        lang: Annotated[TargetLang, Form()] = TargetLang.TRADITIONAL_HK,
        translator: Annotated[str, Form()] = "", reviewer: Annotated[str, Form()] = "",
        style: Annotated[str, Form()] = "",
        termbases: Annotated[list[int], Form()] = [],
        use_learned: Annotated[bool, Form()] = True, use_memory: Annotated[bool, Form()] = True,
        use_drafts: Annotated[bool, Form()] = True,
        file: Annotated[UploadFile | None, File()] = None,
    ):
        if file and file.filename:
            filename, content = Path(file.filename).name, _read(file)
        elif text.strip():
            filename, content = "pasted-text.txt", text.encode()
        else:
            raise HTTPException(422, "Upload a file or paste some text.")
        try:
            units = read_units(filename, content)
        except DocumentError as e:
            raise HTTPException(422, str(e)) from e
        segments = [(i, sentence) for i, unit in enumerate(units) for sentence in split_sentences(unit)]
        if not segments:
            raise HTTPException(422, "The document has no text.")
        known = {t["id"] for t in store.rows("SELECT id, name FROM termbase") if t["name"] not in LEARNED_LISTS.values()}
        chosen, rules = known & set(termbases), [style.strip()]
        if use_learned:
            chosen |= {store.learned_list(lang.value)} - {None}
            rules += store.approved_rules(lang.value)
        memory = store.memory(lang.value) if use_memory else Memory({})
        project_id = store.create_project(
            name.strip() or filename, filename, content, lang.value,
            translator or config.translator_model, reviewer, "\n".join(filter(None, rules)),
            analyse([s for _, s in segments], memory),
            sorted(chosen), segments, use_memory, use_drafts,
        )
        worker.wake()
        return {"id": project_id}

    @app.get("/api/projects/{project_id}")
    def project_detail(project_id: int):
        project = get_project(project_id)
        terms = store.term_index(project_id)
        rows = store.segments(project_id)
        hits = {s["id"]: terms.find(s["source"]) for s in rows}
        mixed = mixed_terms([(s["id"], s["target"], hits[s["id"]]) for s in rows])
        segments = []
        for s in rows:
            issues = load_issues(s["issues"]) + mixed.get(s["id"], [])
            segments.append({
                **{k: s[k] for k in ("id", "ord", "unit", "source", "target", "origin", "match_percent",
                                     "stage", "decision", "score", "lesson")},
                "machine": s["draft"] if s["decision"] == Decision.CONFIRMED and s["draft"] != s["target"] else "",
                "issues": issues,
                "needs_human": s["stage"] == Stage.DONE and s["decision"] == Decision.PENDING and (
                    needs_human(issues) or any(h.counts and not h.right_in(s["target"]) for h in hits[s["id"]])),
                "terms": [
                    {"text": h.text, "allowed": h.allowed, "termbase": h.term.termbase, "dnt": h.term.dnt, "preferred": h.term.soft,
                     "mark": h.term.mark, "type": h.term.kind, "counts": h.counts, "right": h.right_in(s["target"])}
                    for h in hits[s["id"]] if h.certain
                ],
            })
        return {
            **{k: project[k] for k in ("id", "name", "filename", "lang", "translator", "reviewer", "style", "status", "error")},
            "analysis": json.loads(project["analysis"]), "segments": segments, "entities": entities(rows, hits),
            "accuracy": compare("".join(s["target"] for s in rows), project["reference"], [s["source"] for s in rows], terms)
            if project["reference"] else None,
        }

    @app.post("/api/projects/{project_id}/reference")
    def set_reference(project_id: int, file: Annotated[UploadFile, File()]):
        get_project(project_id)
        try:
            text = "\n".join(read_units(file.filename or "", _read(file))).strip()
        except DocumentError as e:
            raise HTTPException(422, str(e)) from e
        if not text:
            raise HTTPException(422, "The document has no text.")
        store.run("UPDATE project SET reference=? WHERE id=?", text, project_id)
        return {"ok": True}

    @app.post("/api/projects/{project_id}/retry")
    def retry(project_id: int):
        get_project(project_id)
        requeue(project_id)
        return {"ok": True}

    @app.delete("/api/projects/{project_id}")
    def delete_project(project_id: int):
        get_project(project_id)
        store.run("DELETE FROM project WHERE id=?", project_id)
        return {"ok": True}

    @app.post("/api/segments/{segment_id}/decision")
    def decide(segment_id: int, body: DecisionIn):
        segment, project = get_segment(segment_id)
        target = " ".join(body.target.split())
        if body.action == "confirm" and not target:
            raise HTTPException(422, "Write a translation before you confirm.")
        edited = target != segment["target"]
        lang = TargetLang(project["lang"])
        issues, points, origin = load_issues(segment["issues"]), segment["score"], segment["origin"]
        if edited:
            # The reviewer scored the old text, so its findings and score no longer apply.
            issues = check(segment["source"], target, lang, store.term_index(project["id"]).find(segment["source"]))
            points, origin = None, Origin.HUMAN.value
        decision, action = {
            "confirm": (Decision.CONFIRMED, "edited" if edited else "accepted"),
            "reject": (Decision.REJECTED, "rejected"),
            "reopen": (Decision.PENDING, "reopened"),
        }[body.action]
        if not store.decide(segment, project, target, decision, origin, issues, points, action, body.reason.strip()):
            raise HTTPException(409, "The model is still working on this segment.")
        if decision == Decision.CONFIRMED:
            store.fill(project["id"], segment, target, [i for i in issues if i.by == "check"])
            worker.wake()  # to look for a lesson
        return {"ok": True}

    @app.post("/api/segments/{segment_id}/marks", status_code=201)
    def add_mark(segment_id: int, body: MarkIn):
        """A person says what a name in the English must become. It applies to the whole project."""
        segment, project = get_segment(segment_id)
        english, chinese = " ".join(body.english.split()), " ".join(body.chinese.split()).strip("「」")
        if chinese and not re.search(r"[\u3400-\u9fff]", chinese):
            raise HTTPException(422, "Write the Chinese name, or leave it empty to keep the English one.")
        hits = store.term_index(project["id"]).marked([Term(english, chinese or english, mark=-1)]).find(segment["source"])
        written = next((h.text for h in hits if h.term.mark == -1), None)
        if written is None:
            longer = next((h.text for h in hits if english and english.lower() in h.text.lower()), None)
            raise HTTPException(422, f"Mark the whole name, {longer}." if longer else f"“{english}” is not in this sentence.")
        store.add_mark(segment, written if written.lower() == english.lower() else english, chinese, body.type)
        worker.wake()  # to look for a lesson when the sentence is already confirmed
        return {"ok": True}

    @app.delete("/api/marks/{mark_id}")
    def delete_mark(mark_id: int):
        if not store.run("DELETE FROM mark WHERE id=?", mark_id):
            raise HTTPException(404, "Mark not found.")
        return {"ok": True}

    @app.post("/api/projects/{project_id}/suggestions")
    def suggest(project_id: int):
        """Look for lessons again in every confirmed sentence of the project."""
        get_project(project_id)
        queued = store.queue_lessons(project_id)
        worker.wake()
        return {"queued": queued}

    @app.get("/api/suggestions")
    def suggestions(lang: TargetLang = TargetLang.TRADITIONAL_HK):
        return store.suggestions(lang.value)

    @app.post("/api/suggestions/{suggestion_id}")
    def decide_suggestion(suggestion_id: int, body: SuggestionIn):
        if not store.decide_suggestion(suggestion_id, body.status, " ".join(body.text.split())):
            raise HTTPException(404, "Suggestion not found.")
        return {"ok": True}

    @app.post("/api/segments/{segment_id}/retranslate")
    def retranslate(segment_id: int, body: RetranslateIn):
        _, project = get_segment(segment_id)
        changed = store.run(
            "UPDATE segment SET stage='new', decision='pending', score=NULL, issues='[]', instruction=? "
            "WHERE id=? AND stage='done'",
            body.instruction.strip() or "Translate it differently.", segment_id,
        )
        if not changed:
            raise HTTPException(409, "The model is still working on this segment.")
        requeue(project["id"])
        return {"ok": True}

    @app.get("/api/projects/{project_id}/export/{kind}")
    def export(project_id: int, kind: Literal["document", "xliff"]):
        project = get_project(project_id)
        segments = store.segments(project_id)
        path = Path(project["filename"])
        if kind == "xliff":
            return _download(
                export_xliff(project["filename"], project["lang"], segments),
                f"{path.stem}.{project['lang']}.xlf", "application/xliff+xml",
            )
        units: dict[int, list[str]] = {}
        for s in segments:
            usable = s["target"] and s["decision"] != Decision.REJECTED
            units.setdefault(s["unit"], []).append(s["target"] if usable else s["source"])
        data = write_units(project["filename"], project["content"], {i: join_sentences(p) for i, p in units.items()})
        return _download(data, f"{path.stem}.{project['lang']}{path.suffix}", "application/octet-stream")

    @app.get("/api/termbases")
    def termbases():
        rows = store.rows("""SELECT b.*, COUNT(t.id) AS terms FROM termbase b
            LEFT JOIN term t ON t.termbase_id=b.id GROUP BY b.id ORDER BY b.name""")
        return [{**r, "learned": r["name"] in LEARNED_LISTS.values()} for r in rows]

    @app.get("/api/termbases/{termbase_id}/terms")
    def terms(termbase_id: int, q: str = ""):
        where = ("termbase_id=? AND (instr(lower(source), lower(?)) OR instr(lower(aliases), lower(?)) "
                 "OR instr(target, ?) OR instr(japanese, ?))")
        args = (termbase_id, q, q, q, q)
        total = store.one(f"SELECT COUNT(*) AS n FROM term WHERE {where}", *args)["n"]
        rows = store.rows(f"SELECT * FROM term WHERE {where} ORDER BY source LIMIT {PAGE}", *args)
        return {"total": total, "terms": [{**r, "aliases": json.loads(r["aliases"]), "accepted": json.loads(r["accepted"])} for r in rows]}

    @app.post("/api/termbases", status_code=201)
    def upload_termbase(
        name: Annotated[str, Form()], level: Annotated[Literal[LEVELS], Form()], file: Annotated[UploadFile, File()],
    ):
        if not name.strip():
            raise HTTPException(422, "Give the list a name.")
        if name.strip() in LEARNED_LISTS.values():
            raise HTTPException(422, "The app keeps that list itself. Choose another name.")
        try:
            parsed = parse_termbase(file.filename or "", _read(file))
        except TermFileError as e:
            raise HTTPException(422, str(e)) from e
        store.add_termbase(name.strip(), level, parsed.terms)
        return {"terms": len(parsed.terms), "warnings": parsed.warnings}

    @app.delete("/api/termbases/{termbase_id}")
    def delete_termbase(termbase_id: int):
        if termbase_id in {store.learned_list(lang.value) for lang in TargetLang}:
            raise HTTPException(409, "Remove these names on the Suggestions page.")
        if not store.delete_termbase(termbase_id):
            raise HTTPException(404, "Term list not found.")
        return {"ok": True}

    @app.get("/api/tm")
    def search_memory(lang: TargetLang = TargetLang.TRADITIONAL_HK, q: str = ""):
        where = "lang=? AND (instr(lower(source), lower(?)) OR instr(target, ?))"
        total = store.one(f"SELECT COUNT(*) AS n FROM tm_unit WHERE {where}", lang.value, q, q)["n"]
        units = store.rows(
            f"SELECT source, target, updated_at FROM tm_unit WHERE {where} ORDER BY updated_at DESC LIMIT {PAGE}",
            lang.value, q, q,
        )
        return {"total": total, "units": units}

    @app.post("/api/tm/import")
    def import_memory(lang: Annotated[TargetLang, Form()], file: Annotated[UploadFile, File()]):
        try:
            units = parse_tmx(_read(file), lang.value)
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(422, "This is not a readable TMX file.") from e
        store.remember(units, lang.value)
        return {"imported": len(units)}

    @app.get("/api/tm/export")
    def export_memory(lang: TargetLang = TargetLang.TRADITIONAL_HK):
        return _download(export_tmx(store.tm_units(lang.value), lang.value), f"memory.{lang.value}.tmx", "application/xml")

    @app.get("/api/feedback/export")
    def export_feedback():
        rows = store.rows("SELECT * FROM feedback ORDER BY id")
        out = io.StringIO()
        columns = ["id", "created_at", "project", "translator", "reviewer", "source", "machine_target",
                   "final_target", "score", "action", "reason", "segment_id"]
        writer = csv.DictWriter(out, columns)
        writer.writeheader()
        writer.writerows(rows)
        return _download(out.getvalue().encode("utf-8-sig"), "feedback.csv", "text/csv")

    app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True), name="ui")
    return app
