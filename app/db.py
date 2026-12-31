"""SQLite storage. Each call opens its own connection, so the worker and web threads stay independent."""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .domain import Decision, Issue, Lesson, Origin, Stage
from .learn import LEARNED_LISTS, Edit, Suggestion, SuggestionStatus
from .terms import Term, TermIndex
from .tm import Memory, normalise

# AUTOINCREMENT never reuses an id, so a late write for a deleted project cannot reach a new one.
SCHEMA = """
CREATE TABLE IF NOT EXISTS project (
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, filename TEXT NOT NULL, content BLOB NOT NULL,
  lang TEXT NOT NULL, translator TEXT NOT NULL, reviewer TEXT NOT NULL, style TEXT NOT NULL DEFAULT '',
  reference TEXT NOT NULL DEFAULT '', use_memory INTEGER NOT NULL DEFAULT 1, use_drafts INTEGER NOT NULL DEFAULT 1,
  status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','ready','failed')),
  error TEXT NOT NULL DEFAULT '', analysis TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS segment (
  id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL REFERENCES project ON DELETE CASCADE,
  ord INTEGER NOT NULL, unit INTEGER NOT NULL, source TEXT NOT NULL, target TEXT NOT NULL DEFAULT '',
  draft TEXT NOT NULL DEFAULT '', candidate TEXT NOT NULL DEFAULT '', origin TEXT NOT NULL DEFAULT '', match_percent INTEGER NOT NULL DEFAULT 0,
  stage TEXT NOT NULL DEFAULT 'new' CHECK (stage IN ('new','translated','to_fix','fixed','done')),
  decision TEXT NOT NULL DEFAULT 'pending' CHECK (decision IN ('pending','confirmed','rejected')),
  issues TEXT NOT NULL DEFAULT '[]', score INTEGER, instruction TEXT NOT NULL DEFAULT '',
  lesson TEXT NOT NULL DEFAULT '',
  UNIQUE (project_id, ord));
CREATE TABLE IF NOT EXISTS termbase (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE,
  level TEXT NOT NULL CHECK (level IN ('project','department','company')));
CREATE TABLE IF NOT EXISTS term (
  id INTEGER PRIMARY KEY, termbase_id INTEGER NOT NULL REFERENCES termbase ON DELETE CASCADE,
  source TEXT NOT NULL, target TEXT NOT NULL, aliases TEXT NOT NULL, accepted TEXT NOT NULL,
  kind TEXT NOT NULL, dnt INTEGER NOT NULL, japanese TEXT NOT NULL DEFAULT '', soft INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS term_by_list ON term (termbase_id, source);
CREATE TABLE IF NOT EXISTS project_termbase (
  project_id INTEGER NOT NULL REFERENCES project ON DELETE CASCADE,
  termbase_id INTEGER NOT NULL REFERENCES termbase ON DELETE CASCADE, PRIMARY KEY (project_id, termbase_id));
CREATE TABLE IF NOT EXISTS tm_unit (
  source TEXT NOT NULL, lang TEXT NOT NULL, target TEXT NOT NULL,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (source, lang));
CREATE TABLE IF NOT EXISTS feedback (
  id INTEGER PRIMARY KEY, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, project TEXT NOT NULL,
  translator TEXT NOT NULL, reviewer TEXT NOT NULL, source TEXT NOT NULL, machine_target TEXT NOT NULL,
  final_target TEXT NOT NULL, score INTEGER, action TEXT NOT NULL, reason TEXT NOT NULL,
  segment_id INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS answer (  -- every usable model answer; rows are only ever added
  id INTEGER PRIMARY KEY, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, request TEXT NOT NULL,
  task TEXT NOT NULL, model TEXT NOT NULL, source TEXT NOT NULL, text TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS answer_by_request ON answer (request, id);
CREATE TABLE IF NOT EXISTS suggestion (  -- text is what is applied: the Chinese name, or the style rule
  id INTEGER PRIMARY KEY, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, lang TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('term','style')), english TEXT NOT NULL, wrong TEXT NOT NULL,
  chinese TEXT NOT NULL, type TEXT NOT NULL, text TEXT NOT NULL, evidence TEXT NOT NULL,
  against INTEGER NOT NULL, replaces TEXT NOT NULL, soft INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','dismissed')),
  UNIQUE (lang, kind, english, wrong, chinese));
CREATE TABLE IF NOT EXISTS mark (  -- names a person marked in one project; no Chinese means keep the English
  id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES project ON DELETE CASCADE,
  english TEXT NOT NULL COLLATE NOCASE, chinese TEXT NOT NULL, type TEXT NOT NULL, UNIQUE (project_id, english));
"""


