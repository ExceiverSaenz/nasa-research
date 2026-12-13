# What MinerU's Flash tier really returns

Two invented papers, their numbers mean nothing, and the answer of the MinerU 4.0.12 service (`POST /parse?tier=flash`) for
each one, packed as the service sends it: `markdown.md`, `middle.json` and the images.

| Files | What they show |
|---|---|
| `text.pdf`, `text.zip` | A PDF with text: page 2 starts with a table (HTML), page 3 with a figure that has letters, page 4 with a table (Markdown) |
| `scan.pdf`, `scan.zip` | A scan, a picture with no text: Flash reads it and gives the table as text of fixed width |

Used by `test_flash_workflow.py`. When the version of MinerU changes, parse the PDFs again and replace the zips.
