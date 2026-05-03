import tempfile
import unittest

from recruiter.state import StateStore


class StateStoreTest(unittest.TestCase):
    def test_missing_state_returns_empty_candidates_and_events(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state = StateStore(tmpdir).load()

        self.assertEqual(state, {"candidates": [], "events": []})

    def test_save_and_reload_round_trips_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            store = StateStore(tmpdir)
            store.save({"candidates": [{"name": "Nikita"}], "events": [{"type": "seed"}]})

            reloaded = StateStore(tmpdir).load()

        self.assertEqual(reloaded["candidates"], [{"name": "Nikita"}])
        self.assertEqual(reloaded["events"], [{"type": "seed"}])


if __name__ == "__main__":
    unittest.main()
