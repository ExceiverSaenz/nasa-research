# Interface Contract · Parsing (reading runs)

**Provider** · the review service (`service/parsing.py`)
**Consumers** · the Parsing tab; later Extraction
**Interface** · HTTP JSON under `/api/v1`, local only; folders read
**Reference** · [100-parsing-specification.md](100-parsing-specification.md); conventions of
[03-interface-contract.md](03-interface-contract.md)

## Files read

| File in `parsed/<set>/<run>/` | Format | Required |
|---|---|---|
| `run.json` | `{"parser", "variant", "version", "created_at"}`, texts; `created_at` starts with `YYYY-MM-DD` | No |
| `<n>/markdown.md`, or `<n>/native/markdown.md` as MinerU 4 writes it | UTF-8 text | For state `ok` |
| `<n>/middle.json` | MinerU 4: `metadata.producer.{name, version}`, `pages[].blocks[].type` | No |
| `<n>/lines.json` | Line boxes ([104](104-parse-interface-contract.md)); computed when missing | No |
| `<n>/manifest.json` | `{"pdf_sha256": "<64 hex>"}`; other keys are ignored | No |

## Operations

- **`GET /parsing`** (OP-P01) → `{configured, shown_root, runs: [run]}`, where run is `{set, name, parser, variant,
  version, created_at, pdfs, parsed, stale, missing, incomplete, no_pdf, unverified, made_here, used_by: [name], problem}`. `made_here`: the tool made the run (104).
  `parsed` counts `ok` and `stale`; `unverified` counts `ok` without a manifest; unknown texts are null.
- **`GET /parsing/{set}/{run}`** (OP-P02) → the run plus `papers: [{paper, state, verified, title, pages, tables,
  figures}]`, in number order. States: BR-P03.
- **`GET /parsing/{set}/{run}/papers/{paper}`** (OP-P03) → `{paper, state, verified, markdown, truncated, files: [{name,
  files, bytes}], pdf_sha256, manifest_sha256, table_check, text_check}`. `markdown` is null when there is no text and is cut at 400,000
  characters (`truncated`). A subfolder is one entry whose name ends in `\`. `table_check` is null without a Paddle
  `tables.json` (108), else `{tables, readers, corrected, checked, removed_rows, marked, marked_cells: [{page, row, col,
  text, reason}]}`, at most 300 cells listed (BR-D06). `readers` are those that read at least one table of the paper.
  `text_check` is null without a Paddle `text.json`, else `{checked, marked, without_source, marked_blocks: [{page, type,
  source, reason, confidence}]}`, least sure first (no confidence last), at most 300 blocks listed (BR-D11).
- **`GET /parsing/{set}/{run}/papers/{paper}/images/{name}`** (OP-P07) → a JPEG, PNG, WebP or GIF of the `images/`
  folder beside the text; anything else is 404 `image_not_found`. SVG is not served, because it can hold scripts.

## Errors and effects

| Condition | Observable | Effect |
|---|---|---|
| No workspace | `configured: false` | — |
| Unknown set or run | 404 `parsing_not_found` | — |
| Paper without a folder in the run | 404 `paper_not_parsed` | — |
| Broken `run.json`, `manifest.json` or `middle.json` | Read as if it were missing | Other papers unaffected |
| A paper that cannot be read | 500 `storage_error` | — |

Every operation only reads.

## Verifiable example

- **Input and prior state** · `ws/papers/tensile/{2,3,10}.pdf`, `ws/parsed/tensile/mineru dec/2/markdown.md`.
- **Expected outcome** · `GET /parsing` → one run with `pdfs` 3, `parsed` 1, `missing` 2 (`test_parsing.py`).
