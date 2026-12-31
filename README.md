# Translation PoC

A local English to Chinese translation workbench. It runs in Docker and uses models on your own PC. Document text is not sent to a cloud service.

More documents:

- [User guide](docs/user-guide.md): how to review sentences and give feedback, with pictures.
- [Technical spec](docs/technical-spec.md): how the app works now, how accuracy is measured, and what is planned. Each section says whether it is built or planned, so a language model can read it too.
- [Racing names](racing-names/README.md): 29,369 horses, jockeys, trainers and races of Hong Kong and Japan, ready to upload as a term list.
- [Samples](samples/README.md): a made-up article to try, and links to published English and Chinese pairs.

## Start it

You need Docker Desktop. In this folder, in PowerShell:

```powershell
Copy-Item .env.example .env
docker compose up -d --build
```

Open <http://localhost:8080>. The top right corner shows whether the app reached your models.

`.env` expects a model server on this PC at port 18080. If yours uses another port, change `LLM_BASE_URL`. If the app cannot connect, make the server listen on `0.0.0.0` instead of `127.0.0.1`. In LM Studio that is "Serve on Local Network".

After the PC restarts, start your model server, then Docker Desktop. The app starts with Docker and continues unfinished translations. If a project says **Stopped**, open it and press **Continue**.

To try the app, upload `samples/entities.csv` under Term lists, then translate `samples/news.txt`.

**No model server yet.** The app can run Ollama in Docker beside it.

1. In `.env`, switch to option B.
2. Also in `.env`, set `TRANSLATOR_MODEL=qwen3.8:27b` and `REVIEWER_MODEL=inkling-2-mini`.
3. Run `docker compose up -d`.
4. Download the models (about 18 GB and 19 GB):

```powershell
docker compose exec ollama ollama pull qwen3.8:27b
docker compose exec ollama ollama pull inkling-2-mini
```

On Windows, Docker can use only NVIDIA graphics cards. With another card, run the model server on Windows itself and use option A. Otherwise the models run on the processor, which is much slower.

**Less memory.** Each model needs roughly its download size in GPU memory or RAM, plus a few GB. Any smaller model that your server offers can be picked on the start screen.

## What it does

