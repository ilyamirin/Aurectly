import tempfile
import unittest

from recruiter_bot.pipeline import CandidateState
from recruiter_bot.runtime import RecruiterRuntime
from recruiter_bot.observability import metrics


class FakeKanboardClient:
    def __init__(self) -> None:
        self.comments = []
        self.columns = [
            {"id": 1, "title": CandidateState.CV_RECEIVED.value},
            {"id": 2, "title": CandidateState.BOT_INTAKE.value},
            {"id": 3, "title": CandidateState.CV_REJECTED.value},
            {"id": 4, "title": CandidateState.SCREENING_SENT.value},
            {"id": 5, "title": CandidateState.SCREENING_ANSWERED.value},
            {"id": 6, "title": CandidateState.SCREENING_REJECTED.value},
            {"id": 7, "title": CandidateState.TEST_SENT.value},
            {"id": 8, "title": CandidateState.TEST_SUBMITTED.value},
            {"id": 9, "title": CandidateState.TEST_REJECTED.value},
            {"id": 10, "title": CandidateState.FINAL_INTERVIEW.value},
            {"id": 11, "title": CandidateState.CLOSED.value},
        ]
        self.column = CandidateState.CV_RECEIVED.value
        self.task = {
            "id": 11,
            "title": "Nikita Sokolov - Go Backend Developer - High-Frequency Crypto Trading",
            "description": (
                "# Nikita Sokolov\n\n"
                "Email: nikita.sokolov@example.test\n\n"
                "Senior Go backend engineer with low latency crypto exchange feed handlers, "
                "order book reconstruction, websocket market data, Kafka, Redis, PostgreSQL, "
                "pprof, race detector, Prometheus, Linux performance tuning."
            ),
            "date_modification": "100",
            "date_moved": "100",
        }

    def _column_id(self, title: str) -> int:
        for column in self.columns:
            if column["title"] == title:
                return int(column["id"])
        raise KeyError(title)

    def get_projects(self):
        return [{"id": 7, "name": "Go Backend Developer - High-Frequency Crypto Trading"}]

    def get_columns(self, project_id):
        return self.columns

    def get_tasks(self, project_id):
        return [{**self.task, "column_id": self._column_id(self.column)}]

    def get_task(self, task_id):
        return {**self.task, "column_id": self._column_id(self.column)}

    def create_comment(self, task_id, content):
        self.comments.append({"id": len(self.comments) + 1, "task_id": task_id, "comment": content})
        return len(self.comments)

    def get_comments(self, task_id):
        return list(self.comments)

    def move_task(self, project_id, task_id, column_id):
        for column in self.columns:
            if int(column["id"]) == int(column_id):
                self.column = str(column["title"])
                next_timestamp = str(int(self.task.get("date_modification") or 0) + 1)
                self.task["date_modification"] = next_timestamp
                self.task["date_moved"] = next_timestamp
                return True
        return False


class FakeMailpitClient:
    def __init__(self) -> None:
        self.messages = []
        self.next_id = 1

    def send(self, to_address: str, subject: str, body: str, headers=None, from_address: str = "recruiter@aurecly.test") -> None:
        self.messages.append(
            {
                "ID": str(self.next_id),
                "From": {"Address": from_address},
                "To": [{"Address": to_address}],
                "Subject": subject,
                "Text": body,
                "Headers": headers or {},
            }
        )
        self.next_id += 1

    def inject_candidate_reply(self, subject: str, body: str) -> None:
        self.send("recruiter@aurecly.test", subject, body, from_address="nikita.sokolov@example.test")

    def list_messages(self):
        return list(self.messages)

    def get_message(self, message_id):
        for message in self.messages:
            if str(message["ID"]) == str(message_id):
                return message
        raise KeyError(message_id)


PASSING_ORDERBOOK_SOLUTION = """
```go.mod
module candidate/orderbook

go 1.24
```

```main.go
package main

import (
    "bufio"
    "fmt"
    "io"
    "sort"
    "strconv"
    "strings"
)

func ProcessUpdates(input io.Reader, output io.Writer) error {
    scanner := bufio.NewScanner(input)
    bids := map[float64]float64{}
    asks := map[float64]float64{}
    first := true
    fmt.Fprintln(output, "best_bid,best_ask")
    for scanner.Scan() {
        line := strings.TrimSpace(scanner.Text())
        if line == "" {
            continue
        }
        if first {
            first = false
            if strings.HasPrefix(line, "side,") {
                continue
            }
        }
        parts := strings.Split(line, ",")
        price, _ := strconv.ParseFloat(parts[1], 64)
        size, _ := strconv.ParseFloat(parts[2], 64)
        book := bids
        if parts[0] == "ask" {
            book = asks
        }
        if size == 0 {
            delete(book, price)
        } else {
            book[price] = size
        }
        fmt.Fprintf(output, "%s,%s\\n", bestBid(bids), bestAsk(asks))
    }
    return scanner.Err()
}

func bestBid(book map[float64]float64) string {
    if len(book) == 0 { return "EMPTY" }
    values := make([]float64, 0, len(book))
    for price := range book { values = append(values, price) }
    sort.Float64s(values)
    return strconv.FormatFloat(values[len(values)-1], 'f', -1, 64)
}

func bestAsk(book map[float64]float64) string {
    if len(book) == 0 { return "EMPTY" }
    values := make([]float64, 0, len(book))
    for price := range book { values = append(values, price) }
    sort.Float64s(values)
    return strconv.FormatFloat(values[0], 'f', -1, 64)
}
```
"""


