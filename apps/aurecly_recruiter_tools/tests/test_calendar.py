import unittest

from aurecly_recruiter_tools.calendar import RadicaleCalendarClient


AVAILABILITY_ICS = "\r\n".join(
    [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "BEGIN:VEVENT",
        "UID:availability-1",
        "DTSTART:20260505T100000Z",
        "DTEND:20260505T130000Z",
        "SUMMARY:Aurecly final interview availability",
        "END:VEVENT",
        "END:VCALENDAR",
        "",
    ]
)

BUSY_ICS = "\r\n".join(
    [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "BEGIN:VEVENT",
        "UID:aurecly-final-interview-task-10",
        "DTSTART:20260505T100000Z",
        "DTEND:20260505T110000Z",
        "SUMMARY:Final interview: Existing Candidate",
        "END:VEVENT",
        "END:VCALENDAR",
        "",
    ]
)


class FakeTransport:
    def __init__(self) -> None:
        self.events = {
            "availability.ics": AVAILABILITY_ICS,
            "busy.ics": BUSY_ICS,
        }
        self.created = {}

    def list_event_names(self):
        return sorted([*self.events, *self.created])

    def get_event(self, name):
        return self.created.get(name) or self.events[name]

    def put_event(self, name, body):
        self.created[name] = body


class CapturingTransportFactory:
    def __init__(self) -> None:
        self.calls = []

    def __call__(self, collection_url, username=None, password=None):
        self.calls.append({"collection_url": collection_url, "username": username, "password": password})
        return FakeTransport()


class RadicaleCalendarClientTest(unittest.TestCase):
    def test_default_transport_uses_collection_owner_without_basic_auth(self) -> None:
        factory = CapturingTransportFactory()

        RadicaleCalendarClient("http://radicale:5232", "team", transport_factory=factory)

        self.assertEqual(
            factory.calls,
            [{"collection_url": "http://radicale:5232/team/aurecly-demo/", "username": None, "password": None}],
        )

    def test_selects_earliest_free_60_minute_segment_after_existing_interview(self) -> None:
        transport = FakeTransport()
        client = RadicaleCalendarClient("http://radicale:5232", "team", transport=transport)

        slot = client.schedule_final_interview(
            task_id=11,
            candidate_name="Nikita Sokolov",
            candidate_email="nikita.sokolov@example.test",
            vacancy_title="Go Backend Developer - High-Frequency Crypto Trading",
        )

        self.assertTrue(slot.scheduled)
        self.assertEqual(slot.starts_at, "2026-05-05T11:00:00Z")
        self.assertEqual(slot.ends_at, "2026-05-05T12:00:00Z")
        self.assertEqual(slot.calendar_uid, "aurecly-final-interview-task-11")
        created = transport.created["final-interview-task-11.ics"]
        self.assertIn("SUMMARY:Final interview: Nikita Sokolov", created)
        self.assertIn("DTSTART:20260505T110000Z", created)

    def test_existing_task_event_is_returned_without_duplicate_put(self) -> None:
        transport = FakeTransport()
        transport.events["final-interview-task-11.ics"] = "\r\n".join(
            [
                "BEGIN:VCALENDAR",
                "VERSION:2.0",
                "BEGIN:VEVENT",
                "UID:aurecly-final-interview-task-11",
                "DTSTART:20260506T130000Z",
                "DTEND:20260506T140000Z",
                "SUMMARY:Final interview: Nikita Sokolov",
                "END:VEVENT",
                "END:VCALENDAR",
                "",
            ]
        )
        client = RadicaleCalendarClient("http://radicale:5232", "team", transport=transport)

        slot = client.schedule_final_interview(
            task_id=11,
            candidate_name="Nikita Sokolov",
            candidate_email="nikita.sokolov@example.test",
            vacancy_title="Go Backend Developer - High-Frequency Crypto Trading",
        )

        self.assertEqual(slot.starts_at, "2026-05-06T13:00:00Z")
        self.assertEqual(transport.created, {})

    def test_run_scoped_final_interview_does_not_reuse_prior_task_event(self) -> None:
        transport = FakeTransport()
        transport.events["final-interview-task-11.ics"] = "\r\n".join(
            [
                "BEGIN:VCALENDAR",
                "VERSION:2.0",
                "BEGIN:VEVENT",
                "UID:aurecly-final-interview-task-11",
                "DTSTART:20260505T110000Z",
                "DTEND:20260505T120000Z",
                "SUMMARY:Final interview: Nikita Sokolov",
                "END:VEVENT",
                "END:VCALENDAR",
                "",
            ]
        )
        client = RadicaleCalendarClient("http://radicale:5232", "team", transport=transport)

        slot = client.schedule_final_interview(
            task_id=11,
            candidate_name="Nikita Sokolov",
            candidate_email="nikita.sokolov@example.test",
            vacancy_title="Go Backend Developer - High-Frequency Crypto Trading",
            run_id="homework_reply:11:cross-exchange-spread:message-2:bodyhash",
        )
        duplicate = client.schedule_final_interview(
            task_id=11,
            candidate_name="Nikita Sokolov",
            candidate_email="nikita.sokolov@example.test",
            vacancy_title="Go Backend Developer - High-Frequency Crypto Trading",
            run_id="homework_reply:11:cross-exchange-spread:message-2:bodyhash",
        )

        self.assertNotEqual(slot.calendar_uid, "aurecly-final-interview-task-11")
        self.assertEqual(slot.starts_at, "2026-05-05T12:00:00Z")
        self.assertEqual(duplicate.calendar_uid, slot.calendar_uid)
        self.assertEqual(len(transport.created), 1)


if __name__ == "__main__":
    unittest.main()
