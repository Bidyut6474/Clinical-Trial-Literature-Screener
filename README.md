# LitScope - Clinical Trial Literature Screener

LitScope is an AI-assisted clinical literature screening project. Its planned workflow combines live PubMed search with retrieval over a local synthetic dataset, applies explicit eligibility rules, creates cited summaries, checks them with a critic agent, and pauses for human approval before any email delivery.

## Dashboard

The `frontend/` dashboard connects to the backend REST API for screening creation,
execution, review, decisions, delivery, Evidence Chat, and synthetic dataset upload/status. Screening runs, decisions, approvals, and delivery records are persisted via `MySQLStore` (`backend/database.py`) when MySQL is configured.

Start the backend from the repository root with `python backend\main.py`. In a
second terminal, install the frontend dependency once and start Vite:

```powershell
Set-Location frontend
npm install
npm run dev
```

Open `http://127.0.0.1:5500`. The dashboard uses the API at
`http://127.0.0.1:8000`; adjust the frontend constant if the backend runs at a
different address. Run workflow execution only when you intend to use configured
PubMed, LLM, and local Qdrant integrations.

## Backend setup

### Requirements

- Python 3.11, 3.12, or 3.13
- Windows PowerShell, macOS, or Linux

### Install

From the repository root:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r backend\requirements.txt
Copy-Item backend\.env.example backend\.env
```

Use the equivalent virtual-environment activation command on macOS/Linux. Edit `backend/.env` and set `GROQ_API_KEY` to your own Groq API key. `GROQ_MODEL` is configurable; the example uses `llama-3.3-70b-versatile`. Keep real API keys, OAuth credentials, and tokens out of source control. The tracked template is `backend/.env.example`; the local `backend/.env` is ignored by Git.

### Check the initial setup

```powershell
python -m backend.main --check-config
```

This validates configuration shape without printing secret values.

Create a validated screening intake request from the CLI with:

```powershell
python -m backend.cli --question "Which recent trials studied metformin and cardiovascular outcomes?" --recipient "reviewer@example.org" --subject "Evidence review"
```

The CLI returns the run ID, normalized request, fixed demonstration scope, and bounded search configuration. This intake step does not run retrieval or the agents.

### Run the REST API scaffold

From the repository root, start the backend API with:

```powershell
python backend\main.py
```

The health endpoint is available at `http://127.0.0.1:8000/api/v1/health`, and interactive API documentation is at `http://127.0.0.1:8000/docs`. `GET /api/v1/screenings` lists the in-memory runs. `POST /api/v1/screenings` accepts a JSON request with `question` and optional `title`, `recipient`, `subject`, and `requested_search_scope`; it validates the input and returns a newly initialized run. `POST /api/v1/screenings/{run_id}/execute` runs the workflow and pauses at critic-approved human review. `GET /api/v1/screenings/{run_id}/review` returns the exact review version, recipient, subject, summary, evidence, citations, source-separated summaries, critic status, warnings, and payload hash. `PATCH /api/v1/screenings/{run_id}/review` updates recipient or subject and creates a new review version. `POST /api/v1/screenings/{run_id}/decision` accepts `approve`, `reject`, or `request_changes` with the displayed version ID and hash. A stale version is rejected. `POST /api/v1/screenings/{run_id}/send` sends only a currently approved version. The dashboard uploads JSON to `POST /api/v1/datasets/synthetic/upload`; the API validates the dataset, replaces the local Qdrant collection, and reports when it is ready to screen. `GET /api/v1/datasets/synthetic/status` reports the indexed record count. The dashboard uses Vite on port 5500, which is an allowed local CORS origin.

Use the CLI to run a screening and interactively review it:

```powershell
python -m backend.cli --question "metformin cardiovascular outcomes" --execute
```

For automation, add `--decision approve`, `--decision reject`, or
`--decision request_changes --comments "..."`. Add `--send` only when you want
the CLI to send after the same invocation records an explicit approval.
Screening runs and approval records are currently held in application memory;
restarting the API loses them. Gmail OAuth requires a downloaded installed-app
client JSON from a Google Cloud project with the Gmail API enabled at
`GMAIL_CREDENTIALS_PATH`; run `python -m backend.cli --gmail-auth` to authorize
the send-only scope and create the local token file. Both files are git-ignored;
do not paste credentials or tokens into chat or source code. No Gmail credential
is needed to run tests or screening/review.

## Planned architecture

The frontend will communicate with the backend over REST. The backend will use a simple Python orchestrator, Groq's API for the LLM, PubMed E-utilities for live search, local sentence-transformers and persistent local Qdrant for synthetic-data retrieval, LangSmith for optional traces, and Gmail API OAuth for approved delivery. Synthetic and live records will remain clearly separated. Local RAG is intentional; other external integrations use their service APIs.

See [WORKFLOW.md](WORKFLOW.md) for the user journey and [TODO.md](TODO.md) for the implementation sequence.

## Agent implementation status

