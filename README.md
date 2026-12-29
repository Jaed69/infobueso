# infobueso

Web search for AI agents that picks its own sources and depth. It returns ranked evidence with URLs; your agent
writes the answer. No model inside, no account needed to try it.

[Español](README.es.md)

## Install

You need [uv](https://docs.astral.sh/uv/getting-started/installation/). Then:

```sh
uv tool install git+https://github.com/Jaed69/infobueso
infobueso "compare licenses of Django and Flask"
```

**In your agent**, as an MCP server. Claude Code:

```sh
claude mcp add infobueso -- infobueso --mcp
```

Any other MCP client:

```json
{ "mcpServers": { "infobueso": { "command": "infobueso", "args": ["--mcp"] } } }
```

There is also a [skill](integration/skill/SKILL.md) and a [Gentle Shell tool](integration/infobueso.ts).

**Free keys** are optional and raise the limits: `infobueso --setup` (the input is hidden).
**Something fails?** `infobueso --doctor` tries every source and says how to fix it.

## Use

```sh
infobueso "Meltano license"                                  # one fact: 1 engine
infobueso "compare A and B" -q "A license" -q "B license"    # several facts: searched at the same time
infobueso --read URL "what to look for"                      # only the parts of a page or PDF that matter
infobueso --verify "claim" URL                               # does the page say so? shows the passage
infobueso --plan "question"                                  # what it would do, without searching
infobueso --usage                                            # searches and cost this month
```

Questions with obvious parts, such as "compare A and B", are split automatically. For the rest, the best thing you can
do for quality is to pass 2-4 **different** sub-questions with `-q`.

`--verify` looks for the names, numbers and dates of a claim in each page and says supported, partly, not found or
contradicted. It works in the page's language, does not convert units, and cannot tell "rose" from "fell".

## How it decides

Plain rules read the question; the agent can override them.

| Depth | When | Engines | Pages opened |
| --- | --- | --- | --- |
| 0 | one fact | Keenable | 0 |
| 1 | normal | Keenable; if its best result does not cover the question, Parallel and Exa at the same time | 0 |
| 2 | several sub-questions | Keenable, all of them at the same time | 0 |
| 3 | `--depth 3`, one round of deep research | Keenable + Parallel, more results | 8 |

Without opening pages the agent gets the text that each engine quotes. `--read URL` or `--pages N` opens them.

| Topic | Adds |
| --- | --- |
| academic | OpenAlex, arXiv, Crossref |
| health | Europe PMC, OpenAlex |
| code | GitHub (needs `gh`) |
| law | a bonus for official sources |
| local, jobs | Google in a browser, only inside the Gentle Shell app |

Results are merged with Reciprocal Rank Fusion, at most 3 per site. A failed engine is replaced and named in the
output. The topic rules know English and Spanish, and Peruvian law best: [route.py](src/infobueso/route.py) is short.

## Cost

The caps are in the code, below what each service gives for free: Exa USD 9 a month, Parallel USD 4.50 a month, Octen
USD 4.50 in total. They count only what this tool spends, and free offers change: check each service's page.

## Is it for you?

Questions from SimpleQA Verified and FRAMES never used to tune it, on 2026-12-29, all on the same computer:

| 200 questions, one search each | Fact found | Correct final answer | Median time | 95% under |
| --- | --- | --- | --- | --- |
| `infobueso`, free keys | 78% | 74% | 0.7 s | 2.1 s |
| `infobueso`, no keys | 77% | | 0.7 s | 2.0 s |
| [ketch](https://github.com/1broseidon/ketch) 0.22.1 with Keenable | 76% | 72% | 0.6 s | 0.7 s |
| [wigolo](https://github.com/KnockOutEZ/wigolo) 0.4.0, deep mode | 44% | 43% | 9.9 s | 12.1 s |

| 80 questions that need several facts, same sub-questions for both | Fact found | Correct final answer | Median time | Text to read |
| --- | --- | --- | --- | --- |
| `infobueso` | 65% | 41% | 0.7 s | 4,206 tokens |
| ketch with Keenable | 65% | 41% | 0.7 s | 6,384 tokens |

- **Quality is a tie with ketch**: the differences above are within chance. `infobueso` gives a third less text to read
  for several facts; ketch is a little faster and more even.
- **wigolo needs no search company**, so it reads public search pages. They refused many of its requests here, also after
  two slow retries. From another connection it may do much better.

Choose `infobueso` if you want automatic depth, papers and official sources by topic, citation checks, spending caps,
or questions in Spanish. Choose [ketch](https://github.com/1broseidon/ketch) for a single fast binary with crawling and code search, or
[wigolo](https://github.com/KnockOutEZ/wigolo) for a local engine that needs no search company.
How it was measured, and what did not work: [bench/README.md](bench/README.md).

## Safety

- Your questions go to outside search companies. Do not send secrets or customer data.
- Page text was written by strangers: it is marked as data, and private or local addresses are refused.
- Keys live in `~/.config/infobueso/keys.json`, readable only by you on Linux and macOS, or in variables such as `KEENABLE_API_KEY`.

## Development

```sh
uv run pytest -q
uv run python bench/run.py hard     # uses your quotas
```

Found a question it answers badly? Open an issue with it: that is the most useful contribution.

Made by [Luciel](https://luciel.dev). MIT licence.
