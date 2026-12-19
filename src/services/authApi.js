/**
 * Authentication API Service
 * Handles candidate sign in, registration, forgot-password token dispatch, and password resets.
 * Cryptographically secured via signed, time-limited JWT tokens with zero API key requirement.
 */

import { API_BASE_URL } from './apiConfig';

const parseErrorDetail = (data, fallback) => {
  if (!data) return fallback;
  if (typeof data === 'string') return data;
  if (typeof data.detail === 'string') return data.detail;
  if (Array.isArray(data.detail)) {
    const msgs = data.detail.map(item => {
      if (typeof item === 'string') return item;
      const loc = Array.isArray(item.loc) ? item.loc : [];
      if (loc.includes('token') && (item.type === 'string_too_short' || (item.msg || '').includes('at least 10'))) {
        return 'Please enter the complete password reset token from your email (at least 10 characters).';
      }
      if (loc.includes('new_password') && item.type === 'string_too_short') {
        return 'New password must be at least 6 characters.';
      }
      return item.msg || item.message || JSON.stringify(item);
    }).filter(Boolean);
    if (msgs.length) return msgs.join('. ');
  }
  if (data.detail && typeof data.detail === 'object') {
    return data.detail.msg || data.detail.message || JSON.stringify(data.detail);
  }
  if (data.message && typeof data.message === 'string') return data.message;
  return fallback;
};

export const authApi = {
  /**
   * Query active authentication providers (Email, Google, GitHub OAuth, SMTP, Demo)
   */
  async getProviders() {
    const res = await fetch(`${API_BASE_URL}/auth/providers`);
    if (!res.ok) {
      return { email: true, google: false, google_client_id: null, github: false, smtp: false, demo: true, _fallback: true };
    }
    return res.json();
  },

  /**
   * Authenticate with a verified Google Identity Services ID token
   */
  async loginWithGoogle(idToken, expectedRole = null) {
    const res = await fetch(`${API_BASE_URL}/auth/google`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        id_token: idToken,
        expected_role: expectedRole || undefined
      })
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(parseErrorDetail(err, 'Google authentication failed. Please verify your account and try again.'));
    }

    return res.json();
  },

  /**
   * Initiate GitHub OAuth 2.0 flow and receive GitHub authorize URL
   */
  async startGithubOAuth({ redirectUri, redirectTo = '/dashboard', expectedRole = null } = {}) {
    const res = await fetch(`${API_BASE_URL}/auth/github/start`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        redirect_uri: redirectUri || undefined,
        redirect_to: redirectTo,
        expected_role: expectedRole || undefined
      })
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(parseErrorDetail(err, 'GitHub Sign-In is currently unavailable.'));
    }

    return res.json();
  },

  /**
   * Complete GitHub OAuth 2.0 callback exchange for an app session JWT
   */
  async completeGithubOAuth({ code, state, redirectUri } = {}) {
    const res = await fetch(`${API_BASE_URL}/auth/github/callback`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        code,
        state,
        redirect_uri: redirectUri || undefined
      })
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(parseErrorDetail(err, 'GitHub authentication failed. Please try again.'));
    }

    return res.json();
  },

  /**
   * Request password recovery token & email dispatch via SMTP
   */
  async forgotPassword(email) {
    const cleanEmail = (email || '').trim().toLowerCase();

    const res = await fetch(`${API_BASE_URL}/auth/forgot-password`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email: cleanEmail })
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(parseErrorDetail(err, 'Could not process password recovery request. Please verify your email.'));
    }

    return res.json();
  },

  /**
   * Complete password reset with one-time signed token
   */
  async resetPassword(token, newPassword) {
    const cleanToken = (token || '').trim();
    if (!cleanToken) {
      throw new Error('A valid password reset token or recovery session is required. Please request a new recovery link.');
    }

    const res = await fetch(`${API_BASE_URL}/auth/reset-password`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        token: cleanToken,
        new_password: newPassword
      })
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(parseErrorDetail(err, 'Could not reset password. The recovery link or token may have expired.'));
    }

    return res.json();
  }
};
