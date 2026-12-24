# Interface Contract · The MinerU service

**Provider** · `parser_service/server.py`, its own container
**Consumer** · `service/parsing_jobs.py`
**Interface** · HTTP on port 8777, inside the container network only

## Operations

- **`GET /health`** → `{parser: "mineru", version, tiers, device, busy}`. `tiers` are those it can run now: `flash` and
  `basic`, and `standard` and `advanced` when the language model answers. `device` is the name of the GPU, or `cpu`.
- **`POST /parse?tier=<tier>`**, the body is the PDF → 200 `application/zip` with `markdown.md`, `middle.json` (MinerU 4) and
  `images/*`. One PDF at a time; others wait.
- **`POST /blocks?pages=1,4`**, the body is the PDF → 200 `{version, pages: {"4": [{type, bbox, text}]}}`: MinerU's own
  blocks of those pages, before they are joined into a document, for the text check of the Paddle service (108). Always
  with Advanced and without reading pictures; whether to use the PDF's text or OCR is decided on the whole PDF.

| Condition | Observable |
|---|---|
| Not a PDF, or an unknown tier; larger than 100 MB | 400; 413, `{message}` |
| The tier needs the language model and it does not answer | 503 `{message}` |
| MinerU fails, or the GPU has no memory left | 500 `{message}`; the whole error is in the container's log |

It keeps no file. It has **no password**: on another computer, publish it on a private network only.

## What is installed

Python 3.11, MinerU 4.0.12 and the versions in `requirements.lock`; the Basic models at one fixed revision, checked by
sha256 when the image is built and kept in it, so it needs no internet afterwards. Tables run on the processor.

The language model is a second container (`parser_service/model/Dockerfile`, only with `compose.gpu.yaml`): MinerU2.5-Pro-2605
of 1.2B parameters, 8 bits, in the CUDA build of llama.cpp, both fixed by sha256 and kept in the image. The MinerU service
asks it at `MINERU_MODEL_VLM_SERVER_URL`, which Compose sets from `REVIEW_MODEL_URL`. Any server with the OpenAI chat
interface, that model and `GET /health` can take its place, for example vLLM on a larger GPU.

With `MINERU_MODEL_VLM_ENGINE=vllm` the language model runs inside this service instead, in full precision: that is how the
text check was measured, and how `text_readers/Dockerfile` (target `mineru`) starts it. `MINERU_ENGINE_GPU_MEMORY` (0 to 1) is the
part of the GPU it may take: 0.25 of 48 GB when measured.

## Measured (2026-12-12, RTX 3050 laptop, 6 GB)

| PDF | Pages | Seconds |
|---|---|---|
| tensile 2 (the first after starting) | 5 | 33 |
| tensile 10 | 14 | 25 |
| tensile 24 | 13 | 17 |
| sic 1, a scan | 26 | 43 |
| sic 15 | 71 | 48 |

With Basic. The most GPU memory seen in use during the last two was 2.4 GB. The text of the three tensile papers is the same, line by line, as
in the Colab run. Not measured: without a GPU, and on a server.

By tier, from the app, tensile 2 and 10 together (19 pages), the same day and computer:

| Tier | Seconds |
|---|---|
| Flash | 24 |
| Basic | 50 |
| Standard | 51 |
| Advanced (the first after starting) | 188 |

The scan sic 1 (26 pages) took 275 seconds with Advanced. The most GPU memory seen in use, with both containers, was
4.4 GB of 6.

## License

MinerU 4.0.12 has its own license, based on Apache 2.0 with two additions: a separate commercial license above 100 million
monthly users or 20 million USD of monthly revenue, and, for online services to third parties, saying clearly that MinerU
is used. The Parsing tab names it. Before a public deployment, the licenses of its libraries should also be reviewed.
