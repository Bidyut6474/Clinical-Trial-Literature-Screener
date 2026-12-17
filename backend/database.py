import hashlib
import json
from contextlib import contextmanager
from datetime import date
from typing import Iterator

import pymysql

from backend.config import Settings
from backend.models import WorkflowRun


class MySQLStore:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.database = settings.mysql_database

    def _connect(self, *, use_database: bool = True) -> pymysql.connections.Connection:
        connection = pymysql.connect(
            host=self.settings.mysql_host,
            port=self.settings.mysql_port,
            user=self.settings.mysql_user,
            password=self.settings.mysql_password.get_secret_value(),
            database=self.database if use_database else None,
            charset="utf8mb4",
            autocommit=False,
            cursorclass=pymysql.cursors.DictCursor,
            connect_timeout=10,
        )
        return connection

    def initialize(self) -> None:
        try:
            with self._connect(use_database=False) as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "CREATE DATABASE IF NOT EXISTS "
                        f"`{self.database}` "
                        "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
                    )

            statements = [
                """
                CREATE TABLE IF NOT EXISTS runs (
                  run_id CHAR(36) PRIMARY KEY,
                  question TEXT NOT NULL,
                  status VARCHAR(50) NOT NOT NULL DEFAULT 'running',
                  search_date DATE,
                  recent_definition VARCHAR(100),
                  error_message TEXT,
                  payload_json MEDIUMTEXT,
                  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
                )
                """.replace("NOT NOT", "NOT"),
                """
                CREATE TABLE IF NOT EXISTS records (
                  record_id BIGINT AUTO_INCREMENT PRIMARY KEY,
                  run_id CHAR(36) NOT NULL,
                  source_type ENUM('synthetic','pubmed','live','web') NOT NULL,
                  external_id VARCHAR(64) NOT NULL,
                  title TEXT NOT NULL,
                  source_text MEDIUMTEXT,
                  url VARCHAR(1000),
                  pub_year SMALLINT,
                  UNIQUE KEY uq_record (run_id, source_type, external_id),
                  FOREIGN KEY (run_id) REFERENCES runs(run_id)
                )
                """,
                """
                CREATE TABLE IF NOT EXISTS screening_decisions (
                  record_id BIGINT PRIMARY KEY,
                  decision ENUM('include','exclude','needs_review') NOT NULL,
                  failed_rule VARCHAR(100),
                  missing_detail VARCHAR(255),
                  reason TEXT NOT NULL,
                  support_quote TEXT,
                  FOREIGN KEY (record_id) REFERENCES records(record_id)
                )
                """,
                """
                CREATE TABLE IF NOT EXISTS evidence (
                  record_id BIGINT PRIMARY KEY,
                  study_design VARCHAR(255),
                  population TEXT,
                  intervention VARCHAR(255),
                  comparator VARCHAR(255),
                  sample_size INT,
                  outcome TEXT,
                  result_text TEXT,
                  FOREIGN KEY (record_id) REFERENCES records(record_id)
                )
                """,
                """
                CREATE TABLE IF NOT EXISTS summaries (
                  summary_id BIGINT AUTO_INCREMENT PRIMARY KEY,
                  run_id CHAR(36) NOT NULL,
                  version_no INT NOT NULL,
                  subject VARCHAR(255) NOT NULL,
                  body MEDIUMTEXT NOT NULL,
                  content_hash CHAR(64) NOT NULL,
                  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                  UNIQUE KEY uq_version (run_id, version_no),
                  FOREIGN KEY (run_id) REFERENCES runs(run_id)
                )
                """,
                """
                CREATE TABLE IF NOT EXISTS critic_reviews (
                  review_id BIGINT AUTO_INCREMENT PRIMARY KEY,
                  summary_id BIGINT NOT NULL,
                  verdict ENUM('pass','revise') NOT NULL,
                  issues TEXT,
                  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                  FOREIGN KEY (summary_id) REFERENCES summaries(summary_id)
                )
                """,
                """
                CREATE TABLE IF NOT EXISTS approvals (
                  approval_id BIGINT AUTO_INCREMENT PRIMARY KEY,
                  summary_id BIGINT NOT NULL,
                  recipient VARCHAR(320),
                  decision ENUM('approved','rejected','changes_requested') NOT NULL,
                  comments TEXT,
                  decided_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                  FOREIGN KEY (summary_id) REFERENCES approvals(approval_id)
                )
                """.replace(
                    "FOREIGN KEY (summary_id) REFERENCES approvals(approval_id)",
                    "FOREIGN KEY (summary_id) REFERENCES summaries(summary_id)",
                ),
                """
                CREATE TABLE IF NOT EXISTS deliveries (
                  delivery_id BIGINT AUTO_INCREMENT PRIMARY KEY,
                  approval_id BIGINT NOT NULL,
                  idempotency_key CHAR(64) NOT NULL UNIQUE,
                  status ENUM('sending','sent','failed','uncertain') NOT NULL DEFAULT 'sending',
                  gmail_message_id VARCHAR(128),
                  attempts INT NOT NULL DEFAULT 1,
                  last_error TEXT,
                  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                  FOREIGN KEY (approval_id) REFERENCES approvals(approval_id)
                )
                """,
                """
                CREATE TABLE IF NOT EXISTS agent_events (
                  event_id BIGINT AUTO_INCREMENT PRIMARY KEY,
                  run_id CHAR(36) NOT NULL,
                  agent_name VARCHAR(50) NOT NULL,
                  tool_name VARCHAR(100),
                  status ENUM('ok','error') NOT NULL,
                  duration_ms INT,
                  retry_count INT NOT NULL DEFAULT 0,
                  tokens_used INT,
                  error_message TEXT,
                  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                  FOREIGN KEY (run_id) REFERENCES runs(run_id)
                )
                """,
            ]

            with self._connect() as connection:
                with connection.cursor() as cursor:
                    for statement in statements:
                        cursor.execute(statement)
                    cursor.execute(
                        "SHOW COLUMNS FROM runs LIKE 'payload_json'"
                    )
                    if cursor.fetchone() is None:
                        cursor.execute(
                            "ALTER TABLE runs "
                            "ADD COLUMN payload_json MEDIUMTEXT"
                        )
                    cursor.execute(
                        "ALTER TABLE approvals "
                        "MODIFY recipient VARCHAR(320) NULL"
                    )
        except pymysql.MySQLError as error:
            raise RuntimeError(
                f"Could not connect to MySQL database '{self.database}'. "
                "Check MYSQL_* credentials and ensure MySQL is running."
            ) from error

    def _run_status(self, run: WorkflowRun) -> str:
        if run.status == "completed":
            return "completed"
        if run.status in {"rejected", "failed"}:
            return run.status
        if run.status == "human_approved":
            return "approved"
        if run.status in {"approved_for_human_review", "changes_requested"}:
            return "awaiting_approval"
        return "running"

    def save_run(self, run: WorkflowRun) -> None:
        payload = run.model_dump(mode="json")
        payload_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))

        try:
            with self._connect() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        INSERT INTO runs (
                          run_id, question, status, search_date,
                          recent_definition, error_message, payload_json
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                        ON DUPLICATE KEY UPDATE
                          question=VALUES(question),
                          status=VALUES(status),
                          search_date=VALUES(search_date),
                          recent_definition=VALUES(recent_definition),
                          error_message=VALUES(error_message),
                          payload_json=VALUES(payload_json)
                        """,
                        (
                            run.run_id,
                            run.request.question,
                            self._run_status(run),
                            run.search_date.date(),
                            run.draft.recent_period if run.draft else None,
                            "\n".join(run.warnings) if run.status == "failed" else None,
                            payload_json,
                        ),
                    )

                    cursor.execute(
                        """
                        DELETE d FROM deliveries d
                        JOIN approvals a ON a.approval_id=d.apapproval_id
                        JOIN summaries s ON s.summary_id=a.summary_id
                        WHERE s.run_id=%s
                        """.replace("d.apapproval_id", "d.approval_id"),
                        (run.run_id,),
                    )
                    cursor.execute(
                        """
                        DELETE a FROM approvals a
                        JOIN summaries s ON s.summary_id=a.summary_id
                        WHERE s.run_id=%s
                        """,
                        (run.run_id,),
                    )
                    cursor.execute(
                        """
                        DELETE cr FROM critic_reviews cr
                        JOIN summaries s ON s.summary_id=cr.summary_id
                        WHERE s.run_id=%s
                        """,
                        (run.run_id,),
                    )
                    cursor.execute(
                        """
                        DELETE e FROM evidence e
                        JOIN records r ON r.record_id=e.record_id
                        WHERE r.run_id=%s
                        """,
                        (run.run_id,),
                    )
                    cursor.execute(
                        """
                        DELETE sd FROM screening_decisions sd
                        JOIN records r ON r.record_id=sd.record_id
                        WHERE r.run_id=%s
                        """,
                        (run.run_id,),
                    )
                    cursor.execute("DELETE FROM summaries WHERE run_id=%s", (run.run_id,))
                    cursor.execute("DELETE FROM records WHERE run_id=%s", (run.run_id,))
                    cursor.execute("DELETE FROM agent_events WHERE run_id=%s", (run.run_id,))

                    record_ids: dict[str, int] = {}
                    for record in run.records:
                        source_type = "pubmed" if record.source_type == "live" else "synthetic"
                        cursor.execute(
                            """
                            INSERT INTO records (
                              run_id, source_type, external_id, title,
                              source_text, url, pub_year
                            ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                            """,
                            (
                                run.run_id,
                                source_type,
                                record.source_id,
                                record.title,
                                record.source_text,
                                record.url,
                                record.publication_year,
                            ),
                        )
                        record_ids[record.source_id] = cursor.lastrowid

                    for decision in run.eligibility.decisions:
                        record_pk = record_ids.get(decision.record_id)
                        if record_pk is None:
                            continue
                        cursor.execute(
                            """
                            INSERT INTO screening_decisions (
                              record_id, decision, failed_rule,
                              missing_detail, reason, support_quote
                            ) VALUES (%s, %s, %s, %s, %s, %s)
                            """,
                            (
                                record_pk,
                                decision.status,
                                None if decision.status == "include" else decision.applied_rule,
                                decision.missing_detail,
                                decision.applied_rule,
                                decision.supporting_quote,
                            ),
                        )

                    if run.draft:
                        for row in run.draft.evidence:
                            record_pk = record_ids.get(row.record_id)
                            if record_pk is None:
                                continue
                            cursor.execute(
                                """
                                INSERT INTO evidence (
                                  record_id, study_design, population,
                                  intervention, comparator, sample_size,
                                  outcome, result_text
                                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                                """,
                                (
                                    record_pk,
                                    row.study_design,
                                    row.population,
                                    row.intervention,
                                    row.comparator,
                                    row.sample_size,
                                    row.outcome,
                                    row.findings,
                                ),
                            )

                        subject = (
                            run.review_payload.subject
                            if run.review_payload
                            else (run.request.subject or "Clinical literature review")
                        )
                        body = json.dumps(
                            run.draft.model_dump(mode="json"),
                            ensure_ascii=False,
                            separators=(",", ":"),
                        )
                        content_hash = (
                            run.review_payload.payload_hash
                            if run.review_payload
                            else hashlib.sha256(body.encode("utf-8")).hexdigest()
                        )
                        cursor.execute(
                            """
                            INSERT INTO summaries (
                              run_id, version_no, subject, body, content_hash
                            ) VALUES (%s, %s, %s, %s, %s)
                            """,
                            (
                                run.run_id,
                                run.revision_count + 1,
                                subject,
                                body,
                                content_hash,
                            ),
                        )
                        summary_id = cursor.lastrowid

                        if run.critic:
                            issues = [
                                *run.critic.issues,
                                *run.critic.unsupported_claims,
                                *run.critic.unresolved_issues,
                                *run.critic.revision_instructions,
                            ]
                            cursor.execute(
                                """
                                INSERT INTO critic_reviews (
                                  summary_id, verdict, issues
                                ) VALUES (%s, %s, %s)
                                """,
                                (
                                    summary_id,
                                    "pass" if run.critic.approved else "revise",
                                    "\n".join(dict.fromkeys(issues)) if issues else None,
                                ),
                            )

                        for approval in run.approval_records:
                            cursor.execute(
                                """
                                INSERT INTO approvals (
                                  summary_id, recipient, decision, comments
                                ) VALUES (%s, %s, %s, %s)
                                """,
                                (
                                    summary_id,
                                    approval.recipient,
                                    (
                                        "changes_requested"
                                        if approval.decision == "change_requested"
                                        else approval.decision
                                    ),
                                    approval.comments,
                                ),
                            )
                            approval_id = cursor.lastrowid

                            for delivery in run.delivery_records:
                                if delivery.approved_version_id != approval.review_version_id:
                                    continue
                                cursor.execute(
                                    """
                                    INSERT INTO deliveries (
                                      approval_id, idempotency_key, status,
                                      gmail_message_id, attempts, last_error
                                    ) VALUES (%s, %s, %s, %s, %s, %s)
                                    """,
                                    (
                                        approval_id,
                                        delivery.delivery_key,
                                        "sending"
                                        if delivery.status == "approved_pending_send"
                                        else delivery.status,
                                        delivery.message_id,
                                        delivery.attempt,
                                        delivery.error,
                                    ),
                                )

                    event_status = "error" if run.status in {"failed", "revision_required"} else "ok"
                    cursor.execute(
                        """
                        INSERT INTO agent_events (
                          run_id, agent_name, tool_name, status,
                          retry_count, error_message
                        ) VALUES (%s, %s, %s, %s, %s, %s)
                        """,
                        (
                            run.run_id,
                            "orchestrator",
                            None,
                            event_status,
                            run.revision_count,
                            "\n".join(run.warnings) if event_status == "error" else None,
                        ),
                    )
                connection.commit()
        except pymysql.MySQLError as error:
            raise RuntimeError(
                f"Could not persist screening run '{run.run_id}' to MySQL."
            ) from error

    def list_runs(self) -> list[WorkflowRun]:
        try:
            with self._connect() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT payload_json FROM runs "
                        "WHERE payload_json IS NOT NULL "
                        "ORDER BY created_at DESC"
                    )
                    rows = cursor.fetchall()
        except pymysql.MySQLError as error:
            raise RuntimeError("Could not load screening runs from MySQL.") from error

        runs: list[WorkflowRun] = []
        for row in rows:
            try:
                runs.append(
                    WorkflowRun.model_validate(json.loads(row["payload_json"]))
                )
            except (json.JSONDecodeError, ValueError):
                continue
        return runs

    def get_run(self, run_id: str) -> WorkflowRun | None:
        try:
            with self._connect() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT payload_json FROM runs WHERE run_id=%s",
                        (run_id,),
                    )
                    row = cursor.fetchone()
        except pymysql.MySQLError as error:
            raise RuntimeError("Could not load the screening run from MySQL.") from error
        if not row or not row["payload_json"]:
            return None
        try:
            return WorkflowRun.model_validate(json.loads(row["payload_json"]))
        except (json.JSONDecodeError, ValueError):
            return None

    def delete_run(self, run_id: str) -> None:
        try:
            with self._connect() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "DELETE FROM deliveries WHERE approval_id IN "
                        "(SELECT approval_id FROM approvals WHERE summary_id IN "
                        "(SELECT summary_id FROM summaries WHERE run_id=%s))",
                        (run_id,),
                    )
                    cursor.execute(
                        "DELETE FROM approvals WHERE summary_id IN "
                        "(SELECT summary_id FROM summaries WHERE run_id=%s)",
                        (run_id,),
                    )
                    cursor.execute(
                        "DELETE FROM critic_reviews WHERE summary_id IN "
                        "(SELECT summary_id FROM summaries WHERE run_id=%s)",
                        (run_id,),
                    )
                    cursor.execute("DELETE FROM summaries WHERE run_id=%s", (run_id,))
                    cursor.execute(
                        "DELETE FROM evidence WHERE record_id IN "
                        "(SELECT record_id FROM records WHERE run_id=%s)",
                        (run_id,),
                    )
                    cursor.execute(
                        "DELETE FROM screening_decisions WHERE record_id IN "
                        "(SELECT record_id FROM records WHERE run_id=%s)",
                        (run_id,),
                    )
                    cursor.execute("DELETE FROM records WHERE run_id=%s", (run_id,))
                    cursor.execute("DELETE FROM agent_events WHERE run_id=%s", (run_id,))
                    cursor.execute("DELETE FROM runs WHERE run_id=%s", (run_id,))
                connection.commit()
        except pymysql.MySQLError as error:
            raise RuntimeError(
                f"Could not delete screening run '{run_id}' from MySQL."
            ) from error
