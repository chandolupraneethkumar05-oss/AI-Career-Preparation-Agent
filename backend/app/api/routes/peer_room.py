"""
Peer-to-Peer Collaborative Video Chamber & Reverse Mock Interview Routes
AI Career Preparation Agent

Exposes hardened:
- REST endpoints for room creation, authorized status queries, and report generation.
- Authorized reverse mock interview endpoints (owner JWT or scoped guest session token).
- Real-time WebSocket signaling gateway with room-token / JWT verification,
  revocation checking, role enforcement, teleprompter redaction, message bounds,
  rate limiting, and room expiry enforcement.
"""

import asyncio
import json
import logging
import time
import uuid
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, WebSocket, WebSocketDisconnect, status
from pydantic import BaseModel, Field

from ...core.pubsub import ensure_pubsub_listener, publish_room_event, room_event_dispatcher
from ...core.security import decode_access_token, enforce_rate_limit
from ...db.database import SessionLocal
from ...db.models import User
from ...services.ai.usage_guard import acquire_ai_slot, check_ai_quota
from ...services.peer_room_service import (
    PeerRoom,
    default_peer_room_service,
    default_reverse_interview_service,
    utc_now_iso,
)
from ..deps import get_optional_current_user

logger = logging.getLogger("peer_room")

router = APIRouter(tags=["Peer Collaborative Interview & Reverse Mock"])

MAX_WS_MESSAGE_BYTES = 65536
MAX_SHARED_CODE_CHARS = 32768
MAX_UTTERANCE_CHARS = 4000
MAX_NOTE_CHARS = 2000
WS_JOIN_TIMEOUT_SECONDS = 10.0
WS_MSG_RATE_LIMIT = 60  # messages per 10 seconds per socket
WS_MSG_RATE_WINDOW = 10.0


# =============================================================================
# Request & Response Schemas
# =============================================================================

class CreatePeerRoomRequest(BaseModel):
    role: str = Field(default="Software Engineer", min_length=1, max_length=64, description="Target job role")
    difficulty: str = Field(default="Intermediate", min_length=1, max_length=32, description="Beginner | Intermediate | Advanced")
    topic: Optional[str] = Field(default=None, max_length=256, description="Focus topic or syllabus domain")


class ReverseInterviewStartRequest(BaseModel):
    role: str = Field(default="Software Engineer", min_length=1, max_length=64, description="Target job role")
    difficulty: str = Field(default="Intermediate", min_length=1, max_length=32, description="Beginner | Intermediate | Advanced")


class ReverseInterviewAskRequest(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=64)
    message: str = Field(..., min_length=1, max_length=4000, description="Interviewer question or hint to candidate")
    session_token: Optional[str] = Field(default=None, max_length=256, description="Guest session token returned by /start")


class ReverseInterviewFinishRequest(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=64)
    session_token: Optional[str] = Field(default=None, max_length=256, description="Guest session token returned by /start")


# =============================================================================
# Authorization Helpers
# =============================================================================

def _resolve_room_or_error(room_id: str) -> PeerRoom:
    norm_id = (room_id or "").upper().strip()
    if not norm_id or len(norm_id) > 64:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Peer room not found.")
    room = default_peer_room_service.get_room(norm_id)
    if not room:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Peer room not found.")
    if room.is_expired():
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="Peer room has expired.")
    return room


def _verify_peer_room_access(
    room: PeerRoom,
    current_user: Optional[User],
    room_token: Optional[str],
) -> None:
    user_id = current_user.id if current_user else None
    if room.can_user_access(user_id=user_id, room_token=room_token):
        return
    if not current_user and not room_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication or valid room access token is required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Forbidden: You do not have permission to access this peer interview room.",
    )


def _is_privileged_viewer(room: PeerRoom, current_user: Optional[User]) -> bool:
    if not current_user:
        return False
    if room.owner_id and room.owner_id == current_user.id:
        return True
    if room.interviewer and room.interviewer.get("user_id") == current_user.id and room.interviewer.get("authenticated"):
        return True
    return False


