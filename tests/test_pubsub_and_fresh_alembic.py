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


def test_peer_room_deliver_local_vs_cross_replica_pubsub():
    from backend.app.api.routes.peer_room import _deliver_to_peer
    from backend.app.services.peer_room_service import PeerRoom

    fake = _FakePubSubRedis()
    redis_client.set_redis_client(fake)
    try:
        sent_local = []

        class _FakeWS:
            async def send_json(self, payload):
                sent_local.append(payload)

        # Case 1: Candidate IS local -> direct delivery, zero Redis publish
        room_local = PeerRoom(room_id="RELAY-LOCAL", role="Backend Engineer", difficulty="Intermediate")
        room_local.candidate = {"ws": _FakeWS()}
        assert asyncio.run(_deliver_to_peer(room_local, "interviewer", {"type": "code_sync", "code": "x = 1"})) is True
        assert sent_local == [{"type": "code_sync", "code": "x = 1"}]
        assert fake.published == []

        # Case 2: Candidate is on ANOTHER replica -> published to Redis Pub/Sub channel
        room_remote = PeerRoom(room_id="RELAY-REMOTE", role="Backend Engineer", difficulty="Intermediate")
        room_remote.candidate = None
        assert asyncio.run(_deliver_to_peer(room_remote, "interviewer", {"type": "signal_offer", "sdp": "v=0"})) is True
        assert len(fake.published) == 1
        channel, raw_msg = fake.published[0]
        assert channel == "peer_room:RELAY-REMOTE"

        # Another replica's dispatcher delivers it cleanly
        peer_replica_received = []

        async def _remote_handler(payload):
            peer_replica_received.append(payload)

        other_disp = pubsub.RoomEventDispatcher(instance_id="replica-2")
        other_disp.register("RELAY-REMOTE", "candidate", _remote_handler)
        assert asyncio.run(other_disp.handle_raw_message(raw_msg)) is True
        assert peer_replica_received == [{"type": "signal_offer", "sdp": "v=0"}]

        # Listener stays inert when injected client has no .pubsub()
        async def _check_listener():
            assert pubsub.ensure_pubsub_listener(asyncio.get_running_loop()) is False

        asyncio.run(_check_listener())
    finally:
        redis_client.reset_redis_client()
