# Specification · Parsing with PaddleOCR-VL and checking its tables

**Reference** · [103-parse-specification.md](103-parse-specification.md) (making a run);
[108-paddle-service-contract.md](108-paddle-service-contract.md); ADR-049, ADR-050;
[110-s10-integration-report.md](110-s10-integration-report.md). Decisions taken with the user on 2026-12-19:
Paddle enters as a second parser, and the three table readers run as services reached by URL.

## Objective

An expert parses a paper set with PaddleOCR-VL 1.8 instead of MinerU, and gets tables whose errors were corrected without
a person: from the PDF's own text where it has one, and otherwise from the agreement of three other table readers. What
could not be checked is kept, marked, so Review can show it. Its running text is checked against the PDF's own text too,
and what does not match is marked, not corrected, with how sure Paddle was of it.

## Evidence

Measured on the 23 tensile papers (61 tables, 10 with a confirmed error), with the criteria fixed before measuring:
`src/raw_results/paddleocr_vl_1_8_dpi_test_20261217/detector/README.md` and `CRITERIOS.md`, outside the repository.

| Step added | Tables with an error corrected | Correct cells changed | Cells left unchecked |
|---|---|---|---|
| Paddle alone | 0 of 10 | 0 | not marked |
| + check against the PDF text | 2 | 0 | 167 |
| + vote of three readers, format guard | 6 | 0 | 151 |
| + rules choose when there is no majority | 8 | 0 | 159 |
| + unanimity counts as checked | 8 | 0 | 14 |

A vision-language judge (Qwen3-VL-8B) choosing among the readings was rejected: it changed 12 of 79 correct cells. Only
10 tables had a real error, so differences of one or two tables are not conclusive.

On running text (2908 units of the 23 papers, 88 with a confirmed error; `detector/metodos/README.md`), comparing with the
PDF text, or with the spotting reading on scans, finds 75 of the 88 errors and sends 228 correct units. Eleven methods from
the literature (dictionary, a language model's surprise, Unicode look-alikes, LaTeX validity, docTR as second reader,
docTR's and Paddle's own word confidence) found no more errors within the same number of correct units, and correcting
letters and figures from the PDF changed correct text in every variant (for example `Lüders` to `Lud̈ers`, `179–181` to
`179±`). The detector used now, S10, came out of a second round of experiments and was frozen before it was tried on the
silicon carbide papers (weighted cost: 1 per minor error missed or correct unit marked, 20 per relevant and 100 per
critical error missed):

| Units | Detector | Errors marked | Severe errors marked | Correct units marked | Weighted cost |
|---|---|---|---|---|---|
| Tensile, 2908 | the earlier one | 75 of 88 | 21 of 26 | 228 | 496 |
| | S10 | 80 of 88 | 26 of 26 | 91 | 99 |
| Silicon carbide, 1957 | the earlier one | 94 of 101 | 19 of 21 | 190 | 235 |
| | S10 | 92 of 101 | 19 of 21 | 102 | 149 |

Paddle's confidence orders well (an error scores below a correct unit in 84 % of the pairs), so it orders the
checks.

## Scope

- **In scope** · A Paddle service with the same answer as the MinerU service; the table check inside it; three table
  readers (TeleOCR, MinerU2.5-Pro, Chandra 2) reached by URL; choosing the parser in the Parsing tab; keeping the check's
  report in the paper's folder; showing in Review the values that come from a marked cell.
- **Out of scope** · Correcting running text (it is only marked, BR-D11);
  joining a table split across two pages; a judge model; running the readers on the computer of the expert (they need a
  GPU of about 16 GB).

## Business rules

- **BR-D01** · Paddle runs the official pipeline of PaddleOCR-VL 1.8 (paddleocr 3.8.0) on pages rendered at 200 DPI, at
  temperature 0, with the settings of the measured run. A second pass with the prompt `spotting` gives lines with boxes;
  it is used only to check tables of pages without a text layer.
- **BR-D02** · The service answers like the MinerU service (106): a zip with `markdown.md`, `middle.json` in the MinerU 4
  form that the app reads (pages with `page_idx` and blocks with `type`, `bbox` from 0 to 1 with the origin at the top
  left, and `content`), `images/`, and also `tables.json` and `text.json`. Paddle is never imported by the review service
  (BR-P14).