_ADDED = (  # after the first version
    ("project", "style", "TEXT NOT NULL DEFAULT ''"), ("project", "reference", "TEXT NOT NULL DEFAULT ''"),
    ("term", "japanese", "TEXT NOT NULL DEFAULT ''"), ("project", "use_memory", "INTEGER NOT NULL DEFAULT 1"),
    ("segment", "draft", "TEXT NOT NULL DEFAULT ''"), ("feedback", "segment_id", "INTEGER NOT NULL DEFAULT 0"),
    ("project", "use_drafts", "INTEGER NOT NULL DEFAULT 1"), ("segment", "lesson", "TEXT NOT NULL DEFAULT ''"),
    ("term", "soft", "INTEGER NOT NULL DEFAULT 0"), ("suggestion", "soft", "INTEGER NOT NULL DEFAULT 0"),
)


class SegmentGone(RuntimeError):
    """The project was deleted while the worker was busy with it."""


class Store:
    def __init__(self, path: str):
        self._path = path
        self._indexes: dict[tuple[int, ...], TermIndex] = {}  # emptied when any list changes
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.tx() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript(SCHEMA)
            for table, column, kind in _ADDED:
                if column in {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}:
                    continue
                c.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
                if column == "draft":  # The feedback log has the machine's text where a person replaced it.
                    c.execute("UPDATE segment SET draft=target WHERE origin<>'human'")
                    c.execute("""UPDATE segment SET draft=COALESCE((
                        SELECT f.machine_target FROM feedback f JOIN project p ON p.name=f.project
                        WHERE p.id=segment.project_id AND f.source=segment.source ORDER BY f.id LIMIT 1), '')
                        WHERE origin='human'""")
                if column == "lesson":  # Sentences confirmed before lessons were automatic
                    c.execute("UPDATE segment SET lesson=? WHERE decision='confirmed' AND draft<>''", (Lesson.QUEUED.value,))

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        c = sqlite3.connect(self._path, timeout=30)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        try:
            with c:
                yield c
        finally:
            c.close()

    def rows(self, sql: str, *args) -> list[dict]:
        with self.tx() as c:
            return [dict(r) for r in c.execute(sql, args)]

    def one(self, sql: str, *args) -> dict | None:
        found = self.rows(sql, *args)
        return found[0] if found else None

    def run(self, sql: str, *args) -> int:
        with self.tx() as c:
            return c.execute(sql, args).rowcount

    # Projects

    def create_project(
        self, name: str, filename: str, content: bytes, lang: str, translator: str, reviewer: str, style: str,
        analysis: list[dict], termbase_ids: list[int], segments: list[tuple[int, str]], use_memory: bool = True,
        use_drafts: bool = True,
    ) -> int:
        with self.tx() as c:
            project_id = c.execute(
                "INSERT INTO project (name, filename, content, lang, translator, reviewer, style, analysis, use_memory, use_drafts) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (name, filename, content, lang, translator, reviewer, style, json.dumps(analysis), use_memory, use_drafts),
            ).lastrowid
            c.executemany(
                "INSERT INTO project_termbase VALUES (?,?)", [(project_id, t) for t in termbase_ids]
            )
            c.executemany(
                "INSERT INTO segment (project_id, ord, unit, source) VALUES (?,?,?,?)",
                [(project_id, i, unit, source) for i, (unit, source) in enumerate(segments)],
            )
        return project_id

    def segments(self, project_id: int, stage: Stage | None = None) -> list[dict]:
        where = "" if stage is None else f" AND stage='{stage.value}'"
        return self.rows(f"SELECT * FROM segment WHERE project_id=?{where} ORDER BY ord", project_id)

    def set_stage(self, segment_id: int, stage: Stage, **values) -> None:
        """Worker writes. Columns come from code, never from a request."""
        if "issues" in values:
            values["issues"] = dump_issues(values["issues"])
        if "target" in values:
            values["draft"] = values["target"]  # kept when a person edits the target
        names = "".join(f", {k}=?" for k in values)
        if not self.run(f"UPDATE segment SET stage=?{names} WHERE id=?", stage.value, *values.values(), segment_id):
            raise SegmentGone

    def decide(
        self, segment: dict, project: dict, target: str, decision: Decision, origin: str,
        issues: list[Issue], score: int | None, action: str, reason: str,
    ) -> bool:
        """Record a person's decision. Returns False when the worker still owns the segment."""
        lesson = Lesson.QUEUED if decision == Decision.CONFIRMED and segment["draft"] else Lesson.NONE
        with self.tx() as c:
            changed = c.execute(
                "UPDATE segment SET target=?, decision=?, origin=?, issues=?, score=?, lesson=? WHERE id=? AND stage='done'",
                (target, decision.value, origin, dump_issues(issues), score, lesson.value, segment["id"]),
            ).rowcount
            if not changed:
                return False
            # A lesson that rests on this sentence alone is out of date. It comes back if the new text still shows it.
            c.execute("DELETE FROM suggestion WHERE status='pending' AND lang=? AND NOT EXISTS "
                      "(SELECT 1 FROM json_each(evidence) WHERE json_extract(value, '$.id')<>?)", (project["lang"], segment["id"]))
            c.execute(
                "INSERT INTO feedback (project, translator, reviewer, source, machine_target, final_target, "
                "score, action, reason, segment_id) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (project["name"], project["translator"], project["reviewer"], segment["source"],
                 segment["draft"] or segment["target"], target, segment["score"], action, reason, segment["id"]),
            )
            if decision == Decision.CONFIRMED:
                self._remember(c, {segment["source"]: target}, project["lang"])
        return True

    def fill(self, project_id: int, segment: dict, target: str, issues: list[Issue]) -> None:
        """Copy a confirmed translation to identical sentences that nobody has decided on."""
        self.run(
            "UPDATE segment SET target=?, origin=?, issues=?, score=NULL WHERE project_id=? AND source=? AND id<>? "
            "AND stage='done' AND decision='pending'",
            target, Origin.REPEAT.value, dump_issues(issues), project_id, segment["source"], segment["id"],
        )

    # Saved answers

    def saved_answer(self, request: str) -> str | None:
        found = self.one("SELECT text FROM answer WHERE request=? ORDER BY id DESC LIMIT 1", request)
        return found["text"] if found else None

    def save_answer(self, request: str, task: str, model: str, source: str, text: str) -> None:
        self.run("INSERT INTO answer (request, task, model, source, text) VALUES (?,?,?,?,?)", request, task, model, source, text)

    # Learning from edits

    def start_lessons(self) -> tuple[dict, set[int]] | None:
        """Take every waiting sentence of one project. A sentence confirmed again meanwhile goes back to queued."""
        project = self.one("SELECT p.* FROM project p JOIN segment s ON s.project_id=p.id WHERE s.lesson IN (?,?) ORDER BY p.id LIMIT 1",
                           Lesson.QUEUED.value, Lesson.READING.value)
        if project is None:
            return None
        self.run("UPDATE segment SET lesson=? WHERE project_id=? AND lesson=?", Lesson.READING.value, project["id"], Lesson.QUEUED.value)
        rows = self.rows("SELECT id FROM segment WHERE project_id=? AND lesson=?", project["id"], Lesson.READING.value)
        return project, {r["id"] for r in rows}

    def finish_lessons(self, project_id: int, result: Lesson) -> None:
        self.run("UPDATE segment SET lesson=? WHERE project_id=? AND lesson=?", result.value, project_id, Lesson.READING.value)

    def queue_lessons(self, project_id: int) -> int:
        return self.run("UPDATE segment SET lesson=? WHERE project_id=? AND decision='confirmed' AND draft<>''", Lesson.QUEUED.value, project_id)

    def confirmed(self, lang: str) -> list[Edit]:
        """Every confirmed sentence, with the machine's text beside the person's."""
        return [Edit(**r) for r in self.rows(
            "SELECT s.id, s.project_id, s.source, s.draft, s.target AS final, COALESCE((SELECT f.reason FROM feedback f "
            "WHERE f.segment_id=s.id AND f.reason<>'' ORDER BY f.id DESC LIMIT 1), '') AS reason "
            "FROM segment s JOIN project p ON p.id=s.project_id "
            "WHERE p.lang=? AND s.decision='confirmed' AND s.draft<>'' ORDER BY s.id", lang,
        )]

    def add_suggestions(self, lang: str, found: list[Suggestion]) -> int:
        """Add new ones and refresh the evidence of pending ones. A decided one is never asked again."""
        with self.tx() as c:
            before = c.execute("SELECT COUNT(*) FROM suggestion").fetchone()[0]
            c.executemany(
                "INSERT INTO suggestion (lang, kind, english, wrong, chinese, type, text, evidence, against, replaces, soft) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO UPDATE SET evidence=excluded.evidence, "
                "against=excluded.against, replaces=excluded.replaces, soft=excluded.soft, type=excluded.type WHERE status='pending'",
                [(lang, s.kind, s.english, s.wrong, s.chinese, s.type, s.text,
                  json.dumps([e.model_dump() for e in s.evidence], ensure_ascii=False), s.against, s.replaces, s.soft) for s in found],
            )
            return c.execute("SELECT COUNT(*) FROM suggestion").fetchone()[0] - before

    def suggestions(self, lang: str) -> list[dict]:
        rows = self.rows("SELECT * FROM suggestion WHERE lang=? ORDER BY id DESC", lang)
        return [{**r, "evidence": json.loads(r["evidence"])} for r in rows]

    def approved_rules(self, lang: str) -> list[str]:
        return [r["text"] for r in self.rows(
            "SELECT text FROM suggestion WHERE lang=? AND kind='style' AND status='approved' ORDER BY id", lang)]

    def learned_list(self, lang: str) -> int | None:
        found = self.one("SELECT id FROM termbase WHERE name=?", LEARNED_LISTS[lang])
        return found["id"] if found else None

    def decide_suggestion(self, suggestion_id: int, status: SuggestionStatus, text: str) -> bool:
        """Approved names are rebuilt into one term list, so the list always equals what was approved."""
        row = self.one("SELECT * FROM suggestion WHERE id=?", suggestion_id)
        if row is None:
            return False
        self.run("UPDATE suggestion SET status=?, text=? WHERE id=?", status.value, text or row["text"], suggestion_id)
        if row["kind"] == "term":
            if status == SuggestionStatus.APPROVED:  # One English name has one approved translation.
                self.run("UPDATE suggestion SET status='dismissed' WHERE lang=? AND kind='term' AND id<>? "
                         "AND lower(english)=lower(?)", row["lang"], suggestion_id, row["english"])
            approved = self.rows(
                "SELECT english, text, type, soft FROM suggestion WHERE lang=? AND kind='term' AND status='approved' ORDER BY id",
                row["lang"])
            self.add_termbase(LEARNED_LISTS[row["lang"]], "project", [
                Term(r["english"], r["text"], kind="" if r["type"] == "Other" else r["type"],
                     dnt=r["text"] == r["english"], soft=bool(r["soft"])) for r in approved])
        return True

    # Terms and memory

    def add_termbase(self, name: str, level: str, terms: list[Term]) -> int:
        """Uploading a list under an existing name replaces its entries."""
        with self.tx() as c:
            c.execute(
                "INSERT INTO termbase (name, level) VALUES (?,?) ON CONFLICT(name) DO UPDATE SET level=excluded.level",
                (name, level),
            )
            termbase_id = c.execute("SELECT id FROM termbase WHERE name=?", (name,)).fetchone()[0]
            c.execute("DELETE FROM term WHERE termbase_id=?", (termbase_id,))
            c.executemany(
                "INSERT INTO term (termbase_id, source, target, aliases, accepted, kind, dnt, japanese, soft) VALUES (?,?,?,?,?,?,?,?,?)",
                [(termbase_id, t.source, t.target, json.dumps(t.aliases), json.dumps(t.accepted), t.kind, t.dnt, t.japanese, t.soft)
                 for t in terms],
            )
        self._indexes = {}
        return termbase_id

    def delete_termbase(self, termbase_id: int) -> bool:
        deleted = self.run("DELETE FROM termbase WHERE id=?", termbase_id)
        self._indexes = {}
        return bool(deleted)

    def term_index(self, project_id: int) -> TermIndex:
        """The project's lists, with the names a person marked in it."""
        return self.list_index(project_id).marked(self.marks(project_id))

    def marks(self, project_id: int) -> list[Term]:
        return [
            Term(r["english"], r["chinese"] or r["english"], kind="" if r["type"] == "Other" else r["type"],
                 dnt=not r["chinese"], termbase="marked by you", mark=r["id"])
            for r in self.rows("SELECT * FROM mark WHERE project_id=? ORDER BY id", project_id)
        ]

    def add_mark(self, segment: dict, english: str, chinese: str, type: str) -> None:
        """Marking a name again replaces the earlier mark."""
        self.run("INSERT INTO mark (project_id, english, chinese, type) VALUES (?,?,?,?) "
                 "ON CONFLICT DO UPDATE SET english=excluded.english, chinese=excluded.chinese, type=excluded.type",
                 segment["project_id"], english, chinese, type)
        self.run("UPDATE segment SET lesson=? WHERE id=? AND decision='confirmed' AND draft<>''", Lesson.QUEUED.value, segment["id"])

    def list_index(self, project_id: int) -> TermIndex:
        indexes = self._indexes
        lists = self.rows("SELECT termbase_id AS id FROM project_termbase WHERE project_id=? ORDER BY 1", project_id)
        key = tuple(r["id"] for r in lists)
        if key not in indexes:
            indexes[key] = self._load_index(project_id)
        return indexes[key]

    def _load_index(self, project_id: int) -> TermIndex:
        rows = self.rows(
            "SELECT t.*, b.name AS termbase, b.level FROM term t JOIN termbase b ON b.id=t.termbase_id "
            "JOIN project_termbase p ON p.termbase_id=b.id WHERE p.project_id=? ORDER BY t.id", project_id,
        )
        return TermIndex([
            Term(r["source"], r["target"], tuple(json.loads(r["aliases"])), tuple(json.loads(r["accepted"])),
                 r["kind"], bool(r["dnt"]), r["japanese"], r["termbase"], r["level"], bool(r["soft"]))
            for r in rows
        ])

    def tm_units(self, lang: str) -> dict[str, str]:
        return {r["source"]: r["target"] for r in self.rows("SELECT * FROM tm_unit WHERE lang=?", lang)}

    def memory(self, lang: str) -> Memory:
        return Memory(self.tm_units(lang))

    def remember(self, units: dict[str, str], lang: str) -> None:
        with self.tx() as c:
            self._remember(c, units, lang)

    @staticmethod
    def _remember(c: sqlite3.Connection, units: dict[str, str], lang: str) -> None:
        c.executemany(
            "INSERT INTO tm_unit (source, lang, target) VALUES (?,?,?) ON CONFLICT(source, lang) "
            "DO UPDATE SET target=excluded.target, updated_at=CURRENT_TIMESTAMP",
            [(normalise(s), lang, t) for s, t in units.items()],
        )


def dump_issues(issues: list[Issue]) -> str:
    return json.dumps([i.model_dump() for i in issues], ensure_ascii=False)


def load_issues(text: str) -> list[Issue]:
    return [Issue(**i) for i in json.loads(text)]
