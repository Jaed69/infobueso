# Measurements (2026-12-29)

A fact counts when it appears in the text the agent would receive; final answers are written and graded by Haiku 5.5.
Times are for this computer and connection; `USD/100` is per 100 questions at list price. p is an exact paired sign test.

## Version 0.5 against ketch and wigolo, unseen questions (2026-12-29)

`public.py --set unseen`: 120 from SimpleQA Verified and 80 from FRAMES, as they are, one search each.

| Strategy | Found | SimpleQA | FRAMES | Correct | Wrong | Median | p95 | Tokens | USD/100 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **infobueso** | 78% | 88% | 62% | 74% | 3% | 0.7 s | 2.1 s | 2,375 | 0.27 |
| infobueso, no keys | 77% | 89% | 59% | | | 0.7 s | 2.0 s | 2,227 | 0 |
| ketch 0.22.1, Keenable, 10 results | 76% | 89% | 56% | 72% | 4% | 0.6 s | 0.7 s | 1,344 | 0 |
| wigolo 0.4.0, deep, 10 results | 44% | 65% | 12% | 43% | 4% | 9.9 s | 12.1 s | 1,315 | 0 |

infobueso against ketch: found 6 to 2 (p = 0.29), correct 11 to 6 (p = 0.33). **A tie.** The advantage published for
version 0.4 (8 to 0) did not repeat the next day; ketch against itself on two days differs in 15 graded answers.

`--split`: the 80 FRAMES questions with the same 2-4 sub-questions for both, written by Haiku without seeing results.

| Strategy | Found | Correct | Wrong | Median | p95 | Tokens |
| --- | --- | --- | --- | --- | --- | --- |
| **infobueso** | 65% | 41% | 10% | 0.7 s | 2.5 s | 4,206 |
| infobueso, no keys | 65% | | | 0.7 s | 0.9 s | 4,202 |
| ketch, one call per sub-question at the same time | 65% | 41% | 6% | 0.7 s | 0.8 s | 6,384 |

How it was kept fair:

- ketch used the same Keenable key and up to 10 results. Without the key Keenable refused 243 of its calls, and that run
  was discarded. Its other backends were not measured here.
- wigolo ran as a warm server with its browser, reranker and embeddings installed; npm had blocked the build of its
  database, which was repaired first. Bing and DuckDuckGo refused many of its requests: in balanced mode 179 of 200 came
  back empty, so that mode is not reported. Deep mode went one question at a time, and the empty ones were repeated twice
  with 30 s between them; 35 stayed empty. It says more about this connection than about its ranking.
- The settings were chosen on `public.json`. The unseen set had been run on version 0.4, but no setting came from it.

What made it faster, measured on `public.json`:

| Change | Before | After |
| --- | --- | --- |
| Normal question: other engines at the same time, 20 results with their full text, no pages | 80%, 2.8 s | 82%, 1.2 s |
| Sub-questions: one engine, 25 results with their full text, no pages | 52%, 3.3 s | 69%, 0.7 s |
| Paper indexes are not waited for longer than 2.5 s once the web answered | p95 20 s, hard set | p95 6 s |

The second row was a real defect: with sub-questions ketch found 68% against 52%. Two engines that agree on the same
pages pushed out the only page with the fact. After the changes, with sub-questions, hard 14/14 and holdout 8/8 at 0.7 s.

## The same 200 questions, version 0.4 (2026-12-28)

`public.py --set unseen`: 120 from SimpleQA Verified and 80 from FRAMES, asked as they are, without sub-questions.

| Strategy | Found | SimpleQA | FRAMES | Median | p95 | Tokens | USD/100 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Keenable alone | 74% | 89% | 50% | 0.6 s | 0.8 s | 1,220 | 0 |
| ketch 0.22.1, Keenable, 10 results | 74% | 89% | 52% | 0.6 s | 0.7 s | 1,343 | 0 |
| infobueso without early stop | 76% | 88% | 59% | 3.0 s | 4.9 s | 2,969 | 0.35 |
| **infobueso** | 78% | 89% | 62% | 2.2 s | 5.4 s | 2,207 | 0.26 |
| infobueso, no keys | 78% | 90% | 59% | 2.3 s | 6.4 s | 2,115 | 0 |

- infobueso against ketch: 8 only infobueso, 0 only ketch, p = 0.008. Against Keenable: 10 to 0, p = 0.002.
  Without keys against ketch: 8 to 2, p = 0.11.
