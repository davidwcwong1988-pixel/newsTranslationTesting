const view = document.getElementById("view");
const LANG = { "zh-HK": "Traditional Chinese (Hong Kong)", "zh-CN": "Simplified Chinese" };
const STATUS = { queued: ["Queued", ""], running: ["Translating", "warn"], ready: ["Ready to review", "good"], failed: ["Stopped", "bad"] };
const STAGE = { new: "Waiting", translated: "Reviewing", to_fix: "Fixing", fixed: "Checking fix" };
const DECISION = { confirmed: ["Confirmed", "good"], rejected: ["Rejected", "bad"] };
const SEVERITY = { critical: "bad", major: "bad", minor: "warn", info: "warn" };
const ORIGIN = { tm: "Translation memory", repeat: "Repeated sentence", llm: "Model draft", saved: "Saved model draft, reused because nothing it depends on has changed", llm_fixed: "Model draft, corrected once", human: "Edited by a person" };

const MAX_NAME = 80;  // a longer selection is text to copy, not a name
const READING = ["queued", "reading"];  // the model has not looked for a lesson yet

let status = { models: [], error: "" };
let timer;

/** Build an element. Text always goes in as text nodes, so document content cannot inject markup. */
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (v === true) node.setAttribute(k, "");
    else if (v !== false && v != null) node.setAttribute(k, v);
  }
  node.append(...children.flat().filter((c) => c != null && c !== false));
  return node;
}
const LETTER = "[\\p{L}\\p{N}]";
const literal = (text) => text.replace(/[.*+?^${}()|[\]\\/]/g, "\\$&");
const count = (n, one) => `${n} ${one}${n === 1 ? "" : "s"}`;
/** The English with its names underlined, in one style when they are right and another when they are not. */
function withNames(source, terms) {
  const names = new Map(terms.filter((t) => t.counts).map((t) => [t.text, t]));
  if (!names.size) return [source];
  const longestFirst = [...names.keys()].sort((a, b) => b.length - a.length).map(literal);
  return source.split(new RegExp(`(?<!${LETTER})(${longestFirst.join("|")})(?!${LETTER})`, "u")).map((part, i) => {
    const t = i % 2 && names.get(part);
    return t ? el("mark", { class: t.right ? "right" : "wrong", title: t.right ? "Right in the translation" : "Not right in the translation" }, part) : part;
  });
}
const tag = ([text, tone]) => el("span", { class: `tag ${tone}` }, text);

async function api(path, options = {}) {
  if (options.json) options = { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(options.json) };
  const r = await fetch(`/api/${path}`, options);
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof body.detail === "string" ? body.detail : `Request failed (${r.status})`);
  return body;
}
function toast(text) {
  const box = document.getElementById("toast");
  box.textContent = text;
  box.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (box.hidden = true), 5000);
}
const guard = (fn) => async (event) => {
  event?.preventDefault?.();
  try { await fn(event); } catch (e) { toast(e.message); }
};

const hasModel = (name) => status.models.some((m) => m === name || m === `${name}:latest`);
async function refreshStatus() {
  status = await api("status");
  const box = document.getElementById("model-status");
  box.classList.toggle("bad", !!status.error);
  box.textContent = status.error ? "Model server offline" : `Model server connected, ${status.models.length} models`;
}
function modelNotice() {
  if (status.error) return el("div", { class: "notice bad" }, `${status.error} Start it, then reload this page.`);
  const missing = [status.translator, status.reviewer].filter((m) => m && !hasModel(m));
  if (!missing.length) return null;
  if (status.base_url.includes("//ollama:")) return el("div", { class: "notice" }, "These default models are not installed yet. Run:",
    missing.map((m) => el("code", {}, `docker compose exec ollama ollama pull ${m}`)));
  return el("div", { class: "notice" }, `${status.base_url} does not offer ${missing.join(" or ")}. Check the models chosen below.`);
}
/** The configured model, or else one of the same family, such as another "qwen". */
function pick(preferred) {
  const family = preferred.toLowerCase().split("/").pop().match(/^[a-z]+/)?.[0];
  return status.models.find((m) => m === preferred || m === `${preferred}:latest`)
    ?? status.models.find((m) => family && m.toLowerCase().includes(family));
}
function modelSelect(name, chosen, extra) {
  const select = el("select", { name }, status.models.map((m) => el("option", { value: m }, m)), extra && el("option", { value: "" }, extra));
  select.value = chosen ?? "";
  return select;
}
const langSelect = (attrs) => el("select", attrs, Object.entries(LANG).map(([v, t]) => el("option", { value: v }, t)));

