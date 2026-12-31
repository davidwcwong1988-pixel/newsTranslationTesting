# How your feedback works in the translation app

When you correct a sentence and press Confirm, the app saves your Chinese and uses it again. It also looks for a lesson in your change, such as a name or a wording. Once you approve the lesson, the app uses it in new articles.

![Your correction improves later articles](images/four-steps.png)

The pictures below use a made-up article with made-up horses. Your screen may have a dark background.

## 1. Read the sentence

Open a project from the Projects page and select a sentence.

![The review screen with numbers 1 to 6 on the two scores, the Needs a person filter, the marks, the Chinese box, the entities and the estimated quality](images/review-screen.png)

The review screen, with a sentence that has a serious problem

1. **Two scores** for the whole article: one for names and one for the sentences.
2. **Needs a person** shows only the sentences with a serious problem or a wrong name. Start there.
3. **The marks** show your decision so far and both scores for the sentence.
4. **The Chinese** is in this box, and you can edit it.
5. **Entities** lists the names in the sentence, and whether each one has the right Chinese.
6. **Estimated quality** lists the problems the app found. Here, “fourth” was translated as race number four instead of fourth place.

### What the two scores tell you

| Score | What it shows | What it can’t tell you |
| --- | --- | --- |
| Entity score | How many of the names have the right Chinese. It counts the names in your term lists and the ones you mark | Whether other names are right. Mark them yourself when they are wrong |
| Quality score | How many problems the app found in the sentences | Whether the Chinese is right. 100 only means that the app found no problem, so read every sentence |

## 2. Correct it and press Confirm

If the Chinese is already right, press Confirm without changing it. Otherwise, correct it first.

![A corrected sentence with numbers 1 to 3 on the Chinese box, the reason and the Confirm button](images/corrected-sentence.png)

A corrected sentence, ready to confirm

1. **Change the Chinese** in the box.
2. **Say why**, if you like. The app reads your reason when it looks for a lesson.
3. **Press Confirm**, or Ctrl+Enter. The app then opens the next sentence that needs a decision.

### Which button to press

| You want to | Press | What happens |
| --- | --- | --- |
| Accept the Chinese, changed or not | Confirm | The app saves the sentence, and reuses it when the same English comes back |
| Get another translation | Translate again | The machine writes a new version, which replaces the text in the box. Type what you want first, such as “shorter”, in “Reason or instruction” |
| Give the right Chinese for a name | Mark a name | The name counts in the entity score, and the machine must use your Chinese for it in this article |
| Leave the sentence untranslated | Reject | The document you download shows the English for this sentence |
| Take back your decision | Undo decision | The sentence becomes a draft again. This button appears after you confirm or reject |

### Mark a name that is missing or wrong

Sometimes the machine leaves out a name or translates it wrongly. Here, Silver Fern is a horse that is in no list, so the machine translated the words as a plant.

![The Mark a name form with numbers 1 to 4 on the English sentence, the right Chinese, the type and the Save button](images/mark-a-name.png)

Marking a name that is in no list

1. **Select the name** in the English. A form opens with the name filled in. You can also press “Mark a name” and type it.
2. **Write the right Chinese.** Leave it empty if the name should stay in English.
3. **Choose the type,** such as Horse or Jockey.
4. **Press Save.** This doesn’t change the Chinese sentence yet.

The name now counts in every sentence of this article that has it.

![The review screen after saving, with numbers 1 to 3 on the entity score, the marks of sentence 5 and the marked name under Entities](images/marked-name.png)

After saving, before the Chinese is corrected

1. **The entity score** falls, because this name isn’t right yet. The quality score stays the same.
2. **The sentence** is marked “Needs a person”, and so are the others where this name is wrong.
3. **Your mark** is listed under Entities, where you can remove it.

Now correct the sentence yourself, or press “Translate again” and the machine uses your Chinese for the name. After you confirm the sentence, the name waits on the Suggestions page. Approve it there to use it in new articles.

## 3. Approve the lesson

Some seconds after you confirm a change, the sentence is marked “Lesson”. Select it again to see what the app learned. The app uses a lesson only after you approve it.

![What the app learned, with numbers 1 to 3 on the two versions, the lesson and the Approve button](images/lesson.png)

What the app learned from the correction

1. **Both versions**, with the differences marked.
2. **The lesson.** Here, the app learned to translate “the one to beat” as 頭號爭勝分子.
3. **Approve or dismiss** it here, or do it later on the Suggestions page.

