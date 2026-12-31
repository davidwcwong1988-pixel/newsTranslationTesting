"""Drive the real HTTP API and worker against a scripted model server."""

import json
import sqlite3
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Config
from app.db import _ADDED
from app.main import create_app


class FakeModels:
    """Answers like an OpenAI-compatible server. `translate`, `fix` and `errors` set the replies."""

    def __init__(self):
        self.calls, self.up, self.can_think = [], True, True
        self.translate, self.fix, self.errors = {}, {}, {}
        self.cut_off, self.systems = set(), []
        self.proposals = ()
        self.on_call = lambda: None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if not self.up:
            raise httpx.ConnectError("down")
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "translator"}, {"id": "reviewer"}]})
        body = json.loads(request.content)
        if "reasoning_effort" in body and not self.can_think:
            return httpx.Response(400, json={"error": {"message": "model does not support thinking"}})
        user = body["messages"][1]["content"]
        about = body.get("response_format", {}).get("json_schema", {}).get("name")
        if about in ("names", "suggestions"):
            mine = [p for p in self.proposals if ("type" in p) == (about == "names")]
            text = self.proposals if isinstance(self.proposals, str) else json.dumps({about: mine})
            return httpx.Response(200, json={"choices": [{"message": {"content": text}, "finish_reason": "stop"}]})
        source = user.split("<source>")[1].split("</source>")[0]
        fixing = "Problems to fix" in user
        self.on_call()
        self.calls.append((body["model"], "fix" if fixing else "run", source, user))
        self.systems.append(body["messages"][0]["content"])
        if body["model"] == "reviewer":
            target = user.split("<translation>")[1].split("</translation>")[0]
            answer = self.errors.get(target, {"errors": []})
            text = answer if isinstance(answer, str) else json.dumps(answer)
        else:
            text = (self.fix if fixing else self.translate).get(source, "這是一句正確的中文翻譯")
        reason = "length" if source in self.cut_off else "stop"
        return httpx.Response(200, json={"choices": [{"message": {"content": text}, "finish_reason": reason}]})


@pytest.fixture
def models(monkeypatch):
    monkeypatch.setattr("app.llm.RETRY_WAITS", (0, 0))
    return FakeModels()


@pytest.fixture
def config(tmp_path):
    return Config(str(tmp_path / "a.db"), "http://llm/v1", "k", "translator", "reviewer", "none", "low", 5)


@pytest.fixture
def api(models, config):
    with TestClient(create_app(config, httpx.MockTransport(models))) as client:
        yield client


def start(api, text, **data) -> int:
    r = api.post("/api/projects", data={"text": text, "reviewer": "reviewer", **data})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def finish(api, project_id, status="ready") -> dict:
    for _ in range(200):
        project = api.get(f"/api/projects/{project_id}").json()
        if project["status"] == status:
            return project
        time.sleep(0.02)
    raise AssertionError(project)


def test_error_is_fixed_once_and_rescored(api, models):
    models.translate["Rates rose."] = "利率下跌。"
    models.fix["Rates rose."] = "利率上升。"
    models.errors["利率下跌。"] = {"errors": [{"category": "mistranslation", "severity": "critical", "explanation": "rose"}]}
    s = finish(api, start(api, "Rates rose."))["segments"][0]
    assert (s["target"], s["score"], s["origin"], s["issues"]) == ("利率上升。", 100, "llm_fixed", [])


def test_worse_fix_is_discarded(api, models):
    models.translate["Rates rose."] = "利率變。"
    models.fix["Rates rose."] = ""
    models.errors["利率變。"] = {"errors": [{"category": "other", "severity": "major", "explanation": "vague"}]}
    s = finish(api, start(api, "Rates rose."))["segments"][0]
    assert (s["target"], s["score"], s["needs_human"]) == ("利率變。", 90, True)


def test_each_model_finishes_the_document_before_the_next_loads(api, models):
    finish(api, start(api, "One came. Two went."))
    assert [c[0] for c in models.calls] == ["translator", "translator", "reviewer", "reviewer"]