class RecruiterPipelineE2ETest(unittest.TestCase):
    def test_cv_received_is_passive_until_manual_bot_intake(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            kanboard = FakeKanboardClient()
            mailpit = FakeMailpitClient()
            runtime = RecruiterRuntime(
                state_dir=tmpdir,
                kanboard=kanboard,
                mailpit=mailpit,
                assignments_dir="assignments",
                email_delivery_mode="mailpit",
                homework_evaluator=lambda body, slug, assignments_dir: {"passed": True, "score": 100, "output": "ok"},
            )

            runtime.tick_once()

            self.assertEqual(kanboard.column, CandidateState.CV_RECEIVED.value)
            self.assertEqual(mailpit.messages, [])
            self.assertEqual(kanboard.comments, [])

    def test_candidate_reaches_final_interview_from_email_replies(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            kanboard = FakeKanboardClient()
            kanboard.column = CandidateState.BOT_INTAKE.value
            mailpit = FakeMailpitClient()
            runtime = RecruiterRuntime(
                state_dir=tmpdir,
                kanboard=kanboard,
                mailpit=mailpit,
                assignments_dir="assignments",
                email_delivery_mode="mailpit",
                homework_evaluator=lambda body, slug, assignments_dir: {"passed": True, "score": 100, "output": "ok"},
            )

            runtime.tick_once()

            self.assertEqual(kanboard.column, CandidateState.SCREENING_SENT.value)
            screening_subject = mailpit.messages[-1]["Subject"]
            self.assertIn("[AUR-TASK-11]", screening_subject)

            mailpit.inject_candidate_reply(
                f"Re: {screening_subject}",
                (
                    "1. I keep the hot path allocation-free, use bounded queues, batch writes and profile with pprof.\n"
                    "2. I detect sequence gaps, pause publication, reload a fresh snapshot and replay buffered deltas.\n"
                    "3. I expose feed lag, gap count, reconnects, stale book age, publish latency and trace slow paths.\n"
                    "4. With Kafka/Redpanda I use keyed partitions, idempotent consumers and explicit replay tooling.\n"
                    "5. I have owned Go services with race detector, benchmarks, incident reviews and on-call.\n"
                ),
            )

            runtime.tick_once()

            self.assertEqual(kanboard.column, CandidateState.TEST_SENT.value)
            self.assertTrue(any("## Bot screening evaluation" in item["comment"] for item in kanboard.comments))
            assignment_subject = mailpit.messages[-1]["Subject"]
            self.assertIn("[AUR-TASK-11]", assignment_subject)

            mailpit.inject_candidate_reply(f"Re: {assignment_subject}", PASSING_ORDERBOOK_SOLUTION)

            runtime.tick_once()

            self.assertEqual(kanboard.column, CandidateState.FINAL_INTERVIEW.value)
            self.assertTrue(any("## Homework test result" in item["comment"] for item in kanboard.comments))
            self.assertTrue(any("## Final interview decision" in item["comment"] for item in kanboard.comments))

    def test_manual_return_to_bot_intake_creates_new_cv_screen_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            kanboard = FakeKanboardClient()
            kanboard.column = CandidateState.BOT_INTAKE.value
            mailpit = FakeMailpitClient()
            runtime = RecruiterRuntime(
                state_dir=tmpdir,
                kanboard=kanboard,
                mailpit=mailpit,
                assignments_dir="assignments",
                email_delivery_mode="mailpit",
                homework_evaluator=lambda body, slug, assignments_dir: {"passed": True, "score": 100, "output": "ok"},
            )

            runtime.tick_once()
            self.assertEqual(kanboard.column, CandidateState.SCREENING_SENT.value)
            self.assertEqual(len(mailpit.messages), 1)

            kanboard.move_task(7, 11, kanboard._column_id(CandidateState.BOT_INTAKE.value))
            runtime.tick_once()

            self.assertEqual(kanboard.column, CandidateState.SCREENING_SENT.value)
            self.assertEqual(len(mailpit.messages), 2)
            cv_comments = [item for item in kanboard.comments if item["comment"].startswith("## Bot CV screen")]
            delivered_comments = [item for item in kanboard.comments if item["comment"].startswith("## Email delivered")]
            self.assertEqual(len(cv_comments), 2)
            self.assertEqual(len(delivered_comments), 2)

    def test_sync_metrics_exports_durable_mail_counts_from_store_and_mailpit(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            kanboard = FakeKanboardClient()
            mailpit = FakeMailpitClient()
            runtime = RecruiterRuntime(
                state_dir=tmpdir,
                kanboard=kanboard,
                mailpit=mailpit,
                assignments_dir="assignments",
                email_delivery_mode="mailpit",
                homework_evaluator=lambda body, slug, assignments_dir: {"passed": True, "score": 100, "output": "ok"},
            )
            runtime.store.mark_message_processed("out-1", "outbound")
            runtime.store.mark_message_processed("screen-1", "screening_reply", 11)
            runtime.store.mark_message_processed("home-1", "homework_reply", 11)
            mailpit.send("candidate@example.test", "one", "body")
            mailpit.inject_candidate_reply("two", "reply")

            runtime.sync_metrics([kanboard.get_task(11)], {1: CandidateState.CV_RECEIVED.value})

            rendered = metrics.render()
            self.assertIn('aurecly_mail_processed_messages{purpose="outbound"} 1.0', rendered)
            self.assertIn('aurecly_mail_processed_messages{purpose="screening_reply"} 1.0', rendered)
            self.assertIn('aurecly_mail_processed_messages{purpose="homework_reply"} 1.0', rendered)
            self.assertIn("aurecly_mailpit_messages_total 2.0", rendered)


if __name__ == "__main__":
    unittest.main()
