from __future__ import annotations

from typing import Any, Dict

from .runtime_store import RuntimeStore, dumps_json, loads_json, utc_now


class StateStore:
    def __init__(self, state_dir: str) -> None:
        self.store = RuntimeStore(state_dir)

    def load(self) -> Dict[str, Any]:
        with self.store.connect() as conn:
            row = conn.execute(
                "select value_json from runtime_state where key = 'pipeline_state'"
            ).fetchone()
        if row is None:
            return {"candidates": [], "events": []}
        return loads_json(row["value_json"], {"candidates": [], "events": []})

    def save(self, state: Dict[str, Any]) -> None:
        with self.store.transaction() as conn:
            conn.execute(
                """
                insert into runtime_state(key, value_json, updated_at)
                values ('pipeline_state', ?, ?)
                on conflict(key) do update set
                    value_json = excluded.value_json,
                    updated_at = excluded.updated_at
                """,
                (dumps_json(state), utc_now()),
            )
