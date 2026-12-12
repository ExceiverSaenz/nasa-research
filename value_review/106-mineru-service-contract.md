# Interface Contract · The MinerU service

**Provider** · `parser_service/server.py`, its own container
**Consumer** · `service/parsing_jobs.py`
**Interface** · HTTP on port 8777, inside the container network only

## Operations

- **`GET /health`** → `{parser: "mineru", variant: "basic", version, device, busy}`. `device` is the name of the GPU, or
  `cpu`.
- **`POST /parse`**, the body is the PDF → 200 `application/zip` with `markdown.md`, `middle.json` (MinerU 4) and
  `images/*`. One PDF at a time; others wait.

| Condition | Observable |
|---|---|
| Not a PDF; larger than 100 MB | 400; 413, `{message}` |
| MinerU fails, or the GPU has no memory left | 500 `{message}`; the whole error is in the container's log |

It keeps no file. It has **no password**: on another computer, publish it on a private network only.

## What is installed

Python 3.11, MinerU 4.0.12 and the versions in `requirements.lock`; the Basic models at one fixed revision, checked by
sha256 when the image is built and kept in it, so it needs no internet afterwards. Tables run on the processor. Language
model features are off.

## Measured (2026-12-12, RTX 3050 laptop, 6 GB)

| PDF | Pages | Seconds |
|---|---|---|
| tensile 2 (the first after starting) | 5 | 33 |
| tensile 10 | 14 | 25 |
| tensile 24 | 13 | 17 |
| sic 1, a scan | 26 | 43 |
| sic 15 | 71 | 48 |

The most GPU memory seen in use during the last two was 2.4 GB. The text of the three tensile papers is the same, line by line, as
in the Colab run. Not measured: without a GPU, and on a server.

## License

MinerU 4.0.12 has its own license, based on Apache 2.0 with two additions: a separate commercial license above 100 million
monthly users or 20 million USD of monthly revenue, and, for online services to third parties, saying clearly that MinerU
is used. The Parsing tab names it. Before a public deployment, the licenses of its libraries should also be reviewed.
