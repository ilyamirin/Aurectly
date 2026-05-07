import json
import tempfile
import unittest

from aurecly_recruiter_tools.observability import metrics
from aurecly_recruiter_tools.pipeline import CandidateState
from aurecly_recruiter_tools.runtime import RecruiterRuntime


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

    def send(self, to_address: str, subject: str, body: str, headers=None, from_address: str = "recruiter@aurecly.test", attachments=None) -> None:
        self.messages.append(
            {
                "ID": str(self.next_id),
                "From": {"Address": from_address},
                "To": [{"Address": to_address}],
                "Subject": subject,
                "Text": body,
                "Headers": headers or {},
                "Attachments": attachments or [],
            }
        )
        self.next_id += 1

    def inject_candidate_reply(self, subject: str, body: str) -> None:
        self.send("recruiter@aurecly.test", subject, body, from_address="nikita.sokolov@example.test")

    def replace_last_candidate_reply(self, subject: str, body: str) -> None:
        self.messages[-1] = {
            **self.messages[-1],
            "From": {"Address": "nikita.sokolov@example.test"},
            "To": [{"Address": "recruiter@aurecly.test"}],
            "Subject": subject,
            "Text": body,
            "Headers": {},
        }

    def list_messages(self):
        return list(self.messages)

    def get_message(self, message_id):
        for message in self.messages:
            if str(message["ID"]) == str(message_id):
                return message
        raise KeyError(message_id)


class FakeCalendarClient:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.events = []

    def schedule_final_interview(self, task_id: int, candidate_name: str, candidate_email: str, vacancy_title: str, run_id: str = ""):
        if self.fail:
            raise RuntimeError("calendar unavailable")
        from aurecly_recruiter_tools.calendar import InterviewSlot

        uid = f"aurecly-final-interview-task-{task_id}"
        if run_id:
            from aurecly_recruiter_tools.calendar import final_interview_uid

            uid = final_interview_uid(task_id, run_id)
        slot = InterviewSlot(
            scheduled=True,
            starts_at="2026-05-05T10:00:00Z",
            ends_at="2026-05-05T11:00:00Z",
            calendar_uid=uid,
            ics_body=f"BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:{uid}\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n",
        )
        self.events.append(
            {
                "task_id": task_id,
                "candidate_name": candidate_name,
                "candidate_email": candidate_email,
                "vacancy_title": vacancy_title,
                "slot": slot,
            }
        )
        return slot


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


def cv_artifact(decision: str = "advance") -> dict:
    return {
        "decision": decision,
        "score": 88,
        "positive_signals": ["go", "market data", "pprof"],
        "risks": ["needs exchange-specific screening"],
        "missing_signals": [],
        "questions": [
            {"source": "vacancy", "question": "How would you keep a Go market-data service low-latency under bursty exchange traffic?"},
            {"source": "vacancy", "question": "How would you detect and recover from gaps in a WebSocket order-book feed?"},
            {"source": "cv", "question": "Your CV mentions pprof. Give an example of a production performance issue you diagnosed."},
            {"source": "cv", "question": "Which delivery guarantees did your Kafka/Redpanda consumers rely on?"},
            {"source": "vacancy", "question": "Which metrics would you expose for trading risk controls?"},
        ],
        "kanboard_comment": "Strong Go market-data profile. Proceed to screening.",
        "email_subject": "Screening questions for Go Backend Developer - High-Frequency Crypto Trading",
        "email_body": "Hi Nikita,\n\nPlease answer the five screening questions from the Kanboard comment.\n\nBest regards,\nAurecly Recruiting",
    }


