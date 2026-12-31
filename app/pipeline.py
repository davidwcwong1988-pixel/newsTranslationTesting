"""The orchestrator: plain code that moves every segment through Stage.

It finishes one stage for the whole document before the next one starts. Both models are about
19 GB, so most PCs hold one at a time, and this order loads each model at most twice per document.
Progress is saved after every segment, so a restart or a retry continues where it stopped.
"""

import logging
import threading

from .db import SegmentGone, Store, load_issues
from .domain import Issue, Lesson, Origin, Severity, Stage, TargetLang, fixable, score
from .learn import Proposal, verify
from .llm import Client, LLMError, ReviewUnreadable
from .qa import check
from .terms import quote_horses
from .tm import Memory, normalise

log = logging.getLogger(__name__)
CONTEXT_SEGMENTS = 5  # enough for a list item to see its heading


class Pipeline:
    def __init__(self, store: Store, client: Client):
        self._store = store
        self._client = client

    def run(self, project: dict) -> None:
        lang = TargetLang(project["lang"])
        terms = self._store.term_index(project["id"])
        self._translate(project, lang, terms)
        self._review(project, lang, terms, Stage.TRANSLATED)
        self._fix(project, lang, terms)
        self._review(project, lang, terms, Stage.FIXED)

    def learn(self) -> bool:
        """Turn newly confirmed sentences into suggestions. Returns False when none are waiting."""
        work = self._store.start_lessons()
        if work is None:
            return False
        project, ids = work
        lang = TargetLang(project["lang"])
        result = Lesson.FAILED
        try:
            own = [s for s in self._store.confirmed(lang.value) if s.id in ids]
            marks = [Proposal(kind="term", english=t.source, chinese=t.target, type=t.kind or "Other", marked=True)
                     for t in self._store.marks(project["id"])]
            proposals, complete = self._client.propose(project["reviewer"] or project["translator"], own, lang)
            # Read the sentences again, because a person may have changed one while the model was thinking.
            found = verify(marks + proposals, self._store.confirmed(lang.value), self._store.list_index(project["id"]))
            self._store.add_suggestions(lang.value, found)
            result = Lesson.DONE if complete else Lesson.FAILED
        except LLMError as e:
            log.warning("no lessons for project %s: %s", project["id"], e)
        except Exception:
            log.exception("lessons for project %s failed", project["id"])
        self._store.finish_lessons(project["id"], result)
        return True

    def _translate(self, project: dict, lang: TargetLang, terms) -> None:
        segments = self._store.segments(project["id"])
        memory = self._store.memory(project["lang"]) if project["use_memory"] else Memory({})
        drafts = {
            normalise(s["source"]): s["target"] for s in segments
            if s["stage"] != Stage.NEW and s["decision"] != "rejected"
        }
        for i, s in enumerate(segments):
            if s["stage"] != Stage.NEW:
                continue
            key = normalise(s["source"])
            matches = memory.best(s["source"])
            percent = matches[0].percent if matches else 0
            hits = terms.find(s["source"])
            if not any(c.isalpha() for c in s["source"]):
                target, origin = s["source"], Origin.REPEAT
            elif percent == 100 and not s["instruction"]:
                target, origin = matches[0].target, Origin.TM
            elif key in drafts and not s["instruction"]:
                target, origin = drafts[key], Origin.REPEAT
            else:
                before = [(p["source"], p["target"]) for p in segments[max(0, i - CONTEXT_SEGMENTS):i]]
                after = segments[i + 1]["source"] if i + 1 < len(segments) else ""
                target, saved = self._client.translate(
                    project["translator"], s["source"], lang, hits, matches, before, after,
                    s["instruction"], project["style"], fresh=bool(s["instruction"]) or not project["use_drafts"],
                )
                target, origin = quote_horses(target, hits), Origin.SAVED if saved else Origin.LLM
            s["target"] = drafts[key] = target
            # A person already approved memory matches, so only the code checks run on them.
            stage = Stage.DONE if origin == Origin.TM else Stage.TRANSLATED
            self._store.set_stage(
                s["id"], stage, target=target, origin=origin.value, match_percent=percent,
                issues=check(s["source"], target, lang, hits), score=None, instruction="",
            )

    def _judge(self, project: dict, lang: TargetLang, source: str, target: str, hits) -> tuple[list[Issue], int | None]:
        """Return the issues and the score. There is no score unless a reviewer model read the text."""
        issues = check(source, target, lang, hits)
        if not project["reviewer"] or not any(c.isalpha() for c in source):
            return issues, None
        try:
            issues += self._client.review(
                project["reviewer"], source, target, lang, hits, project["style"], fresh=not project["use_drafts"])
        except ReviewUnreadable:
            issues.append(Issue(
                category="review", severity=Severity.INFO, needs_human=True,
                message="The reviewer model gave no usable answer.",
            ))
            return issues, None
        return issues, score(issues)

    def _review(self, project: dict, lang: TargetLang, terms, stage: Stage) -> None:
        for s in self._store.segments(project["id"], stage):
            hits = terms.find(s["source"])
            if stage == Stage.TRANSLATED:
                issues, points = self._judge(project, lang, s["source"], s["target"], hits)
                following = Stage.TO_FIX if fixable(issues) else Stage.DONE
                self._store.set_stage(s["id"], following, issues=issues, score=points)
                continue
            issues, points = self._judge(project, lang, s["source"], s["candidate"], hits)
            old = load_issues(s["issues"])
            # A fix can make things worse, so keep it only when it scores higher.
            if score(issues) > score(old):
                self._store.set_stage(
                    s["id"], Stage.DONE, target=s["candidate"], origin=Origin.LLM_FIXED.value,
                    issues=issues, score=points, candidate="",
                )
            else:
                self._store.set_stage(s["id"], Stage.DONE, candidate="")

    def _fix(self, project: dict, lang: TargetLang, terms) -> None:
        for s in self._store.segments(project["id"], Stage.TO_FIX):
            hits = terms.find(s["source"])
            candidate = self._client.fix(
                project["translator"], s["source"], s["target"], lang, hits,
                fixable(load_issues(s["issues"])), project["style"], fresh=not project["use_drafts"],
            )
            self._store.set_stage(s["id"], Stage.FIXED, candidate=quote_horses(candidate, hits))


class Worker:
    """One background thread, because one local GPU serves one request at a time."""

    def __init__(self, store: Store, pipeline: Pipeline):
        self._store = store
        self._pipeline = pipeline
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def wake(self) -> None:
        self._wake.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            self._wake.clear()
            if self._pipeline.learn():
                continue
            project = self._store.one(
                "SELECT * FROM project WHERE status IN ('queued','running') ORDER BY status DESC, id LIMIT 1"
            )
            if project is None:
                self._wake.wait()
                continue
            self._run(project)

    def _run(self, project: dict) -> None:
        self._set(project["id"], "running")
        try:
            self._pipeline.run(project)
        except SegmentGone:
            log.info("project %s was deleted during its run", project["id"])
        except LLMError as e:
            self._set(project["id"], "failed", str(e))
        except Exception as e:
            log.exception("project %s failed", project["id"])
            self._set(project["id"], "failed", f"Unexpected error: {e}")
        else:
            # A retranslate request that arrived during the run leaves a new segment behind.
            left = self._store.one(
                "SELECT 1 FROM segment WHERE project_id=? AND stage<>'done' LIMIT 1", project["id"]
            )
            self._set(project["id"], "queued" if left else "ready")

    def _set(self, project_id: int, status: str, error: str = "") -> None:
        self._store.run("UPDATE project SET status=?, error=? WHERE id=?", status, error, project_id)
