# Tensile Data Review

A local web app that takes tensile-test data out of scientific papers with a language model, and lets an expert check every
value against the PDF before it becomes a dataset.

**PDFs → Parsing (optional) → Extraction → Review → Normalize → CSV**

| Step | What you do |
|---|---|
| **Schema** | Define the fields to look for (material, yield strength, gauge length…). One schema is included |
| **Parsing** | Optional: turn the PDFs into text with MinerU |
| **Extraction** | Choose papers, schema, prompt and model, test on 1 to 3 papers, then launch |
| **Review** | See each value beside the page it came from; accept, correct or reject it |
| **Normalize** | Put units and formats in one form, and download the CSV |

## Start here

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/) running, Git, your own PDFs, and an API key from
Anthropic, OpenAI or Google (or your own compatible server). Papers, results and keys are not in this repository.

**1. Download it.** The option avoids a "Filename too long" error on Windows.

```
git clone -c core.longpaths=true https://github.com/ExceiverSaenz/nasa-research.git
cd nasa-research
```

**2. Make the folders for your papers and results.**

```
mkdir workspace
cd workspace
mkdir papers
mkdir results
cd ..
```

**3. Create the file `value_review/.env`** with your name and those folders:

```
REVIEW_NAME=Your Name
REVIEW_WORKSPACE=../workspace
REVIEW_PDFS=../workspace/papers
REVIEW_LLM_RESULTS=../workspace/results
REVIEW_DATA=./review-data
```

**4. Start it**, and open <http://127.0.0.1:8766/>. The first time takes a few minutes.

```
docker compose -f value_review/compose.yaml up -d --build
```

With no papers yet, the log warns that there are no PDFs or LLM results. That is expected.

To stop it: `docker compose -f value_review/compose.yaml down`. Your work stays in `workspace/` and
`value_review/review-data/`.

## Your first dataset

1. **Settings** (the gear) **› Workspace**: write a name for the paper set and upload your PDFs.
2. **Settings › Models and API keys**: add your key and tick the models you want to use.
3. **Extraction › + New run**: follow **Setup → Prompt → Test → Launch**.
4. **Review**: open the run, check the values of each paper, then **Finish paper** and **Submit paper**.
5. **Normalize**: open the same extraction, and use **Results › Download CSV**. Only submitted papers are in it.

## Before you use it

- **Cost and privacy:** writing a prompt, testing, launching and applying Normalize rules call the provider you chose, with
  your key. Extraction sends it the PDF, or its text. The provider charges you.
- **One person per copy:** the app has no accounts or passwords and opens only on your own computer. Do not publish its port.
- **The model makes mistakes:** nothing here measures its accuracy. Check the values in Review before using them.
- **Parsing** needs two more containers of several GB, and an NVIDIA GPU for its best quality. You can skip it: Extraction can
  read the PDFs directly. See [Parsing with MinerU](value_review/README.md#parsing-with-mineru-optional).

## What is in this repository

| Folder | What it is |
|---|---|
| [`value_review/`](value_review/README.md) | **The app.** Full manual, specifications, decisions and tests |
| `parsing_validator/` | An earlier tool to check MinerU's page layout by hand. It needs data that is not here |
| [`test_libs/`](test_libs/bounding_boxes/README.md) | Reports and data of the comparisons of layout and reading-order libraries |
| `tests/` | Tests of an earlier pipeline (`new_code/`) that is no longer here. Kept for reference; most fail without it |

If you received a folder of results to review, follow the [tester guide](value_review/TESTER-GUIDE.md). To report a problem,
open an [issue](https://github.com/ExceiverSaenz/nasa-research/issues).
