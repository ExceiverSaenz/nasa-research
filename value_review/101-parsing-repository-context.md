# Repository Context · Parsing (reading runs)

**Reference** · [100-parsing-specification.md](100-parsing-specification.md),
[102-parsing-interface-contract.md](102-parsing-interface-contract.md), ADR-039, ADR-040.

## Entry point and relevant files

| Path or symbol | What the LLM should review |
|---|---|
| `value_review/service/parsing.py` `install_parsing`, `_look`, `_state` | The three routes, the papers of a run and their state |
| `value_review/service/workspace.py` `_folders`, `_pdfs`, `_order` | How workspace folders are listed (names starting with "." ignored) |
| `value_review/service/app.py` `create_app` | Installs Parsing after the workspace |
| `value_review/frontend/src/components/Parsing.jsx`, `ParsingRun.jsx` | The list and one run |
| `value_review/frontend/src/lib/parsing.js` | States, status and notes as text |
| `value_review/frontend/src/lib/routes.js` `parsingHash` | `#/parsing/<set>/<run>`, names URL encoded |
| `value_review/tests/test_parsing.py`, `frontend/src/lib/parsing.test.js`, `frontend/e2e/parsing.spec.js` | Tests |
| `test_libs/bounding_boxes/new_code/` | Where MinerU runs today (Colab); not used by the tool |

## Conventions and constraints

- MinerU is AGPL and is not imported (ADR-039); only its output files are read.
- Names from the address are matched against the folders that exist, never joined to a path.
- sha256 and `middle.json` counts are kept in memory while the file has the same time and size.
