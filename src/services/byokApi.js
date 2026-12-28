/**
 * BYOK (Bring Your Own Key) Client Service
 * Allows candidates to store, inspect (masked hints only), and delete personal Gemini/Groq keys.
 */

import { authenticatedFetch, API_BASE_URL } from './apiConfig';

export const byokApi = {
  async listKeys() {
    const res = await authenticatedFetch(`${API_BASE_URL}/ai/keys`, {
      headers: { Accept: 'application/json' }
    });
    if (!res.ok) throw new Error(`Failed to load BYOK key status (HTTP ${res.status})`);
    return res.json();
  },

  async saveKey(provider, apiKey, modelOverride = null) {
    const res = await authenticatedFetch(`${API_BASE_URL}/ai/keys/${encodeURIComponent(provider)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify({ api_key: apiKey, model_override: modelOverride || null })
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `Could not save key (HTTP ${res.status})`);
    }
    return res.json();
  },

  async deleteKey(provider) {
    const res = await authenticatedFetch(`${API_BASE_URL}/ai/keys/${encodeURIComponent(provider)}`, {
      method: 'DELETE',
      headers: { Accept: 'application/json' }
    });
    if (!res.ok) throw new Error(`Could not remove key (HTTP ${res.status})`);
    return res.json();
  }
};
