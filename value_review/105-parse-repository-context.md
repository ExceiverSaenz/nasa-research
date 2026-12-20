# Repository Context · Making a parsing run

**Reference** · [103-parse-specification.md](103-parse-specification.md), ADR-042;
[107-paddle-specification.md](107-paddle-specification.md), ADR-049.

| File | What it does |
|---|---|
| `service/parsing_jobs.py` `Jobs`, `Service`, `write_paper`, `unpack` | The job, the calls to the parser services (`PARSERS`), and the files of a paper |
| `service/boxes.py` `lines_of`, `frame`, `Places` | Line boxes from the PDF's text layer; page coordinates; finding a quote in lines and blocks |
| `service/parsing.py` `paper_places` | The saved lines of a paper, or the lines computed when the file is missing |
| `service/extraction/results.py` `PdfText.locate` | Uses them after the plain search (BR-X15) |
| `parser_service/` | The MinerU service: `server.py`, `models.py`, `requirements.lock`, `config.json`, `Dockerfile` |
| `compose.yaml` (profile `parser`), `compose.gpu.yaml` | Start it beside the app, with or without a GPU |
| `paddle_service/` | The Paddle service: `server.py` (the only file that imports Paddle), `document.py` (its answer in the MinerU 4 form), `tables/` (the table check: `triage`, `rules`, `check`, `text`), `model/` (the Paddle model's server) |
| `table_readers/` | The three table readers, one image per reader (`Dockerfile` targets `teleocr`, `mineru`, `chandra`) |
| `compose.paddle.yaml` (profiles `paddle`, `readers`) | Start them, on a GPU |
| `service/parsing.py` `table_check` | The summary of `tables.json` in the paper's detail |
| `frontend/src/components/ParsingJob.jsx`, `lib/parsing.js` | The dialog, the progress and their texts |
| `tests/fake_parser.py`, `tests/test_parsing_jobs.py`, `tests/test_paddle_jobs.py`, `frontend/e2e/parsing.spec.js` | Tests, without MinerU or Paddle |
| `paddle_service/tests/test_tables.py` | Tests of the table check, without a model; they need PyMuPDF: `python -B -m unittest discover -s paddle_service/tests -t .` from `value_review/` |

- pdfium is not thread-safe: every use takes `boxes.PDFIUM`.
- The research pipeline in `src/` of the main checkout has the same function with its internal evidence. Nothing of it is
  imported or copied here.