def screening_artifact(assignment_slug: str = "orderbook-best-bid-ask") -> dict:
    title = "Order Book Best Bid/Ask Aggregator" if assignment_slug == "orderbook-best-bid-ask" else "Cross-Exchange Spread Detector"
    return {
        "parsed": {
            "is_candidate_reply": True,
            "answers": [
                {"question_index": 1, "answer": "I keep hot paths allocation-light, use bounded queues, profile with pprof.", "confidence": 0.95},
                {"question_index": 2, "answer": "I detect sequence gaps, resync snapshots and replay buffered deltas.", "confidence": 0.95},
                {"question_index": 3, "answer": "I expose latency, lag, reconnects, stale book age and traces.", "confidence": 0.95},
                {"question_index": 4, "answer": "I use keyed partitions, idempotent consumers and explicit replay.", "confidence": 0.95},
                {"question_index": 5, "answer": "I use SLO dashboards, race detector and benchmark regressions.", "confidence": 0.95},
            ],
            "missing_questions": [],
            "ambiguities": [],
            "red_flags": [],
        },
        "evaluation": {
            "decision": "advance",
            "score": 92,
            "rationale": "Answers are specific, operational and match the role.",
            "red_flags": [],
        },
        "assignment": {
            "slug": assignment_slug,
            "title": title,
            "summary": "Implement the selected Go CLI.",
            "rationale": "Matches the candidate's market-data background.",
        },
    }


def homework_artifact(passed_recommendation: bool = True, score: int = 95) -> dict:
    return {
        "score": score,
        "passed_recommendation": passed_recommendation,
        "rationale": "Tests passed and the solution is straightforward.",
        "strengths": ["clear implementation"],
        "risks": [],
    }


