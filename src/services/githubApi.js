/**
 * Frontend API client for GitHub Repository Ingestion, Project Review Agent,
 * and Implementation-Based Interview Questions.
 */

import { API_BASE_URL, authenticatedFetch } from './apiConfig';
import { storageService } from '../utils/storage/storageService';

const parseDetail = async (res, fallback) => {
  const err = await res.json().catch(() => ({}));
  return err?.detail || fallback;
};

export const githubApi = {
  async getStatus() {
    const res = await authenticatedFetch(`${API_BASE_URL}/github/status`, {
      headers: { Accept: 'application/json', ...storageService.getAuthHeaders() }
    });
    if (!res.ok) throw new Error(await parseDetail(res, `HTTP ${res.status}`));
    return res.json();
  },

  async startConnect({ includePrivate = false, redirectUri, redirectTo = '/projects', autoAnalyzeLimit = 5 } = {}) {
    const res = await authenticatedFetch(`${API_BASE_URL}/github/connect/start`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...storageService.getAuthHeaders() },
      body: JSON.stringify({
        include_private: Boolean(includePrivate),
        redirect_uri: redirectUri || `${window.location.origin}/login`,
        redirect_to: redirectTo,
        auto_analyze_limit: autoAnalyzeLimit
      })
    });
    if (!res.ok) throw new Error(await parseDetail(res, 'Could not start GitHub repository connection.'));
    return res.json();
  },

  async completeConnect({ code, state, redirectUri } = {}) {
    const res = await authenticatedFetch(`${API_BASE_URL}/github/connect/callback`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...storageService.getAuthHeaders() },
      body: JSON.stringify({
        code,
        state,
        redirect_uri: redirectUri || `${window.location.origin}/login`
      })
    });
    if (!res.ok) throw new Error(await parseDetail(res, 'Could not complete GitHub repository connection.'));
    return res.json();
  },

  async syncPublicRepos(username = null) {
    const q = username ? `?username=${encodeURIComponent(username)}` : '';
    const res = await authenticatedFetch(`${API_BASE_URL}/github/sync-public${q}`, {
      method: 'POST',
      headers: { Accept: 'application/json', ...storageService.getAuthHeaders() }
    });
    if (!res.ok) throw new Error(await parseDetail(res, 'Could not sync public GitHub repositories.'));
    return res.json();
  },

  async triggerSync({ autoAnalyze = true, maxAnalyze = 5, forceRefresh = false } = {}) {
    const res = await authenticatedFetch(`${API_BASE_URL}/github/sync`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...storageService.getAuthHeaders() },
      body: JSON.stringify({
        auto_analyze: autoAnalyze,
        max_analyze: maxAnalyze,
        force_refresh: forceRefresh
      })
    });
    if (!res.ok) throw new Error(await parseDetail(res, 'Could not start GitHub sync.'));
    return res.json();
  },

  async getJob(jobId) {
    const res = await authenticatedFetch(`${API_BASE_URL}/github/jobs/${encodeURIComponent(jobId)}`, {
      headers: { Accept: 'application/json', ...storageService.getAuthHeaders() }
    });
    if (!res.ok) throw new Error(await parseDetail(res, 'Could not load job status.'));
    return res.json();
  },

  async listRepos({ search = '', language = '', visibility = '', includeForks = true, includeArchived = true } = {}) {
    const params = new URLSearchParams();
    if (search) params.set('search', search);
    if (language) params.set('language', language);
    if (visibility) params.set('visibility', visibility);
    params.set('include_forks', String(includeForks));
    params.set('include_archived', String(includeArchived));
    const res = await authenticatedFetch(`${API_BASE_URL}/github/repos?${params.toString()}`, {
      headers: { Accept: 'application/json', ...storageService.getAuthHeaders() }
    });
    if (!res.ok) throw new Error(await parseDetail(res, 'Could not fetch repositories.'));
    return res.json();
  },

  async getRepoDetail(repoId) {
    const res = await authenticatedFetch(`${API_BASE_URL}/github/repos/${encodeURIComponent(repoId)}`, {
      headers: { Accept: 'application/json', ...storageService.getAuthHeaders() }
    });
    if (!res.ok) throw new Error(await parseDetail(res, 'Could not fetch repository analysis.'));
    return res.json();
  },

  async analyzeRepo(repoId, force = false) {
    const res = await authenticatedFetch(`${API_BASE_URL}/github/repos/${encodeURIComponent(repoId)}/analyze`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...storageService.getAuthHeaders() },
      body: JSON.stringify({ force })
    });
    if (!res.ok) throw new Error(await parseDetail(res, 'Could not launch project review agent.'));
    return res.json();
  },

  async analyzeBatch(repoIds, force = false) {
    const res = await authenticatedFetch(`${API_BASE_URL}/github/repos/analyze-batch`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...storageService.getAuthHeaders() },
      body: JSON.stringify({ repo_ids: repoIds, force })
    });
    if (!res.ok) throw new Error(await parseDetail(res, 'Could not launch batch analysis.'));
    return res.json();
  },

  async listQuestions({ repoId = '', category = '', difficulty = '' } = {}) {
    const params = new URLSearchParams();
    if (repoId) params.set('repo_id', repoId);
    if (category) params.set('category', category);
    if (difficulty) params.set('difficulty', difficulty);
    const qs = params.toString();
    const res = await authenticatedFetch(`${API_BASE_URL}/github/questions${qs ? `?${qs}` : ''}`, {
      headers: { Accept: 'application/json', ...storageService.getAuthHeaders() }
    });
    if (!res.ok) throw new Error(await parseDetail(res, 'Could not fetch project interview questions.'));
    return res.json();
  },

  async disconnect(deleteData = false) {
    const res = await authenticatedFetch(`${API_BASE_URL}/github/connection?delete_data=${deleteData ? 'true' : 'false'}`, {
      method: 'DELETE',
      headers: { Accept: 'application/json', ...storageService.getAuthHeaders() }
    });
    if (!res.ok) throw new Error(await parseDetail(res, 'Could not disconnect GitHub.'));
    return res.json();
  }
};
