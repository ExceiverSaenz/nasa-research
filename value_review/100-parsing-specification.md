# Specification · Parsing (reading runs)

**Reference** · Canvas "Extraction Review Tool", board Parsing; [60-workspace-specification.md](60-workspace-specification.md)
(BR-W09 to BR-W11). Decisions taken with the user on 2026-12-11 (ADR-039, ADR-040).
Making a run is in [103-parse-specification.md](103-parse-specification.md) (ADR-042).

## Objective

An expert sees which parsing runs the workspace holds, how complete each one is, and the text of each paper, before any
of it is used.

## Scope

- **In scope** · The Parsing tab between Schema and Extraction; the list of runs of `parsed\`; one run with its papers,
  their state and their text; out of date papers.
- **Out of scope** · Uploading a run from the page, drawing the layout blocks
  on the page, and showing the cropped images. How an extraction reads a run is BR-X14
  ([70-extraction-specification.md](70-extraction-specification.md)).

## Business rules

- **BR-P01** · Opening the tab, a run or a paper only reads. Nothing is written in the workspace and no parser is
  imported. Only New parsing writes (BR-P08 to BR-P14).
- **BR-P02** · A run is a folder `parsed\<set>\<run>\`. Its papers are its subfolders named by a number, together with
  the PDFs of `papers\<set>\`.
- **BR-P03** · Each paper has one state:

  | State | Shown as | When |
  |---|---|---|
  | `ok` | Parsed | It has text, and its PDF matches the manifest or there is no manifest |
  | `stale` | Out of date | The sha256 of the PDF is not the one in `manifest.json` |
  | `missing` | Not parsed | The PDF has no folder in the run |
  | `incomplete` | No text file | The folder has no `markdown.md` |
  | `no_pdf` | No PDF | The folder's PDF is not in the paper set |

- **BR-P04** · `run.json` and `manifest.json` are optional, because MinerU does not write them. Without `run.json` the
  parser and version come from `middle.json`; the variant and date stay unknown. Without `manifest.json` the paper is
  Parsed and the page says that a change of the PDF cannot be detected. What is not known is never guessed.
- **BR-P05** · A paper's title is the first heading of its text. Pages, tables and figures are counted in `middle.json`
  (MinerU 4); another form shows "—".
- **BR-P06** · The text is shown as it is in the file, never as HTML.
- **BR-P07** · Opening the tab reads the folder again, so a run copied in meanwhile appears without a reload.

## Acceptance criteria

| ID | Given | When | Then |
|---|---|---|---|
| AC-P01 | No workspace, or no `parsed\` | Open Parsing | It says so; nothing fails |
| AC-P02 | A run copied into `parsed\tensile\` | Open Parsing | Listed with its parser, date, papers and status |
| AC-P03 | A listed run | Open it and pick a paper | Its state, counts, text, files and the PDF's sha256 |
| AC-P04 | A parsed paper whose PDF changed | Open its run | Out of date, with the reason; not parsed again |
| AC-P05 | MinerU's output as it comes from Colab (`native\markdown.md`, no `run.json`, no manifest) | Open its run | Read all the same; "cannot be checked" |
| AC-P06 | A folder without text, without its PDF, or with broken JSON | Open its run | The paper says what is wrong; the others are unaffected |
| AC-P07 | An extraction whose `run.json` has `"input": "parsed/<run>"` | Open Parsing | Counted in "Used by" |
| AC-P08 | A set, run or paper that does not exist | Request it | 404 |

## Open questions

- OQ-W02 · Closed by ADR-042: MinerU Basic, in a service of its own.
- OQ-P01 · Closed by ADR-041: a paper that is not ready in the chosen parsing run is not extracted.
