# Unified assistant: usage and acceptance guide

The current UI uses one assistant for document questions, spreadsheet analysis, image/page reading, and general conversation. Older phase documents describe the earlier separate panels. Use this guide for the current interface.

## Start the project

Open Docker Desktop and Ollama. In the project root:

```bash
cd /Users/satyam/Documents/SIH
docker compose up -d qdrant
source .venv/bin/activate
python -m uvicorn --app-dir backend app.main:app --reload --port 8000
```

Keep that terminal open. In a separate terminal:

```bash
cd /Users/satyam/Documents/SIH/frontend
npm run dev
```

Open http://localhost:5173. Use the same browser address each time: `localhost` and `127.0.0.1` have separate browser conversation histories. If a backend is already running on port 8000, do not start another. If it is not using reload, restart it after code changes.

## Daily workflow

1. Add one or several files in the Files panel. Each file may be up to 50 MB. Identical file bytes reuse the existing upload, including when renamed.
2. Select a file above the question box. Spreadsheet questions work directly on XLSX/CSV without embedding/indexing. For document text search, click **Prepare for questions**; scanned documents run OCR first.
3. Leave **Task** on **Choose automatically**. The assistant uses spreadsheet calculations for XLSX/CSV, vision for images, and text search for other documents. PDF questions mentioning a page, diagram, or image use the selected page. You can explicitly choose the task when necessary.
4. For spreadsheets, check the worksheet and the five-row column preview. Choose a different worksheet or specify the heading row if automatic detection is wrong.
5. Type a question. **Preview steps** shows the interpreted spreadsheet operations before execution. **Ask assistant** runs the task and shows the answer next to the input, with earlier messages above.
6. Review the result, statistics, completed steps, and sources. Click **Excel**, **Word**, or **PowerPoint**. The generated file is reopened and its content preview appears before the download link.

## Spreadsheet examples

Use the exact column names from your file. Conditions combine with AND; the assistant supports numeric comparisons, equality for text, age ranges, one sort column, count, average, total, minimum, maximum, and grouped metrics.

```text
Find male members aged 26-49, sort by age descending, show the count and average age, then prepare an Excel file.
Show rows where age is greater than 25 and age is less than 50 and gender is male.
Show rows where city is Mumbai, sort by age ascending.
Show the average age by city.
Sort performance grade descending.
Sort performance grade best first.
```

`Descending` means numeric high-to-low or alphabetical Z-to-A. For letter grades, **best first** orders A before B, while alphabetical descending puts F before A. Blank sort values are placed last. Unknown grade labels trigger an explanation.

Each data request currently starts from the selected worksheet. Follow-up phrases such as “now filter that result” do not inherit previous filters: repeat the full conditions. Unsupported operations, including OR filters, joins, predictions, and negation, need a clearer supported request. This is a bounded planner, not a general data-science coding agent.

## Complete result exports

The backend retains the full result separately from the on-screen preview. The browser shows up to 40 rows; Excel includes all matching rows and all columns, in the same order. Re-exporting uses the saved snapshot and does not rerun the model or analysis. Numeric columns remain numeric where unambiguous; identifiers, leading zeros, and formula-like source text remain literal.

The **Results** worksheet contains the table. **Summary** contains the question, answer, statistics, and sources. Word splits wide tables into labeled column groups. PowerPoint paginates tables and text instead of dropping everything after the first slide. Word/PowerPoint are limited to 2,000 result rows and 24 columns; choose Excel for larger tables. A generated-file preview is a content check, not a guarantee of identical rendering in every Office application.

Input analysis supports up to 100,000 data rows and 100 columns per selected sheet. Oversized sheets fail explicitly rather than returning a partial result. Formula cells need saved calculated values; recalculate and save the workbook in Excel/WPS before uploading. Upload size and analysis capacity are separate limits.

## History, speed, and stopping

Conversations, displayed results, and export links are saved in browser local storage. Clearing browser data removes this history. Completed result snapshots and files remain under the backend's configured data directory (`results.sqlite3` and `saved_results/`). Removing a conversation or uploaded file does not remove existing snapshots or exports.

Spreadsheet parsing is cached for up to three file/sheet/header combinations and invalidates when file size or modification time changes. Sorting and arithmetic run without an LLM. Chat and document answers stream visible tokens as they arrive. Vision remains dependent on local model loading and image-processing speed.

**Stop** closes the browser stream and requests cancellation. The backend checks cancellation between steps and during streamed tokens. A calculation or non-streaming vision call already in progress may finish; no claim of instant process termination is made. Cancellation state is in memory, so run the development backend with one worker.

## Demo with known answers

Upload `demo_assets/assistant_acceptance.csv`. It contains five fictional records.

| Check | Request or action | Expected result |
|---|---|---|
| Combined task | Male members aged 26-49, sort age descending, count and average age | Dev (44), Raj (26); count 2; average 35 |
| Strict boundaries | Age greater than 25 and less than 50 | Excludes ages 25 and 50 |
| No matches | Age greater than 90 | Zero matching rows |
| Text equality | City is Mumbai | Dev and Asha |
| Letter order | Sort Grade descending | F, D, C, B, A |
| Academic order | Sort Grade best first | A, B, C, D, F |
| Duplicate upload | Upload the same CSV twice | One stored file |
| Saved history | Refresh the same browser URL | Conversation and result still visible |
| Full export | Run the acceptance tests below | All 65 test rows appear in XLSX, DOCX, and PPTX |
| Document scope | Select one prepared document | Search is filtered to its document ID |
| Streaming | General conversation → Hello | Visible tokens appear before completion |
| Image reading | Select an image → describe the image | Local vision result and image source; requires Ollama |

## Automated verification

From the project root:

```bash
PYTHONPATH=backend .venv/bin/python -m pytest -q
PYTHONPATH=backend .venv/bin/python scripts/benchmark_assistant.py
```

From `frontend`:

```bash
npm run build
```

The benchmark creates temporary synthetic data, checks 10,000 rows, and prints cold/cached timings plus correctness. It does not measure Ollama inference. The tests cover combined filters, boundary conditions, sort order, numeric exports, formula handling, selected-sheet handling, duplicate uploads, document-scoped retrieval, streamed chat, full exports, and result persistence.

## Explaining the agent to judges

“The assistant selects a supported local workflow from the file and question. For a spreadsheet, it inspects the headings, compiles the request into approved filters and calculations, executes them, checks the result structure, and can prepare a file for review. Document questions retrieve local passages and attach their sources. All model requests use the configured local Ollama service.”

Describe it as a **bounded agentic prototype with deterministic planning**. It does not independently discover arbitrary tools, write unrestricted code, or prove model answers correct. Retrieved excerpts do not establish complete coverage of an entire dataset; use spreadsheet analysis for exhaustive structured calculations.
