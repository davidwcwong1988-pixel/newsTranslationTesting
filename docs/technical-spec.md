# Technical spec

This file describes a local app that translates English news into Chinese. A person approves every sentence.

This is a public copy of the project's spec, checked against app version 4313388. Test results from private articles are left out. People who use the app can read the [user guide](user-guide.md).

## How to read this file

Every section starts with a status:

- BUILT: This describes the app as it runs now.
- PLANNED: This is a proposal. The app does not work this way yet, except where the text says “today”.
- MIXED: Parts are built and parts are planned. The text says which.

The part “How it works today” is the best place to start. A language model that answers questions from this file must not describe something PLANNED as if it exists.

Words used: a “segment” is one sentence. “Memory” or “TM” is translation memory. An “entity” is a name of a horse, jockey, trainer or race. A “lesson” and a “suggestion” are the same thing. “Qwen” is the local model.

## Sections and their status

- How it works today: Parts: BUILT
- How it works today: Stages of a sentence: BUILT
- How it works today: What a translation request contains: BUILT
- How it works today: Database tables: BUILT
- How it works today: API: BUILT
- How it works today: Settings: BUILT
- Feedback rules: How a correction prevents the same mistake: BUILT
- Feedback rules: What each action changes: BUILT
- Feedback rules: Where the reason goes: BUILT
- Feedback rules: When feedback reaches a translation: BUILT
- Feedback rules: Gaps: PLANNED
- Accuracy: Tools: BUILT
- Accuracy: Code checks: BUILT
- Accuracy: Reviewer: BUILT
- Accuracy: Quality score: BUILT
- Accuracy: Entity score: BUILT
- Accuracy: Comparison with a human version: BUILT
- Accuracy: Which mistakes get caught: BUILT
- Accuracy: What each number can tell you: BUILT
- Accuracy: Proposed, not built: PLANNED
- Accuracy: When accuracy drops: PLANNED
- Plan: Goal and scope: MIXED
- Plan: System at a glance: PLANNED
- Plan: Design choice: PLANNED
- Plan: Data model: PLANNED
- Plan: How a sentence moves: MIXED
- Plan: Entity lists: MIXED
- Plan: Learning from edits: BUILT
- Plan: Saved drafts: BUILT
- Plan: Scores and accuracy: MIXED
- Plan: Module and API boundaries: PLANNED
- Plan: Running it: BUILT
- Plan: Build order: PLANNED
- Plan: Open questions: PLANNED
- Plan: Changes from the design review: PLANNED

---

# Part: How it works today

The app is one Python program with one SQLite file, and it calls one model server. This part describes version 4313388, checked against the code on 31 December 2026. It contains nothing that is only planned.

## How it works today: Parts

Status: BUILT. This describes the app as it runs now.

| File | What it does |
| --- | --- |
| `app/main.py` | The web API and the screen’s files. It also contains some SQL |
| `app/pipeline.py` | Moves each sentence through its stages, and runs the one background worker |
| `app/llm.py` | The only code that calls a model. Holds the prompts and reuses saved answers |
| `app/db.py` | The SQLite tables and most of the SQL |
| `app/terms.py` | Reads term lists and finds listed names in a sentence |
| `app/qa.py`, `app/numbers.py` | The code checks |
| `app/tm.py` | Translation memory, word counts and TMX files |
| `app/learn.py` | Checks proposed lessons against confirmed sentences |
| `app/accuracy.py` | Entity score, names matched and chrF2 similarity |
| `app/documents.py` | Reads .docx, .txt and .md files, splits sentences, and writes the result and XLIFF |
| `app/domain.py` | Stages, decisions, severities and the score weights |
| `app/config.py` | Reads the settings |
| `app/static/` | The screen, in plain JavaScript |

## How it works today: Stages of a sentence

Status: BUILT. This describes the app as it runs now.

The model’s progress is the stage. The person’s choice is the decision, which can change only when the stage is `done`.

| Stage | Meaning | Next stage |
| --- | --- | --- |
| `new` | Waiting for a translation | `done` for an exact memory match, otherwise `translated` |
| `translated` | Has a draft, waiting for the checks and the review | `to_fix` if a critical or major problem was found, otherwise `done` |
| `to_fix` | Waiting for the one automatic fix | `fixed` |
| `fixed` | The fix is waiting for its own checks and review | `done`. The fix is kept only if it scores higher |
| `done` | Ready for a person | `new` if the person asks to translate again |

- **Decision:** `pending`, `confirmed` or `rejected`.
- **Project status:** `queued`, `running`, `ready` or `failed`. The screen shows `failed` as “Stopped”.
- **Origin of the text:** `tm` (memory), `repeat` (same sentence elsewhere in the article), `llm` (model), `saved` (saved model answer), `llm_fixed` (automatic fix) or `human`.
- **Order of work:** one stage finishes for the whole article before the next starts. Waiting lessons go before the next article.

## How it works today: What a translation request contains

Status: BUILT. This describes the app as it runs now.

1. The system prompt with the language, the rules and the house style.
2. Required terms, then preferred wording, for names and phrases in this sentence only.
3. Large numbers already converted to Chinese units.
4. Up to three similar confirmed sentences from memory.
5. Up to five sentences before it, with their Chinese, and the English sentence after it.
6. The person’s instruction, if they asked to translate again.
7. The sentence itself, inside `<source>`.

Every call uses temperature 0.2. An answer can have up to 4,096 tokens by default.

## How it works today: Database tables

Status: BUILT. This describes the app as it runs now.

| Table | One row is |
| --- | --- |
| `project` | One translation of one article: the file, language, models, house style, status and human reference |
| `segment` | One sentence: English, current Chinese, machine draft, stage, decision, problems and score |
| `termbase` | One term list and its level: project, department or company |
| `term` | One entry in a term list |
| `project_termbase` | One term list used by one project |
| `tm_unit` | One confirmed or imported sentence pair. One English sentence has one Chinese version per language |
| `mark` | One name that a person marked in one project |
| `suggestion` | One lesson: pending, approved or dismissed |
| `answer` | One saved model answer. Rows are only added |
| `feedback` | One action by a person, with the machine text, final text, score and reason. Rows are only added |

Deleting a project deletes its sentences and marks. Its memory, feedback, saved answers and suggestions stay.

## How it works today: API

Status: BUILT. This describes the app as it runs now.