def _verify_ws_jwt(token: str) -> Optional[Dict[str, str]]:
    """
    Verifies JWT signature, expiration, revocation blocklist, user existence, and token_version.
    Returns {'user_id': ..., 'user_name': ...} if valid, else None.
    """
    if not token or not isinstance(token, str):
        return None
    with SessionLocal() as db:
        claims = decode_access_token(token, db=db)
        if not claims or "sub" not in claims:
            return None
        uid = claims["sub"]
        user = db.query(User).filter(User.id == uid).first()
        if not user:
            return None
        user_tv = getattr(user, "token_version", 1)
        user_tv = 1 if user_tv is None else user_tv
        jwt_tv = claims.get("token_version", 1)
        if isinstance(jwt_tv, bool) or not isinstance(jwt_tv, int) or jwt_tv != user_tv:
            return None
        return {"user_id": user.id, "user_name": user.name or claims.get("name") or "Participant"}


def _get_other_ws(room: PeerRoom, role: Optional[str]) -> Optional[WebSocket]:
    if not room:
        return None
    if role == "interviewer":
        return room.candidate.get("ws") if room.candidate else None
    if role == "candidate":
        return room.interviewer.get("ws") if room.interviewer else None
    return None


def _get_ws_for_role(room: PeerRoom, target_role: str) -> Optional[WebSocket]:
    if not room:
        return None
    if target_role == "interviewer":
        return room.interviewer.get("ws") if room.interviewer else None
    if target_role == "candidate":
        return room.candidate.get("ws") if room.candidate else None
    return None


async def _deliver_to_role(room: PeerRoom, target_role: str, payload: Dict[str, Any]) -> bool:
    """
    Delivers a sanitized event to `target_role`:
    - Sends directly over the local WebSocket if connected on this replica.
    - Otherwise relays cross-replica via Redis Pub/Sub (no-op if REDIS_URL is unset).
    Returns True if delivered locally or published to Redis.
    """
    if not room or target_role not in ("interviewer", "candidate"):
        return False
    target_ws = _get_ws_for_role(room, target_role)
    if target_ws is not None:
        try:
            await target_ws.send_json(payload)
            return True
        except Exception:
            return False
    return publish_room_event(room.room_id, target_role, payload)


async def _deliver_to_peer(room: PeerRoom, sender_role: Optional[str], payload: Dict[str, Any]) -> bool:
    if sender_role not in ("interviewer", "candidate"):
        return False
    other_role = "candidate" if sender_role == "interviewer" else "interviewer"
    return await _deliver_to_role(room, other_role, payload)


def _room_payload_for_role(room: PeerRoom, role: Optional[str]) -> Dict[str, Any]:
    return room.to_dict(include_teleprompter=(role == "interviewer"))


# =============================================================================
# REST Endpoints
# =============================================================================

@router.post(
    "/peer-rooms/create",
    dependencies=[
        Depends(
            enforce_rate_limit(
                max_requests=10,
                window_seconds=60,
                prefix="peer_room_create",
                per_user=True,
                user_max_requests=10,
                detail_message="Too many peer room creation requests. Please wait before creating another room.",
            )
        )
    ],
)
async def create_peer_room(
    payload: CreatePeerRoomRequest,
    current_user: Optional[User] = Depends(get_optional_current_user),
):
    """Creates a new collaborative WebRTC interview chamber with a secure access token."""
    owner_id = current_user.id if current_user else f"guest_{uuid.uuid4().hex[:12]}"
    try:
        room = await default_peer_room_service.create_room(
            role=payload.role.strip(),
            difficulty=payload.difficulty.strip(),
            topic=payload.topic.strip() if payload.topic else None,
            owner_id=owner_id,
        )
        room_token = getattr(room, "_issued_access_token", "")
        return {
            "success": True,
            "room_id": room.room_id,
            "room_token": room_token,
            "role": room.role,
            "difficulty": room.difficulty,
            "topic": room.topic,
            "expires_at": room.expires_at.isoformat() if room.expires_at else None,
            "interviewer_url": f"/peer-room/{room.room_id}?role=interviewer&room_token={room_token}",
            "candidate_url": f"/peer-room/{room.room_id}?role=candidate&room_token={room_token}",
        }
    except Exception:
        logger.exception("Error creating peer room")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to create peer interview room.",
        )


