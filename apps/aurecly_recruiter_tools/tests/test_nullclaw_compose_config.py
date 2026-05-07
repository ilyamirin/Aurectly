from pathlib import Path
import json
import unittest


class NullclawComposeConfigTest(unittest.TestCase):
    def test_old_orchestration_services_are_removed(self) -> None:
        compose = Path("docker-compose.yml").read_text(encoding="utf-8")

        self.assertNotIn("  recruiter-orchestrator:", compose)
        self.assertNotIn("  streamlit-dashboard:", compose)
        self.assertNotIn("  test-runner-go:", compose)

    def test_nullclaw_owns_recruiter_runtime(self) -> None:
        compose = Path("docker-compose.yml").read_text(encoding="utf-8")
        nullclaw_block = compose.split("  nullclaw:", 1)[1].split("  grafana:", 1)[0]

        self.assertNotIn("AURECLY_RECRUITER_DAEMON", nullclaw_block)
        self.assertIn("AURECLY_RECRUITER_METRICS_DAEMON: ${AURECLY_RECRUITER_METRICS_DAEMON:-1}", nullclaw_block)
        self.assertIn("AURECLY_RECRUITER_CRON: ${AURECLY_RECRUITER_CRON:-1}", nullclaw_block)
        self.assertIn('AURECLY_RECRUITER_CRON_EXPRESSION: "${AURECLY_RECRUITER_CRON_EXPRESSION:-*/1 * * * *}"', nullclaw_block)
        self.assertIn("AURECLY_RECRUITER_METRICS_PORT: 9100", nullclaw_block)
        self.assertIn("EMAIL_DELIVERY_MODE: ${EMAIL_DELIVERY_MODE:-mailpit}", nullclaw_block)
        self.assertIn("MAILPIT_API_URL: http://mailpit:8025", nullclaw_block)
        self.assertIn("KANBOARD_URL: http://kanboard/jsonrpc.php", nullclaw_block)
        self.assertIn("./state:/app/state", nullclaw_block)
        self.assertIn("./assignments:/app/assignments:ro", nullclaw_block)

    def test_alloy_scrapes_nullclaw_only_for_recruiting_metrics(self) -> None:
        alloy = Path("configs/alloy/config.alloy").read_text(encoding="utf-8")

        self.assertIn('"__address__" = "nullclaw:9100"', alloy)
        self.assertNotIn("recruiter-orchestrator:9100", alloy)
        self.assertNotIn("test-runner-go:9101", alloy)

    def test_grafana_dashboard_references_nullclaw_logs(self) -> None:
        dashboard = Path("configs/grafana/dashboards/aurecly-overview.json").read_text(encoding="utf-8")

        self.assertIn('compose_service=\\"nullclaw\\"', dashboard)
        self.assertNotIn('compose_service=\\"recruiter-orchestrator\\"', dashboard)

    def test_grafana_dashboard_uses_current_nullclaw_runtime_metrics(self) -> None:
        dashboard = json.loads(Path("configs/grafana/dashboards/aurecly-overview.json").read_text(encoding="utf-8"))
        serialized = json.dumps(dashboard)
        titles = {panel.get("title") for panel in dashboard.get("panels", [])}
        expressions = {
            target.get("expr", "")
            for panel in dashboard.get("panels", [])
            for target in panel.get("targets", [])
        }

        self.assertIn('up{job="nullclaw-recruiter"}', expressions)
        self.assertNotIn("aurecly_nullclaw_healthy", serialized)
        self.assertNotIn("aurecly_recruiter_job_depth", serialized)
        self.assertNotIn("Failed Commands", titles)
        self.assertNotIn("Queued Emails", titles)
        self.assertNotIn("Failed Commands and Delivery Logs", titles)

    def test_event_counter_panels_render_zero_when_no_events_exist(self) -> None:
        dashboard = json.loads(Path("configs/grafana/dashboards/aurecly-overview.json").read_text(encoding="utf-8"))
        event_metric_names = {
            "aurecly_recruiter_errors_total",
            "aurecly_cv_screen_total",
            "aurecly_mail_sent_total",
            "aurecly_homework_evaluations_total",
            "aurecly_mail_messages_processed_total",
            "aurecly_policy_decisions_total",
        }
        for panel in dashboard.get("panels", []):
            expressions = [
                target.get("expr", "")
                for target in panel.get("targets", [])
                if any(metric in target.get("expr", "") for metric in event_metric_names)
            ]
            for expression in expressions:
                self.assertIn("or vector(0)", expression, panel.get("title"))

    def test_durable_event_counter_panels_show_current_totals(self) -> None:
        dashboard = json.loads(Path("configs/grafana/dashboards/aurecly-overview.json").read_text(encoding="utf-8"))
        panels = {panel.get("title"): panel for panel in dashboard.get("panels", [])}

        self.assertEqual(
            [target.get("expr", "") for target in panels["CV Screening Decisions"].get("targets", [])],
            ['sum by (decision) (aurecly_cv_screen_total{job="nullclaw-recruiter"}) or vector(0)'],
        )
        self.assertEqual(
            [target.get("expr", "") for target in panels["Email Sent"].get("targets", [])],
            ['sum by (type,status) (aurecly_mail_sent_total{job="nullclaw-recruiter"}) or vector(0)'],
        )
        self.assertEqual(
            [target.get("expr", "") for target in panels["Go Test Evaluations"].get("targets", [])],
            ['sum by (status) (aurecly_homework_evaluations_total{job="nullclaw-recruiter"}) or vector(0)'],
        )

    def test_processed_mail_panel_uses_durable_runtime_metric(self) -> None:
        dashboard = json.loads(Path("configs/grafana/dashboards/aurecly-overview.json").read_text(encoding="utf-8"))
        panels = {panel.get("title"): panel for panel in dashboard.get("panels", [])}
        expressions = [target.get("expr", "") for target in panels["Processed Mail"].get("targets", [])]

        self.assertEqual(expressions, ['sum(aurecly_mail_processed_messages{job="nullclaw-recruiter"})'])
        self.assertNotIn("aurecly_mail_messages_processed_total", json.dumps(panels["Processed Mail"]))

    def test_grafana_prometheus_queries_ignore_legacy_orchestrator_series(self) -> None:
        dashboard = json.loads(Path("configs/grafana/dashboards/aurecly-overview.json").read_text(encoding="utf-8"))

        for panel in dashboard.get("panels", []):
            for target in panel.get("targets", []):
                expression = target.get("expr", "")
                if "aurecly_" in expression:
                    self.assertIn('job="nullclaw-recruiter"', expression, panel.get("title"))

    def test_nullclaw_command_allowlist_is_persistent_and_narrow(self) -> None:
        entrypoint = Path("scripts/nullclaw-entrypoint.sh").read_text(encoding="utf-8")
        start = entrypoint.index('"allowed_commands": [')
        end = entrypoint.index("    ],", start)
        allowlist_block = entrypoint[start:end]

        actual_commands = [
            line.strip().rstrip(",").strip('"')
            for line in allowlist_block.splitlines()[1:]
            if line.strip()
        ]
        self.assertEqual(
            [
                "aurecly-recruiter",
                "aurecly-recruiter apply-artifact *",
                "aurecly-recruiter *",
                "cat *",
                "cat",
                "date",
                "date *",
                "echo *",
                "echo",
                "grep *",
                "grep",
                "head *",
                "head",
                "ls *",
                "ls",
                "pwd",
                "tail *",
                "tail",
                "which *",
                "which",
            ],
            actual_commands,
        )

        forbidden_commands = [
            '"*"',
            '"python3',
            '"python ',
            '"sh',
            '"bash',
            '"curl',
            '"docker',
            '"go',
            '"git',
            '"rm',
            '"mv',
            '"cp',
            '"pip',
        ]
        for command in forbidden_commands:
            self.assertNotIn(command, allowlist_block)

        self.assertIn('runtime_config_path="$nullclaw_home/config.json"', entrypoint)
        self.assertIn('export HOME="$nullclaw_home"', entrypoint)
        self.assertNotIn('home_config_path="$nullclaw_config_home/config.json"', entrypoint)
        self.assertNotIn('cp "$runtime_config_path" "$home_config_path"', entrypoint)

    def test_recruiter_skill_matches_nullclaw_command_policy(self) -> None:
        skill = Path("nullclaw-data/workspace/skills/recruiter/SKILL.md").read_text(encoding="utf-8")

        self.assertIn("which aurecly-recruiter", skill)
        self.assertIn("aurecly-recruiter summary", skill)
        self.assertIn("aurecly-recruiter next-action --json", skill)
        self.assertIn("aurecly-recruiter apply-artifact", skill)
        self.assertIn("aurecly-recruiter tick --once", skill)
        self.assertIn("`command -v`", skill)
        self.assertIn("Do not use `cd`", skill)
        self.assertIn("Run `aurecly-recruiter` directly", skill)
        self.assertIn("If a task needs side effects, use", skill)

    def test_recruiter_wrapper_survives_nullclaw_sanitized_shell_env(self) -> None:
        wrapper = Path("scripts/aurecly-recruiter.sh").read_text(encoding="utf-8")

        self.assertIn('export PYTHONPATH="/app/apps/aurecly_recruiter_tools${PYTHONPATH:+:$PYTHONPATH}"', wrapper)
        self.assertIn('export KANBOARD_URL="${KANBOARD_URL:-http://kanboard/jsonrpc.php}"', wrapper)
        self.assertIn('default_kanboard_auth="local-development-token"', wrapper)
        self.assertIn('export KANBOARD_API_TOKEN="${KANBOARD_API_TOKEN:-$default_kanboard_auth}"', wrapper)
        self.assertIn('export MAILPIT_API_URL="${MAILPIT_API_URL:-http://mailpit:8025}"', wrapper)
        self.assertIn('export RADICALE_URL="${RADICALE_URL:-http://radicale:5232}"', wrapper)
        self.assertIn('export RADICALE_CALENDAR_OWNER="${RADICALE_CALENDAR_OWNER:-team}"', wrapper)
        self.assertIn('export STATE_DIR="${STATE_DIR:-/app/state}"', wrapper)
        self.assertIn('export ASSIGNMENTS_DIR="${ASSIGNMENTS_DIR:-/app/assignments}"', wrapper)
        self.assertIn('export EMAIL_DELIVERY_MODE="${EMAIL_DELIVERY_MODE:-mailpit}"', wrapper)

    def test_nullclaw_runtime_config_disables_markdown_memory_for_cron_agents(self) -> None:
        entrypoint = Path("scripts/nullclaw-entrypoint.sh").read_text(encoding="utf-8")

        memory_block = entrypoint.split('"memory": {', 1)[1].split('  "models": {', 1)[0]
        self.assertIn('"auto_save": false', memory_block)
        self.assertIn('"backend": "none"', memory_block)
        self.assertNotIn('"backend": "markdown"', memory_block)
        self.assertNotIn('"profile": "markdown_only"', memory_block)

    def test_nullclaw_entrypoint_bootstraps_agent_cron_and_metrics_daemon_by_default(self) -> None:
        entrypoint = Path("scripts/nullclaw-entrypoint.sh").read_text(encoding="utf-8")

        self.assertIn("nullclaw cron add-agent", entrypoint)
        self.assertIn("Run one Aurecly recruiter cycle", entrypoint)
        self.assertIn('${AURECLY_RECRUITER_METRICS_DAEMON:-1}', entrypoint)
        self.assertIn("metrics_pid", entrypoint)
        self.assertIn("python3 -m aurecly_recruiter_tools.daemon", entrypoint)
        self.assertNotIn('${AURECLY_RECRUITER_DAEMON:-0}', entrypoint)
        self.assertNotIn("python3 -m recruiter_bot.daemon", entrypoint)


if __name__ == "__main__":
    unittest.main()
