# Interface Contract · The Paddle service and its table readers

**Provider** · `paddle_service/server.py`, its own container
**Consumer** · `service/parsing_jobs.py`
**Interface** · HTTP on port 8778, inside the container network only
**Reference** · [107-paddle-specification.md](107-paddle-specification.md); the same answer as
[106-mineru-service-contract.md](106-mineru-service-contract.md); ADR-049

## Operations

- **`GET /health`** → `{parser: "paddleocr-vl", version, tiers, device, busy, readers}`.
  - `version` is `"1.8+paddleocr-3.8.0"`; it changes only with the model or the pipeline.
  - `tiers` is `["vl-1.8"]` when the Paddle model answers, else `[]`.
  - `readers` is `{teleocr, mineru, chandra}`, each `{configured, ready}`.
- **`POST /parse?tier=vl-1.8`**, the body is the PDF → 200 `application/zip` with:
  - `markdown.md`, `middle.json`, `images/*`, as the MinerU service gives them;
  - `tables.json`, the table check (below);
  - `text.json`, the text check (below).
  
  One PDF at a time; others wait.

| Condition | Observable |
|---|---|
| Not a PDF, an unknown tier; larger than 100 MB | 400; 413, `{message}` |
| The Paddle model does not answer | 503 `{message}` |
| Paddle fails, or the GPU has no memory left | 500 `{message}`; the whole error is in the container's log |
| A reader fails or is missing | Not an error: the check goes on without it (BR-D05) |

It keeps no file and has no password: on another computer, publish it on a private network only.

## `middle.json`

The subset of MinerU 4 that the app reads (105):

```json
{"metadata": {"producer": {"name": "paddleocr-vl", "version": "1.8+paddleocr-3.8.0"}},
 "pages": [{"page_idx": 0, "blocks": [
   {"type": "text", "bbox": [0.1, 0.2, 0.9, 0.25], "content": "…"},
   {"type": "table", "bbox": [0.1, 0.3, 0.9, 0.6], "content": [
     {"type": "table_caption", "content": [{"type": "text", "content": "Table 1 …"}]},
     {"type": "table_body", "bbox": [0.1, 0.3, 0.9, 0.6], "content": "<table>…</table>"}]}]}]}
```

Boxes go from 0 to 1 of the page as shown, origin at the top left. Paddle's labels are mapped to MinerU's types:
`doc_title`/`paragraph_title` → `title`, `text`/`abstract`/`reference_content` → `text`, `table` → `table`,
`figure_title`/`table_title` → caption of the next figure or table, `image`/`chart` → `image`/`chart`,
`header`/`footer`/`number`/`footnote`/`aside_text` → `header`/`footer`/`page_number`/`page_footnote`/`aside_text`,
`display_formula`/`formula` → `equation`. An unknown label is kept as it is.

## `tables.json`

```json
{"schema": "paddle-tables/1",
 "readers": {"teleocr": "XingChen-AGI/TeleOCR", "mineru": "opendatalab/MinerU2.5-Pro-2605-1.2B", "chandra": null},
 "tables": [{"page": 3, "block": 7, "bbox": [0.1, 0.3, 0.9, 0.6], "source": "pdf | spotting | none",
             "readers": ["teleocr", "mineru"],
             "removed_rows": [0],
             "cells": [{"row": 0, "col": 2, "paddle": "$A_{0}$, %", "final": "$A_{g}$, %",
                        "state": "corrected | checked | marked", "by": "pdf | vote | rules | unanimity",
                        "reason": "…", "readings": {"teleocr": "…", "mineru": "…"}}]}]}
```

- `readers` gives the model of each reader that was set, or null.
- `bbox` is the table's box, from 0 to 1 of the page, top-left origin, like the boxes of Review (BR-D10).
- `source` says what step 1 compared with.
- `cells` lists only the cells some step touched; every other cell is Paddle's and passed step 1.
- `row` and `col` count the `<tr>` and the cells inside it in Paddle's HTML, before rows were removed.