async function projectsView() {
  await refreshStatus();
  const lists = await api("termbases");
  const table = el("div", { class: "scroll" });
  const style = el("textarea", { name: "style", rows: 3, placeholder: "For example: put horse names in 「」. Leave out country codes such as (JPN)." });
  style.value = localStorage.getItem("style") ?? "";
  const form = el("form", { onsubmit: guard(async (e) => {
    localStorage.setItem("style", style.value);
    const body = new FormData(e.target);
    for (const box of ["use_learned", "use_memory", "use_drafts"]) body.set(box, e.target.elements[box].checked);
    const { id } = await api("projects", { method: "POST", body });
    location.hash = `#/projects/${id}`;
  }) },
    el("div", { class: "cols" },
      el("label", {}, "File (.docx, .txt, .md)", el("input", { type: "file", name: "file", accept: ".docx,.txt,.md" })),
      el("label", {}, "Project name", el("input", { name: "name", placeholder: "Uses the file name if empty" }))),
    el("label", {}, "Or paste English text", el("textarea", { name: "text", rows: 4 })),
    el("div", { class: "cols" },
      el("label", {}, "Translate into", langSelect({ name: "lang" })),
      el("label", {}, "Translator model", modelSelect("translator", pick(status.translator) ?? status.models[0])),
      el("label", {}, "Reviewer model", modelSelect("reviewer", pick(status.reviewer), "No reviewer, code checks only"))),
    el("p", { class: "small muted" }, "Use a reviewer from a different model family. A model is lenient with its own work."),
    el("label", {}, "House style (optional)", style),
    lists.some((t) => !t.learned) ? el("fieldset", {}, el("legend", {}, "Term lists"), lists.filter((t) => !t.learned).map((t) =>
      el("label", {}, el("input", { type: "checkbox", name: "termbases", value: t.id, checked: true }), ` ${t.name} (${t.terms})`))) : null,
    el("fieldset", {}, el("legend", {}, "Learned from your edits"),
      el("label", {}, el("input", { type: "checkbox", name: "use_memory", checked: true }), " Translation memory"),
      el("label", {}, el("input", { type: "checkbox", name: "use_learned", checked: true }), " Approved suggestions"),
      el("p", { class: "small muted", style: "margin:4px 0 0" }, "To test whether approved suggestions help, translate a new article twice, with and without them. Leave translation memory off both times.")),
    el("fieldset", {}, el("legend", {}, "Saved drafts"),
      el("label", {}, el("input", { type: "checkbox", name: "use_drafts", checked: true }), " Reuse saved drafts"),
      el("p", { class: "small muted", style: "margin:4px 0 0" }, "The model is asked again only where the English, the names, the style, the memory matches or the model changed.")),
    el("div", {}, el("button", { class: "primary", disabled: !status.models.length }, "Translate")));
  view.replaceChildren(...[
    modelNotice(), el("section", { class: "panel" }, el("h2", {}, "New translation"), form),
    el("section", { class: "panel" }, el("div", { class: "row spread" }, el("h2", {}, "Projects"),
      el("a", { class: "button small", href: "/api/feedback/export" }, "Export feedback (CSV)")), table),
  ].filter(Boolean));

  const load = async () => {
    const rows = await api("projects");
    table.replaceChildren(rows.length ? el("table", {},
      el("tr", {}, ["Name", "Into", "Status", "Processed", "Confirmed", "Average quality", "Entity score", ""].map((h) => el("th", {}, h))),
      rows.map((p) => el("tr", {},
        el("td", {}, el("a", { href: `#/projects/${p.id}` }, p.name)), el("td", {}, LANG[p.lang]), el("td", {}, tag(STATUS[p.status])),
        el("td", { class: "num" }, `${p.processed} / ${p.segments}`), el("td", { class: "num" }, `${p.confirmed} / ${p.segments}`),
        el("td", { class: "num" }, p.average_score ?? "Not scored"), el("td", { class: "num" }, p.entities.score ?? "No names"),
        el("td", {}, el("button", { class: "quiet small", onclick: guard(async () => {
          if (!confirm(`Delete "${p.name}"? Confirmed sentences stay in the translation memory, and model drafts stay saved for reuse.`)) return;
          await api(`projects/${p.id}`, { method: "DELETE" });
          await load();
        }) }, "Delete")))))
      : el("p", { class: "muted" }, "No projects yet. Upload a file or paste text above."));
    return rows.some((p) => ["queued", "running"].includes(p.status));
  };
  poll(load);
}

