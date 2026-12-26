/**
 * Reverse Mock Interview & Peer Room API Service
 * AI Career Preparation Agent
 */

import { API_BASE_URL, authenticatedFetch } from './apiConfig';

const peerRoomTokens = new Map();
const reverseSessionTokens = new Map();

function _readSessionStorage(key) {
  try {
    if (typeof window !== 'undefined' && window.sessionStorage) {
      return window.sessionStorage.getItem(key) || null;
    }
  } catch {
    // ignore storage errors
  }
  return null;
}

function _writeSessionStorage(key, value) {
  try {
    if (typeof window !== 'undefined' && window.sessionStorage && value) {
      window.sessionStorage.setItem(key, value);
    }
  } catch {
    // ignore storage errors
  }
}

export function setPeerRoomToken(roomId, token) {
  const norm = (roomId || '').toUpperCase().trim();
  if (!norm || !token) return;
  peerRoomTokens.set(norm, token);
  _writeSessionStorage(`peer_room_token:${norm}`, token);
}

export function getPeerRoomToken(roomId) {
  const norm = (roomId || '').toUpperCase().trim();
  if (!norm) return null;
  return peerRoomTokens.get(norm) || _readSessionStorage(`peer_room_token:${norm}`);
}

function _setReverseSessionToken(sessionId, token) {
  if (!sessionId || !token) return;
  reverseSessionTokens.set(sessionId, token);
  _writeSessionStorage(`reverse_session_token:${sessionId}`, token);
}

function _getReverseSessionToken(sessionId) {
  if (!sessionId) return null;
  return reverseSessionTokens.get(sessionId) || _readSessionStorage(`reverse_session_token:${sessionId}`);
}

export const reverseInterviewApi = {
  setPeerRoomToken,
  getPeerRoomToken,

  /**
   * Starts a reverse mock interview session where user tests AI applicant Alex.
   */
  async start(role = 'Software Engineer', difficulty = 'Intermediate') {
    const res = await authenticatedFetch(`${API_BASE_URL}/interviews/reverse/start`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ role, difficulty })
    });
    if (!res.ok) {
      throw new Error(`Failed to start reverse interview: ${res.statusText}`);
    }
    const data = await res.json();
    if (data?.session?.session_id && data?.session_token) {
      _setReverseSessionToken(data.session.session_id, data.session_token);
    }
    return data;
  },

  /**
   * User poses a question, probe, or hint to candidate Alex.
   */
  async ask(sessionId, message, sessionToken = null) {
    const token = sessionToken || _getReverseSessionToken(sessionId);
    const headers = { 'Content-Type': 'application/json' };
    if (token) {
      headers['X-Reverse-Session-Token'] = token;
    }
    const res = await authenticatedFetch(`${API_BASE_URL}/interviews/reverse/ask`, {
      method: 'POST',
      headers,
      body: JSON.stringify({
        session_id: sessionId,
        message,
        ...(token ? { session_token: token } : {})
      })
    });
    if (!res.ok) {
      throw new Error(`Failed to send question to candidate: ${res.statusText}`);
    }
    return res.json();
  },

  /**
   * Concludes the reverse interview session and grades the user's interviewing skills.
   */
  async finish(sessionId, sessionToken = null) {
    const token = sessionToken || _getReverseSessionToken(sessionId);
    const headers = { 'Content-Type': 'application/json' };
    if (token) {
      headers['X-Reverse-Session-Token'] = token;
    }
    const res = await authenticatedFetch(`${API_BASE_URL}/interviews/reverse/finish`, {
      method: 'POST',
      headers,
      body: JSON.stringify({
        session_id: sessionId,
        ...(token ? { session_token: token } : {})
      })
    });
    if (!res.ok) {
      throw new Error(`Failed to finish reverse interview: ${res.statusText}`);
    }
    return res.json();
  },

  /**
   * Creates a new collaborative peer interview room.
   */
  async createPeerRoom(role = 'Software Engineer', difficulty = 'Intermediate', topic = null) {
    const res = await authenticatedFetch(`${API_BASE_URL}/peer-rooms/create`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ role, difficulty, topic })
    });
    if (!res.ok) {
      throw new Error(`Failed to create peer room: ${res.statusText}`);
    }
    const data = await res.json();
    if (data?.room_id && data?.room_token) {
      setPeerRoomToken(data.room_id, data.room_token);
    }
    return data;
  },

  /**
   * Retrieves status and participant metadata of a peer room.
   */
  async getPeerRoom(roomId, roomToken = null) {
    const token = roomToken || getPeerRoomToken(roomId);
    const headers = token ? { 'X-Room-Token': token } : {};
    const res = await authenticatedFetch(`${API_BASE_URL}/peer-rooms/${roomId}`, { headers });
    if (!res.ok) {
      throw new Error(`Failed to get peer room info: ${res.statusText}`);
    }
    return res.json();
  },

  /**
   * Generates or retrieves the joint 360° evaluation report for a peer room.
   */
  async getPeerReport(roomId, roomToken = null) {
    const token = roomToken || getPeerRoomToken(roomId);
    const headers = token ? { 'X-Room-Token': token } : {};
    try {
      const getRes = await authenticatedFetch(`${API_BASE_URL}/peer-rooms/${roomId}/report`, {
        method: 'GET',
        headers
      });
      if (getRes.ok) {
        return getRes.json();
      }
    } catch {
      // Fall through to POST if GET fails
    }
    const res = await authenticatedFetch(`${API_BASE_URL}/peer-rooms/${roomId}/report`, {
      method: 'POST',
      headers
    });
    if (!res.ok) {
      throw new Error(`Failed to fetch peer report: ${res.statusText}`);
    }
    return res.json();
  }
};
