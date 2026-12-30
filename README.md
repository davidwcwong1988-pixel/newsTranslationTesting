# Translation PoC

A local English to Chinese translation workbench. It runs in Docker and uses models on your own PC. Document text is not sent to a cloud service.

## Start it

You need Docker Desktop. In this folder, in PowerShell:

```powershell
Copy-Item .env.example .env
docker compose up -d --build
```

Open <http://localhost:8080>. The top right corner shows whether the app reached your models.

`.env` expects a model server on this PC at port 18080. If yours uses another port, change `LLM_BASE_URL`. If the app cannot connect, make the server listen on `0.0.0.0` instead of `127.0.0.1`. In LM Studio that is "Serve on Local Network".

To try the app, upload `samples/entities.csv` under Term lists, then translate `samples/news.txt`.

**No model server yet.** Switch `.env` to option B, run `docker compose up -d` again, then download the models (about 18 GB and 19 GB):

```powershell
docker compose exec ollama ollama pull qwen3.8:27b
docker compose exec ollama ollama pull inkling-2-mini
```

**Less memory.** Each model needs roughly its download size in GPU memory or RAM, plus a few GB. Any smaller model that your server offers can be picked on the start screen.

## What it does

| Trados or GlobalLink idea | Here |
|---|---|
| Side-by-side editor | Sentence list, detail panel, Ctrl+Enter confirms and moves on |
| Translation memory | Confirmed sentences are reused. Similar ones (75% or more) guide the model |
| Termbase | Several CSV or Excel lists in English, Chinese and Japanese, aliases, accepted names, "do not translate". A name with no Chinese stays in English |
| Style guide | House style rules per project, sent to both models |
| QA checker | Numbers, terms, placeholders, links, omissions, wrong script, mixed names |
| Analysis report | Word count by match level |
| Quality score | A second model lists errors, and code works out the score |
| Accuracy | Similarity (chrF) and name matches against a person's translation, when you upload one |
| Review workflow | Confirm, edit, reject with a reason, or ask for a new translation |
| Learning from edits | Your confirmed edits lead to suggested names and style rules. You approve each one |
| Exchange formats | TMX in and out, XLIFF out, original file type out, feedback CSV |

## How a document moves

1. Split into sentences. Exact memory matches are used as they are.
2. The translator drafts the rest with your terms, similar approved sentences and nearby text.
3. Code checks run, then the reviewer lists errors.
4. Sentences with a major or critical error get one fix. The fix is kept only if it scores higher.
5. Anything still wrong is marked "Needs a person".

The score starts at 100 and loses 25 for a critical error, 10 for a major one and 2 for a minor one. It is an estimate, not a measure of accuracy. Change the weights in `app/domain.py`.

Each step finishes for the whole document before the next one starts, so that a PC with room for one model does not reload models for every sentence.

## Saved drafts

Every model answer is saved in the database with a fingerprint of the request that produced it. When the same sentence comes up with the same neighbours, names, style, memory matches, model and settings, the app reuses the saved draft, fix and review instead of asking the model. So:

- Translating an unchanged article again takes seconds.
- After you add a name or approve a suggestion, only the sentences it touches are translated again. A new style rule touches every sentence.
- "Translate again" always asks the model. So does a project with "Reuse saved drafts" unticked, which is what you want after changing the model behind the same name.

Nothing is overwritten, so every draft stays in the `answer` table. Deleting a project does not delete them.

## Names without Chinese

A horse, jockey, trainer or race keeps its English name unless a list, a similar approved sentence or the style rules give its Chinese name. If a list knows the name but has no Chinese, the sentence carries a note with the Japanese name. If the model gave such a name in Chinese anyway, the sentence is marked "Needs a person".

## Learning from your edits

1. Confirm sentences in a project, with your corrections, then press "Learn from my edits".
2. The model proposes names, fixed terms and style rules. Code keeps only those that the text proves: a name needs one confirmed sentence, anything else needs two edited ones. A fixed term is dropped if any confirmed sentence translates it differently.
3. Approve, reword or dismiss each one on the Suggestions page. Approved names override other lists.
4. New projects use approved suggestions unless you untick them. Existing projects keep their style rules.

To test the benefit, translate a new article twice, with and without approved suggestions. Leave translation memory off both times, then upload your own version to each project to compare similarity and names.

## Limits

- There is no sign-in, so the app only listens on this PC.
- Word files keep paragraph styles, tables, headers and footers. Bold or links inside a sentence take the style of the start of the paragraph.
- PDF, Excel and PowerPoint documents are not supported yet.

## Maintenance

```powershell
docker compose logs -f app     # see what it is doing
docker compose down            # stop, keeping data
docker compose down --volumes  # stop and delete all projects, memory and models
```

Run the tests with `pip install -r requirements.txt pytest`, then `python -m pytest`.
