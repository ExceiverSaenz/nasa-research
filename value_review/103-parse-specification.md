# Specification · Making a parsing run

**Reference** · [100-parsing-specification.md](100-parsing-specification.md) (what a run is and how it is read);
[104-parse-interface-contract.md](104-parse-interface-contract.md); ADR-042, ADR-044. Decisions taken with the user on 2026-12-12.

## Objective

An expert turns the PDFs of a paper set into a parsing run from the Parsing tab, with the box of every line, so an
extraction that reads the run can show where each quoted text is.

## Scope

- **In scope** · New parsing (a paper set, a tier and a name), its progress, stopping it, choosing the papers,
  parsing the pending ones later, deleting a run, the boxes of the lines, and the MinerU service as its own container.
- **Out of scope** · Parsers other than MinerU and PaddleOCR-VL (107), more than one job at a time, drawing the boxes on the page,
  and the internal evidence of MinerU (scores and polygons of OCR, decisions about tables).

## Business rules

- **BR-P08** · A paper's folder in a run is never changed or replaced. A changed PDF needs a new run. Only a run the tool
  made takes more papers, and only from the same parser, variant and version.
- **BR-P09** · The PDFs of the set are sent one by one, in number order. A paper's folder appears complete or not at all.
- **BR-P10** · A paper that fails is reported with its reason and the next one goes on. When the service goes away the job
  ends and says so. What was parsed stays.
- **BR-P11** · Stop finishes the paper in progress and sends no more.
- **BR-P12** · The progress is kept in memory. After a restart the run shows which papers are missing, and they can be
  parsed.
- **BR-P13** · `lines.json` holds the box of every line of the PDF's text layer inside each layout block, normalised to
  the page as it is shown. A page without a text layer (a scan) has blocks without lines.
- **BR-P14** · The PDFs go only to the parser services set by whoever installs the tool: MinerU, and Paddle with its
  table readers (107). No parser is imported by the review service.
- **BR-P16** · The expert chooses the tier of a new run: Flash, Basic, Standard or Advanced. A new run starts with the tier of Settings, Advanced unless it was changed (BR-T08). A run
  keeps its tier, shown beside the parser, and papers added later use it.
- **BR-P17** · A tier that cannot run now is shown as not available. When Advanced is not available, the most careful tier
  that is, is chosen in the dialog, where the expert sees it. The service never uses another tier than the one asked for.

- **BR-P18** · Any run can be deleted, after a confirmation that says which extractions read it. It moves to
  `parsed\.deleted\<set>\` with the date added to its name, and no page lists it; taking it back or freeing its space is
  done by hand. A run being parsed, or read by an extraction that has not ended, is not deleted. The PDFs and the results
  do not change. A new run cannot take the name of one that an extraction read and is gone.
- **BR-P19** · The expert chooses which papers of the set a run parses; none is chosen at first. The others stay pending
  and can be parsed later, some or all.

## Acceptance criteria

| ID | Given | When | Then |
|---|---|---|---|
| AC-P09 | A set with PDFs and the service ready | New parsing, Parse | Progress; then the run is listed, complete |
| AC-P10 | A finished run | Look at a paper's folder | Text, layout, images, `lines.json` and a manifest with the PDF's sha256 |
| AC-P11 | A PDF that MinerU cannot parse | Parse the set | Its reason is shown; the others are parsed; no folder for it |
| AC-P12 | A run made here with papers missing | Parse them | Only those are sent; the others do not change |
| AC-P13 | A job running | Stop | The paper in progress is kept; no more are sent |
| AC-P14 | No service, or it stops answering | Open Parsing, or during a job | It says so; nothing is created, or what was done is kept |
| AC-P15 | A bad name, an unknown set or paper, a run copied in, another version | Parse | Refused with the reason; nothing is written |
| AC-P16 | An answer with other file names | Parse | Only the known names are saved, inside the paper's folder |
| AC-P19 | The service with every tier | New parsing | Advanced is chosen; the run records the tier picked and adds papers with it |
| AC-P20 | The language model is not running | New parsing, or a request for Advanced | Standard and Advanced are not available and the page says why; the request is refused and nothing is made |
| AC-P21 | A set with PDFs | New parsing with some of them | Only those are sent; the others show as Pending and can be chosen later |
| AC-P22 | A run being parsed, or read by an extraction in progress | Delete it | Refused with the reason; nothing moves |
| AC-P23 | A finished or copied run | Delete it and confirm | It leaves the list and is whole in `parsed\.deleted\`; a name that an extraction read is not used again |

## Open questions

- OQ-P02 · Lines of scanned pages. MinerU reads them with OCR, but its output gives blocks and not lines.