The four required agent classes are in `backend/agents/`: Search / Retrieval, Eligibility, Summarizer, and Critic. Shared Pydantic contracts for requests, retrieved records, source retrieval status, eligibility decisions, evidence, critic feedback, approvals, and delivery are defined in `backend/models.py`; `backend/agents/schemas.py` re-exports the agent contracts for compatibility. Eligibility applies deterministic scope checks and returns reasons, exact missing details, and verbatim supporting quotes. The Summarizer uses included records only, emits separate live/synthetic summaries and evidence sections, enriches evidence rows with verified screening/publication metadata, and checks numeric claims against source text. The Critic reviews claims against retained source text, receives excluded and `needs_review` records only to catch accidental use, applies deterministic evidence checks, and can request a bounded revision that is reviewed again up to the configured limit. Human approval is bound to a versioned, hashed review payload; edits to recipient or subject create a new version, and stale decisions are rejected. Gmail delivery verifies the exact approval and recipient, uses only the `gmail.send` OAuth scope, records message IDs and safe error classifications, deduplicates successful sends, and blocks automatic retries after uncertain results. The Summarizer and Critic use the shared Groq JSON-output helper with Pydantic validation. Local synthetic retrieval is implemented with sentence-transformers and Qdrant. The Search / Retrieval Agent combines bounded local and live retrievers and reports source-level empty, failed, and capped outcomes. PubMed E-utilities retrieval is implemented in `backend/retrieval/pubmed.py`, with bounded retries and source citations.

The Qdrant adapter builds the local `synthetic_clinical_abstracts` collection when a dataset is uploaded or on the first search, and persists it under `RAG_INDEX_PATH` (default: `backend/data/index`). Upload replaces the active collection. If the configured sentence-transformer model is not cached, the first indexing operation downloads it.

## Dataset status

The supplied eight-record fixture is stored at `backend/data/synthetic_clinical_abstracts.json`. All records are fictional test data, not medical evidence. Keep them separate from live PubMed results and cite their `record_id`; do not present them as real studies.

## Eligibility rules

`EligibilityAgent` (`backend/agents/eligibility_agent.py`) deterministically assigns each retrieved record one of three statuses against `DemonstrationScope`:

- **Include**: Adult population with type 2 diabetes, metformin intervention, cardiovascular outcome, human randomized controlled trial, `publication_year >= publication_year_minimum` (default `2015`, and `<= publication_year_maximum` if set), and total sample size `> minimum_total_sample_size_exclusive` (default `50`).
- **Exclude**: Animal/non-human study, non-randomized study, published outside the configured year range, sample size `<= 50`, or out-of-scope population/intervention/outcome.
- **Needs Review**: A required criterion (such as total sample size or randomization) is missing/unclear and no definite exclusion applies. `Needs Review` records are excluded from synthesis.

## Design rationale & alternative architecture

- **Design rationale**: Keeping `EligibilityAgent` deterministic ensures 100% reproducible, auditable screening decisions, while `SummarizerAgent` and `CriticAgent` use structured Groq JSON outputs verified by verbatim-quote, numeric-subset, and overclaim checks. Human approval is bound to a canonical SHA-256 `payload_hash` and `version_id` so any post-approval edit invalidates prior approval, and `GmailDeliveryTool` uses a `delivery_key` lock with `gmail.send`-only OAuth to prevent duplicate or unauthorized sends.
- **Alternative architecture considered**: LangGraph state-machine orchestration paired with a hosted Qdrant Cloud vector database and an external embedding API. We chose a lightweight Python `WorkflowOrchestrator` + local persistent Qdrant + `sentence-transformers/all-MiniLM-L6-v2` to keep synthetic test data strictly local, avoid paid vector-DB dependencies, and keep every hash check and retry deterministic and unit-testable.

## Investigated failure & post-testing improvement

- **Investigated failure**: During live Example 1 testing against Groq `qwen/qwen3.8-27b`, `SYN002`'s own abstract (`"...do not establish the cause of the difference"`) false-triggered `_OVERCLAIM_PATTERN` (`causes?`) on verbatim findings, and the model's 7,000 ITPM / 1,000 OTPM on-demand limits caused 413/429 failures during multi-study Critic/Summarizer passes.
- **Post-testing improvement**: Refined `_OVERCLAIM_PATTERN` (`causes` instead of `causes?`) and skipped overclaim checks on verbatim-verified `row.findings`, compacted `CriticAgent`'s `screened_records` payload, added a targeted missing-row retry in `SummarizerAgent`, set `CriticAgent` `max_tokens=400`, and enabled `max_retries=4` on the Groq client—resulting in a clean `200 OK` (`approved_for_human_review`) live run for Example 1 (`SYN001`, `SYN002`, `SYN008`).

## Current limitations

- Gmail OAuth must be configured locally (`backend/secrets/gmail_credentials.json` and `python -m backend.cli --gmail-auth`) before sending approved emails; delivery errors and uncertain outcomes are surfaced in run details and fail closed without automatic resend.
- Optional LangSmith tracing requires `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY`; otherwise per-stage metrics are recorded on `WorkflowRun.agent_executions` and `backend/logs/litscope.log`.
- LitScope is a research literature screening prototype and does not provide clinical diagnosis or medical treatment recommendations.

## Evaluation & documentation

- Setup guide: [SETUP_GUIDE.md](SETUP_GUIDE.md)
- Evaluation table & scenarios: [evaluation/evaluation_table.md](evaluation/evaluation_table.md)
- Verified sample cited output: [evaluation/sample_cited_output.md](evaluation/sample_cited_output.md)
- Redacted log trace: [evaluation/traces/sample_redacted_trace.log](evaluation/traces/sample_redacted_trace.log)
- Full PDF & DOCX documentation suite: `Docs/`

## Disclosure of AI coding assistance

Portions of the LitScope codebase, UI refinements, automated test suites, and technical documentation were developed with AI coding assistance (Antigravity / Gemini) under human review, specification, and verification.