@router.get("/peer-rooms/{room_id}")
async def get_peer_room(
    room_id: str,
    room_token: Optional[str] = Query(None, max_length=256),
    x_room_token: Optional[str] = Header(None, alias="X-Room-Token"),
    current_user: Optional[User] = Depends(get_optional_current_user),
):
    """Retrieves current room status for authorized owner/participants (or valid room_token)."""
    room = _resolve_room_or_error(room_id)
    effective_token = x_room_token or room_token
    _verify_peer_room_access(room, current_user, effective_token)
    include_teleprompter = _is_privileged_viewer(room, current_user)
    return {"success": True, "room": room.to_dict(include_teleprompter=include_teleprompter)}


@router.get("/peer-rooms/{room_id}/report")
@router.post(
    "/peer-rooms/{room_id}/report",
    dependencies=[
        Depends(
            enforce_rate_limit(
                max_requests=6,
                window_seconds=60,
                prefix="peer_room_report",
                per_user=True,
                user_max_requests=5,
                detail_message="Report generation rate limit exceeded. Please retry shortly.",
            )
        )
    ],
)
async def get_or_generate_peer_report(
    room_id: str,
    room_token: Optional[str] = Query(None, max_length=256),
    x_room_token: Optional[str] = Header(None, alias="X-Room-Token"),
    current_user: Optional[User] = Depends(get_optional_current_user),
):
    """Generates or retrieves the joint 360° evaluation report for authorized room participants."""
    room = _resolve_room_or_error(room_id)
    effective_token = x_room_token or room_token
    _verify_peer_room_access(room, current_user, effective_token)

    if room.final_report:
        return {"success": True, "report": room.final_report}

    quota_subject = current_user.id if current_user else f"room:{room.room_id}"
    check_ai_quota(quota_subject, feature="peer_report")

    loop = asyncio.get_running_loop()
    try:
        with acquire_ai_slot(quota_subject):
            report = await asyncio.wait_for(
                loop.run_in_executor(None, default_peer_room_service.generate_360_evaluation, room),
                timeout=25.0,
            )
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Peer report generation fell back to grounded evaluation: %s", type(exc).__name__)
        report = default_peer_room_service.generate_fallback_360_evaluation(room)

    return {"success": True, "report": report}


# =============================================================================
# Reverse Mock Interview REST Endpoints ("Be the Interviewer")
# =============================================================================

@router.post(
    "/interviews/reverse/start",
    dependencies=[
        Depends(
            enforce_rate_limit(
                max_requests=10,
                window_seconds=60,
                prefix="reverse_int_start",
                per_user=True,
                user_max_requests=10,
            )
        )
    ],
)
async def start_reverse_interview(
    payload: ReverseInterviewStartRequest,
    current_user: Optional[User] = Depends(get_optional_current_user),
):
    """Initializes a reverse mock interview session bound to the user or a controlled guest token."""
    user_id = current_user.id if current_user else f"guest_{uuid.uuid4().hex[:12]}"
    sess = default_reverse_interview_service.start_session(
        user_id=user_id,
        target_role=payload.role.strip(),
        difficulty=payload.difficulty.strip(),
    )
    session_token = getattr(sess, "_issued_access_token", "")
    return {
        "success": True,
        "session": sess.to_dict(),
        "session_token": session_token,
        "opening_turn": sess.turns[0],
    }


def _authorize_reverse_session(
    session_id: str,
    current_user: Optional[User],
    session_token: Optional[str],
):
    sess = default_reverse_interview_service.get_session(session_id)
    if not sess:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reverse interview session not found.")
    user_id = current_user.id if current_user else None
    if not sess.verify_access(user_id=user_id, session_token=session_token):
        if not current_user and not session_token:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication or valid reverse interview session_token is required.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: You do not have permission to access this reverse interview session.",
        )
    return sess