- Early stop against no early stop: 4 to 0, p = 0.13. It loses nothing measurable, and half of the questions end in 0.6 s.
- The rule (stop when the best result has 60% of the question's words) was chosen on the other 200 questions, `public.json`,
  where infobueso without it found 80%, Keenable 75% and ketch 74%.

Final answers, written from the evidence by Haiku 5.5 and graded by the same model:

| | Correct | Wrong | Not answered |
| --- | --- | --- | --- |
| ketch | 70% | 4% | 26% |
| infobueso | 74% | 4% | 22% |

15 to 7, p = 0.13: it may be chance. The first grading put 20 answers in each call and marked right answers as wrong; it was
discarded and both arms were graded again one by one. Every "wrong" and every disagreement was then read by hand: one or
two debatable labels in 30, both against infobueso, left as they were.

On the easy set early stop took the median from 2.4 s to 0.6 s and scored 23 of 24.

Automatic splitting, hard set, no sub-questions given: 90% never splitting, 91% splitting, 98% with the agent's own.
It only splits obvious parts, so the agent's sub-questions are still worth much more.

## Published sets, version 0.2 (2026-12-28)

`+` means with the sub-questions in the file. Hard has 14 questions and was used for tuning; holdout has 8, written after
the first tuning and run on several versions since; easy has 24 one-fact questions.

| Strategy | Hard | Holdout | Easy | Median, hard | Tokens, hard |
| --- | --- | --- | --- | --- | --- |
| Keenable + | 96% | 100% | | 0.7 s | 1,748 |
| ketch 0.22.1, Keenable, 10 results | 90% | | 100% | 0.6 s | 1,622 |
| ketch 0.22.1, Keenable, 10 results + | 98% | 100% | | 1.9 s | 5,538 |
| ketch 0.22.1, four engines merged + | 94% | | | 6.3 s | 4,959 |
| infobueso, no keys + | 94% | 100% | 100% (no sub-questions) | 4.1 s | 5,430 |
| infobueso, free keys + | 100% | 100% | 100% (no sub-questions) | 4.0 s | 5,334 |

ketch ran without keys, one call per sub-question, one after the other. Its mode that opens pages took about 12 s a call
and was not finished. wigolo was tried, but its installation was incomplete here, so its numbers would not be fair.

The sections below are earlier runs, with one more hard question and six more easy ones that were removed before publishing.

## Second engine, with keys for Parallel and Octen

All with sub-questions; the pairs open 5 pages.

| Strategy | Hard | Holdout | USD/100 |
| --- | --- | --- | --- |
| Parallel alone | 85% | 96% | 0.35 |
| Octen alone (normal search) | 95% | 93% | 0.35 |
| Keenable + Exa | 98% | 100% | 2.43 |
| Keenable + Octen | 98% | 100% | 0.35 |
| **Keenable + Parallel** (what `infobueso` uses) | 98% | 100% | 0.35 |

`infobueso` automatic on the easy set: 30/30, 2.4 s, USD 0.08.

## Trap questions

`traps.json`: 6 with a false premise, 6 about things that do not exist or are not public, 4 real ones. The agent had only
`infobueso`; the answers were read one by one. Opus 5.6 and Haiku 5.5 invented nothing in 16 of 16. Haiku once answered
about the real Enterprise plan without saying that the plan asked about does not exist. Opus answered two real ones
from memory, and said so.

## Pages that cannot be read

`pages.py`, 240 top results: 183 read here (76%), 45 by Keenable's reader (19%), 12 unread (5%). A real browser, which is
what Crawl4AI would add, read 5 of the 12, all Facebook or Instagram. The rest refused it too (publishers, CanLII).
Not worth a permanent browser.

## What the numbers decided

- Parallel is second to Keenable: the same facts as Exa at a seventh of the price.
- Sub-questions are the cheapest improvement: +8 points for Keenable at no cost and no extra time.
- Opening pages added almost nothing to the text the engines already quote (0.5); before that, ten pages found nothing that six did not (98% both), so more depth means another round, not more pages.
- Keyless Parallel answered well until it started returning HTTP 429; it is a reserve, like DuckDuckGo.
- Topic indexes (OpenAlex) displaced a correct web result when weighted equally; they now weigh 0.6.

## Limits

- The sets are small: differences of one or two questions are noise. Keenable with sub-questions is close to `infobueso`.
- Finding the fact in the text is not the same as writing a correct answer; only the 16 trap questions and the 200 graded answers
  check that.
- `infobueso` with keys has scored 98% and 100% on the hard set in different runs. One fact of difference is noise.
- The holdout was run on several versions, so it is no longer fully unseen. Add new questions from real failures.
- A first run was discarded: the computer went to sleep and lost the connection.