def test_unreadable_review_gives_no_score(api, models):
    models.translate["Rates rose."] = "利率上升。"
    models.errors["利率上升。"] = "looks good!"
    s = finish(api, start(api, "Rates rose."))["segments"][0]
    assert (s["score"], s["needs_human"]) == (None, True)


def test_confirmed_edit_is_reused_and_logged(api, models):
    first = finish(api, start(api, "Rates rose. Rates rose."))
    a, b = first["segments"]
    assert b["origin"] == "repeat"
    r = api.post(f"/api/segments/{a['id']}/decision", json={"action": "confirm", "target": "息率上升。", "reason": "house style"})
    assert r.status_code == 200
    a, b = api.get(f"/api/projects/{first['id']}").json()["segments"]
    assert (a["decision"], a["score"], b["target"], b["decision"]) == ("confirmed", None, "息率上升。", "pending")

    calls = len(models.calls)
    s = finish(api, start(api, "Rates rose."))["segments"][0]
    assert (s["target"], s["origin"], len(models.calls)) == ("息率上升。", "tm", calls)
    log = api.get("/api/feedback/export").text
    assert "house style" in log and "edited" in log


def test_a_dropped_connection_is_tried_again(api, models):
    def drop_once():
        models.on_call = lambda: None
        raise httpx.ConnectError("reset")

    models.on_call = drop_once
    assert finish(api, start(api, "Rates rose."))["segments"][0]["score"] == 100


def test_server_outage_keeps_progress(api, models):
    models.up = False
    project_id = start(api, "Rates rose.")
    assert "did not answer" in finish(api, project_id, "failed")["error"]
    models.up = True
    api.post(f"/api/projects/{project_id}/retry")
    assert finish(api, project_id)["segments"][0]["score"] == 100


def test_models_that_cannot_think_still_work(api, models):
    models.can_think = False
    assert finish(api, start(api, "Rates rose."))["segments"][0]["score"] == 100


def test_deleting_a_running_project_frees_the_model(api, models):
    def delete_first():
        models.on_call = lambda: None
        api.delete("/api/projects/1")
    models.on_call = delete_first
    start(api, "One came. Two went. Three stayed.")
    finish(api, start(api, "Rates rose."))
    assert [c[2] for c in models.calls] == ["One came.", "Rates rose.", "Rates rose."]


def test_ids_are_not_reused_after_delete(api):
    first = start(api, "Rates rose.")
    old = finish(api, first)["segments"][0]["id"]
    api.delete(f"/api/projects/{first}")
    second = start(api, "Rates rose.")
    assert second != first and finish(api, second)["segments"][0]["id"] != old


def test_cut_off_answer_reaches_a_person(api, models):
    models.cut_off = {"Rates rose."}
    s = finish(api, start(api, "Rates rose.", reviewer=""))["segments"][0]
    assert (s["target"], s["needs_human"]) == ("", True)


def test_restart_resumes_without_repeating_work(models, config):
    def app():
        return TestClient(create_app(config, httpx.MockTransport(models)))
    models.errors["壞"] = {"errors": []}
    with app() as api:
        project_id = start(api, "Rates rose.", use_drafts="false")
        finish(api, project_id)
    with sqlite3.connect(config.db_path) as c:
        c.execute("UPDATE project SET status='running'")
        c.execute("UPDATE segment SET stage='translated', score=NULL")
    models.calls.clear()
    with app() as api:
        assert finish(api, project_id)["segments"][0]["score"] == 100
    assert [c[0] for c in models.calls] == ["reviewer"]


def test_reject_then_translate_again_uses_the_instruction(api, models):
    project = finish(api, start(api, "Rates rose."))
    sid = project["segments"][0]["id"]
    api.post(f"/api/segments/{sid}/decision", json={"action": "reject", "target": project["segments"][0]["target"]})
    assert api.get(f"/api/projects/{project['id']}/export/document").text == "Rates rose."
    api.post(f"/api/segments/{sid}/retranslate", json={"instruction": "Use 息率"})
    s = finish(api, project["id"])["segments"][0]
    assert s["decision"] == "pending" and any("Use 息率" in c[3] for c in models.calls)


