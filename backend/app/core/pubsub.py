"""
Cross-Replica WebSocket Signaling Relay via Redis Pub/Sub
AI Career Preparation Agent

Allows multiple backend replicas to relay Peer Room WebSocket events when REDIS_URL
is configured, while remaining a zero-overhead no-op on single-node deployments.
"""

import json
import logging
import uuid
from typing import Any, Awaitable, Callable, Dict, Optional

from .redis_client import get_redis_client

logger = logging.getLogger("pubsub")

INSTANCE_ID = uuid.uuid4().hex[:12]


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