function poll(load) {
  const token = (timer = {});
  const tick = async () => {
    if (timer !== token) return;
    try { if (!(await load()) || timer !== token) return; } catch (e) { toast(e.message); }
    setTimeout(tick, 2000);
  };
  tick();
}

async function editorView(id) {
  let project, suggestions, selected, shown = "", dirty = false, marking = false, filter = "all";
  const head = el("div"), list = el("div", { class: "segments" }), detail = el("aside", { class: "panel detail" });
  const FILTERS = {
    all: ["All", () => true], human: ["Needs a person", (s) => s.needs_human],
    open: ["Not confirmed", (s) => s.decision !== "confirmed"],
  };
  const load = async () => {
    const known = new Set(suggestions?.map((s) => s.id));
    project = await api(`projects/${id}`);
    const latest = await api(`suggestions?lang=${project.lang}`);
    const fresh = suggestions ? latest.filter((s) => s.status === "pending" && !known.has(s.id)) : [];
    suggestions = latest;
    if (fresh.length) toast(`New ${fresh.length === 1 ? "lesson" : "lessons"} from your edits: ${fresh.map((s) => (s.kind === "term" ? `${s.english} → ${s.text}` : s.text)).join("; ")}`);
    selected ??= project.segments[0].id;
    renderHead(); renderList(); renderDetail();
    return ["queued", "running"].includes(project.status) || project.segments.some((s) => READING.includes(s.lesson));
  };
  const lessonsFrom = (segment) => suggestions.filter((s) => s.status !== "dismissed" && s.evidence.some((e) => e.id === segment.id));
  const act = async (path, json) => { await api(path, { json }); dirty = false; poll(load); };

  function renderHead() {
    const all = project.segments, done = all.filter((s) => s.stage === "done").length;
    const confirmed = all.filter((s) => s.decision === "confirmed").length;
    const waiting = suggestions.filter((s) => s.status === "pending").length;
    head.replaceChildren(
      el("div", { class: "row spread" },
        el("div", {}, el("h1", {}, project.name), el("p", { class: "muted small" },
          `${LANG[project.lang]}. Translator ${project.translator}. ${project.reviewer ? `Reviewer ${project.reviewer}` : "No reviewer model"}.`)),
        el("div", { class: "row" }, tag(STATUS[project.status]),
          waiting ? el("a", { class: "button", href: "#/suggestions", onclick: () => sessionStorage.setItem("suggestions-lang", project.lang) }, `Review ${waiting} ${waiting === 1 ? "lesson" : "lessons"}`) : null,
          el("a", { class: "button", href: `/api/projects/${id}/export/document` }, "Download document"),
          el("a", { class: "button", href: `/api/projects/${id}/export/xliff` }, "Download XLIFF"))),
      ...(project.status === "failed" ? [el("div", { class: "notice bad row spread" }, `${project.error} Finished sentences are saved.`,
        el("button", { onclick: guard(() => act(`projects/${id}/retry`, {})) }, "Continue"))] : []),
      ...(done < all.length ? [el("label", {}, `${done} of ${all.length} sentences processed`, el("progress", { max: all.length, value: done }))] : []),
      scores(),
      accuracyPanel(),
      el("details", { class: "small" }, el("summary", {}, "Word count by match"), el("table", {},
        el("tr", {}, ["Match", "Sentences", "Words"].map((h) => el("th", {}, h))),
        project.analysis.map((b) => el("tr", {}, el("td", {}, b.band), el("td", {}, String(b.segments)), el("td", {}, String(b.words)))))),
      el("div", { class: "row", style: "margin:12px 0" }, Object.entries(FILTERS).map(([key, [name, test]]) =>
        el("button", { class: filter === key ? "primary" : "", "aria-pressed": String(filter === key), onclick: () => { filter = key; renderHead(); renderList(); } },
          `${name} (${all.filter(test).length})`)), el("span", { class: "muted small" }, `${confirmed} of ${all.length} confirmed`)));
  }
  function scores() {
    const e = project.entities, scored = project.segments.filter((s) => s.stage === "done" && s.score != null);
    const box = (name, points, text) => el("div", {}, el("h2", {}, name), points == null ? "" : [el("span", { class: "points" }, String(points)), " / 100"], el("p", { class: "muted small" }, text));
    return el("div", { class: "panel cols scores" },
      box("Entity score", e.score, !project.segments.some((s) => s.stage === "done") ? "Counted as sentences are finished."
        : !e.names ? "None of the names in your term lists is in this text. Select a name in a sentence to mark it."
        : `${e.right} of ${count(e.names, "name")} right.${e.right_before !== e.right ? ` Before your edits it was ${e.right_before} of ${e.names}.` : ""} Counts the names in your term lists and the ones you mark.`),
      box("Quality score", scored.length ? Math.round(scored.reduce((sum, s) => sum + s.score, 0) / scored.length) : null,
        scored.length ? `Average of ${count(scored.length, "sentence")}. A sentence you edit drops out, because the reviewer model has not read the new text.` : "No sentence has a quality score."));
  }
  function accuracyPanel() {
    const a = project.accuracy;
    const file = el("input", { type: "file", accept: ".docx,.txt,.md", "aria-label": "Your own translation", onchange: guard(async () => {
      const body = new FormData(); body.append("file", file.files[0]);
      await api(`projects/${id}/reference`, { method: "POST", body });
      poll(load);
    }) });
    return el("details", { class: "small", open: !!a }, el("summary", {}, "Accuracy against your own translation"),
      a ? el("p", { style: "margin-top:8px" }, el("strong", {}, `${a.similarity} / 100 similarity. `), `${a.names - a.missing_names.length} of ${a.names} names match. `,
        a.missing_names.length ? `Missing: ${a.missing_names.join(", ")}. ` : "",
        el("span", { class: "muted" }, "Similarity is chrF, which compares wording. Two good translations can differ, so use it to compare versions, not as a pass mark."))
        : el("p", { class: "muted", style: "margin-top:8px" }, "Upload a translation by a person to compare this one with it."), file);
  }
  function stateTags(s) {
    if (s.stage !== "done") return [tag([STAGE[s.stage], ""])];
    const names = s.terms.filter((t) => t.counts), right = names.filter((t) => t.right).length;
    return [s.decision !== "pending" ? tag(DECISION[s.decision]) : s.needs_human ? tag(["Needs a person", "bad"]) : tag(["Draft", ""]),
      s.score != null && tag([`Quality ${s.score}`, s.score >= 90 ? "good" : s.score >= 75 ? "warn" : "bad"]),
      names.length > 0 && tag([`Entities ${right}/${names.length}`, right === names.length ? "good" : "bad"]),
      s.origin === "tm" && tag(["TM 100%", "good"]),
      lessonsFrom(s).some((l) => l.status === "pending") && tag(["Lesson", "warn"])];
  }
  function select(segment) {
    if (dirty && !confirm("Leave this sentence? Your edit is not confirmed.")) return;
    selected = segment.id; dirty = marking = false;
    renderList(); renderDetail();
  }
  function renderList() {
    const rows = project.segments.filter(FILTERS[filter][1]);
    list.replaceChildren(...(rows.length ? rows.map((s) =>
      el("button", { class: "segment", "aria-current": s.id === selected && "true", onclick: () => select(s) },
        el("span", { class: "muted small" }, String(s.ord + 1)), el("span", { lang: "en" }, withNames(s.source, s.terms.filter((t) => !t.right && s.stage === "done"))),
        el("span", { lang: project.lang }, s.target), el("span", { class: "state" }, stateTags(s))))
      : [el("p", { class: "muted", style: "padding:16px;margin:0" }, "No sentences here.")]));
  }
  function renderDetail() {
    const s = project.segments.find((x) => x.id === selected);
    const lessons = lessonsFrom(s);
    const key = JSON.stringify([s, lessons]);
    if (key === shown || dirty || marking) return;
    shown = key;
    const busy = s.stage !== "done";
    const target = el("textarea", { lang: project.lang, rows: 4, "aria-label": "Translation", disabled: busy, oninput: () => (dirty = target.value !== s.target) });
    target.value = s.target;
    const reason = el("input", { placeholder: "Optional for confirm. Guides a new translation.", disabled: busy });
    const decide = (action) => guard(async () => {
      const ids = project.segments.map((x) => x.id);
      await api(`segments/${s.id}/decision`, { json: { action, target: target.value, reason: reason.value } });
      dirty = false;
      if (action !== "reopen") {
        const after = project.segments.slice(ids.indexOf(s.id) + 1).find((x) => x.decision === "pending");
        selected = after?.id ?? s.id;
      }
      poll(load);
      if (action === "confirm") detail.addEventListener("rendered", () => detail.querySelector("textarea").focus(), { once: true });
    });
    const source = el("p", { lang: "en", onmouseup: () => {
      const picked = getSelection(), text = picked.toString().trim();
      if (!busy && text && text.length <= MAX_NAME && source.contains(picked.anchorNode) && source.contains(picked.focusNode)) openMark(text);
    } }, withNames(s.source, busy ? [] : s.terms));
    const markForm = el("div");
    const openMark = (text) => {
      const whole = text && s.source.match(new RegExp(`${LETTER}*${literal(text)}${LETTER}*`, "u"))?.[0];
      const known = s.terms.find((t) => t.mark && t.text === whole);
      const english = el("input", { required: true }), chinese = el("input", { lang: project.lang, placeholder: "Empty keeps the English name" });
      const type = el("select", {}, ["Horse", "Jockey", "Trainer", "Race", "Other"].map((t) => el("option", {}, t)));
      english.value = whole ?? text;
      if (known) { chinese.value = known.dnt ? "" : known.allowed[0]; type.value = known.type || "Other"; }
      marking = true;
      markForm.replaceChildren(el("form", { class: "mark-form", onsubmit: guard(async () => {
        const edit = dirty ? target.value : null;
        await api(`segments/${s.id}/marks`, { json: { english: english.value, chinese: chinese.value, type: type.value } });
        await refresh(edit);
      }) }, el("strong", {}, "Mark a name"), el("label", {}, "English", english), el("label", {}, "Right Chinese", chinese), el("label", {}, "Type", type),
        el("p", { class: "small muted" }, "Counts in the entity score of every sentence here with this name. Translate again uses it, and after you confirm the sentence it waits under Suggestions for new articles."),
        el("div", { class: "row" }, el("button", { class: "primary" }, "Save"),
          el("button", { type: "button", onclick: () => { marking = false; markForm.replaceChildren(); } }, "Cancel"))));
      (text ? chinese : english).focus();
    };
    /** Load the new names without losing a translation that is being edited. */
    const refresh = async (edit) => {
      dirty = marking = false; shown = "";
      await load();
      if (edit == null) return;
      const box = detail.querySelector("textarea");
      box.value = edit; box.dispatchEvent(new Event("input"));
    };
    const names = s.terms.filter((t) => t.counts), others = s.terms.filter((t) => !t.counts);
    const term = (t) => el("li", {}, t.counts && !busy && tag(t.right ? ["Right", "good"] : ["Not right", "bad"]), " ", el("strong", {}, t.text), t.preferred && " (preferred)", ": ",
      t.dnt || !t.allowed.length ? "keep in English" : el("span", { lang: project.lang }, t.allowed.join(" / ")),
      el("span", { class: "muted small" }, ` ${t.termbase}${t.allowed.length ? "" : ", no Chinese listed"} `),
      t.mark > 0 && el("button", { class: "quiet small", onclick: guard(async () => {
        const edit = dirty ? target.value : null;
        await api(`marks/${t.mark}`, { method: "DELETE" }); await refresh(edit);
      }) }, "Remove mark"));
    detail.onkeydown = (e) => { if (e.ctrlKey && e.key === "Enter" && !busy) decide("confirm")(e); };
    detail.replaceChildren(
      el("div", { class: "row spread" }, el("h2", {}, `Sentence ${s.ord + 1}`), el("span", { class: "row" }, stateTags(s))),
      source, markForm, target,
      el("p", { class: "muted small", style: "margin-top:6px" }, busy ? "The model is working on this sentence." :
        `${ORIGIN[s.origin] ?? ""}${["llm", "saved"].includes(s.origin) && s.match_percent ? `, guided by a ${s.match_percent}% memory match` : ""}`),
      el("label", {}, "Reason or instruction", reason),
      el("div", { class: "row", style: "margin-top:12px" },
        el("button", { class: "primary", disabled: busy, onclick: decide("confirm"), title: "Ctrl+Enter" }, "Confirm"),
        el("button", { disabled: busy, onclick: decide("reject") }, "Reject"),
        el("button", { disabled: busy, onclick: guard(() => act(`segments/${s.id}/retranslate`, { instruction: reason.value })) }, "Translate again"),
        s.decision !== "pending" && el("button", { class: "quiet", onclick: decide("reopen") }, "Undo decision")),
      lessonPanel(s, lessons),
      el("section", {}, el("h2", {}, "Entities"),
        names.length && !busy ? el("div", {}, el("span", { class: "points" }, String(names.filter((t) => t.right).length)), ` of ${count(names.length, "name")} right`) : null,
        el("ul", {}, names.map(term)),
        el("p", { class: "small muted" }, "Is a name missing or wrong? Select it in the English above, or type it."),
        el("button", { class: "small", disabled: busy, onclick: () => openMark("") }, "Mark a name")),
      el("section", {}, el("h2", {}, "Estimated quality"),
        s.score != null ? el("div", {}, el("span", { class: "points" }, String(s.score)), " / 100")
          : el("p", { class: "muted small" }, s.origin === "tm" ? "Not scored. A person approved this sentence before." : "Not scored. No reviewer model has read this version."),
        el("ul", {}, s.issues.map((i) => el("li", {}, tag([i.severity, SEVERITY[i.severity]]), ` ${i.message} `,
          el("span", { class: "muted small" }, i.by === "check" ? "Code check" : i.by)))),
        !busy && !s.issues.length ? el("p", { class: "small muted" }, "No problems found.") : null),
      others.length ? el("section", {}, el("h2", {}, "Other terms"), el("ul", {}, others.map(term))) : "");
    detail.dispatchEvent(new Event("rendered"));
  }
  function lessonPanel(s, lessons) {
    if (s.decision !== "confirmed" || !(s.machine || lessons.length)) return "";
    return el("section", {}, el("h2", {}, "What the app learned"),
      s.machine && beforeAndAfter(s.machine, s.target, project.lang),
      READING.includes(s.lesson) && el("p", { class: "small muted" }, "Looking for a lesson in this sentence…"),
      s.lesson === "failed" && el("p", { class: "small" }, "The model gave no usable answer. ",
        el("button", { class: "small", onclick: guard(() => act(`projects/${id}/suggestions`, {})) }, "Look again")),
      s.lesson === "done" && !lessons.length && el("p", { class: "small muted" }, "No lesson for other sentences. This translation is in the memory, so it is reused for the same English and guides similar English."),
      lessons.map((l) => suggestionCard(l, suggestions, project.lang, async () => { shown = ""; await load(); })));
  }
  view.replaceChildren(head, el("div", { class: "editor" }, list, detail));
  poll(load);
}

