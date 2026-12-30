# Interface Contract · Making a parsing run

**Provider** · the review service (`service/parsing_jobs.py`, `service/boxes.py`)
**Consumers** · the Parsing tab; Extraction reads `lines.json`
**Reference** · [103-parse-specification.md](103-parse-specification.md);
[106-mineru-service-contract.md](106-mineru-service-contract.md) for the service it calls; conventions of
[03-interface-contract.md](03-interface-contract.md)

## Operations

- **`GET /parsing-jobs`** (OP-P04) → `{job, service, services}`. `service` is MinerU's `{configured, ready, parser, version, device,
  tiers}`; `tiers` are those it can run now. `services` is `{mineru, paddle}`, each in that form (ADR-049). `job` is null, or the running or last job: `{set, name, running, stopping, total, done, paper, parser, tier,
  failed: {paper: reason}, started_at, ended_at, problem}`.
- **`POST /parsing-jobs`** (OP-P05) `{set, name, parser?, tier?, papers?}` → 202 `{job}`. Makes the run, or adds to one the tool made.
  `parser` is `mineru` or `paddle`; without it, the run's own, or MinerU for a new run. `tier` is `flash`, `basic`,
  `standard` or `advanced` for MinerU and `vl-1.8` for Paddle; without it, the run's own, or for a new run the one of
  Settings (MinerU) or `vl-1.8` (Paddle). A run made with the other parser is 409 `other_version`; a tier of the other
  parser is 409 `other_tier`.
  Without `papers`, every PDF of the set that has no folder in the run.
- **`POST /parsing-jobs/stop`** (OP-P06) → `{job}`.
- **`GET /parsing-sets/{set}`** (OP-P08) → `{set, papers: [{paper, title}]}`, the PDFs that can be parsed, in number order.
  `title` comes from another parsing run of the set, or is null.
- **`DELETE /parsing/{set}/{run}`** (OP-P09) → 204. Moves the run to `parsed/.deleted/<set>/<run> <date>/`.

| Condition | Observable |
|---|---|
| A name that is empty, longer than 80, or that a folder cannot have | 400 `invalid_name` |
| Unknown set, or a paper not in it | 404 `set_not_found`, `paper_not_found` |
| No workspace; the service is not set or not answering | 409 `workspace_not_set`, `parser_not_ready` |
| A job is running | 409 `parsing_running` |
| A run with that name was copied in; the run has another version | 409 `name_taken`, `other_version` |
| Another tier than the run's; a tier the service cannot run now | 409 `other_tier`, `tier_not_ready` |
| Delete a run that does not exist | 404 `parsing_not_found` |
| Delete a run being parsed, or read by an extraction that is running or paused | 409 `parsing_running`, `parsing_in_use` |
| A new run with the name of a deleted one that an extraction read | 409 `name_taken` |
| No paper is missing | 409 `nothing_to_parse` |

## Files written in `parsed/<set>/<run>/`

| File | Content |
|---|---|
| `run.json` | `{parser, variant, version, created_at, made_by: "tensile-data-review"}` |
| `<n>/markdown.md`, `<n>/middle.json`, `<n>/images/*` | The parser's output as it came |
| `<n>/tables.json` | Paddle only: what its table check did (108) |
| `<n>/lines.json` | `{schema: "tensile-lines/1", source, pages: [{page, blocks: [{index, type, bbox, lines: [{bbox, text}]}]}]}` |
| `<n>/manifest.json` | `{pdf_sha256, parser, variant, version, parsed_at, files: {name: sha256}}` |

`variant` is the tier. `page` counts from 1 and `index` is the block's position in `middle.json`. Every `bbox` is `[left, top, right, bottom]`
from 0 to 1 of the page as it is shown (CropBox and rotation), origin at the top left. `lines` is empty for a figure and
for a page without a text layer.

## Setting

`VALUE_REVIEW_PARSER_URL`, the address of the MinerU service; empty for none. `VALUE_REVIEW_PADDLE_URL`, the Paddle
service's (108); empty for none. Compose sets it from `REVIEW_PARSER_URL`,
by default its own `parser` container.