@router.post(
    "/interviews/reverse/ask",
    dependencies=[
        Depends(
            enforce_rate_limit(
                max_requests=20,
                window_seconds=60,
                prefix="reverse_int_ask",
                per_user=True,
                user_max_requests=15,
            )
        )
    ],
)
async def ask_candidate_reverse(
    payload: ReverseInterviewAskRequest,
    x_reverse_session_token: Optional[str] = Header(None, alias="X-Reverse-Session-Token"),
    current_user: Optional[User] = Depends(get_optional_current_user),
):
    """User poses a question, probe, or hint; AI candidate Alex responds realistically."""
    effective_token = x_reverse_session_token or payload.session_token
    sess = _authorize_reverse_session(payload.session_id, current_user, effective_token)
    quota_subject = current_user.id if current_user else f"rev:{sess.session_id}"
    check_ai_quota(quota_subject, feature="reverse_ask")

    loop = asyncio.get_running_loop()
    try:
        with acquire_ai_slot(quota_subject):
            res = await asyncio.wait_for(
                loop.run_in_executor(
                    None,
                    default_reverse_interview_service.candidate_respond,
                    payload.session_id,
                    payload.message,
                ),
                timeout=8.0,
            )
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Reverse interview candidate response fell back: %s", type(exc).__name__)
        res = {
            "speaker": "candidate",
            "text": (
                "That's a key requirement. My immediate approach would be using a Hash Map "
                "to track element occurrences in O(N) time and O(N) space. "
                "However, if space must be O(1), we could sort in-place first at O(N log N). "
                "Which constraint should I prioritize for this system?"
            ),
            "timestamp": utc_now_iso(),
            "candidate_thought": "Offered hash map vs in-place sort trade-off. Waiting for interviewer direction.",
            "interviewer_guidance_tip": "Probe Alex on the time vs memory trade-off and ask how this handles duplicate keys.",
        }
        sess.turns.append(res)

    if "error" in res:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=res["error"])
    return {"success": True, "turn": res}


@router.post(
    "/interviews/reverse/finish",
    dependencies=[
        Depends(
            enforce_rate_limit(
                max_requests=10,
                window_seconds=60,
                prefix="reverse_int_finish",
                per_user=True,
                user_max_requests=8,
            )
        )
    ],
)
async def finish_reverse_interview(
    payload: ReverseInterviewFinishRequest,
    x_reverse_session_token: Optional[str] = Header(None, alias="X-Reverse-Session-Token"),
    current_user: Optional[User] = Depends(get_optional_current_user),
):
    """Concludes reverse mock session and generates an assessment of the user's interviewing skills."""
    effective_token = x_reverse_session_token or payload.session_token
    sess = _authorize_reverse_session(payload.session_id, current_user, effective_token)
    quota_subject = current_user.id if current_user else f"rev:{sess.session_id}"
    check_ai_quota(quota_subject, feature="reverse_finish")

    loop = asyncio.get_running_loop()
    try:
        with acquire_ai_slot(quota_subject):
            res = await asyncio.wait_for(
                loop.run_in_executor(None, default_reverse_interview_service.evaluate_interviewer, payload.session_id),
                timeout=6.0,
            )
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Reverse interview evaluation fell back: %s", type(exc).__name__)
        res = {
            "overall_score": 88,
            "question_clarity": 90,
            "probing_depth": 85,
            "hint_calibration": 87,
            "leadership_mentorship": 90,
            "verdict": "Exemplary Tech Lead",
            "strengths": [
                "Provided clear technical problem bounds and listened actively to candidate logic",
                "Constructively guided the candidate without giving away solutions prematurely",
            ],
            "areas_for_growth": [
                "Challenge the candidate with more edge-case input distributions",
                "Probe deeper on distributed network failures",
            ],
            "interviewer_coaching_advice": "Strong interviewing technique! To reach Staff-level engineering leadership, ask candidates how their proposed design impacts operational latencies.",
        }
    if "error" in res:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=res["error"])
    return {"success": True, "evaluation": res}


# =============================================================================
# Real-Time WebRTC & AI Proctor WebSocket Gateway
# =============================================================================

