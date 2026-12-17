# LitScope Setup Guide

Complete setup and run instructions for the **LitScope – Clinical Trial Literature Screener** backend and frontend.

---

## 1. Prerequisites

- **Python**: 3.11, 3.12, or 3.13
- **Node.js**: 18+ and `npm`
- **MySQL**: 8.x running locally (or a reachable MySQL server)
- **Groq API Key**: Required for LLM synthesis, Critic review, and Evidence Chat
- **Optional**:
  - NCBI PubMed email / API key (`PUBMED_EMAIL`, `PUBMED_API_KEY`)
  - LangSmith API key (`LANGSMITH_TRACING=true`, `LANGSMITH_API_KEY`)
  - Google Cloud OAuth 2.0 installed-app JSON (`gmail.send` scope only) for live Gmail delivery

---

## 2. Backend Setup

From the repository root (`Clinical-Trial-Literature-Screener/`):

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r backend\requirements.txt
Copy-Item backend\.env.example backend\.env
```

*(On macOS/Linux, activate with `source .venv/bin/activate` and copy with `cp backend/.env.example backend/.env`.)*

### Configure `backend/.env`

Edit `backend/.env` and set your local values (never commit `backend/.env` or `backend/secrets/`):

```env
APP_ENVIRONMENT=development
FRONTEND_ORIGINS=http://localhost:5500,http://127.0.0.1:5500

LLM_PROVIDER=groq
GROQ_API_KEY=your_groq_api_key_here
GROQ_MODEL=llama-3.3-70b-versatile
LLM_TIMEOUT_SECONDS=60
WORKFLOW_TIMEOUT_SECONDS=300

PUBMED_EMAIL=your_email@example.com
PUBMED_API_KEY=
PUBMED_TIMEOUT_SECONDS=20

RAG_DATASET_PATH=backend/data/synthetic_clinical_abstracts.json
RAG_INDEX_PATH=backend/data/index
RAG_EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2
RAG_TOP_K=8

LANGSMITH_TRACING=false
LANGSMITH_API_KEY=
LANGSMITH_PROJECT=litscope

GMAIL_CREDENTIALS_PATH=backend/secrets/gmail_credentials.json
GMAIL_TOKEN_PATH=backend/secrets/gmail_token.json

MYSQL_HOST=127.0.0.1
MYSQL_PORT=3306
MYSQL_DATABASE=clinical_screener
MYSQL_USER=litscope_app
MYSQL_PASSWORD=your_mysql_password_here
```

> **Note on `GROQ_MODEL`:** `llama-3.3-70b-versatile` is recommended for faster multi-pass runs. If using `qwen/qwen3.8-27b` on Groq's on-demand tier (1,000 OTPM / 7,000 ITPM), the Groq client automatically waits on `Retry-After` windows.

### Validate Configuration

```powershell
python -m backend.main --check-config
```

### Authorize Gmail OAuth (Optional, for Email Delivery)

1. Download your Google Cloud OAuth 2.0 Desktop/Installed-App client JSON to `backend/secrets/gmail_credentials.json`.
2. Run the consent flow once (requests only `https://www.googleapis.com/auth/gmail.send`):

```powershell
python -m backend.cli --gmail-auth
```

This writes the local token to `backend/secrets/gmail_token.json`.

### Start the Backend Server

```powershell
python backend\main.py
```

- API base URL: `http://127.0.0.1:8000`
- Health check: `http://127.0.0.1:8000/api/v1/health`
- Interactive OpenAPI docs: `http://127.0.0.1:8000/docs`

---

## 3. Frontend Setup

In a second terminal, from the repository root:

```powershell
Set-Location frontend
npm install
npm run dev
```

Open `http://127.0.0.1:5500` in your browser.

To create a production bundle in `frontend/dist/`:

```powershell
npm run build
```

---

## 4. Quick Verification & CLI Usage

### Run a Screening via CLI

```powershell
python -m backend.cli --question "What do the eligible synthetic trials report about metformin and cardiovascular outcomes?" --execute
```

### Full Automated Approval & Send via CLI

```powershell
python -m backend.cli --question "metformin cardiovascular outcomes" --execute --decision approve --recipient "reviewer@example.org" --send
```

### Upload Synthetic Dataset via Dashboard

1. Open `http://127.0.0.1:5500/upload`.
2. Drag and drop `backend/data/synthetic_clinical_abstracts.json` (or click **Browse files** -> **Upload abstracts**).
3. Ask questions in **Evidence chat** (`/evidence-chat`) or start a screening in **New screening** (`/new-screening`).