def test_terms_reach_the_model_and_the_check(api, models):
    csv = "English,Chinese\nsettlement,交收\n".encode()
    r = api.post("/api/termbases", data={"name": "Fin", "level": "company"}, files={"file": ("t.csv", csv)})
    assert r.json()["terms"] == 1
    tid = api.get("/api/termbases").json()[0]["id"]
    models.translate["The settlement is late."] = "和解延遲了。"
    models.fix["The settlement is late."] = "交收延遲了。"
    s = finish(api, start(api, "The settlement is late.", termbases=[tid]))["segments"][0]
    assert (s["target"], s["score"]) == ("交收延遲了。", 100)
    assert "settlement: 交收" in models.calls[0][3]


def test_reference_gives_an_accuracy_result(api):
    project = finish(api, start(api, "Rates rose."))
    assert project["accuracy"] is None
    r = api.post(f"/api/projects/{project['id']}/reference", files={"file": ("ref.txt", project["segments"][0]["target"].encode())})
    assert r.status_code == 200
    assert api.get(f"/api/projects/{project['id']}").json()["accuracy"]["similarity"] == 100


def test_house_style_reaches_both_models(api, models):
    finish(api, start(api, "Rates rose.", style="Use short sentences"))
    assert len(models.systems) == 2 and all("Use short sentences" in s for s in models.systems)


def test_an_older_database_still_opens_and_its_edits_give_lessons(models, config):
    def app():
        return TestClient(create_app(config, httpx.MockTransport(models)))

    with app() as api:
        p = edited(api, models, ("It is one of the main risks.", "這是主要風險之一。", "此乃最大隱憂之一。"))
        lessons(api, p)
    with sqlite3.connect(config.db_path) as c:
        for table, column, _ in _ADDED:
            c.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
    models.proposals = [WORDING | {"english": "main risks", "chinese": "最大隱憂"}]
    with app() as api:
        assert lessons(api, p) == ["done"]
        [s] = api.get("/api/suggestions").json()
        assert s["evidence"][0]["draft"] == "這是主要風險之一。"  # recovered from the feedback log


def test_exports(api):
    project_id = start(api, "Rates rose.\n\nThey fell.")
    finish(api, project_id)
    assert api.get(f"/api/projects/{project_id}/export/document").text.count("\n") == 2
    assert "trans-unit" in api.get(f"/api/projects/{project_id}/export/xliff").text


def test_bad_uploads_get_a_clear_message(api):
    assert api.post("/api/projects", data={"text": " "}).status_code == 422
    r = api.post("/api/projects", files={"file": ("a.docx", b"nope")})
    assert (r.status_code, r.json()["detail"]) == (422, "This is not a readable .docx file.")


def confirm(api, segment, target, action="confirm", reason=""):
    r = api.post(f"/api/segments/{segment['id']}/decision", json={"action": action, "target": target, "reason": reason})
    assert r.status_code == 200, r.text


def lessons(api, project_id) -> list[str]:
    """The lesson state of each sentence, once the worker has read them all."""
    for _ in range(200):
        states = [s["lesson"] for s in api.get(f"/api/projects/{project_id}").json()["segments"]]
        if not {"queued", "reading"} & set(states):
            return states
        time.sleep(0.02)
    raise AssertionError(states)


def learn(api, models, project_id, *proposals):
    lessons(api, project_id)
    models.proposals = proposals
    r = api.post(f"/api/projects/{project_id}/suggestions")
    assert r.status_code == 200, r.text
    lessons(api, project_id)
    return api.get("/api/suggestions").json()


WORDING = {"kind": "term", "english": "", "wrong": "", "chinese": "", "rule": ""}
PERCENT = {"kind": "style", "english": "5 per cent, 8 per cent", "wrong": "百分之", "chinese": "%", "rule": "Write per cent as %."}


