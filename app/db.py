"""SQLite storage. Each call opens its own connection, so the worker and web threads stay independent."""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .domain import Decision, Issue, Stage
from .terms import Term, TermIndex
from .tm import Memory, normalise

# AUTOINCREMENT never reuses an id, so a late write for a deleted project cannot reach a new one.
SCHEMA = """
CREATE TABLE IF NOT EXISTS project (
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, filename TEXT NOT NULL, content BLOB NOT NULL,
  lang TEXT NOT NULL, translator TEXT NOT NULL, reviewer TEXT NOT NULL, style TEXT NOT NULL DEFAULT '',
  reference TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','ready','failed')),
  error TEXT NOT NULL DEFAULT '', analysis TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS segment (
  id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL REFERENCES project ON DELETE CASCADE,
  ord INTEGER NOT NULL, unit INTEGER NOT NULL, source TEXT NOT NULL, target TEXT NOT NULL DEFAULT '',
  candidate TEXT NOT NULL DEFAULT '', origin TEXT NOT NULL DEFAULT '', match_percent INTEGER NOT NULL DEFAULT 0,
  stage TEXT NOT NULL DEFAULT 'new' CHECK (stage IN ('new','translated','to_fix','fixed','done')),
  decision TEXT NOT NULL DEFAULT 'pending' CHECK (decision IN ('pending','confirmed','rejected')),
  issues TEXT NOT NULL DEFAULT '[]', score INTEGER, instruction TEXT NOT NULL DEFAULT '',
  UNIQUE (project_id, ord));
CREATE TABLE IF NOT EXISTS termbase (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE,
  level TEXT NOT NULL CHECK (level IN ('project','department','company')));
CREATE TABLE IF NOT EXISTS term (
  id INTEGER PRIMARY KEY, termbase_id INTEGER NOT NULL REFERENCES termbase ON DELETE CASCADE,
  source TEXT NOT NULL, target TEXT NOT NULL, aliases TEXT NOT NULL, accepted TEXT NOT NULL,
  kind TEXT NOT NULL, dnt INTEGER NOT NULL, japanese TEXT NOT NULL DEFAULT '');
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
  final_target TEXT NOT NULL, score INTEGER, action TEXT NOT NULL, reason TEXT NOT NULL);
"""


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
            for table, column in (("project", "style"), ("project", "reference"), ("term", "japanese")):  # added after the first version
                if column not in {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")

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
        analysis: list[dict], termbase_ids: list[int], segments: list[tuple[int, str]],
    ) -> int:
        with self.tx() as c:
            project_id = c.execute(
                "INSERT INTO project (name, filename, content, lang, translator, reviewer, style, analysis) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (name, filename, content, lang, translator, reviewer, style, json.dumps(analysis)),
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
        names = "".join(f", {k}=?" for k in values)
        if not self.run(f"UPDATE segment SET stage=?{names} WHERE id=?", stage.value, *values.values(), segment_id):
            raise SegmentGone

    def decide(
        self, segment: dict, project: dict, target: str, decision: Decision, origin: str,
        issues: list[Issue], score: int | None, action: str, reason: str,
    ) -> bool:
        """Record a person's decision. Returns False when the worker still owns the segment."""
        with self.tx() as c:
            changed = c.execute(
                "UPDATE segment SET target=?, decision=?, origin=?, issues=?, score=? WHERE id=? AND stage='done'",
                (target, decision.value, origin, dump_issues(issues), score, segment["id"]),
            ).rowcount
            if not changed:
                return False
            c.execute(
                "INSERT INTO feedback (project, translator, reviewer, source, machine_target, final_target, "
                "score, action, reason) VALUES (?,?,?,?,?,?,?,?,?)",
                (project["name"], project["translator"], project["reviewer"], segment["source"],
                 segment["target"], target, segment["score"], action, reason),
            )
            if decision == Decision.CONFIRMED:
                self._remember(c, {segment["source"]: target}, project["lang"])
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
                "INSERT INTO term (termbase_id, source, target, aliases, accepted, kind, dnt, japanese) VALUES (?,?,?,?,?,?,?,?)",
                [(termbase_id, t.source, t.target, json.dumps(t.aliases), json.dumps(t.accepted), t.kind, t.dnt, t.japanese)
                 for t in terms],
            )
        self._indexes = {}
        return termbase_id

    def delete_termbase(self, termbase_id: int) -> bool:
        deleted = self.run("DELETE FROM termbase WHERE id=?", termbase_id)
        self._indexes = {}
        return bool(deleted)

    def term_index(self, project_id: int) -> TermIndex:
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
                 r["kind"], bool(r["dnt"]), r["japanese"], r["termbase"], r["level"])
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
