from pathlib import Path
import unittest


class ComposeConfigTest(unittest.TestCase):
    def test_mailpit_has_persistent_database_volume(self) -> None:
        compose = Path("docker-compose.yml").read_text(encoding="utf-8")

        self.assertIn('command: ["--database", "/data/mailpit.db"]', compose)
        self.assertIn("./data/mailpit:/data", compose)


if __name__ == "__main__":
    unittest.main()