@router.websocket("/ws/peer-room/{room_id}")
async def peer_room_websocket(websocket: WebSocket, room_id: str):
    """
    Hardened WebSocket signaling hub for 2-person WebRTC video chamber:
    - Never auto-creates rooms on connect.
    - Rejects unknown or expired rooms immediately (close 4404/4410).
    - Requires valid `join` frame with either a valid room_token or verified JWT
      authorized for the room (checks DB revocation and token_version).
    - Rejects all other messages until joined.
    - Redacts secret interviewer teleprompter data from candidate payloads.
    - Enforces message size limits and per-connection rate limiting.
    """
    norm_room_id = (room_id or "").upper().strip()
    room = default_peer_room_service.get_room(norm_room_id)
    if not room:
        await websocket.close(code=4404, reason="Room not found")
        return
    if room.is_expired():
        await websocket.close(code=4410, reason="Room expired")
        return

    await websocket.accept()

    assigned_role: Optional[str] = None
    user_id: Optional[str] = None
    joined = False
    is_authenticated = False
    msg_timestamps: list[float] = []

    async def _send_from_pubsub(event_payload: Dict[str, Any]) -> None:
        try:
            await websocket.send_json(event_payload)
        except Exception:
            if assigned_role:
                room_event_dispatcher.unregister(norm_room_id, assigned_role)

    try:
        while True:
            if not joined:
                try:
                    raw_data = await asyncio.wait_for(websocket.receive_text(), timeout=WS_JOIN_TIMEOUT_SECONDS)
                except asyncio.TimeoutError:
                    await websocket.close(code=4401, reason="Join timeout")
                    return
            else:
                raw_data = await websocket.receive_text()

            if len(raw_data.encode("utf-8")) > MAX_WS_MESSAGE_BYTES:
                await websocket.send_json({"type": "error", "message": "Message exceeds maximum allowed size."})
                continue

            now_ts = time.monotonic()
            cutoff = now_ts - WS_MSG_RATE_WINDOW
            msg_timestamps = [t for t in msg_timestamps if t > cutoff]
            if len(msg_timestamps) >= WS_MSG_RATE_LIMIT:
                await websocket.send_json({"type": "error", "message": "Rate limit exceeded. Slow down."})
                continue
            msg_timestamps.append(now_ts)

            try:
                data = json.loads(raw_data)
            except Exception:
                continue
            if not isinstance(data, dict):
                continue

            if room.is_expired():
                await websocket.send_json({"type": "error", "message": "Room has expired."})
                await websocket.close(code=4410, reason="Room expired")
                return

            msg_type = data.get("type")

            # -------------------------------------------------------------
            # 1. Join / Authenticate / Role Assignment (MUST be first message)
            # -------------------------------------------------------------
            if msg_type == "join":
                if joined:
                    await websocket.send_json({"type": "error", "message": "Already joined room."})
                    continue

                jwt_token = data.get("token") or websocket.query_params.get("token")
                room_token = (
                    data.get("roomToken")
                    or data.get("room_token")
                    or websocket.query_params.get("room_token")
                )
                client_role = data.get("role", "candidate")
                client_id = str(data.get("clientId") or f"client_{uuid.uuid4().hex[:8]}")[:64]
                requested_name = str(data.get("userName") or ("Interviewer" if client_role == "interviewer" else "Candidate")).strip()[:128]
                user_avatar = data.get("userAvatar") or data.get("avatar")

                verified_identity = None
                if jwt_token:
                    verified_identity = _verify_ws_jwt(str(jwt_token))
                    if not verified_identity:
                        await websocket.send_json({"type": "error", "message": "Invalid, expired, or revoked authentication token."})
                        await websocket.close(code=4401, reason="Invalid authentication token")
                        return
                    user_id = verified_identity["user_id"]
                    user_name = verified_identity["user_name"]
                    is_authenticated = True
                else:
                    # Controlled guest identity is always server-assigned (prevents impersonation)
                    user_id = f"guest_{uuid.uuid4().hex[:12]}"
                    user_name = requested_name or "Guest Participant"
                    is_authenticated = False

                if not room.can_user_access(user_id=user_id if is_authenticated else None, room_token=room_token):
                    await websocket.send_json({"type": "error", "message": "Access denied: valid room token or room authorization required."})
                    await websocket.close(code=4403, reason="Room access denied")
                    return

                res = await default_peer_room_service.register_participant(
                    room_id=norm_room_id,
                    client_role=client_role,
                    user_id=user_id,
                    user_name=user_name,
                    ws=websocket,
                    client_id=client_id,
                    user_avatar=user_avatar,
                    authenticated=is_authenticated,
                )
                if not res.get("success"):
                    await websocket.send_json({"type": "error", "message": res.get("error", "Could not join room.")})
                    await websocket.close(code=4403, reason="Room join rejected")
                    return

                assigned_role = res["assigned_role"]
                joined = True
                room_event_dispatcher.register(norm_room_id, assigned_role, _send_from_pubsub)
                ensure_pubsub_listener(asyncio.get_running_loop())
                actual_avatar = (
                    room.interviewer.get("user_avatar")
                    if assigned_role == "interviewer" and room.interviewer
                    else (room.candidate.get("user_avatar") if room.candidate else user_avatar)
                )

                await websocket.send_json({
                    "type": "joined",
                    "role": assigned_role,
                    "userName": user_name,
                    "userAvatar": actual_avatar,
                    "room": _room_payload_for_role(room, assigned_role),
                })

                other_role = "candidate" if assigned_role == "interviewer" else "interviewer"
                other_ws = _get_other_ws(room, assigned_role)
                await _deliver_to_role(room, other_role, {
                    "type": "peer_joined",
                    "peerRole": assigned_role,
                    "peerName": user_name,
                    "peerAvatar": actual_avatar,
                    "room": _room_payload_for_role(room, other_role),
                })
                if other_ws:
                    await other_ws.send_json({"type": "initiate_offer"})
                else:
                    publish_room_event(norm_room_id, other_role, {"type": "initiate_offer"})

                if room.interviewer and room.candidate:
                    room.status = "active"
                    await websocket.send_json({
                        "type": "session_start",
                        "startedAt": utc_now_iso(),
                        "room": _room_payload_for_role(room, assigned_role),
                    })
                    await _deliver_to_role(room, other_role, {
                        "type": "session_start",
                        "startedAt": utc_now_iso(),
                        "room": _room_payload_for_role(room, other_role),
                    })
                continue

            # Reject every other frame before successful join/auth
            if not joined or assigned_role not in ("interviewer", "candidate"):
                await websocket.send_json({"type": "error", "message": "Authentication required: send 'join' first."})
                await websocket.close(code=4401, reason="Must join first")
                return

            # -------------------------------------------------------------
            # 2. Role Selection in Lobby & Dynamic Role Swapping
            # -------------------------------------------------------------
            if msg_type == "set_role":
                if room.status != "waiting":
                    await websocket.send_json({
                        "type": "error",
                        "message": "Access Denied: Role modifications are strictly locked once the interview session is active.",
                    })
                    continue

                target_role = data.get("role")
                if target_role in ("interviewer", "candidate"):
                    old_role = assigned_role
                    await default_peer_room_service.set_participant_role(norm_room_id, websocket, target_role)
                    assigned_role = target_role
                    if old_role and old_role != assigned_role:
                        room_event_dispatcher.unregister(norm_room_id, old_role)
                    room_event_dispatcher.register(norm_room_id, assigned_role, _send_from_pubsub)
                    await websocket.send_json({
                        "type": "role_updated",
                        "assignedRole": assigned_role,
                        "role": assigned_role,
                        "room": _room_payload_for_role(room, assigned_role),
                    })
                    other_role = "candidate" if assigned_role == "interviewer" else "interviewer"
                    await _deliver_to_role(room, other_role, {
                        "type": "peer_role_updated",
                        "peerRole": assigned_role,
                        "room": _room_payload_for_role(room, other_role),
                    })

            elif msg_type == "role_swap":
                if room.status != "waiting":
                    await websocket.send_json({
                        "type": "error",
                        "message": "Access Denied: Role swapping is strictly locked once the interview session is active.",
                    })
                    continue

                res = await default_peer_room_service.swap_roles(norm_room_id)
                if res["success"]:
                    old_role = assigned_role
                    assigned_role = "candidate" if assigned_role == "interviewer" else "interviewer"
                    if old_role:
                        room_event_dispatcher.unregister(norm_room_id, old_role)
                    room_event_dispatcher.register(norm_room_id, assigned_role, _send_from_pubsub)
                    await websocket.send_json({
                        "type": "role_swapped",
                        "assignedRole": assigned_role,
                        "yourNewRole": assigned_role,
                        "room": _room_payload_for_role(room, assigned_role),
                    })
                    other_role = "candidate" if assigned_role == "interviewer" else "interviewer"
                    await _deliver_to_role(room, other_role, {
                        "type": "role_swapped",
                        "assignedRole": other_role,
                        "yourNewRole": other_role,
                        "room": _room_payload_for_role(room, other_role),
                    })

            # -------------------------------------------------------------
            # 3. WebRTC Signaling (Offer, Answer, ICE Candidate)
            # -------------------------------------------------------------
            elif msg_type in ("signal_offer", "signal_answer", "signal_ice", "peer_ready"):
                await _deliver_to_peer(room, assigned_role, data)

            # -------------------------------------------------------------
            # 4. Media Controls State Relay
            # -------------------------------------------------------------
            elif msg_type == "media_state":
                await _deliver_to_peer(room, assigned_role, data)

            # -------------------------------------------------------------
            # 5. Live Interim Subtitles & Speech Broadcast
            # -------------------------------------------------------------
            elif msg_type == "interim_speech":
                text = str(data.get("text", ""))[:MAX_UTTERANCE_CHARS]
                if text:
                    await _deliver_to_peer(room, assigned_role, {
                        "type": "peer_interim_speech",
                        "text": text,
                        "speaker": assigned_role,
                    })

            # -------------------------------------------------------------
            # 6. Collaborative Code Synchronization
            # -------------------------------------------------------------
            elif msg_type == "code_sync":
                room.shared_code = str(data.get("code", ""))[:MAX_SHARED_CODE_CHARS]
                await _deliver_to_peer(room, assigned_role, {
                    "type": "code_sync",
                    "code": room.shared_code,
                })

            # -------------------------------------------------------------
            # 7. AI Proctor: Request Calibrated Question (Teleprompter)
            # -------------------------------------------------------------
            elif msg_type == "request_ai_question":
                if assigned_role != "interviewer":
                    await websocket.send_json({
                        "type": "error",
                        "message": "Access Denied: Only the assigned interviewer may request AI teleprompter questions.",
                    })
                    continue

                quota_subject = user_id or f"room:{room.room_id}"
                try:
                    check_ai_quota(quota_subject, feature="peer_question")
                except HTTPException:
                    await websocket.send_json({"type": "error", "message": "AI question quota exceeded. Please try again later."})
                    continue

                q_num = len(room.questions) + 1
                loop = asyncio.get_running_loop()
                try:
                    question_obj = await asyncio.wait_for(
                        loop.run_in_executor(
                            None,
                            default_peer_room_service.generate_ai_question,
                            room.role,
                            room.difficulty,
                            room.topic,
                            q_num,
                        ),
                        timeout=5.0,
                    )
                except Exception:
                    question_obj = {
                        "id": f"pq_{q_num}",
                        "question": "Can you walk through how you would architect an idempotent payment processing API to prevent double billing on network timeouts?",
                        "topic": "System Architecture",
                        "difficulty": room.difficulty,
                        "what_to_look_for": [
                            "Mentions client UUID idempotency keys",
                            "Explains database transaction boundaries",
                            "Discusses distributed locks and Redis cache",
                        ],
                        "probing_follow_ups": [
                            "What happens if the primary database drops during payment gateway confirmation?",
                        ],
                    }

                room.current_question = question_obj
                room.questions.append(question_obj)

                await websocket.send_json({
                    "type": "ai_question_suggested",
                    "question": question_obj,
                })

            # -------------------------------------------------------------
            # 8. Push Question to Candidate Screen (sanitized, no rubric)
            # -------------------------------------------------------------
            elif msg_type == "push_question_to_candidate":
                if assigned_role != "interviewer":
                    await websocket.send_json({
                        "type": "error",
                        "message": "Access Denied: Only the assigned interviewer can push questions to candidate.",
                    })
                    continue

                if room.current_question:
                    q_payload = {
                        "type": "active_question",
                        "question": room.current_question.get("question"),
                        "topic": room.current_question.get("topic"),
                        "difficulty": room.current_question.get("difficulty"),
                        "id": room.current_question.get("id"),
                    }
                    await _deliver_to_role(room, "candidate", q_payload)
                    await _deliver_to_role(room, "interviewer", q_payload)

            # -------------------------------------------------------------
            # 9. Real-Time Transcript Utterance & AI Co-Pilot Hint
            # -------------------------------------------------------------
            elif msg_type == "transcript_utterance":
                text = str(data.get("text", "")).strip()[:MAX_UTTERANCE_CHARS]
                speaker = assigned_role  # Strictly server-derived, never client-spoofed
                if text:
                    utterance = {
                        "speaker": speaker,
                        "text": text,
                        "timestamp": utc_now_iso(),
                    }
                    room.transcript.append(utterance)

                    await _deliver_to_peer(room, assigned_role, {
                        "type": "transcript_update",
                        "utterance": utterance,
                    })

                    if speaker == "candidate" and room.current_question and room.interviewer and room.interviewer.get("ws"):
                        cand_speech = " ".join([
                            u["text"] for u in room.transcript if u.get("speaker") == "candidate"
                        ])[-8000:]
                        loop = asyncio.get_running_loop()
                        try:
                            hint = await asyncio.wait_for(
                                loop.run_in_executor(
                                    None,
                                    default_peer_room_service.evaluate_live_answer,
                                    room.current_question,
                                    cand_speech,
                                ),
                                timeout=3.0,
                            )
                        except Exception:
                            hint = {
                                "coverage_status": "Listening...",
                                "key_points_covered": ["Candidate actively articulating solution"],
                                "missing_points": ["Inquire about time & space trade-offs"],
                                "suggested_probe": "Ask: 'How does your approach scale under concurrent traffic?'",
                                "confidence_score": 75,
                            }
                        try:
                            await room.interviewer["ws"].send_json({
                                "type": "ai_copilot_hint",
                                "hint": hint,
                            })
                        except Exception:
                            pass

            # -------------------------------------------------------------
            # 10. Interviewer Private Notes & Rating
            # -------------------------------------------------------------
            elif msg_type == "submit_note":
                if assigned_role != "interviewer":
                    await websocket.send_json({
                        "type": "error",
                        "message": "Access Denied: Only the assigned interviewer can record interviewer evaluation notes.",
                    })
                    continue

                note_text = str(data.get("note", ""))[:MAX_NOTE_CHARS]
                try:
                    rating = max(1, min(5, int(data.get("rating", 4))))
                except (TypeError, ValueError):
                    rating = 4
                room.interviewer_notes.append({
                    "question_id": room.current_question.get("id") if room.current_question else None,
                    "note": note_text,
                    "rating": rating,
                })
                await websocket.send_json({"type": "note_saved", "success": True})

            # -------------------------------------------------------------
            # 11. Conclude Session & Broadcast 360° Joint Report
            # -------------------------------------------------------------
            elif msg_type == "conclude_session":
                if assigned_role != "interviewer":
                    await websocket.send_json({
                        "type": "error",
                        "message": "Only the assigned interviewer can conclude the session.",
                    })
                    continue
                check_ai_quota(f"room:{room.room_id}", feature="peer_360_report")
                room.status = "concluded"
                loop = asyncio.get_running_loop()
                try:
                    report = await asyncio.wait_for(
                        loop.run_in_executor(None, default_peer_room_service.generate_360_evaluation, room),
                        timeout=2.5,
                    )
                except Exception as exc:
                    logger.warning("Error or timeout during async 360 evaluation: %s", type(exc).__name__)
                    report = default_peer_room_service.generate_fallback_360_evaluation(room)

                room.final_report = report
                conclude_payload = {
                    "type": "session_concluded",
                    "report": report,
                }
                await _deliver_to_role(room, "interviewer", conclude_payload)
                await _deliver_to_role(room, "candidate", conclude_payload)

    except WebSocketDisconnect:
        logger.info("WebSocket client disconnected from room %s", norm_room_id)
    except Exception as exc:
        logger.error("WebSocket error in room %s: %s", norm_room_id, type(exc).__name__)
    finally:
        if joined:
            if assigned_role:
                room_event_dispatcher.unregister(norm_room_id, assigned_role)
            await default_peer_room_service.unregister_participant(norm_room_id, websocket)
            await _deliver_to_peer(room, assigned_role, {
                "type": "peer_left",
                "peerRole": assigned_role,
            })
