from pathlib import Path
import unittest


class ComposeConfigTest(unittest.TestCase):
    def test_mailpit_has_persistent_database_volume(self) -> None:
        compose = Path("docker-compose.yml").read_text(encoding="utf-8")

        self.assertIn('command: ["--database", "/data/mailpit.db"]', compose)
        self.assertIn("./data/mailpit:/data", compose)

    def test_authelia_does_not_load_entire_dotenv(self) -> None:
        compose = Path("docker-compose.yml").read_text(encoding="utf-8")
        authelia_block = compose.split("  authelia:", 1)[1].split("  kanboard:", 1)[0]

        self.assertNotIn("env_file:", authelia_block)


if __name__ == "__main__":
    unittest.main()
