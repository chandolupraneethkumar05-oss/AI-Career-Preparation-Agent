/**
 * Centralized API Base URL Configuration
 * Resolves API URL dynamically:
 * - In local dev with Vite: Uses '/api' (proxied via vite.config.js to http://127.0.0.1:8000)
 * - In production (Render/Docker): Uses '/api' (FastAPI serves both frontend and API on the same origin)
 * - If VITE_API_URL is explicitly configured: Uses the provided environment variable
 */

export const API_BASE_URL = import.meta.env.VITE_API_URL || '/api';

export const BACKEND_BASE_URL = (import.meta.env.VITE_API_URL || '').replace(/\/api\/?$/, '');

import { storageService } from '../utils/storage/storageService';

let demoLoginInFlight = null;
let demoLoginAvailable = null;

async function isDemoLoginEnabled() {
  if (demoLoginAvailable !== null) return demoLoginAvailable;
  try {
    const res = await fetch(`${API_BASE_URL}/auth/providers`);
    if (res.ok) {
      const data = await res.json();
      demoLoginAvailable = Boolean(data?.demo);
      return demoLoginAvailable;
    }
  } catch {
    // If providers check fails transiently, avoid caching false permanently
    return false;
  }
  demoLoginAvailable = false;
  return false;
}

/**
 * Ensures an active JWT access token is present in storage.
 * If missing, lazily initializes an isolated demo session token via /auth/demo-login
 * ONLY when the backend explicitly advertises demo login as enabled (dev environments).
 */
export async function ensureAuthToken(force = false) {
  const existingToken = storageService.getToken();
  if (existingToken) return existingToken;

  // Suppress automatic background demo login if the candidate explicitly logged out
  if (!force && typeof window !== 'undefined' && localStorage.getItem('talentpath_explicit_logout') === 'true') {
    return null;
  }

  if (!force && demoLoginAvailable === false) {
    return null;
  }

  if (demoLoginInFlight) return demoLoginInFlight;

  demoLoginInFlight = (async () => {
    try {
      if (!force) {
        const enabled = await isDemoLoginEnabled();
        if (!enabled) {
          return null;
        }
      }

      const res = await fetch(`${API_BASE_URL}/auth/demo-login`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({})
      });
      if (res.status === 403) {
        demoLoginAvailable = false;
        return null;
      }
      if (res.ok) {
        demoLoginAvailable = true;
        const data = await res.json();
        // Guard against overwriting an authenticated session or explicit logout that raced in flight
        const raceToken = storageService.getToken();
        if (raceToken) {
          return raceToken;
        }
        if (typeof window !== 'undefined' && localStorage.getItem('talentpath_explicit_logout') === 'true') {
          return null;
        }
        if (data.access_token) {
          storageService.setToken(data.access_token);
          if (data.user) {
            storageService.saveCurrentUser(data.user);
          }
          return data.access_token;
        }
      }
    } catch (err) {
      console.warn('[apiConfig] Auto-initialization of demo auth token failed:', err);
    } finally {
      demoLoginInFlight = null;
    }
    return null;
  })();

  return demoLoginInFlight;
}

/**
 * Universal authenticated fetch with automated token attachment.
 * On HTTP 401, clears invalid credentials and dispatches 'auth:unauthorized'
 * event without silently re-authenticating as a demo user.
 */
export async function authenticatedFetch(url, options = {}) {
  let token = storageService.getToken();
  if (!token) {
    token = await ensureAuthToken();
  }

  const headers = new Headers(options.headers || {});
  if (token && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${token}`);
  }

  const response = await fetch(url, { ...options, headers });

  if (response.status === 401) {
    storageService.removeToken();
    if (typeof window !== 'undefined') {
      window.dispatchEvent(new Event('auth:unauthorized'));
    }
  }

  return response;
}


/**
 * Resolves the absolute WebSocket URL matching current origin or VITE_API_URL.
 */
export function getWebSocketUrl(path) {
  let cleanPath = (path || '').startsWith('/') ? path : `/${path || ''}`;
  // Strip duplicate /api prefixes if already included by caller
  if (cleanPath.startsWith('/api/')) {
    cleanPath = cleanPath.slice(4);
  } else if (cleanPath === '/api') {
    cleanPath = '';
  }

  const rawApiUrl = (typeof import.meta !== 'undefined' && import.meta.env?.VITE_API_URL) ? import.meta.env.VITE_API_URL : (API_BASE_URL || '/api');

  if (typeof window === 'undefined') {
    if (rawApiUrl.startsWith('http://') || rawApiUrl.startsWith('https://')) {
      const parsed = new URL(rawApiUrl);
      const wsProto = parsed.protocol === 'https:' ? 'wss:' : 'ws:';
      const basePrefix = parsed.pathname.replace(/\/+$/, '') || '/api';
      return `${wsProto}//${parsed.host}${basePrefix}${cleanPath}`;
    }
    return `ws://127.0.0.1:8000/api${cleanPath}`;
  }

  if (rawApiUrl.startsWith('http://') || rawApiUrl.startsWith('https://')) {
    const parsed = new URL(rawApiUrl);
    const wsProto = parsed.protocol === 'https:' ? 'wss:' : 'ws:';
    const basePrefix = parsed.pathname.replace(/\/+$/, '') || '/api';
    return `${wsProto}//${parsed.host}${basePrefix}${cleanPath}`;
  }

  const isHttps = window.location.protocol === 'https:';
  const wsProto = isHttps ? 'wss://' : 'ws://';
  let basePrefix = rawApiUrl.startsWith('/') ? rawApiUrl.replace(/\/+$/, '') : `/${rawApiUrl}`;
  if (!basePrefix || basePrefix === '/') {
    basePrefix = '/api';
  }
  const wsHost = window.location.hostname.endsWith('.vercel.app')
    ? 'ai-career-agent-jevx.onrender.com'
    : window.location.host;
  return `${wsProto}//${wsHost}${basePrefix}${cleanPath}`;
}