class RecruiterPipelineE2ETest(unittest.TestCase):
    def test_cv_received_is_passive_until_manual_bot_intake(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            runtime = RecruiterRuntime(tmpdir, FakeKanboardClient(), FakeMailpitClient(), assignments_dir="assignments")

            action = runtime.next_action()

            self.assertEqual(action, {"action": "none"})

    def test_candidate_reaches_final_interview_from_bot_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            kanboard = FakeKanboardClient()
            kanboard.column = CandidateState.BOT_INTAKE.value
            mailpit = FakeMailpitClient()
            calendar = FakeCalendarClient()
            runtime = RecruiterRuntime(
                tmpdir,
                kanboard,
                mailpit,
                calendar=calendar,
                assignments_dir="assignments",
                email_delivery_mode="mailpit",
                homework_evaluator=lambda body, slug, assignments_dir: {"passed": True, "score": 100, "output": "ok"},
            )

            action = runtime.next_action()
            self.assertEqual(action["action"], "cv_screen")
            runtime.apply_artifact(action["request_id"], json.dumps(cv_artifact()))

            self.assertEqual(kanboard.column, CandidateState.SCREENING_SENT.value)
            screening_subject = mailpit.messages[-1]["Subject"]
            self.assertIn("[AUR-TASK-11]", screening_subject)

            mailpit.inject_candidate_reply(f"Re: {screening_subject}", "strong answers")
            action = runtime.next_action()
            self.assertEqual(action["action"], "screening_reply")
            runtime.apply_artifact(action["request_id"], json.dumps(screening_artifact()))

            self.assertEqual(kanboard.column, CandidateState.TEST_SENT.value)
            assignment_subject = mailpit.messages[-1]["Subject"]
            self.assertIn("[AUR-TASK-11]", assignment_subject)

            mailpit.inject_candidate_reply(f"Re: {assignment_subject}", PASSING_ORDERBOOK_SOLUTION)
            action = runtime.next_action()
            self.assertEqual(action["action"], "homework_reply")
            result = runtime.apply_artifact(action["request_id"], json.dumps(homework_artifact()))

            self.assertEqual(kanboard.column, CandidateState.FINAL_INTERVIEW.value)
            self.assertTrue(result["interview"]["scheduled"])
            self.assertEqual(result["interview"]["starts_at"], "2026-05-05T10:00:00Z")
            self.assertEqual(len(calendar.events), 1)
            self.assertIn("Final interview", mailpit.messages[-1]["Subject"])
            self.assertIn("2026-05-05T10:00:00Z", mailpit.messages[-1]["Text"])
            self.assertEqual(mailpit.messages[-1]["Attachments"][0].filename, "final-interview-task-11.ics")
            self.assertEqual(mailpit.messages[-1]["Attachments"][0].content_type, "text/calendar")
            self.assertIn("BEGIN:VCALENDAR", mailpit.messages[-1]["Attachments"][0].content)
            self.assertTrue(any("## Homework test result" in item["comment"] for item in kanboard.comments))
            self.assertTrue(any("## Final interview decision" in item["comment"] for item in kanboard.comments))
            self.assertTrue(any("## Final interview scheduled" in item["comment"] for item in kanboard.comments))
            mail_count = len(mailpit.messages)
            event_count = len(calendar.events)

            duplicate = runtime.apply_artifact(action["request_id"], json.dumps(homework_artifact()))

            self.assertFalse(duplicate["applied"])
            self.assertEqual(len(mailpit.messages), mail_count)
            self.assertEqual(len(calendar.events), event_count)

    def test_final_interview_calendar_event_is_created_when_email_delivery_is_off(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            kanboard = FakeKanboardClient()
            kanboard.column = CandidateState.TEST_SENT.value
            kanboard.create_comment(11, "## Coding assignment sent\n\nAssignment: orderbook-best-bid-ask\n\nSubject: Test assignment [AUR-TASK-11]")
            mailpit = FakeMailpitClient()
            calendar = FakeCalendarClient()
            runtime = RecruiterRuntime(
                tmpdir,
                kanboard,
                mailpit,
                calendar=calendar,
                assignments_dir="assignments",
                email_delivery_mode="off",
                homework_evaluator=lambda body, slug, assignments_dir: {"passed": True, "score": 100, "output": "ok"},
            )
            mailpit.inject_candidate_reply("Re: Test assignment [AUR-TASK-11]", PASSING_ORDERBOOK_SOLUTION)

            action = runtime.next_action()
            result = runtime.apply_artifact(action["request_id"], json.dumps(homework_artifact()))

            self.assertEqual(kanboard.column, CandidateState.FINAL_INTERVIEW.value)
            self.assertTrue(result["interview"]["scheduled"])
            self.assertFalse(result["interview"]["email_sent"])
            self.assertEqual(len(calendar.events), 1)
            self.assertEqual(len(mailpit.messages), 1)
            self.assertTrue(any("Email delivery: suppressed" in item["comment"] for item in kanboard.comments))

    def test_calendar_failure_keeps_passed_homework_in_test_submitted_for_manual_scheduling(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            kanboard = FakeKanboardClient()
            kanboard.column = CandidateState.TEST_SENT.value
            kanboard.create_comment(11, "## Coding assignment sent\n\nAssignment: orderbook-best-bid-ask\n\nSubject: Test assignment [AUR-TASK-11]")
            mailpit = FakeMailpitClient()
            runtime = RecruiterRuntime(
                tmpdir,
                kanboard,
                mailpit,
                calendar=FakeCalendarClient(fail=True),
                assignments_dir="assignments",
                email_delivery_mode="mailpit",
                homework_evaluator=lambda body, slug, assignments_dir: {"passed": True, "score": 100, "output": "ok"},
            )
            mailpit.inject_candidate_reply("Re: Test assignment [AUR-TASK-11]", PASSING_ORDERBOOK_SOLUTION)

            action = runtime.next_action()
            result = runtime.apply_artifact(action["request_id"], json.dumps(homework_artifact()))

            self.assertEqual(kanboard.column, CandidateState.TEST_SUBMITTED.value)
            self.assertTrue(result["interview"]["scheduling_failed"])
            self.assertTrue(any("## Final interview scheduling failed" in item["comment"] for item in kanboard.comments))

    def test_manual_return_to_bot_intake_creates_new_cv_screen_action(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            kanboard = FakeKanboardClient()
            kanboard.column = CandidateState.BOT_INTAKE.value
            runtime = RecruiterRuntime(tmpdir, kanboard, FakeMailpitClient(), assignments_dir="assignments")

            first = runtime.next_action()
            runtime.apply_artifact(first["request_id"], json.dumps(cv_artifact()))
            kanboard.move_task(7, 11, kanboard._column_id(CandidateState.BOT_INTAKE.value))
            second = runtime.next_action()

            self.assertEqual(second["action"], "cv_screen")
            self.assertNotEqual(first["request_id"], second["request_id"])

    def test_reprocessed_screening_reply_ignores_historical_markers_but_deduplicates_same_request(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            kanboard = FakeKanboardClient()
            kanboard.column = CandidateState.SCREENING_SENT.value
            kanboard.create_comment(11, "## Candidate screening answers\n\n1. Old answer from a previous run")
            kanboard.create_comment(
                11,
                "## Bot screening evaluation\n\nDecision: advance\n\nScore: **91/100**\n\nRationale: Old evaluation",
            )
            kanboard.create_comment(
                11,
                "## Coding assignment sent\n\n"
                "Assignment: orderbook-best-bid-ask\n\n"
                "Subject: Test assignment for Go Backend Developer - High-Frequency Crypto Trading [AUR-TASK-11]",
            )
            mailpit = FakeMailpitClient()
            runtime = RecruiterRuntime(tmpdir, kanboard, mailpit, assignments_dir="assignments", email_delivery_mode="mailpit")
            old_assignment_subject = "Test assignment for Go Backend Developer - High-Frequency Crypto Trading [AUR-TASK-11]"
            self.assertTrue(runtime.store.claim_key(f"email:assignment:11:{old_assignment_subject}"))
            mailpit.inject_candidate_reply("Re: Screening questions [AUR-TASK-11]", "fresh screening answers")

            action = runtime.next_action()
            self.assertEqual(action["action"], "screening_reply")
            result = runtime.apply_artifact(action["request_id"], json.dumps(screening_artifact()))

            self.assertTrue(result["applied"])
            self.assertEqual(kanboard.column, CandidateState.TEST_SENT.value)
            self.assertEqual(len(mailpit.messages), 2)
            self.assertEqual(mailpit.messages[-1]["Headers"]["X-Aurecly-Email-Type"], "assignment")
            answer_comments = [item["comment"] for item in kanboard.comments if item["comment"].startswith("## Candidate screening answers")]
            evaluation_comments = [item["comment"] for item in kanboard.comments if item["comment"].startswith("## Bot screening evaluation")]
            assignment_comments = [item["comment"] for item in kanboard.comments if item["comment"].startswith("## Coding assignment sent")]
            self.assertEqual(len(answer_comments), 2)
            self.assertEqual(len(evaluation_comments), 2)
            self.assertEqual(len(assignment_comments), 2)
            for comment in (answer_comments[-1], evaluation_comments[-1], assignment_comments[-1]):
                self.assertIn(f"Request: {action['request_id']}", comment)
                self.assertIn(f"Message: {action['message_id']}", comment)

            comment_count = len(kanboard.comments)
            mail_count = len(mailpit.messages)
            duplicate = runtime.apply_artifact(action["request_id"], json.dumps(screening_artifact()))

            self.assertFalse(duplicate["applied"])
            self.assertEqual(len(kanboard.comments), comment_count)
            self.assertEqual(len(mailpit.messages), mail_count)

    def test_reprocessed_homework_reply_ignores_historical_markers_but_deduplicates_same_request(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            kanboard = FakeKanboardClient()
            kanboard.column = CandidateState.TEST_SENT.value
            kanboard.create_comment(
                11,
                "## Coding assignment sent\n\n"
                "Request: screening_reply:11:old-message:oldhash\n\n"
                "Message: old-message\n\n"
                "Assignment: cross-exchange-spread\n\n"
                "Subject: Test assignment for Go Backend Developer - High-Frequency Crypto Trading [AUR-TASK-11]",
            )
            kanboard.create_comment(11, "## Homework submission received\n\nSource: inbound email")
            kanboard.create_comment(
                11,
                "## Homework test result\n\nAssignment: orderbook-best-bid-ask\n\nPassed: True\n\nScore: **94/100**",
            )
            kanboard.create_comment(
                11,
                "## Final interview decision\n\nHomework passed. Final interview calendar event created and candidate notification handled.",
            )
            kanboard.create_comment(
                11,
                "## Final interview scheduled\n\n"
                "Slot: 2026-05-01T10:00:00Z - 2026-05-01T11:00:00Z UTC\n\n"
                "Assignment: orderbook-best-bid-ask",
            )
            mailpit = FakeMailpitClient()
            calendar = FakeCalendarClient()
            runtime = RecruiterRuntime(
                tmpdir,
                kanboard,
                mailpit,
                calendar=calendar,
                assignments_dir="assignments",
                email_delivery_mode="mailpit",
                homework_evaluator=lambda body, slug, assignments_dir: {"passed": True, "score": 100, "output": f"slug={slug}"},
            )
            old_final_subject = "Final interview for Go Backend Developer - High-Frequency Crypto Trading [AUR-TASK-11]"
            self.assertTrue(runtime.store.claim_key(f"email:final_interview:11:aurecly-final-interview-task-11:{old_final_subject}"))
            mailpit.inject_candidate_reply(
                "Re: Test assignment for Go Backend Developer - High-Frequency Crypto Trading [AUR-TASK-11]",
                PASSING_ORDERBOOK_SOLUTION,
            )

            action = runtime.next_action()
            self.assertEqual(action["action"], "homework_reply")
            self.assertEqual(action["assignment"]["slug"], "cross-exchange-spread")
            result = runtime.apply_artifact(action["request_id"], json.dumps(homework_artifact()))

            self.assertTrue(result["applied"])
            self.assertEqual(kanboard.column, CandidateState.FINAL_INTERVIEW.value)
            self.assertEqual(len(calendar.events), 1)
            self.assertEqual(len(mailpit.messages), 2)
            self.assertEqual(mailpit.messages[-1]["Headers"]["X-Aurecly-Email-Type"], "final_interview")
            submission_comments = [item["comment"] for item in kanboard.comments if item["comment"].startswith("## Homework submission received")]
            result_comments = [item["comment"] for item in kanboard.comments if item["comment"].startswith("## Homework test result")]
            decision_comments = [item["comment"] for item in kanboard.comments if item["comment"].startswith("## Final interview decision")]
            scheduled_comments = [item["comment"] for item in kanboard.comments if item["comment"].startswith("## Final interview scheduled")]
            self.assertEqual(len(submission_comments), 2)
            self.assertEqual(len(result_comments), 2)
            self.assertEqual(len(decision_comments), 2)
            self.assertEqual(len(scheduled_comments), 2)
            for comment in (submission_comments[-1], result_comments[-1], decision_comments[-1], scheduled_comments[-1]):
                self.assertIn(f"Request: {action['request_id']}", comment)
                self.assertIn(f"Message: {action['message_id']}", comment)

            comment_count = len(kanboard.comments)
            mail_count = len(mailpit.messages)
            event_count = len(calendar.events)
            duplicate = runtime.apply_artifact(action["request_id"], json.dumps(homework_artifact()))

            self.assertFalse(duplicate["applied"])
            self.assertEqual(len(kanboard.comments), comment_count)
            self.assertEqual(len(mailpit.messages), mail_count)
            self.assertEqual(len(calendar.events), event_count)

    def test_homework_request_id_includes_latest_assignment_run_identity(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            kanboard = FakeKanboardClient()
            kanboard.column = CandidateState.TEST_SENT.value
            mailpit = FakeMailpitClient()
            runtime = RecruiterRuntime(
                tmpdir,
                kanboard,
                mailpit,
                assignments_dir="assignments",
                homework_evaluator=lambda body, slug, assignments_dir: {"passed": True, "score": 100, "output": "ok"},
            )
            reply_subject = "Re: Test assignment for Go Backend Developer - High-Frequency Crypto Trading [AUR-TASK-11]"
            kanboard.create_comment(
                11,
                "## Coding assignment sent\n\n"
                "Request: screening_reply:11:first-message:firsthash\n\n"
                "Message: first-message\n\n"
                "Assignment: orderbook-best-bid-ask\n\n"
                "Subject: Test assignment for Go Backend Developer - High-Frequency Crypto Trading [AUR-TASK-11]",
            )
            mailpit.inject_candidate_reply(reply_subject, PASSING_ORDERBOOK_SOLUTION)

            first = runtime.next_action()
            self.assertEqual(first["action"], "homework_reply")

            kanboard.create_comment(
                11,
                "## Coding assignment sent\n\n"
                "Request: screening_reply:11:second-message:secondhash\n\n"
                "Message: second-message\n\n"
                "Assignment: cross-exchange-spread\n\n"
                "Subject: Test assignment for Go Backend Developer - High-Frequency Crypto Trading [AUR-TASK-11]",
            )
            mailpit.replace_last_candidate_reply(reply_subject, PASSING_ORDERBOOK_SOLUTION)

            second = runtime.next_action()

            self.assertEqual(second["action"], "homework_reply")
            self.assertEqual(first["message_id"], second["message_id"])
            self.assertEqual(first["email"]["body"], second["email"]["body"])
            self.assertNotEqual(first["request_id"], second["request_id"])
            self.assertIn("orderbook-best-bid-ask", first["request_id"])
            self.assertIn("cross-exchange-spread", second["request_id"])

    def test_homework_uses_assignment_recorded_in_kanboard_comment(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            kanboard = FakeKanboardClient()
            kanboard.column = CandidateState.TEST_SENT.value
            kanboard.create_comment(11, "## Coding assignment sent\n\nAssignment: cross-exchange-spread\n\nSubject: Test assignment [AUR-TASK-11]")
            mailpit = FakeMailpitClient()
            slugs = []
            runtime = RecruiterRuntime(
                tmpdir,
                kanboard,
                mailpit,
                assignments_dir="assignments",
                homework_evaluator=lambda body, slug, assignments_dir: slugs.append(slug) or {"passed": True, "score": 100, "output": "ok"},
            )
            mailpit.inject_candidate_reply("Re: Test assignment [AUR-TASK-11]", PASSING_ORDERBOOK_SOLUTION)

            action = runtime.next_action()

            self.assertEqual(slugs, ["cross-exchange-spread"])
            self.assertEqual(action["assignment"]["slug"], "cross-exchange-spread")

    def test_screening_reply_context_omits_large_raw_task_payloads_but_keeps_reply_body(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            huge_cv = "CV-EXCERPT-START\n" + ("market-data low-latency details " * 5000) + "\nCV-TAIL-SHOULD-NOT-LEAK"
            huge_raw_payload = "RAW-TASK-BLOB-" + ("kanboard raw payload " * 5000)
            long_reply_body = "candidate answer\n" + ("full answer line\n" * 4000)
            kanboard = FakeKanboardClient()
            kanboard.column = CandidateState.SCREENING_SENT.value
            kanboard.task["description"] = f"# Nikita Sokolov\n\nEmail: nikita.sokolov@example.test\n\n{huge_cv}"
            kanboard.task["raw_cv_payload"] = huge_raw_payload
            kanboard.create_comment(
                11,
                "## Bot CV screen\n\nRun: 100:abc\n\n## Screening questions\n\n"
                "1. [vacancy] How do you keep Go services low latency?\n"
                "2. [cv] What did you diagnose with pprof?",
            )
            mailpit = FakeMailpitClient()
            runtime = RecruiterRuntime(tmpdir, kanboard, mailpit, assignments_dir="assignments")
            mailpit.inject_candidate_reply("Re: Screening questions [AUR-TASK-11]", long_reply_body)

            action = runtime.next_action()

            self.assertEqual(action["action"], "screening_reply")
            self.assertEqual(action["candidate"]["candidate"]["name"], "Nikita Sokolov")
            self.assertEqual(action["candidate"]["candidate"]["email"], "nikita.sokolov@example.test")
            self.assertIn("cv_excerpt", action["candidate"]["candidate"])
            cv_excerpt = action["candidate"]["candidate"]["cv_excerpt"]
            self.assertIn("CV-EXCERPT-START", cv_excerpt)
            self.assertLessEqual(len(cv_excerpt), 1200)
            self.assertNotIn("CV-TAIL-SHOULD-NOT-LEAK", cv_excerpt)
            self.assertEqual(
                action["candidate"]["task"],
                {
                    "id": 11,
                    "title": "Nikita Sokolov - Go Backend Developer - High-Frequency Crypto Trading",
                    "column": CandidateState.SCREENING_SENT.value,
                },
            )
            self.assertEqual(action["candidate"]["vacancy"]["title"], "Go Backend Developer - High-Frequency Crypto Trading")
            self.assertIn("Go", action["candidate"]["vacancy"]["stack"])
            self.assertEqual(action["message_id"], "1")
            self.assertTrue(action["request_id"].startswith("screening_reply:11:1:"))
            self.assertEqual(action["email"]["subject"], "Re: Screening questions [AUR-TASK-11]")
            self.assertEqual(action["email"]["body"], long_reply_body)
            self.assertEqual(len(action["questions"]), 2)
            self.assertIn("assignments", action)
            self.assertEqual(action["schema"], "screening_reply_v1")
            self.assertLess(len(json.dumps(action["candidate"])), 2000)
            serialized_action = json.dumps(action)
            self.assertNotIn("cv_text", serialized_action)
            self.assertNotIn("description", serialized_action)
            self.assertNotIn("CV-TAIL-SHOULD-NOT-LEAK", serialized_action)
            self.assertNotIn("RAW-TASK-BLOB-", serialized_action)

    def test_failed_go_tests_cannot_be_overridden_by_positive_bot_review(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            kanboard = FakeKanboardClient()
            kanboard.column = CandidateState.TEST_SENT.value
            kanboard.create_comment(11, "## Coding assignment sent\n\nAssignment: orderbook-best-bid-ask\n\nSubject: Test assignment [AUR-TASK-11]")
            mailpit = FakeMailpitClient()
            runtime = RecruiterRuntime(
                tmpdir,
                kanboard,
                mailpit,
                assignments_dir="assignments",
                homework_evaluator=lambda body, slug, assignments_dir: {"passed": False, "score": 40, "output": "compile failed"},
            )
            mailpit.inject_candidate_reply("Re: Test assignment [AUR-TASK-11]", "broken solution")

            action = runtime.next_action()
            runtime.apply_artifact(action["request_id"], json.dumps(homework_artifact(passed_recommendation=True, score=100)))

            self.assertEqual(kanboard.column, CandidateState.TEST_REJECTED.value)
            self.assertTrue(any("Score: **0/100**" in item["comment"] for item in kanboard.comments))

    def test_invalid_artifact_creates_manual_review_comment(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            kanboard = FakeKanboardClient()
            kanboard.column = CandidateState.BOT_INTAKE.value
            runtime = RecruiterRuntime(tmpdir, kanboard, FakeMailpitClient(), assignments_dir="assignments")

            action = runtime.next_action()
            result = runtime.apply_artifact(action["request_id"], "not json")

            self.assertFalse(result["applied"])
            self.assertEqual(result["reason"], "artifact validation failed")
            self.assertTrue(any("## Bot manual review required" in item["comment"] for item in kanboard.comments))

            retry = runtime.next_action()

            self.assertEqual(retry["action"], "cv_screen")
            self.assertEqual(retry["request_id"], action["request_id"])

    def test_sync_metrics_exports_durable_mail_counts_from_store_and_mailpit(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            kanboard = FakeKanboardClient()
            mailpit = FakeMailpitClient()
            runtime = RecruiterRuntime(tmpdir, kanboard, mailpit, assignments_dir="assignments", email_delivery_mode="mailpit")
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

    def test_sync_metrics_reconstructs_event_counters_from_durable_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            kanboard = FakeKanboardClient()
            mailpit = FakeMailpitClient()
            runtime = RecruiterRuntime(tmpdir, kanboard, mailpit, assignments_dir="assignments", email_delivery_mode="mailpit")
            kanboard.create_comment(
                11,
                "## Bot CV screen\n\n"
                "Decision: **advance**\n\n"
                "Score: **88/100**\n\n"
                "Reason: proceed",
            )
            kanboard.create_comment(
                11,
                "## Homework test result\n\n"
                "Go tests passed: True\n\n"
                "Passed: True\n\n"
                "Score: **95/100**",
            )
            mailpit.send(
                "candidate@example.test",
                "Screening questions for Go Backend Developer [AUR-TASK-11]",
                "body",
                headers={"X-Aurecly-Email-Type": "screening"},
            )

            with metrics._lock:
                metrics._counters.clear()
                metrics._gauges.clear()

            runtime.sync_metrics([kanboard.get_task(11)], {1: CandidateState.CV_RECEIVED.value})

            rendered = metrics.render()
            self.assertIn('aurecly_cv_screen_total{decision="advance"} 1.0', rendered)
            self.assertIn('aurecly_homework_evaluations_total{status="passed"} 1.0', rendered)
            self.assertIn('aurecly_mail_sent_total{status="sent",type="screening"} 1.0', rendered)


if __name__ == "__main__":
    unittest.main()