async function termsView() {
  const lists = await api("termbases");
  const preview = el("div");
  const show = guard(async (t) => {
    const table = el("div", { class: "scroll" });
    const query = el("input", { type: "search", placeholder: "Search English, Chinese or Japanese", "aria-label": "Search names", oninput: () => search() });
    const search = guard(async () => {
      const asked = query.value;
      const { total, terms } = await api(`termbases/${t.id}/terms?q=${encodeURIComponent(asked)}`);
      if (asked !== query.value) return;
      table.replaceChildren(el("p", { class: "muted small", style: "margin-top:10px" }, `${total} names${total > terms.length ? `, showing ${terms.length}` : ""}`), el("table", {},
        el("tr", {}, ["English", "Chinese", "Japanese", "Type", "Aliases", "Also accepted"].map((h) => el("th", {}, h))),
        terms.map((r) => el("tr", {}, el("td", {}, r.source), el("td", { lang: "zh" }, r.dnt ? "Keep in English" : r.target || "None"),
          el("td", { lang: "ja" }, r.japanese), el("td", {}, r.kind), el("td", {}, r.aliases.join(", ")), el("td", { lang: "zh" }, r.accepted.join(", "))))));
    });
    preview.replaceChildren(el("section", { class: "panel" }, el("h2", {}, t.name), query, table));
    await search();
  });
  view.replaceChildren(
    el("section", { class: "panel" }, el("h2", {}, "Upload a term list"),
      el("p", { class: "muted small" }, "CSV or Excel. Columns: English, Chinese, Japanese, Type, Aliases, Also accepted, Do not translate. Horse, Jockey, Trainer and Race names match only when capitalised. Separate several values with a semicolon. Uploading under an existing name replaces that list."),
      el("form", { onsubmit: guard(async (e) => {
        const r = await api("termbases", { method: "POST", body: new FormData(e.target) });
        await termsView();
        view.prepend(el("div", { class: "notice" }, `${r.terms} terms saved.`, r.warnings.map((w) => el("div", {}, w))));
      }) }, el("div", { class: "cols" },
        el("label", {}, "Name", el("input", { name: "name", required: true })),
        el("label", {}, "Applies to", el("select", { name: "level" }, [["company", "Whole company"], ["department", "Department"], ["project", "One project"]].map(([v, t]) => el("option", { value: v }, t)))),
        el("label", {}, "File", el("input", { type: "file", name: "file", accept: ".csv,.xlsx", required: true }))),
        el("div", {}, el("button", { class: "primary" }, "Upload")))),
    el("section", { class: "panel scroll" }, el("h2", {}, "Term lists"),
      el("p", { class: "muted small" }, "When lists disagree, project beats department, and department beats company."),
      lists.length ? el("table", {}, el("tr", {}, ["Name", "Applies to", "Terms", ""].map((h) => el("th", {}, h))), lists.map((t) => el("tr", {},
        el("td", {}, t.name), el("td", {}, t.level), el("td", {}, String(t.terms)),
        el("td", { class: "row" }, el("button", { onclick: () => show(t) }, "View"),
          !t.learned && el("button", { class: "quiet", onclick: guard(async () => {
            if (!confirm(`Delete "${t.name}"?`)) return;
            await api(`termbases/${t.id}`, { method: "DELETE" }); await termsView();
          }) }, "Delete"))))) : el("p", { class: "muted" }, "No term lists yet.")),
    preview);
}

