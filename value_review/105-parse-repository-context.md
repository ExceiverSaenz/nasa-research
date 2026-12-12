# Repository Context · Making a parsing run

**Reference** · [103-parse-specification.md](103-parse-specification.md), ADR-042.

| File | What it does |
|---|---|
| `service/parsing_jobs.py` `Jobs`, `Service`, `write_paper`, `unpack` | The job, the calls to the MinerU service, and the files of a paper |
| `service/boxes.py` `lines_of`, `frame`, `Places` | Line boxes from the PDF's text layer; page coordinates; finding a quote in lines and blocks |
| `service/parsing.py` `paper_places` | The saved lines of a paper, or the lines computed when the file is missing |
| `service/extraction/results.py` `PdfText.locate` | Uses them after the plain search (BR-X15) |
| `parser_service/` | The MinerU service: `server.py`, `models.py`, `requirements.lock`, `config.json`, `Dockerfile` |
| `compose.yaml` (profile `parser`), `compose.gpu.yaml` | Start it beside the app, with or without a GPU |
| `frontend/src/components/ParsingJob.jsx`, `lib/parsing.js` | The dialog, the progress and their texts |
| `tests/fake_parser.py`, `tests/test_parsing_jobs.py`, `frontend/e2e/parsing.spec.js` | Tests, without MinerU |

- pdfium is not thread-safe: every use takes `boxes.PDFIUM`.
- The research pipeline in `src/` of the main checkout has the same function with its internal evidence. Nothing of it is
  imported or copied here.
