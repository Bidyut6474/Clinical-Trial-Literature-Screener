# Phase 5 Evaluation Evidence

The repository-backed results below come from the local test suite run on
2026-12-17. "Live" means a PubMed client using `httpx` mock transport unless
explicitly identified as a real network run. Real PubMed/Gmail demonstrations
remain pending when credentials or external account access are unavailable.

| Scenario | Expected behavior | Actual repository result | Lesson learned |
| --- | --- | --- | --- |
| Normal synthetic run | Retrieve synthetic evidence, screen, synthesize, critic-approve, and create human-review payload. | Local test `test_normal_synthetic_run_reaches_human_review` passed; run reached `approved_for_human_review`. | Synthetic RAG and orchestrator smoke coverage are effective without external credentials. |
| Normal live PubMed run (mock transport) | PubMed records are returned and the mocked-live run reaches human review. | Local test `test_normal_live_pubmed_run_reaches_human_review` passed; live record `PMID:123` reached human review. | Mock transport validates orchestration, parsing, and source routing without external network dependence. |
| Real live PubMed run | Perform a real NCBI search and inspect its trace/evidence. | Not captured; pending external network/account and credentials as applicable. | Do not label mock transport as a real-live demonstration. |
| Ambiguous or weak draft | Ambiguous input remains inspectable; weak critic output enters revision or revision-limit handling. | Ambiguous-question test passed. Critic revision tests passed for weak drafts and revision limits. | Keep ambiguity visible rather than silently rewriting intent; preserve critic instructions across revisions. |
| No PubMed/RAG results | Workflow reports empty sources without inventing evidence. | `test_orchestrator_returns_disclosed_empty_retrieval_result` passed; run reached `retrieval_complete` with warnings. | Empty-result disclosure is a required branch, not merely an error fallback. |
| Temporary API failure, then retry success | Transient failure retries within bounds and succeeds. | PubMed transient transport/status retry tests passed. | Retry behavior should remain bounded and separately visible from permanent failures. |
| Persistent API failure | Failure at/beyond retry limit is surfaced and does not look successful. | Persistent PubMed failure test passed and sanitized request details. | Error types and retry limits need traceable metadata; secrets must not enter errors. |
| Human approval | Approval is bound to the exact payload and is not sent without explicit delivery action. | Approval tests passed; payload hash/version and approval state were recorded. Gmail tests permitted exactly one send after approval. | Approval and delivery state must remain separate and tied to a payload identity. |
| Human rejection | Rejection records state and creates no send evidence. | Rejection test passed; Gmail tool rejects unapproved/rejected runs and performs no send. | Explicitly test the absence of send calls, not only rejection status. |
| Gmail success (mock) | Approved payload is sent once and Gmail message ID is stored. | Mock Gmail success, concurrency, and retry tests passed. | Idempotency/delivery-key checks are necessary to protect against duplicate sends. |
| Gmail uncertainty (mock) | Ambiguous result is stored and never retried automatically. | Mock uncertain-result test passed; result was uncertain and no resend occurred. | Uncertain sends must fail closed for automatic retries and require manual/operational handling. |

## Evidence limitations

- Mocked live PubMed and mock Gmail runs are test evidence, not demonstrations
  against external services.
- Trace exports are not present under `evaluation/traces/` yet.
- UI/API screenshots are not present under `evaluation/screenshots/` yet.
- Real Gmail delivery and real live PubMed evidence require explicit external
  execution and must be added only after secret-safe review.

## Local test command

```text
.venv\Scripts\python.exe -m pytest
backend/tests/test_orchestrator.py backend/tests/test_workflow.py
backend/tests/test_pubmed.py backend/tests/test_approval.py
backend/tests/test_gmail.py -q
```

Result: 33 passed in 3.53s.
