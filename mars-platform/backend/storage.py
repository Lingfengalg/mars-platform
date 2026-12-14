"""
SQLite 持久化存储与可撤回存取台账（借鉴 Grocy 事务流水 + OpenBin/Kept 草稿箱审核模式）：
- 保存每个场景完整 SceneState JSON
- 记录每一次草稿箱确认、属性修改、物品取出、借出、归还操作，支持一键撤回上一步状态！
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

from mars_core.schemas import LedgerEvent, SceneState


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class MarsStore:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        con = sqlite3.connect(str(self.db_path))
        con.row_factory = sqlite3.Row
        try:
            yield con
            con.commit()
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()

    def _init_db(self) -> None:
        with self._conn() as con:
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS scenes (
                    scene_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    state_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS ledger_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    scene_id TEXT NOT NULL,
                    item_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    detail TEXT NOT NULL,
                    borrower TEXT,
                    prev_item_json TEXT,
                    created_at TEXT NOT NULL,
                    reverted INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS app_config (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )

    def list_scene_summaries(self) -> list[dict[str, Any]]:
        with self._conn() as con:
            rows = con.execute("SELECT scene_id, title, state_json, updated_at FROM scenes ORDER BY scene_id").fetchall()
        out = []
        for r in rows:
            st = json.loads(r["state_json"])
            out.append({
                "scene_id": r["scene_id"],
                "title": r["title"],
                "model_name": st["recon"]["model_name"],
                "n_items": len(st["items"]),
                "confirmed_items": sum(1 for i in st["items"] if i["review_status"] == "confirmed"),
                "updated_at": r["updated_at"],
            })
        return out

    def get_scene(self, scene_id: str) -> SceneState | None:
        with self._conn() as con:
            row = con.execute("SELECT state_json FROM scenes WHERE scene_id = ?", (scene_id,)).fetchone()
        if not row:
            return None
        return SceneState.model_validate_json(row["state_json"])

    def save_scene(self, state: SceneState) -> None:
        with self._conn() as con:
            con.execute(
                """
                INSERT INTO scenes(scene_id, title, state_json, updated_at)
                VALUES(?, ?, ?, ?)
                ON CONFLICT(scene_id) DO UPDATE SET
                    title = excluded.title,
                    state_json = excluded.state_json,
                    updated_at = excluded.updated_at
                """,
                (state.scene_id, state.title, state.model_dump_json(), _now()),
            )

    def add_ledger_event(
        self,
        scene_id: str,
        item_id: str,
        action: str,
        detail: str,
        prev_item_snapshot: dict[str, Any] | None = None,
        borrower: str | None = None,
    ) -> LedgerEvent:
        ts = _now()
        prev_json = json.dumps(prev_item_snapshot, ensure_ascii=False) if prev_item_snapshot is not None else None
        with self._conn() as con:
            cur = con.execute(
                """
                INSERT INTO ledger_events(scene_id, item_id, action, detail, borrower, prev_item_json, created_at, reverted)
                VALUES(?, ?, ?, ?, ?, ?, ?, 0)
                """,
                (scene_id, item_id, action, detail, borrower, prev_json, ts),
            )
            eid = int(cur.lastrowid)
        return LedgerEvent(
            event_id=eid,
            scene_id=scene_id,
            item_id=item_id,
            action=action,  # type: ignore[arg-type]
            detail=detail,
            borrower=borrower,
            created_at=ts,
            reverted=False,
        )

    def list_ledger(self, scene_id: str, limit: int = 40) -> list[LedgerEvent]:
        with self._conn() as con:
            rows = con.execute(
                """
                SELECT event_id, scene_id, item_id, action, detail, borrower, created_at, reverted
                FROM ledger_events
                WHERE scene_id = ?
                ORDER BY event_id DESC
                LIMIT ?
                """,
                (scene_id, limit),
            ).fetchall()
        return [
            LedgerEvent(
                event_id=int(r["event_id"]),
                scene_id=r["scene_id"],
                item_id=r["item_id"],
                action=r["action"],
                detail=r["detail"],
                borrower=r["borrower"],
                created_at=r["created_at"],
                reverted=bool(r["reverted"]),
            )
            for r in rows
        ]

    def undo_last_event(self, scene_id: str) -> tuple[bool, str, dict[str, Any] | None]:
        with self._conn() as con:
            row = con.execute(
                """
                SELECT event_id, item_id, action, detail, prev_item_json
                FROM ledger_events
                WHERE scene_id = ? AND reverted = 0 AND prev_item_json IS NOT NULL
                ORDER BY event_id DESC
                LIMIT 1
                """,
                (scene_id,),
            ).fetchone()
            if not row:
                return False, "当前没有可撤回的操作记录", None
            con.execute("UPDATE ledger_events SET reverted = 1 WHERE event_id = ?", (row["event_id"],))
            prev_item = json.loads(row["prev_item_json"])
            return True, f"已撤回「{row['detail']}」", prev_item

    def get_config(self, key: str, default: str = "") -> str:
        with self._conn() as con:
            row = con.execute("SELECT value FROM app_config WHERE key = ?", (key,)).fetchone()
        return str(row["value"]) if row else default

    def set_config(self, key: str, value: str) -> None:
        with self._conn() as con:
            con.execute(
                "INSERT INTO app_config(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