def edited(api, models, *pairs):
    """Translate one sentence per pair of (source, machine, person), and confirm the person's text."""
    models.translate.update({s: m for s, m, _ in pairs})
    project_id = start(api, "\n".join(s for s, _, _ in pairs), use_memory="false")
    for segment, (_, _, final) in zip(finish(api, project_id)["segments"], pairs):
        confirm(api, segment, final)
    return project_id


def test_confirming_one_edit_gives_a_lesson_without_asking(api, models):
    models.proposals = [WORDING | {"english": "main risks", "wrong": "風險", "chinese": "最大隱憂"}]
    p = edited(api, models, ("It is one of the main risks.", "這是主要風險之一。", "此乃最大隱憂之一。"))
    assert lessons(api, p) == ["done"]
    [s] = api.get(f"/api/projects/{p}").json()["segments"]
    assert (s["machine"], s["target"]) == ("這是主要風險之一。", "此乃最大隱憂之一。")
    [found] = api.get("/api/suggestions").json()
    assert (found["text"], found["soft"], [e["id"] for e in found["evidence"]]) == ("最大隱憂", 1, [s["id"]])

    api.post(f"/api/suggestions/{found['id']}", json={"status": "approved"})
    models.calls.clear()
    [new, other] = finish(api, start(api, "Debt is among the main risks. Rates rose."))["segments"]
    prompts = {source: user for _, _, source, user in models.calls}
    assert "Preferred wording, where the meaning is the same:\n- main risks: 最大隱憂" in prompts[new["source"]]
    assert "Preferred wording" not in prompts[other["source"]]
    assert (new["issues"], new["terms"][0]["preferred"]) == ([], True)  # told, but not enforced


def test_a_lesson_follows_the_sentence_it_came_from(api, models):
    models.proposals = [WORDING | {"english": "main risks", "chinese": c} for c in ("最大隱憂", "頭號風險")]
    p = edited(api, models, ("It is one of the main risks.", "這是主要風險之一。", "此乃最大隱憂之一。"))
    lessons(api, p)
    [s] = api.get(f"/api/projects/{p}").json()["segments"]
    confirm(api, s, "此乃頭號風險之一。")
    lessons(api, p)
    assert [f["text"] for f in api.get("/api/suggestions").json()] == ["頭號風險"]
    confirm(api, s, "此乃頭號風險之一。", action="reopen")
    assert (lessons(api, p), api.get("/api/suggestions").json()) == ([""], [])


def test_wording_reaches_new_projects_only_when_approved(api, models):
    first = edited(api, models, ("Profit rose 5 per cent.", "盈利升百分之五。", "盈利升5%。"))
    second = edited(api, models, ("Sales fell 8 per cent.", "銷售跌百分之八。", "銷售跌8%。"))
    assert len(learn(api, models, first, PERCENT)[0]["evidence"]) == 2  # counted across projects
    [s] = learn(api, models, second, PERCENT)
    assert (len(s["evidence"]), s["status"]) == (2, "pending")

    def style(**data):
        return finish(api, start(api, "Rates rose.", style="Be brief.", **data))["style"]

    assert style() == "Be brief."
    api.post(f"/api/suggestions/{s['id']}", json={"status": "approved", "text": "Always write per cent as %."})
    assert style() == "Be brief.\nAlways write per cent as %."
    assert style(use_learned="false") == "Be brief."
    assert [f["status"] for f in learn(api, models, second, PERCENT)] == ["approved"]  # not asked again
    api.post(f"/api/suggestions/{s['id']}", json={"status": "dismissed"})
    assert style() == "Be brief."