| Route | What it does |
| --- | --- |
| `GET /api/status` | Lists the models, or the connection error |
| `GET /api/projects` | Lists projects with their progress and scores |
| `POST /api/projects` | Starts a translation from a file or pasted text |
| `GET /api/projects/{project_id}` | Returns one project with every sentence, problem and score |
| `DELETE /api/projects/{project_id}` | Deletes a project |
| `POST /api/projects/{project_id}/retry` | Continues a stopped project |
| `POST /api/projects/{project_id}/reference` | Uploads the human version to compare with |
| `POST /api/projects/{project_id}/suggestions` | Looks for lessons again in every confirmed sentence |
| `GET /api/projects/{project_id}/export/{kind}` | Downloads the result. `kind` is `document` or `xliff` |
| `POST /api/segments/{segment_id}/decision` | Saves a decision: `confirm`, `reject` or `reopen` |
| `POST /api/segments/{segment_id}/retranslate` | Asks the model for another version |
| `POST /api/segments/{segment_id}/marks` | Marks a name for the whole project |
| `DELETE /api/marks/{mark_id}` | Removes a mark |
| `GET /api/suggestions` | Lists lessons for one language |
| `POST /api/suggestions/{suggestion_id}` | Approves, rewords or dismisses a lesson |
| `GET /api/termbases` | Lists the term lists |
| `POST /api/termbases` | Uploads a term list, and replaces one with the same name |
| `GET /api/termbases/{termbase_id}/terms` | Searches one list |
| `DELETE /api/termbases/{termbase_id}` | Deletes a term list |
| `GET /api/tm` | Searches translation memory |
| `POST /api/tm/import` | Imports a TMX file |
| `GET /api/tm/export` | Downloads the memory as TMX |
| `GET /api/feedback/export` | Downloads the feedback log as CSV |

The app answers 409 if a person decides on a sentence while the model is still working on it. It doesn’t notice when two browser tabs save the same sentence, so the later save wins.

## How it works today: Settings

Status: BUILT. This describes the app as it runs now.

The settings are in the `.env` file beside `compose.yaml`.

| Setting | What it sets |
| --- | --- |
| `LLM_BASE_URL` | Address of the model server. Any server with an OpenAI-compatible API works |
| `LLM_API_KEY` | Key for that server, if it needs one |
| `TRANSLATOR_MODEL` | Model that translates and fixes |
| `REVIEWER_MODEL` | Model that reviews. By default it is the same Qwen model |
| `TRANSLATOR_REASONING`, `REVIEWER_REASONING` | How much each model thinks first: `none`, `low`, `medium` or `high` |
| `APP_PORT` | Port on the PC, 8080 by default |

---

# Part: Feedback rules

Confirming saves a sentence at once, and approving decides what the app applies to other sentences. These are the rules in version 4313388 on GitHub, checked by running its code with a stand-in model on 31 December 2026. People who use the app have their own [illustrated guide](user-guide.md).

Diagram as text, feedback flow, from the machine draft to later articles:

1. Qwen translates the sentence and reviews it for a score.
2. A person reads the English, the Chinese and the listed errors, then chooses one of three actions.
3. Action “Translate again”, with an instruction: go back to step 1.
4. Action “Reject”: the downloaded document shows the English for this sentence.
5. Action “Confirm”, as it is or after correcting the Chinese: two things happen.
6. At once, the whole sentence and its confirmed Chinese are saved in translation memory.
7. Some seconds later, the model looks for names and compares its draft with the final text. Code keeps only the lessons that the texts prove.
8. A person approves, rewords or dismisses each lesson. Until then, a lesson changes nothing.
9. In later articles, the same English reuses the saved Chinese, similar English is shown to the model as an example, approved names and required terms are used and checked, and approved wording and style rules guide the model.
10. In the design only, not built: if accuracy still drops, a data scientist fine-tunes the model on confirmed sentences and tests it on articles it has not seen. If it does better, the new model writes the drafts in step 1.

## Feedback rules: How a correction prevents the same mistake

Status: BUILT. This describes the app as it runs now.

None of this retrains Qwen. The app stores what a person confirmed and approved, and gives it back to Qwen with every later sentence that it fits. Code then checks the parts that can be checked.

**In the design only:** if accuracy drops and these corrections no longer hold it up, a data scientist fine-tunes the model on confirmed sentences. The steps are at the end of Accuracy.

| What is stored | When it is used | What the app does | Can the mistake return? |
| --- | --- | --- | --- |
| Confirmed sentence | The same English | Reuses the Chinese without asking Qwen | Not while translation memory is on |
| Confirmed sentence | English that is at least 75% alike, word by word | Shows Qwen the pair as an example | Yes, and nothing marks it |
| Name marked in a sentence | The English contains it, in the same project | Counts it in the entity score at once, and tells Qwen to use it on Translate again. It becomes a lesson when a sentence with the right name is confirmed | Yes, but the sentence is marked. New articles need the approved lesson |
| Approved name or required term | The English contains it | Tells Qwen to use it, and code checks the Chinese. If it’s missing, Qwen gets one fix, then the sentence goes to a person | Yes, but the sentence is marked |
| Approved preferred wording | The English contains it | Tells Qwen to prefer it | Yes, and nothing marks it |
| Approved style rule | Every new translation in a new project | Adds it to the house style that Qwen is given | Yes, and nothing marks it |

### One correction, step by step

This example was run through the app’s code with a stand-in for Qwen. It shows what the app sends, not how well Qwen follows it.

1. **Draft:** “She remains the one to beat.” comes back as 牠仍然是要被擊敗的那一匹。 No problem is found, so it scores 100.
2. **Correction:** a person changes it to 牠仍是頭號爭勝分子。 and gives the reason “Too literal for a racing page”.
3. **Lesson:** Qwen receives the English, both versions and the reason. It proposes 頭號爭勝分子 for “the one to beat”.
4. **Proof:** code confirms that the phrase is in the English and that the person added the Chinese. With one correction behind it, the lesson is a preferred wording.
5. **Approval:** the person approves it.
6. **Next article:** Qwen receives a new sentence together with what was learned:

```
Required terms:
- (Horse) Copper Bell: 銅鐘

Preferred wording, where the meaning is the same:
- the one to beat: 頭號爭勝分子

<source>Copper Bell is the one to beat on Wednesday.</source>
```

If Qwen still writes the old wording, the sentence scores 100 and nothing marks it. If the wording were a required term, the code check would report “the one to beat: use 頭號爭勝分子”, take off 10 points and ask for a fix.

### What the app doesn’t learn

- **To review better:** a mistake that only a person noticed doesn’t make the reviewer stricter. Names are the exception, because a marked name is checked by code from then on.
- **From a one-off mistake:** if nothing in the correction carries over to other sentences, only the sentence itself is kept in memory.
- **To insist:** after approval, a preferred wording stays preferred, however many later corrections agree. To make it required now, add it to a term list.

Whether approved lessons improve new articles hasn’t been measured.

## Feedback rules: What each action changes

Status: BUILT. This describes the app as it runs now.

| Action | The sentence | Translation memory | Lessons |
| --- | --- | --- | --- |
| Confirm, no edit | Confirmed, and keeps its score | Saved | Names only |
| Edit, then Confirm | Confirmed, and loses its score because no model has reviewed the new text. The code checks run again | Saved with the new Chinese | Names, wording and style |
| Reject | Rejected. The downloaded document shows the English | Not changed | A waiting lesson that rests on this sentence alone is removed |
| Translate again | A new draft replaces the old text, including unsaved changes, and is reviewed | Not changed | Not changed |
| Mark a name | The Chinese stays as it is. Every undecided sentence in the project where the name is wrong is marked “Needs a person” | Not changed | The name is added once a sentence with it is confirmed, without waiting for Qwen to spot it |
| Undo decision | A draft again, with whatever text is in the box | Not changed | A waiting lesson that rests on this sentence alone is removed. An approved one stays |