| Trados or GlobalLink idea | Here |
|---|---|
| Side-by-side editor | Sentence list, detail panel, Ctrl+Enter confirms and moves on |
| Translation memory | Confirmed sentences are reused. Similar ones (75% or more) guide the model |
| Termbase | Several CSV or Excel lists. See [Term lists](#term-lists) |
| Style guide | House style rules per project, sent to both models |
| QA checker | Numbers, terms, placeholders, links, omissions, wrong script, mixed names |
| Analysis report | Word count by match level |
| Quality score | A second model lists errors, and code works out the score |
| Entity score | Code counts the names that are right, apart from the quality score. See [Entity score](#entity-score) |
| Accuracy | Similarity (chrF) and name matches against a person's translation, when you upload one |
| Review workflow | Confirm, edit, reject with a reason, or ask for a new translation |
| Learning from edits | Each confirmed edit is compared with the machine's draft and leads to suggested names, wording and style rules. You approve each one |
| Exchange formats | TMX in and out, XLIFF out, original file type out, feedback CSV |

## How a document moves

1. The document is split into sentences. An exact memory match is used as it is. Only the code checks read it, so it has no score.
2. The translator drafts the rest with your terms, similar approved sentences and nearby text.
3. Code checks run, then the reviewer lists errors. If you chose no reviewer, there is no score.
4. Sentences with a major or critical error get one fix. The fix is kept only if it scores higher.
5. Anything still wrong is marked "Needs a person".

The score starts at 100 and loses 25 for a critical error, 10 for a major one and 2 for a minor one. It is an estimate, not a measure of accuracy. Change the weights in `app/domain.py`.

Each step finishes for the whole document before the next one starts, so that a PC with room for one model does not reload models for every sentence.

If the connection to the model server drops, the app tries three more times. After that the project stops, and **Continue** picks up from the last finished sentence.

## Term lists

Upload a `.csv` file saved as UTF-8, or an `.xlsx` file. From a workbook, the app reads only the sheet that was open when you saved it. The first row holds the column names:

| Column | What it holds |
|---|---|
| English | The name or term. Required |
| Chinese | The translation to use. Leave it empty if there is none |
| Japanese | For lookup only. The models never see it |
| Type | Horse, Jockey, Trainer and Race match only when capitalised as in the list. Horse names get 「」. Other types match in any case, unless the name is written all in capitals |
| Aliases | Other English spellings, separated by semicolons |
| Also accepted | Other Chinese versions that pass the check, separated by semicolons |
| Do not translate | `yes` keeps the English |

When names overlap, the longest match wins. When lists disagree, a project list beats a department list, which beats a company list. If two lists of the same level disagree, the sentence is marked "Needs a person".

Uploading a list under an existing name replaces it, in finished projects too. Their entity score follows the new list, and their quality score and listed problems stay as they were.

## Entity score

The project page shows two scores side by side. The quality score is about the whole sentence and needs the reviewer model. The entity score is about names only, and code counts it without a model:

entity score = names right ÷ names in the English × 100, rounded down

- A name is right when its listed Chinese, or an also accepted version, is in the translation of that sentence. A name with no Chinese is right when it stays in English.
- Each name counts once per sentence. Each sentence shows its own count, such as "Entities 3/4".
- The score follows the text on screen, so it goes up when you correct a name. The page also shows what it was before your edits.
- It counts the names in the project's term lists and the ones you mark. **A name that is in neither is not counted**, so 100 does not prove that every name is right.
- Listed entries in small letters, such as "settlement", are wording and don't count. Neither do names with one capital letter and no Chinese, because code can't tell them from ordinary words such as Sunday.
- A wrong name still lowers the quality score too, as before.

**Mark a name that is missing or wrong.** Open the sentence and select the name in the English. Give the right Chinese, or leave it empty to keep the English, and save. From then on:

- The name counts in every sentence of the project that has it. Sentences where it is wrong are marked "Needs a person".
- Your mark beats the term lists in this project. "Translate again" gives it to the model.
- After you confirm the sentence, the name waits on the Suggestions page. Approve it to use it in new projects.

## Saved drafts

Every usable model answer is saved in the database with a fingerprint of the request that produced it. When the same sentence comes up with the same neighbours, names, style, memory matches, model and settings, the app reuses the saved draft, fix and review instead of asking the model. So:

- Translating an unchanged article again takes seconds.
- After you add a name or approve a suggestion, only the sentences it touches are translated again. A new style rule touches every sentence.
- "Translate again" always asks the model. So does a project with "Reuse saved drafts" unticked, which is what you want after changing the model behind the same name.

Nothing is overwritten, so every draft stays in the `answer` table. Deleting a project does not delete them.

## Names without Chinese

A horse, jockey, trainer or race keeps its English name unless a list, a similar approved sentence or the style rules give its Chinese name. If a list knows the name but has no Chinese, the sentence carries a note with the Japanese name. If the English name is missing from the translation, the sentence is marked "Needs a person".

Names with one capital letter, such as Silverbrook, are not checked, because code can't tell them from ordinary words such as Sunday. When you see a wrong one, [mark it](#entity-score).

## Learning from your edits

1. Confirm a sentence. If you changed it, its panel shows the machine's text beside yours with the differences marked.
2. In the background, the model proposes what to learn: names, wording and style rules. Names that you marked are added to them. Code keeps only those that the confirmed text proves. One edit is enough, and it is marked "Seen once".
3. Approve, reword or dismiss each lesson, in the sentence's panel or on the Suggestions page.
4. New projects use approved lessons unless you untick them. Existing projects keep their style rules. A project that already uses approved names or wording also picks up ones you approve later.

| Lesson | When approved |
|---|---|
| Horse, jockey, trainer or race, or any name that you marked | Joins a term list that overrides your other lists. The name is required, in Chinese or in English |
| Required term: the same wording in at least two edits, and no confirmed sentence that differs | Joins the same list. The wording is required |
| Preferred wording: anything less certain | The model is told to prefer it, only in sentences with that English. Nothing enforces it |
| Style rule | Joins the house style of new projects |

Read each lesson before you approve it. Code drops a lesson that adds a count, or a common word that your confirmed sentences translate in several ways, but it can't judge meaning. Editing or reopening the sentence removes a waiting lesson that rests on it alone.

To test the benefit, translate a new article twice, with and without approved suggestions. Leave translation memory off both times, then upload your own version to each project to compare similarity and names.

## Limits

- Rejecting a sentence, undoing a decision or asking for a new translation does not remove the Chinese you confirmed earlier from translation memory. To replace it, correct the sentence and confirm it again.
- You can confirm a sentence that still has a major error. The app gives no warning.
- The entity score looks for the Chinese name anywhere in the sentence, so a short name inside a longer word counts as right.
- A mark applies to every sentence of its project. Marking a horse called Sunday also marks the day.
- A listed one-word name also matches the same word at the start of a sentence. A horse called Unbelievable matches "Unbelievable scenes followed the race".
- A file can be up to 20 MB, and up to 200 listed names are used in each sentence.
- There is no sign-in, so the app only listens on this PC.
- Word files keep paragraph styles, tables, headers and footers. Bold or links inside a sentence take the style of the start of the paragraph.
- Documents can be `.docx`, `.txt` or `.md`. PDF, Excel and PowerPoint are not supported.

## Maintenance

```powershell
docker compose up -d --build   # rebuild after the code changes, keeping data
docker compose logs -f app     # see what it is doing
docker compose down            # stop, keeping data
docker compose down --volumes  # stop and delete all projects, memory and models
```

The tests need Python 3.12 or later, but no model server. Run `pip install -r requirements.txt pytest`, then `python -m pytest`.
