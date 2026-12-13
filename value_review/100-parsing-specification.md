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
  on the page, and changing the text. How an extraction reads a run is BR-X14
  ([70-extraction-specification.md](70-extraction-specification.md)).

## Business rules

- **BR-P01** · Opening the tab, a run or a paper only reads. Nothing is written in the workspace and no parser is
  imported. Only New parsing (BR-P08 to BR-P14) and deleting a run (BR-P18) write.
- **BR-P02** · A run is a folder `parsed\<set>\<run>\`. Its papers are its subfolders named by a number, together with
  the PDFs of `papers\<set>\`.
- **BR-P03** · Each paper has one state:

  | State | Shown as | When |
  |---|---|---|
  | `ok` | Parsed | It has text, and its PDF matches the manifest or there is no manifest |
  | `stale` | Out of date | The sha256 of the PDF is not the one in `manifest.json` |
  | `missing` | Pending | The PDF has no folder in the run |
  | `incomplete` | No text file | The folder has no `markdown.md` |
  | `no_pdf` | No PDF | The folder's PDF is not in the paper set |

- **BR-P04** · `run.json` and `manifest.json` are optional, because MinerU does not write them. Without `run.json` the
  parser and version come from `middle.json`; the variant and date stay unknown. Without `manifest.json` the paper is
  Parsed and the page says that a change of the PDF cannot be detected. What is not known is never guessed.
- **BR-P05** · A paper's title is the first main heading (`#`) of its text, or the first heading of any level. Pages, tables and figures are counted in `middle.json`
  (MinerU 4); another form shows "—".
- **BR-P06** · The text is shown as a preview (the default) or as Markdown, exactly as it is in the file. The choice
  stays when another paper of the run is picked.
- **BR-P15** · The preview draws headings, tables, formulas and the paper's own images. The text comes from a PDF and is
  not trusted: no script, form or style in it works, no image is asked of another server, and only http(s) links open,
  in another tab. What MinerU reads inside a figure is closed and marked as not being text of the paper: with
  Advanced it is a language model's description, whose numbers are estimates.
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
| AC-P17 | A paper whose text shows images | Open it | The preview shows them; a file that is not a picture of the paper is 404 |
| AC-P18 | A text with formulas, HTML tables, scripts and outside images | Open it, then choose Markdown | Drawn, with nothing active; then the text as it is in the file |

## Open questions

- OQ-W02 · Closed by ADR-042: MinerU Basic, in a service of its own.
- OQ-P01 · Closed by ADR-041: a paper that is not ready in the chosen parsing run is not extracted.