- **Confirming again** replaces the saved text in memory and looks for a lesson again.
- **Identical sentences** in the same article receive the confirmed Chinese, but stay drafts.
- **The download** includes unconfirmed drafts. Only a rejected or empty sentence appears in English.
- **“Needs a person”** applies only to undecided sentences, so any decision clears it.

## Feedback rules: Where the reason goes

Status: BUILT. This describes the app as it runs now.

| With | What happens to it |
| --- | --- |
| Confirm | Logged, and given to the model with the edit when it looks for a lesson |
| Translate again | Sent to the model for this attempt only. If empty, the app sends “Translate it differently” |
| Reject | Logged. The model reads it only if the sentence is later edited and confirmed without a new reason |

## Feedback rules: When feedback reaches a translation

Status: BUILT. This describes the app as it runs now.

| Feedback | In the same project | In a new project |
| --- | --- | --- |
| Confirmed sentence, same English | Copied to identical undecided sentences | Reused without asking the model, marked “TM 100%”, and still needs confirming |
| Confirmed sentence, similar English (75% or more) | Shown to the model on Translate again | Shown to the model as an example, up to three for each sentence |
| Marked name | Checked at once in every sentence that has it, and given to the model on Translate again | Used only after it is approved as a lesson |
| Approved name or wording | Can apply on Translate again, if the project was created after the first approved name or wording | Used wherever the English appears |
| Approved style rule | No effect | Added to the house style when the project is created |

- **A sentence reused from memory isn’t reviewed by the model.** Only the code checks run, so a wrong confirmed sentence returns with no score as a warning.
- **Saved drafts follow the feedback.** A new name or wording redoes only the sentences it touches. A new style rule redoes every sentence that isn’t in memory.
- **Lessons wait their turn.** One worker does all model work, so a lesson waits until the article being translated is finished.
- **If the model server is off**, the sentence is still confirmed and saved. The lesson fails, and “Look again” retries it.
- **An approved name** beats company and department lists. If a project list disagrees, the sentence goes to a person.
- **A marked name** beats every list, but only in its own project. Marking the same name again replaces the earlier mark, and “Remove mark” undoes it.

## Feedback rules: Gaps

Status: PLANNED. This is a proposal. The app does not work this way yet, except where the text says “today”.

These are proposals, and none is built. The first two matter most, because they let wrong Chinese into memory and leave it there.

| What happens now | Proposed change |
| --- | --- |
| Reject, Undo decision and Translate again leave the earlier Chinese in memory. The only way to correct it is to confirm better text | Remove the memory entry when its approval is withdrawn or its Chinese is rejected, even if it was imported |
| A sentence that still has a major error can be confirmed with no warning | Ask once before confirming a sentence with a critical or major error |
| An approved preferred wording never becomes required, so if Qwen ignores it, the same mistake returns with no mark | Suggest it again as a required term once two corrections agree, and add a minor note whenever a draft doesn’t use it |
| After an edit, the machine’s score disappears | Keep showing the draft’s score beside the edited version |
| An instruction given to Translate again isn’t kept and teaches nothing | Keep it, and give it to the model as the reason when the result is confirmed |
| A project created after the first approved name or wording also picks up names approved later, while its stored checks stay as they were. The Suggestions page says “new projects only” | Fix the names a project uses when it is created |

---

# Part: Accuracy

The app measures accuracy in three ways. A quality score counts the problems found in each sentence, an entity score counts the names that are right, and a whole article can be compared with a human version if you upload one. None of them proves that a translation is right, so a person still reads every sentence.

This describes version 4313388 on GitHub, checked by running its code on 31 December 2026. Ideas that aren’t built are only in the last section.

Diagram as text, how the app measures a sentence and a whole article:

For each sentence, as soon as it is translated:
1. Code checks compare numbers, listed names, length, leftover English and script.
2. The reviewer, Qwen, lists the errors it finds, each with a severity.
3. Code works out the quality score from both: 100, less 25 for a critical problem, 10 for a major one and 2 for a minor one.
4. If there is a critical or major problem, Qwen tries one fix, which is checked again. If a problem is left, a person must look.
5. Separately, code works out the entity score: the share of the listed and marked names in the English that are right in the Chinese. A sentence with a wrong name goes to a person.
For the whole article, if a person uploads a human version:
6. Names matched: the listed names that agree with the human version.
7. Similarity (chrF2): how many runs of characters the app's text and the human version share.

## Accuracy: Tools

Status: BUILT. This describes the app as it runs now.

| Part | What it does | What it is |
| --- | --- | --- |
| Code checks | Compare the Chinese with the English and with your lists | Python rules in `app/qa.py` and `app/numbers.py`. No model is involved, so the same text always gets the same answer |
| Reviewer | Lists the errors in each sentence | The same Qwen model that translates (`qwen4-35b-a3b-balanced`), asked separately through the model server |
| Quality score | Turns the problems into a number from 0 to 100 | Arithmetic in `app/domain.py` |
| Entity score | Counts the names in the English that are right in the Chinese | Name matching in `app/terms.py` and a count in `app/accuracy.py`. No model is involved |
| Comparison | Checks names and wording against a human version | `app/accuracy.py`: a count of names, and the published similarity measure chrF2 |

Everything runs on one PC. The app uses no cloud service and no trained scoring model such as COMET.

## Accuracy: Code checks

Status: BUILT. This describes the app as it runs now.

| Check | What counts as a problem | Severity |
| --- | --- | --- |
| Numbers | A number in the English whose value isn’t in the Chinese. 1.2 million and 120萬 count as equal | Major |
| Listed names and required terms | None of the accepted Chinese forms appears | Major |
| Leftover English | A word from the English sentence is still there, unless it belongs to a name that stays in English | Major |
| Length | No Chinese at all, or far too little for a sentence of eight or more words | Major |
| Script | Simplified characters in a Traditional article, or the reverse | Major |
| Links, email addresses and placeholders | One is missing or changed | Major |
| Empty translation | There is no text | Critical |
| Consistency | A name appears in two accepted forms in the same article | Minor. Shown, but not taken off the score |
| Lists disagree | Two lists of the same level give different Chinese for a name | Sent to a person. The score doesn’t change |
| Name with no Chinese | The English name isn’t in the translation, so the model may have invented a Chinese one. Names with one capital letter are skipped, because they can be ordinary words, unless a person marks them | Sent to a person. The score doesn’t change |

## Accuracy: Reviewer

Status: BUILT. This describes the app as it runs now.

- **What it receives:** the English sentence, its Chinese, the listed names and wording, large numbers already converted, and the house style. It doesn’t see the sentences before and after, so it can miss a mistake that only the context shows.
- **What it returns:** up to six errors in a fixed format, each with a type, a severity and a short explanation. It isn’t asked for a score.
- **Severity:** critical reverses or invents a fact. Major changes the meaning or drops information. Minor is awkward but correct.
- **If its answer can’t be read twice:** the sentence gets no score and goes to a person.
- **Weak point:** Qwen is checking its own work. In an early test, it gave 100 to a sentence in which a fourth place had become race four.