- **BR-D03** · Each table is checked in this order, and each step only acts on cells the earlier steps left:
  1. **PDF text.** On a page with a text layer, a cell whose sub- or superscripts the PDF marks differently is corrected
     from the PDF; a cell whose figures or letters the PDF does not have is marked. On a scan, the cell is compared with
     the `spotting` reading.
  2. **Rules.** R1 Min ≤ quartiles ≤ Max, R4 physical ranges of elongation, reduction of area, stress, r and modulus,
     R7 a header symbol with a sub- or superscript appears in the paper's text, R8 a footnote mark has its note, R9 the
     first row is not one wide caption cell. A cell they flag is marked.
  3. **Vote.** For each marked cell, the readings of the readers at the same place are compared. A reading shared by two
     of three readers replaces Paddle's, unless the only change is to drop sub- or superscript marks or to turn a decimal
     comma into a point. A row that two of three readers do not have, and that is marked, is removed.
  4. **Rules choose.** When there is no majority, the reading of one reader that breaks no rule is taken, if only one
     such reading exists.
  5. **Unanimity.** A marked cell that Paddle and every reader read the same is checked.
  6. What is left stays marked.
- **BR-D04** · No step writes a value that nobody read: a new value always comes from the PDF or from a reader.
- **BR-D05** · Each reader has its own URL. With three readers a majority is two; with two, both must agree; with fewer
  than two there is no vote and no unanimity, and steps 1, 2 and 6 still run. A reader that does not answer for a page is
  left out for that page. `tables.json` says which readers took part in each table.
- **BR-D06** · `markdown.md` and `middle.json` carry the corrected tables, so Extraction reads them. `tables.json` keeps,
  for every cell that a step touched, Paddle's reading, the final reading, its state (`corrected`, `checked`, `marked`)
  and the reason.
- **BR-D07** · A run keeps its parser. Papers added later to a Paddle run are parsed by Paddle, with the same version
  (BR-P08). The readers' versions are recorded per paper and may differ.
- **BR-D08** · The expert chooses the parser of a new run: MinerU or Paddle. A parser whose service is not set or not
  answering is shown as not available, with the reason.
- **BR-D10** · In Review, a model value of an extraction that read a Paddle run needs a check
  (`table:cell_unchecked`, BR-R04) when it comes from a marked cell: one of its evidence is on the cell's page, inside
  the table's box when the evidence has a box, and the value reads as the cell (the same text without LaTeX marks,
  spaces or case, or the same figures). "Check this" says where the cell is and why it was marked. A value that reads
  what the cell should say, not what it read, is not flagged. When the parsing run is deleted, its marks go with it.

- **BR-D11** · Every block that is not a table or a picture (text, titles, captions, headers, footnotes, formulas) is
  checked, and marked or accepted, by the frozen S10 detector. Nobody is asked, and nothing is changed: `middle.json` and
  `markdown.md` keep Paddle's text.
  - Paddle's text is compared with the PDF's visible characters of its box, and with the spotting lines, MinerU and docTR.
    The rules see different letters, figures, accents or sub- and superscripts, an empty or repeated block, a block with
    no second source, and a minus sign that is printed on the page and missing in the text.
  - A block that Paddle left empty where the page has text, and a text that neither the PDF, MinerU nor spotting has, are
    always marked: with nothing to compare, the model below would accept them.
  - A frozen model of three values (is there a mark, is the text far from MinerU's, how many readings differ) decides.
    MiniCPM-OCR-Jev then looks at crops of the differences. It can only silence a mark: at 0.95 or more, when no other
    reading scores better there, and never a sub- or superscript or a minus sign.
  - A reading is asked for only while it can change the decision, in the order Jev, MinerU, docTR; spotting is already
    there, because the tables use it. The decision is the one of asking for everything.
  - Formulas keep the earlier rule, their letters and figures against one source: S10 was not measured on them.
  - Each marked block gets the probability of its least sure word, from the Paddle model reading the block's crop again
    with Paddle's text as its answer; when the model does not answer it has none, and the block stays marked.
- **BR-D12** · In Review, a model value of an extraction that read a Paddle run needs a check (`text:block_unchecked`,
  BR-R04) when it comes from a marked block: one of its evidence is on the block's page, inside the block's box when the
  evidence has a box, and the block's text holds the value (the same characters without LaTeX marks, spaces or case, or
  its figures in order). "Check this" gives the block's page and kind, why it was marked and Paddle's confidence. With
  "only values to check", values from the least sure text come first; the rest keep their order.
