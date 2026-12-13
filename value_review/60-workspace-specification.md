# Specification · Workspace

**Reference** · Canvas "Extraction Review Tool", board Settings (Workspace) and the rule note Settings 2;
[40-settings-specification.md](40-settings-specification.md). Decisions taken with the user on 2026-11-26
(ADR-023, ADR-024); the `parsed\` folder on 2026-12-11 (ADR-039).

## Objective

An expert keeps papers and results in one folder, `papers\<set>\` and `results\<set>\<run>\`, and the parsed text of
the papers in `parsed\<set>\<parse-run>\`; the tool finds what it holds without any setup, shows it in Settings, and
opens each run in Review, beside the folder pairs used before.

## Scope

- **In scope** · The root set at startup; finding sets and runs; loading new papers when Review or Settings › Workspace
  opens; reviewing a run (drafts, versions, downloads); showing counts and problems; uploading PDFs into a paper set
  from Settings › Workspace (ADR-038).
- **Out of scope** · Writing results into the workspace (Extraction), copying or moving other data into it, deleting or
  renaming uploaded papers, the rows of PDFs without results in the papers table (PEND-02), typing the root in the page.

## Business rules

- **BR-W01** · The root is read only from startup configuration (`REVIEW_WORKSPACE` in `value_review/.env` with Docker;
  `--workspace` or `VALUE_REVIEW_WORKSPACE` without it). The page never changes it.
- **BR-W02** · A run `results\<set>\<run>\` with at least one result file (`<paper>-pdf_with_feature_guide.json`) and a
  folder `papers\<set>\` is one extraction. Folders starting with "." are ignored.
- **BR-W03** · Its id is made from `<set>/<run>` (name plus a short hash): the same after a restart or after moving the
  root. Renaming a set or run folder makes a new extraction; the old data stays on disk.
- **BR-W04** · A folder pair on the same two folders as a run keeps its own id and reviews; the run is not listed twice.
- **BR-W05** · Loading only adds originals; an existing original is never changed (as OP-12). Only papers with both a
  result and a PDF are loaded.
- **BR-W06** · The tool reads the workspace and writes only the results of runs made in Extraction, under
  `results/<set>/<run>/` (ADR-028), and the PDFs the expert uploads, under `papers/<set>/` (BR-W08). It never changes or
  removes a PDF already there.
- **BR-W07** · The default folder pair is not shown when its folders are missing, it has no data, and the workspace has
  runs.
- **BR-W08** · Settings › Workspace can add PDFs to an existing or new paper set. Each file is saved as
  `papers/<set>/<n>.pdf`, where n is one more than the largest number already in the set (a result file is named by
  that number). A file must start with `%PDF-` and be at most 100 MB; the set name cannot be empty, start with "." or
  contain a slash, and has at most 80 characters. The original file name is not kept.
- **BR-W09** · The workspace has three folders, each with one kind of data:

  | Folder | Holds | Written by |
  |---|---|---|
  | `papers\<set>\<n>.pdf` | The original PDFs | Upload (BR-W08); never changed |
  | `parsed\<set>\<parse-run>\` | One parsing of the set: text, tables and layout blocks per paper | Copied in by hand for now; read in Parsing (ADR-040) |
  | `results\<set>\<run>\` | One extraction: `<n>-pdf_with_feature_guide.json` per paper | Extraction (ADR-028) |

  A parse run never goes in `results\`, and an extraction never goes in `parsed\`. One parse run can feed many
  extractions.
- **BR-W10** · A parse run is a folder with a free name, like an extraction run, so parsing again never replaces an
  earlier one. It holds:

  | Path | Content |
  |---|---|
  | `run.json` | Parser, variant, parser version, date, and the papers it includes |
  | `<n>\markdown.md` | Text and tables of paper n, in reading order |
  | `<n>\middle.json` | Layout blocks with their page and box, as MinerU writes them |
  | `<n>\images\` | Cropped figures and tables |
  | `<n>\manifest.json` | sha256 of the PDF used and of each file above |

  `run.json` and `manifest.json` are optional while runs are made outside the tool (BR-P04).
  The files are kept as MinerU writes them; another parser has to be brought to this same form. A paper whose PDF no
  longer matches the sha256 in its manifest is shown as out of date, never parsed again on its own.
- **BR-W11** · An extraction's `run.json` says what the model read: `"input": "pdf"` (today's behaviour) or
  `"input": "parsed/<parse-run>"`. A run without the field read the PDF. `"input_tier"` is the
  tier that made that parsing run, when its `run.json` says it; it is kept because the parsing run can be deleted.

## Acceptance criteria

| ID | Given | When | Then |
|---|---|---|---|
| AC-W01 | No root set | GET `/workspace` | `configured: false`; the folder pairs unchanged |
| AC-W02 | A set with two runs | Load | Two extractions; counts of PDFs, results and PDFs without results |
| AC-W03 | Already loaded | Load again | Nothing rewritten |
| AC-W04 | A new run folder | Open Review | It appears and is loaded, with no setup |
| AC-W05 | A workspace extraction | Review and submit a paper | Draft, version and downloads as for a folder pair |
| AC-W06 | A run with no paper set, or no result files | Load | Listed with its problem; nothing loaded for it |
| AC-W07 | A loaded run whose folder is removed | Load | Listed as missing, "Folders not found"; its versions stay |
| AC-W08 | A folder pair on a run's folders | Load | One extraction, the pair's |
| AC-W09 | Settings › Workspace | Open | The real folder (read only), its sets, runs and problems; no sample data, no Save |
| AC-W10 | A set with papers 7 and 9, or a new set | Upload PDFs | Saved as 10, 11… (or 1, 2…); none replaced; the set shows the new count |
| AC-W11 | A name with a slash or a dot first, a file that is not a PDF or too large, or no workspace | Upload | Refused with its reason (400, 413, 409); nothing written |
| AC-W12 | A `parsed\<set>\<parse-run>\` folder | Load | It is not listed as an extraction; the runs of `results\` are unchanged (pending: parsing) |
| AC-W13 | A parsed paper whose PDF changed | Open its parse run | Shown as out of date; not parsed again |

## Consequence to know

Copying today's folders into the workspace makes a **new** extraction: the reviews made before stay with the old folder
pair.

## Constraints and references

- No new dependency; nothing is written inside the workspace.
- Repository context: [61-workspace-repository-context.md](61-workspace-repository-context.md). Interface contract:
  [62-workspace-interface-contract.md](62-workspace-interface-contract.md).

## Open questions

- OQ-W01 · Whether renamed or removed runs should offer to move their reviews to the new folder.
- OQ-W02 · Closed by ADR-042 (a service of its own, MinerU; the tier is chosen for each run, ADR-044). Was: where parsing runs (imported results, a local container, Colab, or the MinerU API) and which variant
  (pipeline, VLM or both). The folder above holds the output in every case.
