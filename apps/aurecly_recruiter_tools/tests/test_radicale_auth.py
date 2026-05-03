from pathlib import Path
import unittest


class RadicaleAuthConfigTest(unittest.TestCase):
    def test_radicale_has_no_internal_authentication(self) -> None:
        config = Path("configs/radicale/config").read_text(encoding="utf-8")

        self.assertIn("type = none", config)
        self.assertIn("type = authenticated", config)
        self.assertNotIn("htpasswd", config)
        self.assertNotIn("htpasswd_filename", config)

    def test_compose_exposes_radicale_only_behind_authelia_without_service_password(self) -> None:
        compose = Path("docker-compose.yml").read_text(encoding="utf-8")
        radicale_block = compose.split("  radicale:", 1)[1].split("  nullclaw:", 1)[0]
        nullclaw_block = compose.split("  nullclaw:", 1)[1].split("  grafana:", 1)[0]

        self.assertIn("traefik.http.routers.radicale.middlewares=authelia@docker", radicale_block)
        self.assertIn("RADICALE_CALENDAR_OWNER: team", nullclaw_block)
        self.assertNotIn("RADICALE_USERNAME", nullclaw_block)
        self.assertNotIn("RADICALE_PASSWORD", nullclaw_block)


if __name__ == "__main__":
    unittest.main()