Some changes give no lesson, such as correcting a typing mistake. Your sentence is still saved.

### See every waiting lesson

The Suggestions page collects the lessons from all your articles. Approve a lesson if it would be right in other articles too.

![The Suggestions page with numbers 1 to 4 on the menu, the Chinese, the sentence it came from and the Approve button](images/suggestions.png)

The Suggestions page, with one lesson waiting

1. **Suggestions** lists every lesson that is waiting for you.
2. **You can change the Chinese** before you approve it.
3. **The sentence it came from** is shown here, so you can check it.
4. **Approve** uses the lesson in new articles. **Dismiss** drops it.

| Mark | What it means |
| --- | --- |
| Horse, Jockey, Trainer, Race or Required term | The machine must use this Chinese. A sentence without it is marked as a problem |
| Preferred wording | The machine is told to prefer this Chinese, but may use another |
| Style rule | A habit for the whole article, such as writing % instead of 百分之 |
| Seen once | Only one sentence supports this lesson |
| Changes a list | Your uploaded list has a different Chinese name |
| Choose one | You have confirmed two Chinese versions. Approving one dismisses the other |
| Check | Some sentences you confirmed don’t follow this lesson |

## 4. See it in the next article

When you start a translation, keep both boxes under “Learned from your edits” ticked.

![The Translation memory and Approved suggestions boxes, both ticked](images/learned-boxes.png)

The two boxes on the New translation form

The new article then uses what you confirmed and approved.

![The next article with numbers 1 to 3 on the new sentence, the approved wording under Other terms and the TM 100% mark](images/next-article.png)

The next article, using the approved wording and a saved sentence

1. **Your wording** is used in a new sentence.
2. **Other terms** shows that it came from your approved suggestions. An approved name is listed under Entities.
3. **TM 100%** means you confirmed the same English before, so the app reused your Chinese. Read it and confirm it like any other sentence.

Approving a lesson doesn’t change articles that are already translated.

## How the app avoids the same mistake

The machine itself doesn’t change. The app keeps what you confirmed and approved, and gives it to the machine with later sentences.

![Correct a phrase once, and the next article can use it](images/one-correction.png)

| What you did | What happens next time | Can the mistake come back? |
| --- | --- | --- |
| Confirmed a sentence | The same English gets your Chinese. For similar English, the machine sees yours as an example | Not for the same English. Check similar sentences |
| Marked a name | In this article, the machine must use your Chinese for it. In new articles, only after you confirm the sentence and approve the name | If it does, the sentence is marked “Needs a person” |
| Approved a name or a required term | The machine must use your Chinese | If it does, the sentence is marked “Needs a person” |
| Approved a preferred wording or a style rule | The machine is told to follow it | Yes, and the app doesn’t warn you |

Apart from names, the app doesn’t learn to spot a mistake that only you noticed, so keep reading every sentence.

### When corrections aren’t enough

This step is only part of the design and isn’t in use. If more and more sentences need correcting, even with good lists and lessons, a data scientist can train the machine itself.

![If corrections are not enough, a data scientist improves the machine](images/data-scientist.png)

You don’t need to do anything extra. The sentences you confirm become the training examples, so correct them fully and give a reason. If you notice the drafts getting worse, tell the person who runs the app.

## If something goes wrong

| Problem | What to do |
| --- | --- |
| You confirmed a mistake | Select the sentence, correct the Chinese and press Confirm again. Reject or Undo decision isn’t enough, because the app would still reuse the old Chinese |
| You approved the wrong lesson | Press “Stop using” on the Suggestions page |
| You marked a name that is also an ordinary word, such as a horse called Sunday | The ordinary word now counts as the name too. Press “Remove mark”, then correct the name yourself |
| The app says “The model gave no usable answer” | Your sentence is saved. Press “Look again”. If the message returns, tell the person who runs the app |
| The downloaded document has English sentences | They were rejected. Correct and confirm them, then download again |
| The machine keeps ignoring a wording you approved | Add it to a term list on the Term lists page. In new articles that use the list, the app then checks for it |
| The downloaded document has Chinese that nobody confirmed | The download includes drafts. Choose “Not confirmed” above the sentences and finish those, then download again |
| The project says “Stopped” | The app lost contact with the machine. Finished sentences are saved. Ask the person who runs the app to start the model server, then press “Continue” |