async function memoryView() {
  const results = el("div", { class: "scroll" });
  const lang = langSelect({ "aria-label": "Language", onchange: () => search() });
  const query = el("input", { type: "search", placeholder: "Search English or Chinese", "aria-label": "Search", oninput: () => search() });
  const search = guard(async () => {
    const asked = query.value;
    const { total, units } = await api(`tm?lang=${lang.value}&q=${encodeURIComponent(asked)}`);
    if (asked !== query.value) return;
    results.replaceChildren(el("p", { class: "muted small" }, `${total} sentence pairs${total > units.length ? `, showing ${units.length}` : ""}`),
      el("table", {}, units.map((u) => el("tr", {}, el("td", {}, u.source), el("td", { lang: lang.value }, u.target)))));
  });
  const file = el("input", { type: "file", accept: ".tmx", "aria-label": "TMX file" });
  view.replaceChildren(el("section", { class: "panel" }, el("h2", {}, "Translation memory"),
    el("p", { class: "muted small" }, "Every confirmed sentence is saved here and reused. TMX files move it to and from Trados."),
    el("div", { class: "cols" }, lang, query),
    el("div", { class: "row", style: "margin:14px 0" }, el("div", {}, file), el("button", { onclick: guard(async () => {
      if (!file.files.length) throw new Error("Choose a TMX file first.");
      const body = new FormData(); body.append("file", file.files[0]); body.append("lang", lang.value);
      toast(`${(await api("tm/import", { method: "POST", body })).imported} sentence pairs imported.`); search();
    }) }, "Import TMX"), el("button", { onclick: () => (location.href = `/api/tm/export?lang=${lang.value}`) }, "Export TMX")), results));
  search();
}

