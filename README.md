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
infobueso "compare A and B" -q "A license" -q "B license"    # several facts: 2 engines, pages opened
infobueso --read URL "what to look for"                      # only the parts of a page or PDF that matter
infobueso --plan "question"                                  # what it would do, without searching
infobueso --usage                                            # searches and cost this month
```

The best thing you can do for quality is to split a question into 2-4 **different** sub-questions with `-q`.

## How it decides

Plain rules read the question; the agent can override them.

| Depth | When | Engines | Pages opened |
| --- | --- | --- | --- |
| 0 | one fact | Keenable | 0 |
| 1 | normal | Keenable + Parallel | 2 |
| 2 | comparison or several facts | both, with every sub-question | 5 |
| 3 | one round of deep research | both, more results | 8 |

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

Share of the needed facts found in the text the agent receives (one run on 2026-12-28, small sets, differences of one
or two questions are noise):

| | 14 hard questions | 8 unseen at first | Median time |
| --- | --- | --- | --- |
| Keenable alone + sub-questions | 96% | 100% | 0.7 s |
| [ketch](https://github.com/1broseidon/ketch) 0.22.1 + sub-questions | 98% | 100% | 2 s |
| `infobueso`, no keys + sub-questions | 94% | 100% | 4 s |
| `infobueso`, free keys + sub-questions | 100% | 100% | 4 s |

So: **a good engine with good sub-questions does most of the work, and `infobueso` is not clearly better than ketch.**
Choose `infobueso` if you want automatic depth, papers and official sources by topic, spending caps, or questions in
Spanish. Choose [ketch](https://github.com/1broseidon/ketch) for a single fast binary with crawling and code search, or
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

Found a question it answers badly? Open an issue with it: that is the most useful contribution. MIT licence.