## The table readers

`table_readers/server.py`, one container per reader (`READER=teleocr`, `mineru` or `chandra`). Each runs its model the
way the measured run did, so what was measured is what runs: TeleOCR at commit `1e71f4f` through its own `do_parse`
with the vLLM engine; MinerU2.5-Pro through `mineru-vl-utils` 2.1.0 with the vLLM engine (vllm 0.35.0); Chandra 2
through `chandra-ocr` 0.3.0 and a vLLM server inside the same container. TeleOCR has no client for a remote server, and
its own engine adds a logits processor that a plain `vllm serve` would not, so no reader is called as a bare
OpenAI-compatible server.

- **`GET /health`** → `{reader, model, version, ready, busy}`; `ready` once the model is loaded.
- **`POST /tables`**, the body is the page as PNG → 200 `{tables: [{bbox, html}]}`, `bbox` from 0 to 1 of the page,
  origin at the top left. Chandra's title row is taken out of its table. 400 not a PNG, 413 larger than 40 MB, 503 the
  model is loading, 500 the reader failed.

| Paddle variable | Model | Licence of the weights |
|---|---|---|
| `PADDLE_TELEOCR_URL` | `XingChen-AGI/TeleOCR` | Apache 2.0 |
| `PADDLE_MINERU_VL_URL` | `opendatalab/MinerU2.5-Pro-2605-1.2B` | Apache 2.0 |
| `PADDLE_CHANDRA_URL` | `datalab-to/chandra-ocr-2` | modified OpenRAIL-M, with use restrictions |

An unset variable means that reader is not used. The Paddle service sends each page with a table, rendered at 200 DPI
with pypdfium2, to every reader at the same time, and waits up to `PADDLE_READER_MINUTES` (10) for each. Their tables
are matched with Paddle's by box overlap (intersection over union at least 0.3). Measured on an L4: 2.7, 5.7 and 9.1 Wh
for 19 pages; about 16 GB of GPU each.

The Paddle model itself is `PaddleOCR-VL-1.8-0.9B` behind `paddleocr genai_server` with vLLM 0.19.0, at
`PADDLE_MODEL_URL` (`paddle_service/model/`).

## `text.json`

```json
{"schema": "paddle-text/1", "checked": 412,
 "blocks": [{"page": 2, "block": 5, "bbox": [0.1, 0.2, 0.9, 0.4], "type": "text", "source": "pdf | spotting | none",
             "codes": ["CIF", "LET"], "reason": "figures differ from the PDF text: \"5l0\" / \"510\"",
             "text": "…Paddle's text, as in middle.json…", "confidence": 0.31}]}
```

- `checked` counts the blocks compared: every block that is not a table or a picture.
- `blocks` lists only the marked ones. `codes`: `CIF` figures, `LET` letters, `ACE` accents, `POS` sub- or superscript
  position, `EST` structure (an empty block, text repeated in another block), `SF` no second source.
- `source`: what the block was compared with: the PDF's visible characters, the spotting reading of the same region, or
  nothing.
- `confidence`: the probability of the least sure word of `text` when the Paddle model reads it again as its answer to
  the block's image (vLLM `prompt_logprobs`, one request per marked block); null when the model did not answer. A word's
  probability is that of its least sure token.

## Checked against the measured run

`detector/validar_servicio.py` (outside the repository) runs `paddle_service/tables` on the 61 tables from the saved
Paddle blocks, spotting lines, PDFs and readers' answers, and compares every cell with the measured pipeline: no
difference; 8 of 10 tables with an error corrected, 14 cells left marked, 145 checked by unanimity (2026-12-19).

`detector/validar_texto.py` runs `paddle_service/textcheck` on every block of the 23 papers and compares it with the
measured detector (`config_final.json`): 3315 blocks, 491 marked, no difference in codes or source (2026-12-22). The
confidence of `paddle_service/document.lowest_word` equals the measured one on the 2929 scored blocks.