Listing errors by type and severity, then adding up penalties, is the method of [MQM](https://www.themqm.org/mqm-pillars/the-mqm-scoring-models/), a framework for judging translations. [GEMBA-MQM](https://arxiv.org/abs/2310.13988) used a language model, GPT-4, to list the errors. The app follows that idea with its own, simpler weights.

## Accuracy: Quality score

Status: BUILT. This describes the app as it runs now.

The score is 100, less 25 for each critical problem, 10 for each major one and 2 for each minor one, and never below 0. A sentence with one major and one minor problem scores 88.

- **Automatic fix:** a critical or major problem gives Qwen one attempt to correct the sentence. The new version is checked and reviewed again, and is kept only if it scores higher.
- **“Needs a person”:** marks a sentence that still has a critical or major problem, or a name that isn’t right.
- **No score:** a sentence has none after a person edits it, when it comes from translation memory, when it is copied from an identical confirmed sentence, or when no reviewer was chosen.
- **“Average quality” on the Projects page:** the average of the sentences that have a score. Edited sentences drop out, so it can rise after corrections although the machine did no better.

## Accuracy: Entity score

Status: BUILT. This describes the app as it runs now.

The entity score is the names that are right, divided by the names in the English, times 100 and rounded down. It is shown beside the quality score, for each sentence and for the whole article. Take “Ann Lee trains Amber Kite, Copper Bell and Silver Fern”. If three of the four names are right, the sentence shows 3/4 and the score is 75.

| Question | Rule |
| --- | --- |
| Which names count? | Names in the project’s lists, and names that a person marked. A name counts once for each sentence that has it |
| When is a name right? | When its listed Chinese, or an accepted version, is in the Chinese sentence. A name with no Chinese must stay in English |
| What is left out? | Listed entries in small letters, such as “settlement”, because they are wording. Also names with one capital letter and no Chinese, unless a person marks them |
| Does it change after an edit? | Yes. It follows the text on screen, and the project page also shows the count before any edits |
| Does it change the quality score? | No. A wrong listed name also takes 10 points off the quality score, as before |

**Marking a name.** A person selects a name in the English and gives its Chinese, or keeps it in English. The mark applies to every sentence of that project and beats the lists. Sentences where the name is wrong go to a person, and “Translate again” gives the name to Qwen.

**Weak point.** A name that is in no list and that nobody marked isn’t counted, so 100 doesn’t prove that every name is right. In a test, Silver Fern became 銀色蕨類 (the plant) and the entity score stayed at 100 until the name was marked. The check also looks for the Chinese anywhere in the sentence, so a short name inside a longer word counts as right.

## Accuracy: Comparison with a human version

Status: BUILT. This describes the app as it runs now.

Open “Accuracy against your own translation” in a project and upload the human version as a .docx, .txt or .md file.

- **Names:** takes every listed name whose Chinese appears in the human version, and checks that the app’s text has it too.
- **Similarity:** [chrF2](https://aclanthology.org/W15-3049/) counts the runs of one to six characters that the two texts share, from 0 to 100. Missing text costs more than extra text. It needs no word breaks, so it works for Chinese.
- **Reliability of the calculation:** the app’s own code gave the same result as the standard tool, [sacreBLEU](https://github.com/mjpost/sacrebleu) 2.6.0, on 303 test pairs.
- **Whole article:** the texts are compared from start to end, because people merge and split sentences.
- **Note the result before you correct anything.** The comparison uses the text now on the screen, including your edits. In a three-sentence test, correcting one sentence moved similarity from 19.8 to 36.6.

## Accuracy: Which mistakes get caught

Status: BUILT. This describes the app as it runs now.

The code checks were run on eleven made-up sentences, each with one mistake put in on purpose:

| Mistake | Example | Code checks |
| --- | --- | --- |
| Wrong number | 1600m became 1200米 | Caught |
| Wrong unit | $1.2 million became 12萬元 | Caught |
| Wrong horse name | A listed name was replaced by another | Caught |
| Required term not used | handicap wasn’t 讓賽 | Caught |
| English left in | “gallop” stayed in the Chinese | Caught |
| Most of a sentence missing | 16 words became 練馬師滿意 | Caught |
| Right number, wrong meaning | “finished fourth” became 第四場 (race 4) | Missed |
| Opposite meaning | “not expected to be good” became 預計場地為好地 | Missed |
| One clause missing | The horse’s next run was left out | Missed |
| Wrong name that is in no list | The horse Silver Fern became 銀色蕨類 (the plant) | Missed until a person marks the name |
| Preferred wording not used | “the one to beat” wasn’t 頭號爭勝分子 | Missed |

The first four missed mistakes can be caught only by the reviewer or a person. How many of them Qwen finds hasn’t been measured. The reviewer is told not to report preferred wording, so only a person catches the last one.

## Accuracy: What each number can tell you

Status: BUILT. This describes the app as it runs now.

| Number | Use it to | Don’t use it to |
| --- | --- | --- |
| Score of a sentence | Choose which sentences to check first | Skip a sentence. 100 means that no problem was found |
| Average quality | Notice a run that went badly wrong | Say how accurate an article is |
| Entity score | Find sentences with a wrong name, and follow names from article to article | Trust a name that is in no list and isn’t marked |
| Names matched | Check that your lists work | Judge anything except names |
| Similarity | Compare two runs of the same article | Grade one run. Two good translations can differ a lot |

## Accuracy: Proposed, not built

Status: PLANNED. This is a proposal. The app does not work this way yet, except where the text says “today”.

| Proposal | What it would show |
| --- | --- |
| Compare each draft’s score with whether the person changed it | Whether a low score really means more mistakes. The feedback export already holds the draft, its score and the final text |
| Give the reviewer sentences with mistakes put in on purpose | What share of mistakes Qwen finds |
| Use a second model as the reviewer | Whether it finds what Qwen misses |
| Show the reviewer the sentences before and after | Whether context helps it find more |
| Measure two or three new articles that have human versions | How the app does on text it wasn’t tuned on |

## Accuracy: When accuracy drops

Status: PLANNED. This is a proposal. The app does not work this way yet, except where the text says “today”.

This is covered in the design only. The app needs no fine-tuning code, and no fine-tuning is scheduled. Corrections, term lists and lessons deal with everyday mistakes. When they no longer hold accuracy up, a data scientist looks for the cause and fine-tunes the model if that would help.

Diagram as text, who acts when accuracy drops:

This is covered in the design only. No fine-tuning code is needed.
1. The editor corrects and confirms every sentence, with a reason.
2. The app owner checks how many of the last 100 sentences needed no change.
3. Has accuracy dropped? If not, carry on as before. If it has, go to step 4.
4. The app owner undoes a recent change, or corrects term lists, lessons and style rules.
5. Is it still low? If not, carry on as before. If it is, the app owner calls the data scientist.
6. The data scientist finds the cause, and fine-tunes the model on confirmed sentences if that would help.
7. The data scientist tests: the old and the new model translate the same articles, which were kept out of the training.
8. The app owner decides, and switches only if the new model did better.
9. The new model goes live under its own name, and the old model is kept for going back.

| Role | When | What they do |
| --- | --- | --- |
| Editor | Every article | Corrects and confirms each sentence, and gives a reason. These sentences are the evidence, and later the training examples |
| App owner | After every 100 sentences | Watches for a drop, tries the everyday fixes, calls the data scientist, and decides whether a new model goes live |
| Data scientist | When the everyday fixes haven’t worked | Finds the cause, prepares the examples, fine-tunes the model and tests it against the old one |

### What counts as a drop

These limits are proposals, because the app doesn’t follow accuracy over time yet.

- **Warning:** of the last 100 sentences decided, the share confirmed without a change is at least 10 points below the starting level. The starting level comes from the first 100 to 200 sentences. Sentences reused from memory and repeats within an article don’t count. A sentence that was translated again counts as changed.
- **Check:** translate a fixed set of test articles again, with memory and saved drafts off, and compare them with their human versions. If they are worse too, a change to the app, its lists or the model is the likely cause. If they aren’t, the new articles are probably of a different kind.
- **Not the quality score:** Qwen reviews its own work, so its score can stay high while mistakes increase.

### What the data scientist does

1. **Find the cause.** Sort the corrected sentences by kind of mistake. Wrong names and numbers belong in term lists and code checks. Fine-tuning suits wrong meaning and style that keep coming back.
2. **Prepare the examples.** The feedback export has the English, the draft, the final Chinese, the score and the reason. Use only confirmed sentences, and check that the articles may be used for training.
3. **Keep the test articles out.** An article used for training can’t show whether the model improved.
4. **Fine-tune a small add-on.** This method, called LoRA, trains a small extra file and leaves the original model unchanged.
5. **Compare both models on the test articles.** Use the human versions and count the sentences that need correcting. The new model must do better overall, with no more wrong names or numbers than before.
6. **Hand over.** Give the new model its own name, so the app doesn’t reuse drafts saved from the old one. Keep the old model.

**If fine-tuning is ever needed, check this first:** [Unsloth’s guide](https://unsloth.ai/docs/models/qwen4/train) says its lightest method for Qwen4-35B-A3B needs 8 GB of graphics memory and 32 GB of ordinary memory. A short trial must show whether it works on the app’s own computer. It must also show that the model server can load the result. Renting a larger computer would send article text off the PC, so that needs the app owner’s approval.

---

# Part: Plan

The app translates English news into Chinese on one PC, using the local Qwen model, and a person approves every sentence. The first version already runs. This spec keeps its pipeline and changes how it stores work, so that machine output, human decisions and entity lists never overwrite each other.

**Built or planned:** the version that runs now is described in How it works today. In this part, “Data model” and “Module and API boundaries” are a plan that isn’t built. Other sections say which parts are planned.

## Plan: Goal and scope

Status: MIXED. Parts are built and parts are planned. The text says which.

The proof of concept must answer one question: can a local model with entity lists produce Hong Kong racing copy that an editor would rather correct than write from scratch?

| Requirement | Today | In this spec |
| --- | --- | --- |
| English to Chinese, Traditional (Hong Kong) by default | Built | Keep |
| Local models only, in Docker on one PC | Built | Keep |
| Review screen with a score for each sentence | Built | Keep, and also show the machine’s own score after an edit |
| Separate entity score, and marking a name the translation missed | Built | Keep |
| Confirm, edit, reject or retranslate | Built | Keep the full history |
| Upload several entity lists, with several accepted names | Built | Add list versions |
| Horses, jockeys, trainers and races in English, Chinese and Japanese | Built | Names with no Chinese stay in English (built) |
| Trados-style memory, TMX and XLIFF | Built | Undo a memory entry when its approval is withdrawn |
| Accuracy against a human translation | One reference per project | Compare runs of the same article |
| Learn from a person’s edits | Built: each confirmed edit is compared with the draft, and its lesson is used only once approved | Keep, and measure the benefit on new articles |
| A data scientist fine-tunes the model if accuracy drops | Not built | Covered in the design only. No fine-tuning code is needed |

**Out of scope:** other language pairs, PDF input, cloud models, several users, fine-tuning code, and content the source doesn’t contain.

## Plan: System at a glance

Status: PLANNED. This is a proposal. The app does not work this way yet, except where the text says “today”.

Diagram as text, system parts and what calls what:

1. The review screen in the browser calls the API at localhost:8080.
2. The API checks each request, records decisions and calls the Store. It contains no SQL.
3. The Worker is one thread that handles one sentence at a time. It adds drafts and reviews through the Store.
4. The API and the Worker both use the Rules: plain functions that find names, check numbers and script, work out scores and decide the next step. They use no database and no model.
5. Only the Worker calls the Model gateway. The gateway is the only code that calls a model.
6. The gateway calls the model server on the PC, port 18080, model qwen4-35b-a3b-balanced.
7. The Store is the only code with SQL. It uses one SQLite file on a Docker volume.
The API, Store, Worker, Rules and gateway run in one Docker container.

The language, framework and database stay as they are: Python with FastAPI, SQLite and a plain JavaScript screen. The orchestrator is ordinary code, not another model.

The diagram shows the planned split. Today, `main.py` and `pipeline.py` also contain some SQL.

## Plan: Design choice

Status: PLANNED. This is a proposal. The app does not work this way yet, except where the text says “today”.

**Chosen: keep every version and work out the current state from them.** Today each sentence is one row that the model and the person both overwrite. That is simple, but it loses the evidence this proof of concept exists to collect.

Each problem below was reproduced on 30 December 2026, using a scripted stand-in for the model. The first, fourth and fifth have since been fixed. The other three remain. The third is smaller since version 4313388: the entity score and “Needs a person” now follow the new list, but the quality score and the listed problems don’t:

| What was found | Why it matters |
| --- | --- |
| Editing a confirmed sentence again logs the person’s earlier text as the machine’s | Feedback can’t be used to test whether scores are right |
| Rejecting a sentence after confirming it leaves it in translation memory | The next article reuses the rejected text as a 100% match, and the model never reviews it |
| Re-uploading an entity list changes finished projects, but not their stored checks | A sentence shows the new required name beside the old name, with no warning |
| A listed name with no Chinese reaches neither the model’s prompt nor a person | The model invents a name and can still score 100 |
| A new run of the same article reuses confirmed sentences | An accuracy test can partly measure the person’s own answers |
| Two saves of the same sentence both succeed | The later one silently wins, for example from a second browser tab |

|  | A. One row per sentence (today) | B. Kept versions (chosen) |
| --- | --- | --- |
| Machine text and human text | Share the same columns | Separate records, each with one writer |
| Progress | Stored in a stage column that code must keep correct | Worked out from the drafts that exist |
| Comparing two settings | Make a second project and compare by eye | Two runs of one article, side by side |
| Entity list changes | Affect finished work | Affect new runs only |
| Cost | None now, but each problem needs its own patch | A new database layout and a rewritten storage module |

The first, third and last problems share a cause: a record with more than one writer, or one that changes after something depends on it. Shape B removes that cause. The other three need their own rule under either shape.

## Plan: Data model

Status: PLANNED. This is a proposal. The app does not work this way yet, except where the text says “today”.

**Planned, not built.** Today, each sentence is one row in the `segment` table.

Every value has one writer. Six things can change later: a run’s queue status, a lesson check’s status, a memory entry, a suggestion’s approval, a marked name, and a document’s reference or hidden flag. Everything else is added once and kept.

| Record | Holds | Written by |
| --- | --- | --- |
| Document | Original file, its sentences, optional human reference | Upload |
| Run | One translation of a document with fixed settings, plus its queue status | Settings by the person at the start; status by the worker |
| Draft | One machine text for one sentence, with its code checks | Worker |
| Review | The reviewer’s errors for one draft | Worker |
| Decision | What a person did, their text and their reason | Person |
| Lesson check | Whether one confirmed sentence has been read for lessons: queued, reading, done or failed. After a restart, “reading” counts as queued | Added when the person confirms; status by the worker |
| List version | One upload of an entity list | Upload |
| Memory entry | Approved English and Chinese pair, and the decision it came from | Decisions and TMX import |
| Suggestion | A proposed name or style rule, its evidence, and whether it was approved | Proposed by the app; approved, reworded or dismissed by the person |
| Mark | A name that a person marked in one run: the English, its Chinese (empty means keep the English) and its type | Person |
| Saved answer | One model answer and a fingerprint of the request that produced it | Worker |

A retry or a retranslate request may put a run back in the queue. That is the only time a person’s action changes the status. “Look again” does the same for a lesson check.

```python
@dataclass(frozen=True)
class RunSettings:
    lang: TargetLang
    translator: str
    reviewer: str                   # empty means code checks only
    style: str                      # includes the style rules approved by then
    list_versions: tuple[int, ...]  # exact uploads, not list names
    use_memory: bool                # off for accuracy tests
    use_drafts: bool                # off asks the model again
    app_version: str                # which prompts and checks ran

@dataclass(frozen=True)
class Review:
    status: Literal["ok", "unreadable", "skipped"]
    issues: tuple[Issue, ...]

@dataclass(frozen=True)
class Draft:
    id: int
    segment_id: int
    round: int                      # goes up with each retranslate request
    origin: Origin                  # tm, repeat, llm, saved or llm_fixed
    text: str
    checks: tuple[Issue, ...]
    review: Review | None           # None means not reviewed yet

@dataclass(frozen=True)
class Decision:
    id: int
    draft_id: int                   # the draft the person was looking at
    action: Action                  # confirm, reject, reopen, retranslate or fill
    text: str
    checks: tuple[Issue, ...]       # code checks on the person's text
    note: str
```

- **Shown text:** the decision’s text if the person has decided on the current round, otherwise the best draft.
- **Fill:** confirming a sentence copies its text to identical undecided sentences in the run. They stay undecided.
- **Score:** worked out from the issues when read, never stored. Changing the weights rescores old runs too.
- **Checks:** stored, so that a new check in a later version doesn’t reopen finished work.
- **Delete:** hides a document and its runs. A separate “erase” removes them for good, along with their feedback.

## Plan: How a sentence moves

Status: MIXED. Parts are built and parts are planned. The text says which.

The path in the diagram is built. The two functions below it, and the rule for decisions, are planned. Today, the app stores a stage for each sentence.

Diagram as text, path of one sentence:

1. New sentence. If translation memory has the exact same English, use its Chinese, run the code checks only, and go to step 6.
2. The model writes a draft, and code checks it.
3. The model reviews the draft.
4. If there is no critical or major error, go to step 6.
5. The model fixes the draft once. The fix is checked and reviewed. It is kept only if it scores higher. Go to step 6 even if an error remains.
6. A person decides. If the person asks for another version, go back to step 2.

After the fix is reviewed, the sentence goes to a person even if an error remains. The fix is shown only if it scores higher than the first draft. In the plan, the first draft also stays on screen while the fix waits for its review, or if that review can’t be read.

The next step is a pure function of the stored records, so there is no stage to keep in sync. After a crash, the worker asks the same question again and carries on.

```python
def next_step(drafts: list[Draft], decision: Decision | None) -> Step:
    """decision is the latest one for this sentence."""
    if not drafts:
        return Step.DRAFT
    latest = [d for d in drafts if d.round == drafts[-1].round]
    if decision and decision.action == "retranslate" and decision.draft_id in {d.id for d in latest}:
        return Step.DRAFT
    if latest[-1].review is None:
        return Step.REVIEW
    if len(latest) == 1 and latest[0].origin != "tm" and serious(latest[0]):
        return Step.FIX
    return Step.DONE


def current(drafts: list[Draft]) -> Draft:
    latest = [d for d in drafts if d.round == drafts[-1].round]
    # A fix counts only once its review can be read. points is the quality score.
    ready = [d for d in latest if d is latest[0] or (d.review and d.review.status != "unreadable")]
    return max(ready, key=points)  # a tie keeps the first draft
```

- **Order of work:** the worker finishes one kind of step for the whole document before the next. If the reviewer becomes a second model, the PC loads each model at most twice.
- **Skipped reviews:** a memory match, or a run with no reviewer, is saved with a `skipped` review. Its score shows as “Not reviewed”. A retranslate request always goes to the model, with the person’s note, even if memory has a match.
- **Decisions:** the app accepts one only when the sentence is at `DONE` and the person saw its latest version. Otherwise it answers 409 and shows the newer text.

## Plan: Entity lists

Status: MIXED. Parts are built and parts are planned. The text says which.

A list is a CSV or Excel file with these columns: English, Chinese, Japanese, Type, Aliases, Also accepted, Do not translate. Uploading a list under an existing name adds a version. New runs use the newest version, and existing runs keep the one they started with.

List versions are planned, not built. Today, uploading a list under an existing name replaces it, in finished projects too.

| Case | Rule | Status |
| --- | --- | --- |
| Several names overlap | The longest match wins | Built |
| Lists disagree | Project beats department, which beats company. A list that has the Chinese name beats one that doesn’t, whatever its level | Built |
| Lists disagree at the same level | The sentence goes to a person | Built |
| Name that a person marked in the project | Beats every list in that project. The Chinese the person gave is required, or the English name if they gave none | Built |
| Name of a horse, jockey, trainer or race | Must be capitalised as in the list | Built |
| Horse name in the output | Code adds 「」 if missing | Built |
| Listed name has no Chinese | Keep the English name and add a note with the Japanese one. If the English name is missing from the translation, the sentence goes to a person. Names with one capital letter are skipped, because they can be ordinary words | Built |
| One-word name at the start of a sentence | Treat as a possible match: tell the model, but don’t require it or add 「」 | New |

The last rule matters once a full list of racing names is loaded. Today, a horse called Unbelievable would match “Unbelievable scenes followed the race”, and the check would demand the horse’s Chinese name.

Japanese names are stored for lookup and search. They aren’t sent to the model, but the note on a name with no Chinese shows them.

## Plan: Learning from edits

Status: BUILT. This describes the app as it runs now.

Confirmed edits improve later articles in two ways: translation memory reuses sentences, and approved suggestions add names, wording and style rules. Lessons don’t retrain the Qwen model itself.

How a correction prevents the same mistake, the exact rules for each button and the known gaps are in Feedback rules. People who use the app have an [illustrated guide](user-guide.md).

1. When a person confirms a sentence, the app compares it with the machine’s draft in the background and shows both versions with the differences marked.
2. The model first lists the names in the confirmed sentence. If the person edited it, the model then proposes what to learn from the change.
3. Code checks each proposal against all confirmed sentences in that language, and drops any that the text doesn’t prove.
4. The person approves, rewords or dismisses each suggestion.
5. New projects use what was approved.

| Suggestion | Evidence needed | Where it goes once approved |
| --- | --- | --- |
| Horse, jockey, trainer or race name | One confirmed sentence, edited or not | A term list that overrides uploaded lists |
| Name that a person marked | One confirmed sentence that has it | The same list, in Chinese or as a name that stays in English |
| Required term | Two edited sentences before it is approved, and no confirmed sentence that translates it differently | The same list |
| Preferred wording | One edited sentence | The same list, as a preference that no check enforces |
| Style rule, such as replacing one wording with another | One edited sentence, or two if the edits only removed wording | Added to the house style of new projects |

- **Evidence:** wording counts only where the person added it, and a style rule only where they also removed the old wording. Identical sentences count once. A suggestion with one sentence behind it is marked “Seen once”.
- **Warnings:** a suggestion shows when it would change an uploaded list, when confirmed sentences don’t follow it, or when one name has two translations. Approving one version dismisses the other.
- **Undo:** “Stop using” removes a suggestion from new projects. Once decided, a suggestion isn’t raised again. Editing or reopening a sentence removes a waiting suggestion that rests on it alone.
- **Limit:** broad advice, such as “use a livelier tone”, isn’t suggested because code can’t prove it from the text. Add that to the house style by hand.

**Testing the benefit:** translate an article that wasn’t used for learning twice, with and without approved suggestions. Turn translation memory and “Reuse saved drafts” off both times. Upload the human version to both projects and compare similarity. Don’t compare the two name counts in today’s app, because each project counts only the names in its own lists.

## Plan: Saved drafts

Status: BUILT. This describes the app as it runs now.

Every usable model answer is kept in the app’s database and reused when nothing it depends on has changed. An unchanged article therefore takes seconds, and a new name redoes only the sentences it touches.

| One article, 24 sentences | Time |
| --- | --- |
| First translation, three names without Chinese | 170 seconds |
| Same again | 1 second, identical text |
| After adding the three Chinese names | 36 seconds, 6 sentences redone |
| Saved drafts turned off | 153 seconds |

- **What must match:** the sentence, the English around it, its listed names and wording, the house style, memory matches, prompts, model and settings. The Chinese before a sentence is left out on purpose, or one new draft would redo every sentence after it.
- **When the model is always asked:** for “Translate again”, and for a project with “Reuse saved drafts” unticked. Untick it after changing the model behind the same name.
- **What is never saved:** an empty, cut-off or unreadable answer.
- **Storage:** about 40 KB for the four translations above. Nothing is overwritten, and deleting a project does not delete its saved drafts.

## Plan: Scores and accuracy

Status: MIXED. Parts are built and parts are planned. The text says which.

Accuracy is measured in three ways today: a quality score, an entity score for the names, and a comparison of the whole article with a human version. The tools behind each number, and the mistakes they miss, are in Accuracy.

The quality score means “problems found”, not “accuracy”. It starts at 100 and loses 25 for each critical error, 10 for each major one and 2 for each minor one. Code works it out from the listed errors.

Qwen currently reviews its own translations, so scores run high. In an early test, a sentence with a wrong meaning scored 100.

| Measure | What it tells you | Proposed pass mark |
| --- | --- | --- |
| Entity score, before edits | How many listed and marked names the app got right | All listed names |
| Names matched against the human version | Whether entity lists work | All listed names |
| Similarity to the human version (chrF) | Which of two runs is closer in wording | None: compare runs only |
| Sentences confirmed without edits | How much work the app saves | 50% |
| Edit rate of high-scoring and low-scoring sentences | Whether the score can be trusted | Low scores edited at least twice as often |

The app doesn’t work out the last two measures yet. The pass marks are starting proposals. Set them properly after the first 100 to 200 reviewed sentences.

**When accuracy drops (design only):** the app owner first tries the everyday fixes. If accuracy stays low, a data scientist finds the cause and fine-tunes the model if that would help. The steps, the roles and the proposed limits are at the end of Accuracy.

**Rules for a fair test**

- Turn translation memory and saved drafts off for the run. A saved draft can contain wording that came from memory.
- Use articles that played no part in tuning.
- Compare two runs of the same document that differ in one setting. The planned comparison counts names against one shared set: every name in either run’s lists or marks. A name is right when the run has the Chinese that the human version uses.

## Plan: Module and API boundaries

Status: PLANNED. This is a proposal. The app does not work this way yet, except where the text says “today”.

**Planned, not built.** The calls for marks, suggestions, saved answers and memory search stay as they are, so they aren’t listed here.

The API and the worker see the store only through these calls. The SQL now in `main.py` moves behind them.

```python
class Store:
    # Uploads
    def add_document(self, file: DocumentFile) -> int: ...
    def publish_list(self, name: str, level: Level, terms: list[Term]) -> int: ...

    # Worker
    def start_run(self, document_id: int, settings: RunSettings) -> int: ...
    def next_run(self) -> Run | None: ...
    def add_draft(self, draft: NewDraft) -> int: ...
    def add_review(self, draft_id: int, review: Review) -> None: ...
    def finish_run(self, run_id: int, error: str = "") -> None: ...  # ready, failed, or queued again
    def next_lesson(self) -> LessonWork | None: ...
    def finish_lesson(self, decision_ids: list[int], ok: bool) -> None: ...

    # Person
    def decide(self, new: NewDecision, seen: Seen) -> int: ...  # raises Stale
    def retry_run(self, run_id: int) -> None: ...
    def look_again(self, run_id: int) -> int: ...
    def set_reference(self, document_id: int, text: str) -> None: ...
    def import_memory(self, lang: TargetLang, pairs: dict[str, str]) -> int: ...
    def hide(self, document_id: int) -> None: ...
    def erase(self, document_id: int) -> None: ...

    # Reading
    def documents(self) -> list[DocumentSummary]: ...  # with their runs and progress
    def run_view(self, run_id: int) -> RunView: ...
    def compare(self, run_ids: list[int]) -> Comparison: ...
```

`decide` takes the ids of the draft and decision the person last saw, and refuses if either is out of date. It does everything a decision causes in one transaction: it saves the decision, fills identical sentences and updates memory. Confirming adds the memory entry. Rejecting, reopening or retranslating removes the entry that came from the earlier approval. Rejecting also removes any entry for the same English that has the rejected Chinese, wherever it came from: another run, a TMX file or the old database.

| Route | Change |
| --- | --- |
| `POST /api/documents` | New: upload once |
| `POST /api/documents/{id}/runs` | New: start a run with its settings |
| `PUT /api/documents/{id}/reference` | Moves from project to document |
| GET /api/documents | Replaces the project list. Shows each document’s runs, progress, scores and any error |
| DELETE /api/documents/{id} | Replaces deleting a project. Hides the document, or erases it for good with ?erase=true |
| POST /api/runs/{id}/retry | Moves from project to run. Continues a stopped run |
| `GET /api/runs/{id}` | Replaces `GET /api/projects/{id}` |
| `GET /api/documents/{id}/compare?runs=1,2` | New: names counted against one shared set, similarity and changed sentences |
| `POST /api/segments/{id}/decisions` | Replaces the decision and retranslate routes, and requires the version the person saw |
| `POST /api/termbases` | Same request, but adds a list version |
| Memory, export and feedback routes | Unchanged for the user, except that document and XLIFF downloads move from project to run, and the feedback export adds each draft’s origin and round |
| GET /api/suggestions and POST /api/suggestions/{id} | Unchanged. The route that looks for suggestions moves from project to run |
| `POST /api/segments/{id}/marks and DELETE /api/marks/{id}` | Unchanged, but a mark belongs to a run instead of a project |

The screen is the only client, so the old project routes are removed rather than kept beside the new ones.

## Plan: Running it

Status: BUILT. This describes the app as it runs now.

The app runs with `docker compose up -d --build` and answers only on `localhost:8080`, because it has no sign-in. It reaches the model server at `host.docker.internal:18080`.

| Failure | What the app does |
| --- | --- |
| Model server is down or returns an error | Tries a dropped connection three more times. Then it stops the run, shows the error, and keeps finished sentences for a retry |
| Model answer is cut off or empty | Treats it as a critical error, tries one fix, then sends it to a person if still empty |
| Reviewer’s answer can’t be read twice | Shows no score and sends the sentence to a person |
| App or PC restarts | Continues from the last saved draft. A person must start the model server and Docker Desktop after a restart |
| Document is deleted during a run | Skips its remaining sentences and moves to the next run |

- **Speed today:** 24 sentences take about 3 minutes with the same Qwen model translating and reviewing, or about 1 second when nothing has changed since the last time.
- **Limits today:** 20 MB per upload and 200 names per sentence. Name lookup is tested with a list of 100,000 names.
- **Privacy:** document text goes only to the configured model server.
- **Prompt safety:** source text is marked as material to translate, so instructions inside an article should not be followed. Model output is shown as text and never run.

## Plan: Build order

Status: PLANNED. This is a proposal. The app does not work this way yet, except where the text says “today”.

The remaining name rule comes first, because it doesn’t depend on the new layout.

1. **Name rule.** Add the one-word rule. *Check:* “Unbelievable scenes” is not read as a horse.
2. **Records and rules.** Add the new types, `next_step` and `current`. *Check:* tests cover each path in the sentence diagram.
3. **Store.** Write the new storage in a new database file. Copy across the entity lists, memory, suggestions and feedback log, and the confirmed sentences with their drafts. Keep the old file as a backup. Copied sentences go into hidden documents. They still count as evidence, and each suggestion points to its sentences’ new numbers. Leave out a memory pair if the last decision on it was to reject or undo it. *Check:* each problem listed under Design choice has a test that passes on the new code, no rejected pair is copied, and a third agreeing edit after the move keeps a required term required.
4. **Worker and API.** Move both onto the new store and remove the old project routes. *Check:* the existing tests pass after moving to the new routes, including outage and restart.
5. **Screen.** Show the machine’s draft and score beside the person’s text, and add a run comparison. *Check:* a person can compare two runs of one article.
6. **Accuracy test.** Run two or three new articles with memory and saved drafts off, each with and without approved suggestions. *Check:* every measure in the table above has a number.
7. **Accuracy watch (proposed).** Show the share of sentences confirmed without a change, for every 100 sentences decided, so that a drop is seen. This only counts sentences and includes no fine-tuning. *Check:* the figure matches a count made by hand from the feedback export.

Old projects stay in the backup file and don’t appear in the new version. Translating those articles again takes minutes.

## Plan: Open questions

Status: PLANNED. This is a proposal. The app does not work this way yet, except where the text says “today”.

The spec uses the assumption in the right-hand column until the project owner decides otherwise.

| Question | Assumption |
| --- | --- |
| What should appear for a Japanese horse with no Hong Kong name? | Decided: the English name |
| Is less editing work the right test of success? | Yes, measured by sentences confirmed without edits |
| When does a second model take over reviewing? | After the first accuracy test, if scores don’t match the edits |
| Will more than one person use the app? | No. Sharing it needs sign-in and a record of who decided what |
| Can two or three more articles with human translations be supplied? | Yes. Without them, step 6 can’t start |
| What counts as a drop in accuracy? | Of the last 100 sentences, the share confirmed without a change is at least 10 points below the starting level |
| Who notices a drop and calls the data scientist? | The app owner, after trying the everyday fixes |
| May fine-tuning use a rented computer? | No. Article text stays on the PC unless the app owner approves it |

## Plan: Changes from the design review

Status: PLANNED. This is a proposal. The app does not work this way yet, except where the text says “today”.

Eight changes were added to the plan on 31 December 2026, after a review that tested it with stand-in model answers. None is built or approved yet. To undo one, put the earlier wording back in the places named.

| Change | Where | Earlier wording |
| --- | --- | --- |
| 1. Rejected Chinese leaves memory wherever it came from, and rejected pairs aren’t copied to the new database | Module and API boundaries, Build order step 3, and Gaps in Feedback rules | Only “the entry that came from the earlier approval” was removed. Step 3 copied all of memory |
| 2. Two runs are compared on one shared set of names | Rules for a fair test, the compare route, and Testing the benefit | “Compare two runs of the same document that differ in one setting”, and “compare names and similarity” |
| 3. Accuracy tests turn saved drafts off as well as memory | Rules for a fair test, Build order step 6, and Testing the benefit | “Turn translation memory off for the run”, “with memory off”, and “Leave translation memory off both times” |
| 4. The feedback export shows each draft’s origin and round, and the accuracy watch leaves out repeats | Module and API boundaries, and What counts as a drop in Accuracy | “Unchanged for the user”, and “Sentences reused from memory don’t count” |
| 5. The move also copies the feedback log and the confirmed sentences behind each suggestion | Build order step 3 | “Copy entity lists, memory and suggestions across”, checked by “suggestions still work from the kept drafts” |
| 6. A fix isn’t shown until its review can be read | How a sentence moves: the text under the diagram, and `current` | `return max(latest, key=points)`, with no `ready` line |
| 7. A lesson check records whether a lesson is queued, reading, done or failed | Data model | “Five things can change later”, with no Lesson check row and no “Look again” sentence |
| 8. A run can finish, fail and be retried, and documents can be listed, hidden and erased | Module and API boundaries | The Store had only `add_document`, `publish_list`, `start_run`, `next_run`, `add_draft`, `add_review`, `decide` and `run_view`. The table had no list, delete or retry route |