/** The two texts as nodes, with the characters that only one of them has marked. */
function compare(before, after) {
  const a = [...before], b = [...after];
  const same = Array.from({ length: a.length + 1 }, () => new Uint16Array(b.length + 1));
  for (let i = a.length - 1; i >= 0; i--) for (let j = b.length - 1; j >= 0; j--)
    same[i][j] = a[i] === b[j] ? same[i + 1][j + 1] + 1 : Math.max(same[i + 1][j], same[i][j + 1]);
  const out = [[], []];
  const add = (side, char, kept) => {
    const last = out[side].at(-1);
    if (last?.kept === kept) last.text += char; else out[side].push({ text: char, kept });
  };
  for (let i = 0, j = 0; i < a.length || j < b.length;) {
    if (i < a.length && j < b.length && a[i] === b[j]) { add(0, a[i++], true); add(1, b[j++], true); }
    else if (j >= b.length || (i < a.length && same[i + 1][j] >= same[i][j + 1])) add(0, a[i++], false);
    else add(1, b[j++], false);
  }
  return out.map((runs, side) => runs.map((r) => (r.kept ? r.text : el(side ? "ins" : "del", {}, r.text))));
}
function beforeAndAfter(machine, person, lang) {
  const [before, after] = compare(machine, person);
  return el("dl", { class: "compare" }, el("dt", {}, "Machine"), el("dd", { lang }, before), el("dt", {}, "You"), el("dd", { lang }, after));
}

