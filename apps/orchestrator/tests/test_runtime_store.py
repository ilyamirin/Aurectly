import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from recruiter.runtime_store import RuntimeStore


class RuntimeStoreTest(unittest.TestCase):
    def test_creates_sqlite_database_and_schema(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            store = RuntimeStore(tmpdir)

            self.assertTrue((Path(tmpdir) / "aurecly_orchestrator.db").exists())
            with store.connect() as conn:
                tables = {
                    row[0]
                    for row in conn.execute(
                        "select name from sqlite_master where type = 'table'"
                    ).fetchall()
                }
                versions = [
                    row[0]
                    for row in conn.execute(
                        "select version from schema_migrations order by version"
                    ).fetchall()
                ]

        self.assertIn("runtime_state", tables)
        self.assertIn("commands", tables)
        self.assertIn("email_outbox", tables)
        self.assertIn("notification_history", tables)
        self.assertEqual(versions, [1])

    def test_imports_legacy_json_once_and_creates_backups(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            (root / "pipeline_state.json").write_text(
                json.dumps(
                    {
                        "candidates": [{"name": "Nikita"}],
                        "events": [{"type": "seed"}],
                        "notified_event_ids": ["event-1"],
                    }
                ),
                encoding="utf-8",
            )
            (root / "commands.json").write_text(
                json.dumps(
                    {
                        "commands": [
                            {
                                "id": "cmd_1",
                                "idempotency_key": "key-1",
                                "type": "screening/send",
                                "task_id": 11,
                                "target_state": "Screening sent",
                                "content_hash": "abc",
                                "payload": {"query": "Nikita"},
                                "source": "api",
                                "status": "queued",
                                "created_at": "2026-05-03T00:00:00+00:00",
                                "updated_at": "2026-05-03T00:00:00+00:00",
                                "attempts": 0,
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            (root / "email_outbox.json").write_text(
                json.dumps(
                    {
                        "items": [
                            {
                                "id": "email_000001",
                                "idempotency_key": "email-key-1",
                                "type": "screening",
                                "task_id": 11,
                                "candidate": "Nikita",
                                "to": "nikita@example.test",
                                "subject": "Subject",
                                "body": "Body",
                                "state": "queued",
                                "created_at": "2026-05-03T00:00:00+00:00",
                                "updated_at": "2026-05-03T00:00:00+00:00",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )

            RuntimeStore(tmpdir)
            RuntimeStore(tmpdir)

            with sqlite3.connect(root / "aurecly_orchestrator.db") as conn:
                state_json = conn.execute(
                    "select value_json from runtime_state where key = 'pipeline_state'"
                ).fetchone()[0]
                command_count = conn.execute("select count(*) from commands").fetchone()[0]
                email_count = conn.execute("select count(*) from email_outbox").fetchone()[0]
                notification_count = conn.execute(
                    "select count(*) from notification_history"
                ).fetchone()[0]

            imported_state = json.loads(state_json)
            self.assertEqual(imported_state["candidates"][0]["name"], "Nikita")
            self.assertNotIn("notified_event_ids", imported_state)
            self.assertEqual(command_count, 1)
            self.assertEqual(email_count, 1)
            self.assertEqual(notification_count, 1)
            self.assertTrue((root / "pipeline_state.json.migrated.bak").exists())
            self.assertTrue((root / "commands.json.migrated.bak").exists())
            self.assertTrue((root / "email_outbox.json.migrated.bak").exists())

    def test_legacy_json_is_not_reimported_after_backup_exists(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            (root / "commands.json").write_text(
                json.dumps(
                    {
                        "commands": [
                            {
                                "id": "cmd_1",
                                "idempotency_key": "key-1",
                                "type": "screening/send",
                                "task_id": 11,
                                "target_state": "Screening sent",
                                "content_hash": "abc",
                                "payload": {"query": "Nikita"},
                                "source": "api",
                                "status": "queued",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )

            store = RuntimeStore(tmpdir)
            store.clear_demo_runtime()
            RuntimeStore(tmpdir)

            self.assertEqual(RuntimeStore(tmpdir).table_counts()["commands"], 0)

    def test_clear_demo_runtime_removes_operational_tables_and_pipeline_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            (root / "pipeline_state.json").write_text(
                json.dumps({"candidates": [{"name": "Nikita"}], "notified_event_ids": ["event-1"]}),
                encoding="utf-8",
            )
            (root / "commands.json").write_text(
                json.dumps(
                    {
                        "commands": [
                            {
                                "id": "cmd_1",
                                "idempotency_key": "key-1",
                                "type": "screening/send",
                                "task_id": 11,
                                "target_state": "Screening sent",
                                "content_hash": "abc",
                                "payload": {"query": "Nikita"},
                                "source": "api",
                                "status": "queued",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            (root / "email_outbox.json").write_text(
                json.dumps(
                    {
                        "items": [
                            {
                                "id": "email_000001",
                                "idempotency_key": "email-key-1",
                                "type": "screening",
                                "task_id": 11,
                                "candidate": "Nikita",
                                "to": "nikita@example.test",
                                "subject": "Subject",
                                "body": "Body",
                                "state": "queued",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            store = RuntimeStore(tmpdir)

            store.clear_demo_runtime()

            self.assertEqual(
                store.table_counts(),
                {"runtime_state": 0, "commands": 0, "email_outbox": 0, "notification_history": 0},
            )


if __name__ == "__main__":
    unittest.main()