def test_approved_name_overrides_the_uploaded_list(api, models):
    csv = "English,Chinese,Type\nDeep Wave,深浪,Horse\n".encode()
    api.post("/api/termbases", data={"name": "L", "level": "company"}, files={"file": ("a.csv", csv)})
    [base] = api.get("/api/termbases").json()
    models.translate["Deep Wave won easily."] = "深浪輕鬆勝出。"
    p = finish(api, start(api, "Deep Wave won easily.", termbases=[base["id"]]))
    confirm(api, p["segments"][0], "「大浪」輕鬆勝出。")
    name = {"english": "Deep Wave", "chinese": "「大浪」", "type": "Horse"}
    [s] = learn(api, models, p["id"], name)
    assert (s["text"], s["replaces"]) == ("大浪", "深浪")
    api.post(f"/api/suggestions/{s['id']}", json={"status": "approved"})

    models.translate["Deep Wave is back."] = "大浪回歸。"
    new = finish(api, start(api, "Deep Wave is back.", termbases=[base["id"]]))["segments"][0]
    assert (new["target"], new["terms"][0]["allowed"]) == ("「大浪」回歸。", ["大浪"])
    learned = next(t for t in api.get("/api/termbases").json() if t["learned"])
    assert api.delete(f"/api/termbases/{learned['id']}").status_code == 409

    api.post(f"/api/suggestions/{s['id']}", json={"status": "pending"})
    assert next(t for t in api.get("/api/termbases").json() if t["learned"])["terms"] == 0


def test_lessons_that_say_more_than_the_edit_are_dropped(api, models):
    p = edited(api, models, ("The house will be sold twice.", "這房子將被賣兩次。", "房子會兩度出售。"), ("Rates will rise.", "利率將上升。", "利率將上升。"))
    found = learn(
        api, models, p,
        WORDING | {"english": "sold", "chinese": "兩度出售"},  # the count belongs to "twice"
        WORDING | {"english": "sold twice", "chinese": "兩度出售"},
        WORDING | {"english": "will", "chinese": "會"},  # a common word that another sentence translates differently
        WORDING | {"kind": "style", "wrong": "這", "rule": "Drop 這."},  # left out only once
    )
    assert [s["english"] for s in found] == ["sold twice"]


def test_a_word_is_required_only_when_every_confirmed_sentence_agrees(api, models):
    pairs = [("The settlement was late.", "結算延遲。", "交收延遲。"), ("One settlement failed.", "一宗結算失敗。", "一宗交收失敗。")]
    claim = WORDING | {"english": "settlement", "chinese": "交收"}
    [s] = learn(api, models, edited(api, models, *pairs), claim)
    assert (len(s["evidence"]), s["against"], s["soft"]) == (2, 0, 0)
    [s] = learn(api, models, edited(api, models, ("They reached a settlement.", "他們達成結算。", "他們達成和解。")), claim)
    assert (len(s["evidence"]), s["against"], s["soft"]) == (2, 1, 1)


def test_claims_the_edits_do_not_prove_are_dropped(api, models):
    p = edited(api, models, ("The settlement was late.", "結算延遲。", "交收延遲。"))
    found = learn(
        api, models, p,
        WORDING | {"english": "settlement", "chinese": "清算"},  # not what the person wrote
        WORDING | {"english": "deal", "chinese": "交收"},  # not in the source
        {"english": "Silver Fern", "chinese": "銀蕨", "type": "Horse"},  # invented
        WORDING | {"kind": "style", "wrong": "結算", "chinese": "清算", "rule": "x"},  # not what the person wrote
        WORDING | {"kind": "style", "wrong": "結算", "chinese": "交收"},  # says nothing
    )
    assert found == []


def test_confirmed_names_count_without_an_edit_but_common_words_do_not(api, models):
    p = edited(api, models, ("The jockey rode Copper Lantern.", "騎師策騎銅燈籠。", "騎師策騎銅燈籠。"),
               ("Northern Quay is out.", "Northern Quay退出。", "Northern Quay退出。"))
    found = learn(
        api, models, p, {"english": "Copper Lantern", "chinese": "銅燈籠", "type": "Horse"},
        {"english": "jockey", "chinese": "騎師", "type": "Jockey"},
        {"english": "Northern Quay", "chinese": "Northern Quay", "type": "Horse"},
    )
    assert [(s["english"], s["text"], s["type"]) for s in found] == [("Copper Lantern", "銅燈籠", "Horse")]