function suggestionCard(s, all, lang, reload) {
  const term = s.kind === "term", open = s.status === "pending", n = s.evidence.length;
  const kind = !term ? "Style rule" : s.type !== "Other" ? s.type : s.soft ? "Preferred wording" : "Required term";
  const rivals = term && open ? all.filter((o) => o.id !== s.id && o.kind === "term" && o.status !== "dismissed" && o.english.toLowerCase() === s.english.toLowerCase()) : [];
  const text = el(term ? "input" : "textarea", { rows: 2, lang: term ? lang : "en", "aria-label": term ? "Chinese" : "Rule", disabled: !open });
  text.value = s.text;
  const set = (status) => guard(async () => { await api(`suggestions/${s.id}`, { json: { status, text: text.value } }); await reload(); });
  return el("article", { class: "suggestion" },
    el("div", { class: "row" }, tag([kind, ""]), n === 1 && tag(["Seen once", ""]),
      el("strong", {}, term ? s.english : [s.wrong || "(nothing)", " → ", s.chinese || "(removed)"])),
    text,
    term && (s.type === "Other" || s.text === s.english) && el("p", { class: "small muted" }, s.text === s.english ? "The name stays in English, and a sentence that changes it is flagged."
      : s.soft ? "The model is told to prefer this where the meaning is the same. No check demands it."
      : "The model must use this, and a sentence without it is flagged."),
    s.replaces && el("p", { class: "small" }, tag(["Changes a list", "warn"]), ` Your term lists now say ${s.replaces}.`),
    rivals.length > 0 && el("p", { class: "small" }, tag(["Choose one", "warn"]), ` Your confirmed sentences also use ${rivals.map((o) => o.text).join(" and ")}. Approving this one dismisses the other.`),
    s.against > 0 && el("p", { class: "small" }, tag(["Check", "warn"]), ` ${s.against} confirmed ${s.against === 1 ? "sentence does" : "sentences do"} not follow this.`),
    el("details", { class: "small" }, el("summary", {}, `From ${n} confirmed ${n === 1 ? "sentence" : "sentences"}`), s.evidence.map((e) =>
      el("div", { class: "example" }, el("div", { lang: "en" }, e.source), e.draft === e.final ? el("div", { lang }, `Confirmed: ${e.final}`) : beforeAndAfter(e.draft, e.final, lang)))),
    el("div", { class: "row" }, ...(open ? [el("button", { class: "primary", onclick: set("approved") }, "Approve"), el("button", { onclick: set("dismissed") }, "Dismiss")]
      : [el("button", { class: "quiet", onclick: set("pending") }, s.status === "approved" ? "Stop using" : "Reconsider")])));
}

