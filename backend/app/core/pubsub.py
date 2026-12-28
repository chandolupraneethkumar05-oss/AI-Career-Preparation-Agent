"""
Cross-Replica WebSocket Signaling Relay via Redis Pub/Sub
AI Career Preparation Agent

Allows multiple backend replicas to relay Peer Room WebSocket events when REDIS_URL
is configured, while remaining a zero-overhead no-op on single-node deployments.
"""

import asyncio
import json
import logging
import threading
import time
import uuid
from typing import Any, Awaitable, Callable, Dict, Optional

from ..core.config import get_runtime_setting
from .redis_client import get_redis_client, normalize_redis_url

logger = logging.getLogger("pubsub")

INSTANCE_ID = uuid.uuid4().hex[:12]
ROOM_CHANNEL_PATTERN = "peer_room:*"


def room_channel(room_id: str) -> str:
    return f"peer_room:{room_id.strip().upper()}"


def publish_room_event(
    room_id: str,
    target_role: str,
    payload: Dict[str, Any],
    origin_instance: Optional[str] = None,
) -> bool:
    """
    Publishes a peer-room signaling message to Redis Pub/Sub for other replicas.
    Returns True if published, False if Redis is unconfigured/unavailable.
    """
    client = get_redis_client()
    if client is None:
        return False
    envelope = {
        "origin": origin_instance or INSTANCE_ID,
        "room_id": room_id.strip().upper(),
        "target_role": target_role,
        "payload": payload,
    }
    try:
        client.publish(room_channel(room_id), json.dumps(envelope))
        return True
    except Exception as exc:
        logger.warning("Redis publish_room_event failed (%s); local delivery only.", type(exc).__name__)
        return False


class RoomEventDispatcher:
    """
    Routes incoming cross-replica Redis Pub/Sub messages to local WebSocket handlers.
    Ignores envelopes originating from this same replica instance.
    """

    def __init__(self, instance_id: str = INSTANCE_ID):
        self.instance_id = instance_id
        self._handlers: Dict[str, Dict[str, Callable[[Dict[str, Any]], Awaitable[None]]]] = {}

    def register(
        self,
        room_id: str,
        role: str,
        handler: Callable[[Dict[str, Any]], Awaitable[None]],
    ) -> None:
        norm = room_id.strip().upper()
        self._handlers.setdefault(norm, {})[role] = handler

    def unregister(self, room_id: str, role: str) -> None:
        norm = room_id.strip().upper()
        bucket = self._handlers.get(norm)
        if not bucket:
            return
        bucket.pop(role, None)
        if not bucket:
            self._handlers.pop(norm, None)

    async def handle_raw_message(self, raw_data: str) -> bool:
        """
        Parses a Pub/Sub envelope and delivers to the registered local peer handler.
        Returns True if delivered locally, False if ignored (same origin or no local handler).
        """
        try:
            envelope = json.loads(raw_data)
        except Exception:
            return False
        if not isinstance(envelope, dict):
            return False
        if envelope.get("origin") == self.instance_id:
            return False
        norm = str(envelope.get("room_id") or "").strip().upper()
        target_role = str(envelope.get("target_role") or "")
        payload = envelope.get("payload")
        if not isinstance(payload, dict):
            return False
        handler = self._handlers.get(norm, {}).get(target_role)
        if handler is None:
            return False
        await handler(payload)
        return True


room_event_dispatcher = RoomEventDispatcher()


class RoomPubSubListener:
    """
    Single shared background Redis Pub/Sub listener (`peer_room:*`).
    Started lazily on the first Peer Room WebSocket connection when REDIS_URL is configured.
    Uses a single Redis connection across all rooms to stay friendly with free-tier connection limits.
    """

    def __init__(self, dispatcher: RoomEventDispatcher = room_event_dispatcher):
        self.dispatcher = dispatcher
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._stop_event = threading.Event()

    def is_running(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    def ensure_started(self, loop: asyncio.AbstractEventLoop) -> bool:
        client = get_redis_client()
        if client is None or not callable(getattr(client, "pubsub", None)):
            return False
        raw_url = normalize_redis_url(str(get_runtime_setting("REDIS_URL", "REDIS_URL") or ""))
        if not raw_url:
            return False
        with self._lock:
            self._loop = loop
            if self._thread is not None and self._thread.is_alive():
                return True
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run_loop,
                args=(raw_url,),
                name="peer-room-pubsub",
                daemon=True,
            )
            self._thread.start()
            return True

    def stop(self, timeout: float = 2.0) -> None:
        self._stop_event.set()
        with self._lock:
            thread = self._thread
            self._thread = None
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)

    def _run_loop(self, redis_url: str) -> None:
        import redis  # type: ignore

        while not self._stop_event.is_set():
            pubsub_conn = None
            dedicated_client = None
            try:
                dedicated_client = redis.Redis.from_url(
                    redis_url,
                    socket_timeout=2.0,
                    socket_connect_timeout=3.0,
                    decode_responses=True,
                )
                pubsub_conn = dedicated_client.pubsub(ignore_subscribe_messages=True)
                pubsub_conn.psubscribe(ROOM_CHANNEL_PATTERN)
                logger.info("Subscribed to Redis Pub/Sub pattern %s (instance=%s)", ROOM_CHANNEL_PATTERN, self.dispatcher.instance_id)

                while not self._stop_event.is_set():
                    msg = pubsub_conn.get_message(ignore_subscribe_messages=True, timeout=1.0)
                    if not msg:
                        continue
                    raw_data = msg.get("data")
                    if not isinstance(raw_data, str):
                        continue
                    loop = self._loop
                    if loop is not None and not loop.is_closed():
                        asyncio.run_coroutine_threadsafe(
                            self.dispatcher.handle_raw_message(raw_data),
                            loop,
                        )
            except Exception as exc:
                if not self._stop_event.is_set():
                    logger.warning("Redis Pub/Sub listener error (%s); retrying in 5s.", type(exc).__name__)
                    self._stop_event.wait(5.0)
            finally:
                try:
                    if pubsub_conn is not None:
                        pubsub_conn.close()
                except Exception:
                    pass
                try:
                    if dedicated_client is not None:
                        dedicated_client.close()
                except Exception:
                    pass


room_pubsub_listener = RoomPubSubListener(room_event_dispatcher)


def ensure_pubsub_listener(loop: asyncio.AbstractEventLoop) -> bool:
    """Starts the shared cross-replica Redis Pub/Sub listener if REDIS_URL is configured."""
    return room_pubsub_listener.ensure_started(loop)