def test_two_versions_of_a_name_leave_one_approved(api, models):
    p = edited(api, models, ("Copper Lantern won.", "銅燈勝出。", "「銅燈籠」勝出。"), ("He beat Copper Lantern.", "牠擊敗銅燈。", "牠擊敗銅燈。"))
    found = learn(api, models, p, *({"english": "Copper Lantern", "chinese": c, "type": "Horse"} for c in ("銅燈籠", "銅燈")))
    ids = {s["text"]: s["id"] for s in found}
    assert {s["text"]: (len(s["evidence"]), s["against"]) for s in found} == {"銅燈籠": (1, 1), "銅燈": (1, 1)}
    for text in ("銅燈", "銅燈籠"):
        api.post(f"/api/suggestions/{ids[text]}", json={"status": "approved"})
    assert {s["text"]: s["status"] for s in api.get("/api/suggestions").json()} == {"銅燈籠": "approved", "銅燈": "dismissed"}
    [learned] = api.get("/api/termbases").json()
    assert [t["target"] for t in api.get(f"/api/termbases/{learned['id']}/terms").json()["terms"]] == ["銅燈籠"]


def test_a_failed_lesson_is_shown_and_can_be_tried_again(api, models):
    models.proposals = "no idea"
    p = edited(api, models, ("Rates rose.", "息率升。", "利率上升。"))
    assert lessons(api, p) == ["failed"]
    models.up = False
    api.post(f"/api/projects/{p}/suggestions")
    assert lessons(api, p) == ["failed"]
    models.up, models.proposals = True, [WORDING | {"english": "Rates", "chinese": "利率"}]
    api.post(f"/api/projects/{p}/suggestions")
    assert (lessons(api, p), len(api.get("/api/suggestions").json())) == (["done"], 1)


def test_second_edit_still_logs_the_machine_text(api):
    s = finish(api, start(api, "Rates rose."))["segments"][0]
    confirm(api, s, "甲。")
    confirm(api, s, "乙。")
    rows = api.get("/api/feedback/export").text.splitlines()[1:]
    assert all("這是一句正確的中文翻譯" in r for r in rows)


def test_memory_can_be_left_out(api):
    s = finish(api, start(api, "Rates rose."))["segments"][0]
    confirm(api, s, "息率上升。")
    assert finish(api, start(api, "Rates rose.", use_memory="false"))["segments"][0]["origin"] == "saved"


def asked(models):
    """The sentences sent to each model since the last look."""
    calls = [(model, source) for model, _, source, _ in models.calls]
    models.calls.clear()
    return calls


def test_an_unchanged_article_reuses_every_saved_answer(api, models):
    models.errors["利率下跌。"] = {"errors": [{"category": "mistranslation", "severity": "critical", "explanation": "rose"}]}
    models.translate["Rates rose."], models.fix["Rates rose."] = "利率下跌。", "利率上升。"
    first = finish(api, start(api, "Rates rose. Shares fell."))["segments"]
    assert len(asked(models)) == 6  # two drafts, two reviews, one fix and its review
    again = finish(api, start(api, "Rates rose. Shares fell."))["segments"]
    assert asked(models) == []
    assert [(s["target"], s["score"]) for s in again] == [(s["target"], s["score"]) for s in first]
    assert [s["origin"] for s in again] == ["llm_fixed", "saved"]


def test_only_sentences_with_a_changed_input_are_asked_again(api, models):
    text = "Amber Kite won. Rates rose. Shares fell."
    finish(api, start(api, text))
    asked(models)
    models.translate["Amber Kite won."] = "「琥珀風箏」勝出。"
    csv = "English,Chinese,Type\nAmber Kite,琥珀風箏,Horse\n".encode()
    api.post("/api/termbases", data={"name": "horses", "level": "company"}, files={"file": ("h.csv", csv)})
    lists = [t["id"] for t in api.get("/api/termbases").json()]
    project = finish(api, start(api, text, termbases=lists))
    assert asked(models) == [("translator", "Amber Kite won."), ("reviewer", "Amber Kite won.")]
    assert [s["origin"] for s in project["segments"]] == ["llm", "saved", "saved"]
    finish(api, start(api, text, termbases=lists, style="Be brief."))
    assert len(asked(models)) == 6  # the style applies to every sentence


