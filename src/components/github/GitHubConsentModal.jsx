import React, { useState } from 'react';
import { ShieldCheck, Lock, Globe, X, Loader2, Sparkles, AlertTriangle } from 'lucide-react';
import GitHubIcon from './GitHubIcon';
import { githubApi } from '../../services/githubApi';

export default function GitHubConsentModal({
  isOpen,
  onClose,
  githubUsername = '',
  oauthConfigured = false,
  onJobStarted
}) {
  const [includePrivate, setIncludePrivate] = useState(false);
  const [usernameInput, setUsernameInput] = useState(githubUsername || '');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');

  if (!isOpen) return null;

  const handleConfirm = async () => {
    setSubmitting(true);
    setError('');
    try {
      // Option 1: Public repos only (safe default, zero write scope)
      if (!includePrivate) {
        if (oauthConfigured && !usernameInput.trim()) {
          sessionStorage.setItem('talentpath_oauth_flow', 'github_connect');
          sessionStorage.setItem('talentpath_oauth_redirect', '/projects');
          const { authorize_url } = await githubApi.startConnect({
            includePrivate: false,
            redirectUri: `${window.location.origin}/login`,
            redirectTo: '/projects',
            autoAnalyzeLimit: 5
          });
          window.location.assign(authorize_url);
          return;
        }
        const job = await githubApi.syncPublicRepos(usernameInput.trim() || githubUsername || null);
        onJobStarted?.(job);
        onClose?.();
        return;
      }

      // Option 2: Optional full repo scope (private + public) via GitHub OAuth
      sessionStorage.setItem('talentpath_oauth_flow', 'github_connect');
      sessionStorage.setItem('talentpath_oauth_redirect', '/projects');
      const { authorize_url } = await githubApi.startConnect({
        includePrivate: true,
        redirectUri: `${window.location.origin}/login`,
        redirectTo: '/projects',
        autoAnalyzeLimit: 5
      });
      window.location.assign(authorize_url);
    } catch (err) {
      setError(err.message || 'Could not start GitHub repository import.');
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-sm">
      <div className="w-full max-w-lg rounded-2xl bg-[var(--theme-card,#FFFDF9)] border border-[var(--theme-border,#E5E0D5)] shadow-2xl p-6 space-y-5">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-slate-900 text-white flex items-center justify-center shrink-0">
              <GitHubIcon className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-lg font-serif font-bold text-[var(--theme-text,#1F1B16)]">
                Connect Your GitHub Repositories
              </h2>
              <p className="text-xs text-[var(--theme-text-muted,#70685E)]">
                Catalog all repos, launch the review agent on your top 5, and generate project-specific interview questions.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-600 hover:bg-slate-100 cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="space-y-3">
          <button
            type="button"
            onClick={() => setIncludePrivate(false)}
            className={`w-full text-left p-4 rounded-xl border transition-all cursor-pointer ${
              !includePrivate
                ? 'border-emerald-600 bg-emerald-50/70 ring-2 ring-emerald-500/20'
                : 'border-[var(--theme-border,#E5E0D5)] hover:bg-slate-50'
            }`}
          >
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 font-semibold text-sm text-slate-900">
                <Globe className="w-4 h-4 text-emerald-700" />
                <span>Public Repositories Only</span>
              </div>
              <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-emerald-100 text-emerald-800">
                Recommended • Default
              </span>
            </div>
            <p className="text-xs text-slate-600 mt-1.5 leading-relaxed">
              Reads public repo metadata, READMEs, dependency manifests, and key source files with zero write permissions.
            </p>
          </button>

          <button
            type="button"
            onClick={() => setIncludePrivate(true)}
            className={`w-full text-left p-4 rounded-xl border transition-all cursor-pointer ${
              includePrivate
                ? 'border-indigo-600 bg-indigo-50/70 ring-2 ring-indigo-500/20'
                : 'border-[var(--theme-border,#E5E0D5)] hover:bg-slate-50'
            }`}
          >
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 font-semibold text-sm text-slate-900">
                <Lock className="w-4 h-4 text-indigo-700" />
                <span>All Repositories (Public + Private)</span>
              </div>
              <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-indigo-100 text-indigo-800">
                Optional
              </span>
            </div>
            <p className="text-xs text-slate-600 mt-1.5 leading-relaxed">
              Requests GitHub&apos;s <code className="px-1 py-0.5 bg-slate-200/70 rounded text-[10px]">repo</code> OAuth scope so private projects can also be inspected. Note: GitHub has no read-only private OAuth scope — our backend strictly performs read-only API calls, encrypts your token at rest, and lets you revoke anytime.
            </p>
          </button>
        </div>

        {!includePrivate && (
          <div className="space-y-1.5">
            <label className="block text-xs font-semibold text-[var(--theme-text-muted,#70685E)]">
              GitHub Username (for public repos)
            </label>
            <input
              type="text"
              value={usernameInput}
              onChange={(e) => setUsernameInput(e.target.value)}
              placeholder="e.g. octocat"
              className="w-full px-3 py-2 rounded-lg border border-[var(--theme-border,#E5E0D5)] bg-white text-sm text-slate-900 focus:outline-none focus:border-emerald-600"
            />
          </div>
        )}

        <div className="p-3 rounded-lg bg-slate-50 border border-slate-200 text-[11px] text-slate-600 flex items-start gap-2">
          <ShieldCheck className="w-4 h-4 text-emerald-700 shrink-0 mt-0.5" />
          <span>
            No repositories are cloned or executed. The agent inspects only file structure, README, manifests, and up to 8 key source files per project (auto-analyzing top 5 first; remaining repos available on demand).
          </span>
        </div>

        {error && (
          <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-xs text-red-800 flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <div className="flex items-center justify-end gap-2.5 pt-2 border-t border-[var(--theme-border,#E5E0D5)]">
          <button
            type="button"
            onClick={onClose}
            className="px-4 py-2 rounded-lg border border-[var(--theme-border,#E5E0D5)] text-xs font-semibold text-slate-700 hover:bg-slate-50 cursor-pointer"
          >
            Maybe Later
          </button>
          <button
            type="button"
            disabled={submitting || (includePrivate && !oauthConfigured)}
            onClick={handleConfirm}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 disabled:opacity-50 text-white text-xs font-semibold cursor-pointer"
          >
            {submitting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Sparkles className="w-3.5 h-3.5" />}
            <span>{includePrivate ? 'Authorize Private + Public Repos' : 'Import & Analyze Public Repos'}</span>
          </button>
        </div>
      </div>
    </div>
  );
}