- **BR-D13** · A failure never accepts a block and never stops a paper. A page of 200 letters and figures or more where a
  reader gave fewer than half of Paddle's is read once more (spotting, with the pictures painted white) and the longer
  reading is kept; when it is still partial, that reading failed. A service that is not set, does not answer, answers
  something else or takes too long failed too; after three failures in a row, or one
  answer that does not come in time, it is not asked again in that paper. One that is still loading is waited for, up to 3
  minutes. A block
  that needed a failed reading stays marked (`NC`), and the reason names the reading. An error inside the check marks the
  blocks of its page.
- **BR-D14** · `text_trace.json` keeps, for every block, what the rules saw, the readings it needed, those that failed,
  Jev's answers and why it stopped. It is evidence for a developer; Review does not show it.

## Acceptance criteria

| ID | Given | When | Then |
|---|---|---|---|
| AC-D01 | The saved readings of the measured run | The check runs on the 61 tables | 8 of the 10 tables with an error end correct; no cell of the 51 correct tables changes; 14 cells stay marked |
| AC-D02 | A table whose PDF marks a subscript Paddle wrote on the line | The check runs | The cell is corrected from the PDF, with the reason |
| AC-D03 | No reader set | A paper is parsed | Only PDF corrections; marked cells stay marked; `tables.json` says no reader took part |
| AC-D04 | Two readers set, and they disagree on a cell | The check runs | The cell is not changed and stays marked |
| AC-D05 | A reader fails on one page | The paper is parsed | The other pages use it; that page is checked with the others; the paper is not lost |
| AC-D06 | Readers that only drop a subscript | The vote runs | Paddle's reading stays |
| AC-D07 | The Paddle service set and answering | New parsing | Paddle can be chosen; the run records `parser: paddleocr-vl` |
| AC-D08 | A Paddle run | Add papers with MinerU | Refused with `other_version`; nothing is made |
| AC-D09 | A finished Paddle paper | Open its folder | `markdown.md`, `middle.json`, `images/`, `lines.json`, `tables.json`, `text.json`, `text_trace.json` and a manifest with their sha256 |
| AC-D10 | An extraction of a Paddle run; a value reads as a marked cell of its page | Open the paper in Review | The value needs a check; "Check this" gives the cell's page, row, column and reason; the list counts it (`test_flash_workflow.py`, `test_table_marks.py`) |
| AC-D11 | The saved readings of the 4,865 measured units | The text check runs | The decisions of S10 as it was frozen (`validar_s10.py`, `test_engine.py`; the differences are in 110) |
| AC-D12 | A block whose figures or letters differ, in a PDF with text and in a scan | The paper is parsed | It is in `text.json`, with the reason and the source; Paddle's text is unchanged (`test_text.py`, `test_server.py`) |
| AC-D13 | An extraction of a Paddle run; a value held by a marked block of its page | Open the paper in Review | The value needs a check; "Check this" gives the page, the reason and the confidence; with only values to check, the least sure come first (`test_text_marks.py`, `test_flash_workflow.py`, `fieldFit.test.js`, `review-schema.spec.js`) |
| AC-D14 | Any subset of the readings | The rule stops | The decision is the one of all the readings; a block that nothing can change asks for nothing (`test_engine.py`) |
| AC-D15 | A reading service that is down, slow, partial or answers something else | The paper is parsed | It ends; no block in doubt is accepted; the reason names the reading (`test_readers.py`, `test_text.py`, `test_engine.py`) |
| AC-D16 | The spotting pass fails, or an error breaks the check of a page | The paper is parsed | It ends, with the blocks concerned marked (`test_server.py`, `test_text.py`) |
| AC-D17 | A run made before S10 | It is opened; papers are added | Its marks are read as before; new papers are refused with `other_version` (`test_text_marks.py`, `test_paddle_jobs.py`) |

## Constraints

- PyMuPDF (AGPL) reads the PDF's characters with their size and baseline; it runs only inside the Paddle service, never in
  the review service. The licence was accepted by the user.
- The weights of Chandra 2 have a modified OpenRAIL-M licence with use restrictions; TeleOCR and MinerU2.5-Pro are Apache
  2.0. Before a public deployment the restrictions must be reviewed.
- Each reader runs in its own container the way it was measured (108), because TeleOCR has no client for a remote server
  and its engine adds a logits processor. The images have not been built or run on a GPU yet: the first real run is
  compared with the measured readings before it is trusted.
- The images of the text readings (`text_readers/Dockerfile`) have not been built either; their installation and the
  whole service ran on a rented GPU on 2026-12-24 (110).
- Paddle's boxes are taken as given on the page Paddle read; a page that Paddle turned has not been tested.