def test_a_request_for_a_new_translation_never_gets_a_saved_one(api, models):
    project = finish(api, start(api, "Rates rose."))
    for wording in ("息率上升。", "息口向上。"):
        models.translate["Rates rose."] = wording
        api.post(f"/api/segments/{project['segments'][0]['id']}/retranslate", json={"instruction": "Shorter."})
        assert finish(api, project["id"])["segments"][0]["target"] == wording


def test_saved_answers_can_be_skipped_and_the_newest_wins(api, models):
    finish(api, start(api, "Rates rose."))
    models.translate["Rates rose."] = "息率上升。"
    assert finish(api, start(api, "Rates rose.", use_drafts="false"))["segments"][0]["target"] == "息率上升。"
    asked(models)
    assert finish(api, start(api, "Rates rose."))["segments"][0]["target"] == "息率上升。"
    assert asked(models) == []


def test_unusable_answers_are_not_saved(api, models):
    models.cut_off.add("Rates rose.")
    finish(api, start(api, "Rates rose."))
    models.cut_off.clear()
    models.errors["利率上升。"], models.translate["Rates rose."] = "looks good!", "利率上升。"
    assert finish(api, start(api, "Rates rose."))["segments"][0]["score"] is None
    models.errors.clear()
    s = finish(api, start(api, "Rates rose."))["segments"][0]
    assert (s["target"], s["origin"], s["score"]) == ("利率上升。", "saved", 100)


def test_names_without_chinese_are_explained_to_both_models_and_the_person(api, models):
    csv = "English,Chinese,Japanese,Type\nAmber Kite,,アンバーカイト,Horse\n".encode()
    api.post("/api/termbases", data={"name": "horses", "level": "company"}, files={"file": ("h.csv", csv)})
    lists = [t["id"] for t in api.get("/api/termbases").json()]
    models.translate["Then Amber Kite won."] = "其後Amber Kite勝出。"
    s = finish(api, start(api, "Then Amber Kite won.", termbases=lists))["segments"][0]
    assert all("English name" in system for system in models.systems)
    assert (s["needs_human"], s["score"]) == (False, 100)
    assert [(t["text"], t["allowed"], t["right"]) for t in s["terms"]] == [("Amber Kite", [], True)]
    assert "stays in English" in s["issues"][0]["message"]


def upload(api, csv: str) -> list[int]:
    api.post("/api/termbases", data={"name": "names", "level": "company"}, files={"file": ("n.csv", csv.encode())})
    return [t["id"] for t in api.get("/api/termbases").json()]


def mark(api, segment: dict, english: str, chinese: str = "", type: str = "Horse"):
    return api.post(f"/api/segments/{segment['id']}/marks", json={"english": english, "chinese": chinese, "type": type})


def race(api, models) -> dict:
    """Deep Wave is on a list. Amber Kite is not, and the model makes a name up for it."""
    lists = upload(api, "English,Chinese,Type\nDeep Wave,深浪,Horse\n")
    models.translate |= {"Deep Wave beat Amber Kite.": "「深浪」擊敗風箏。", "Amber Kite is lame.": "風箏不良於行。", "Rates rose.": "利率上升。"}
    return finish(api, start(api, "Deep Wave beat Amber Kite. Amber Kite is lame. Rates rose.", termbases=lists))


