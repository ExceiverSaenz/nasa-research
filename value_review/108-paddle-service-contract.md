# Interface Contract · The Paddle service and its table readers

**Provider** · `paddle_service/server.py`, its own container
**Consumer** · `service/parsing_jobs.py`
**Interface** · HTTP on port 8778, inside the container network only
**Reference** · [107-paddle-specification.md](107-paddle-specification.md); the same answer as
[106-mineru-service-contract.md](106-mineru-service-contract.md); ADR-049, ADR-050

## Operations

- **`GET /health`** → `{parser: "paddleocr-vl", version, tiers, device, busy, readers, text_readers}`.
  - `version` is `"1.8+paddleocr-3.8.0+s10"`; it changes only with the model, the pipeline or the text check.
  - `tiers` is `["vl-1.8"]` when the Paddle model answers, else `[]`.
  - `readers` is `{teleocr, mineru, chandra}`, each `{configured, ready}`; `text_readers` is `{mineru, doctr, jev}`, the same way.
- **`POST /parse?tier=vl-1.8`**, the body is the PDF → 200 `application/zip` with:
  - `markdown.md`, `middle.json`, `images/*`, as the MinerU service gives them;
  - `tables.json`, the table check (below);
  - `text.json`, the text check, and `text_trace.json`, how each block was decided (below).
  
  One PDF at a time; others wait.

| Condition | Observable |
|---|---|
| Not a PDF, an unknown tier; larger than 100 MB | 400; 413, `{message}` |
| The Paddle model does not answer | 503 `{message}` |
| Paddle fails, or the GPU has no memory left | 500 `{message}`; the whole error is in the container's log |
| A reader fails or is missing | Not an error: the check goes on without it (BR-D05, BR-D13) |
| The spotting pass fails | Not an error: the text check reads again the pages it needs (BR-D13) |

It keeps no file and has no password: on another computer, publish it on a private network only.

## `middle.json`

The subset of MinerU 4 that the app reads (105):

```json
{"metadata": {"producer": {"name": "paddleocr-vl", "version": "1.8+paddleocr-3.8.0+s10"}},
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
`PADDLE_MODEL_URL` (`paddle_service/model/`). `PADDLE_MODEL_GPU_MEMORY` (0 to 1; 0.5 by default, as Paddle sets it) is the part of
the GPU it may take: 0.25 of 48 GB when the text check was measured beside it.

## The readings of the text check

Three services, asked only for the pages that need them (BR-D11). An unset variable means that reading always fails, and
what needed it stays marked (BR-D13).

| Paddle variable | Service | Operation |
|---|---|---|
| `PADDLE_MINERU_URL` | the MinerU service (106) with `MINERU_MODEL_VLM_ENGINE=vllm` | `POST /blocks?pages=1,4` |
| `PADDLE_DOCTR_URL` | `text_readers/doctr_server.py`: python-doctr 1.2.0, `db_resnet50` + `parseq`, 300 DPI | `POST /blocks?pages=1,4` |
| `PADDLE_JEV_URL` | the score service of MiniCPM-OCR-Jev, as its authors publish it | `POST /v1/rm/score` |

- **`POST /blocks`**, the body is the PDF → 200 `{version, pages: {"4": [{type, bbox, text}]}}`, `bbox` from 0 to 1 of the
  page, origin at the top left; a page that could not be read is null; docTR gives lines, without `type`. 400 not a PDF or
  a wrong `pages`; 413 larger than 100 MB; 503 the model is loading; 500 it failed. The client sends 8 pages at a time.
- **`POST /v1/rm/score`** → for groups of 8 crops with a text, the probability that the text is what the crop shows.
  Jev answers 200 also for a text that it could not score: only `precheck_reject` (a text that cannot be drawn) counts as no
  score; any other `verdict` that is not `scored` is a failure.
- Each request waits up to `PADDLE_READER_MINUTES` (10), and all those of a paper up to 20 minutes together. A service that
  does not answer in time is not asked again in that paper. One that answers 503 is asked again every 5 seconds, for up to 3
  minutes in a paper.

`text_readers/Dockerfile` has one image for each (Compose profile `text-readers`). The measured run did not record the
commit of Jev's code nor the revision of its weights: the image takes the last ones published before that run.

## `text.json`

```json
{"schema": "paddle-text/2", "checked": 412,
 "blocks": [{"page": 2, "block": 5, "bbox": [0.1, 0.2, 0.9, 0.4], "type": "text", "source": "pdf | mineru | spotting | none",
             "codes": ["CIF", "NC"], "reason": "figures differ from the PDF text: \"5l0\" / \"510\"; not checked: no answer from docTR",
             "text": "…Paddle's text, as in middle.json…", "confidence": 0.31}]}
```

- `checked` counts the blocks checked: every block that is not a table or a picture. An empty box whose text is in another
  box of its group is not counted.
- `blocks` lists only the marked ones. `codes`: `CIF` figures, `LET` letters, `ACE` accents, `POS` sub- or superscript
  position, `MENOS` a printed minus sign that the text lacks, `EST` structure (an empty block, text repeated in another
  block), `SF` no second source, `NC` a needed reading failed.
- `source`: what the differences in `reason` come from; the decision may use the other readings too.
- `confidence`: the probability of the least sure word of `text` when the Paddle model reads it again as its answer to
  the block's image (vLLM `prompt_logprobs`, one request per marked block); null when the model did not answer. A word's
  probability is that of its least sure token.
- `paddle-text/1`, from runs made before S10, has the same fields without `MENOS`, `NC` and `mineru`; the app reads both.

## `text_trace.json`

```json
{"schema": "paddle-text-trace/1", "detector": "S10", "model_sha256": "f8f43490…", "order": ["spotting", "jev", "mineru", "doctr"],
 "blocks": [{"page": 2, "block": 5, "type": "text", "doubt": true, "rules": ["CIF"], "source": "pdf",
             "readings": ["mineru", "spotting"], "failed": [], "needed": ["jev", "mineru"],
             "jev": [{"text": "…", "box": [72.0, 100.1, 180.2, 112.4], "score": 0.12}],
             "stopped": "marked: nothing left to ask could change it"}]}
```

One entry per block checked. `readings` are those that arrived for the page, `needed` those asked for because of this
block, `failed` those that did not come; `box` is in points of the page.

## Checked against the measured run

`detector/validar_servicio.py` (outside the repository) runs `paddle_service/tables` on the 61 tables from the saved
Paddle blocks, spotting lines, PDFs and readers' answers, and compares every cell with the measured pipeline: no
difference; 8 of 10 tables with an error corrected, 14 cells left marked, 145 checked by unanimity (2026-12-19).

`detector/validar_s10.py` runs `paddle_service/textcheck` on every block of the 23 tensile and 11 silicon carbide papers
with their saved readings, and compares it with the frozen S10 (110). The confidence of `paddle_service/document.lowest_word` equals the measured one on the 2929 scored blocks.