async function suggestionsView() {
  const lang = langSelect({ "aria-label": "Language", onchange: guard(() => load()) });
  lang.value = sessionStorage.getItem("suggestions-lang") ?? "zh-HK";
  const body = el("div");
  const GROUPS = [["pending", "Waiting for you"], ["approved", "Approved"], ["dismissed", "Dismissed"]];
  const load = async () => {
    sessionStorage.setItem("suggestions-lang", lang.value);
    const all = await api(`suggestions?lang=${lang.value}`);
    body.replaceChildren(...GROUPS.map(([key, name]) => {
      const rows = all.filter((s) => s.status === key);
      if (!rows.length && key !== "pending") return "";
      return el("section", { class: "panel" }, el("h2", {}, `${name} (${rows.length})`),
        rows.length ? rows.map((s) => suggestionCard(s, all, lang.value, load)) : el("p", { class: "muted" }, "Nothing waiting. Edit and confirm a sentence in a project, and the app looks for a lesson in it."));
    }));
  };
  view.replaceChildren(el("section", { class: "panel" }, el("h1", {}, "Suggestions from your edits"),
    el("p", { class: "muted small" }, "When you confirm a sentence, the app compares it with the machine's draft and suggests what to learn. Names that you marked in it come here too. Nothing here is used until you approve it. Approved suggestions apply to new projects only."), lang), body);
  await load();
}

const route = guard(async () => {
  timer = null;
  const [, page, id] = location.hash.split("/");
  document.querySelectorAll("nav a").forEach((a) => a.toggleAttribute("aria-current", a.hash === `#/${page || "projects"}`));
  if (page === "projects" && id) await editorView(id);
  else if (page === "terms") await termsView();
  else if (page === "memory") await memoryView();
  else if (page === "suggestions") await suggestionsView();
  else await projectsView();
});
addEventListener("hashchange", route);
route();
refreshStatus().catch(() => {});
