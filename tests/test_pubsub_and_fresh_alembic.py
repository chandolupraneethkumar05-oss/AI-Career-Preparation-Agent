"""
Tests for Checkpoint 3:
- Cross-replica Redis Pub/Sub relay helper (self-echo suppression + role routing)
- Standalone `alembic upgrade head` on a 100% empty fresh SQLite database
"""

import asyncio
import shutil
import sqlite3
import tempfile
from pathlib import Path

from alembic import command
from alembic.config import Config

from backend.app.core import pubsub, redis_client


class _FakePubSubRedis:
    def __init__(self):
        self.published = []

    def publish(self, channel, message):
        self.published.append((channel, message))
        return 1


def test_pubsub_relay_suppresses_self_echo_and_routes_to_peer():
    fake = _FakePubSubRedis()
    redis_client.set_redis_client(fake)
    try:
        disp = pubsub.RoomEventDispatcher(instance_id="node-b")
        received = []

        async def _handler(payload):
            received.append(payload)

        disp.register("PEER-ABC123", "candidate", _handler)

        # Published from node-a -> delivered on node-b
        ok = pubsub.publish_room_event(
            "PEER-ABC123",
            "candidate",
            {"type": "webrtc_offer", "sdp": "v=0"},
            origin_instance="node-a",
        )
        assert ok is True
        channel, raw_msg = fake.published[0]
        assert channel == "peer_room:PEER-ABC123"
        delivered = asyncio.run(disp.handle_raw_message(raw_msg))
        assert delivered is True
        assert received == [{"type": "webrtc_offer", "sdp": "v=0"}]

        # Published from node-b itself -> ignored (no self-echo)
        pubsub.publish_room_event(
            "PEER-ABC123",
            "candidate",
            {"type": "echo_test"},
            origin_instance="node-b",
        )
        _, echo_msg = fake.published[1]
        assert asyncio.run(disp.handle_raw_message(echo_msg)) is False
        assert len(received) == 1

        disp.unregister("PEER-ABC123", "candidate")
    finally:
        redis_client.reset_redis_client()


def test_alembic_upgrade_head_creates_all_tables_on_empty_db():
    backend_dir = Path(__file__).resolve().parents[1] / "backend"
    tmp_dir = tempfile.mkdtemp(prefix="alembic_fresh_")
    try:
        db_path = Path(tmp_dir) / "fresh.db"
        cfg = Config(str(backend_dir / "alembic.ini"))
        cfg.set_main_option("script_location", str(backend_dir / "alembic"))
        cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")

        command.upgrade(cfg, "head")

        con = sqlite3.connect(str(db_path))
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        pr_cols = {r[1] for r in con.execute("PRAGMA table_info(peer_room_sessions)").fetchall()}
        ra_cols = {r[1] for r in con.execute("PRAGMA table_info(resume_analyses)").fetchall()}
        con.close()

        for expected in ("users", "interviews", "peer_room_sessions", "github_repositories", "product_feedbacks", "reminder_logs"):
            assert expected in tables
        for col in ("owner_id", "access_token_hash", "expires_at"):
            assert col in pr_cols
        for col in ("used_custom_jd", "generation_source", "is_local_fallback"):
            assert col in ra_cols
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