def test_a_marked_name_counts_in_the_entity_score_and_not_in_quality(api, models):
    p = race(api, models)
    assert p["entities"] == {"names": 1, "right": 1, "score": 100, "right_before": 1, "score_before": 100}
    assert mark(api, p["segments"][0], "Amber Kite", "「琥珀風箏」").status_code == 201
    p = finish(api, p["id"])
    assert (p["entities"]["right"], p["entities"]["names"], p["entities"]["score"]) == (1, 3, 33)
    assert [[(t["text"], t["allowed"], t["right"]) for t in s["terms"]] for s in p["segments"]] == [
        [("Deep Wave", ["深浪"], True), ("Amber Kite", ["琥珀風箏"], False)], [("Amber Kite", ["琥珀風箏"], False)], []]
    assert [(s["needs_human"], s["score"]) for s in p["segments"]] == [(True, 100), (True, 100), (False, 100)]

    models.translate["Amber Kite is lame."] = "琥珀風箏不良於行。"
    api.post(f"/api/segments/{p['segments'][1]['id']}/retranslate", json={})
    p = finish(api, p["id"])
    assert "Amber Kite: 琥珀風箏" in models.calls[-1][3]
    confirm(api, p["segments"][0], "「深浪」擊敗「琥珀風箏」。")
    [row] = api.get("/api/projects").json()
    assert row["entities"] == {"names": 3, "right": 3, "score": 100, "right_before": 2, "score_before": 66}


def test_a_mark_can_be_changed_and_removed(api, models):
    p = race(api, models)
    mark(api, p["segments"][0], "Amber Kite", "琥珀風箏")
    mark(api, p["segments"][0], "amber kite", "風箏")
    p = finish(api, p["id"])
    assert (p["entities"]["right"], p["entities"]["names"]) == (3, 3)
    assert api.delete(f"/api/marks/{p['segments'][1]['terms'][0]['mark']}").status_code == 200
    assert finish(api, p["id"])["entities"]["names"] == 1
    assert api.delete("/api/marks/99").status_code == 404


@pytest.mark.parametrize("english, chinese, problem", [
    ("Silver Fern", "銀蕨", "not in this sentence"),
    ("Wave", "浪", "Deep Wave"),  # the longer listed name would win, so the mark would do nothing
    ("Amber Kite", "Amber", "Chinese name"),
    (" ", "銀蕨", "not in this sentence"),
])
def test_a_mark_that_could_not_work_is_refused(api, models, english, chinese, problem):
    p = race(api, models)
    r = mark(api, p["segments"][0], english, chinese)
    assert r.status_code == 422 and problem in r.json()["detail"]
    assert finish(api, p["id"])["entities"]["names"] == 1


@pytest.mark.parametrize("english, chinese, type, target, allowed", [
    ("Amber Kite", "琥珀風箏", "Horse", "「深浪」擊敗「琥珀風箏」。", ["琥珀風箏"]),
    ("Amber Kite", "琥珀風箏", "Other", "「深浪」擊敗琥珀風箏。", ["琥珀風箏"]),
    ("Amber Kite", "", "Horse", "「深浪」擊敗Amber Kite。", ["Amber Kite"]),
])
def test_a_marked_name_becomes_a_suggestion_when_the_sentence_is_confirmed(api, models, english, chinese, type, target, allowed):
    p = race(api, models)
    mark(api, p["segments"][0], english, chinese, type)
    assert api.get("/api/suggestions").json() == []
    confirm(api, p["segments"][0], target)
    [s] = learn(api, models, p["id"])
    assert (s["english"], s["text"], s["type"], s["soft"], s["status"]) == (english, allowed[0], type, 0, "pending")
    api.post(f"/api/suggestions/{s['id']}", json={"status": "approved"})
    models.translate["Amber Kite won."] = "風箏勝出。"
    new = finish(api, start(api, "Amber Kite won."))
    assert ([t["allowed"] for t in new["segments"][0]["terms"]], new["entities"]["score"]) == ([allowed], 0)


def test_a_name_marked_after_the_sentence_was_confirmed_is_learned_too(api, models):
    p = race(api, models)
    confirm(api, p["segments"][0], "「深浪」擊敗「琥珀風箏」。")
    assert learn(api, models, p["id"]) == []
    mark(api, p["segments"][0], "Amber Kite", "琥珀風箏")
    for _ in range(200):
        if found := api.get("/api/suggestions").json():
            break
        time.sleep(0.02)
    assert [s["text"] for s in found] == ["琥珀風箏"]
