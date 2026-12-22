import React, { useEffect, useState, useCallback, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  RefreshCw,
  Sparkles,
  CheckCircle2,
  AlertCircle,
  Search,
  Star,
  GitFork,
  ExternalLink,
  Copy,
  Check,
  ShieldCheck,
  Lock,
  Globe,
  Mic,
  Trash2,
  ChevronDown,
  ChevronUp,
  FileCode2,
  Wrench,
  HelpCircle,
  Loader2,
  Archive
} from 'lucide-react';
import GlassCard from '../components/GlassCard';
import GradientButton from '../components/GradientButton';
import Badge from '../components/Badge';
import ProgressBar from '../components/ProgressBar';
import GenerationSourceBadge from '../components/GenerationSourceBadge';
import GitHubConsentModal from '../components/github/GitHubConsentModal';
import GitHubIcon from '../components/github/GitHubIcon';
import { githubApi } from '../services/githubApi';
import { useAuth } from '../context/AuthContext';

const SEVERITY_STYLES = {
  high: 'bg-rose-50 border-rose-200 text-rose-800',
  medium: 'bg-amber-50 border-amber-200 text-amber-800',
  low: 'bg-slate-50 border-slate-200 text-slate-700'
};

export default function GitHubProjectsPage() {
  const { user } = useAuth();
  const navigate = useNavigate();

  const [status, setStatus] = useState(null);
  const [repos, setRepos] = useState([]);
  const [allQuestions, setAllQuestions] = useState([]);
  const [selectedRepoId, setSelectedRepoId] = useState(null);
  const [repoDetail, setRepoDetail] = useState(null);
  const [detailLoading, setDetailLoading] = useState(false);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [activeTab, setActiveTab] = useState('repos'); // repos | questions | connection
  const [detailTab, setDetailTab] = useState('improvements'); // overview | improvements | questions | bullets
  const [showConsentModal, setShowConsentModal] = useState(false);

  // Filters
  const [search, setSearch] = useState('');
  const [languageFilter, setLanguageFilter] = useState('');
  const [visibilityFilter, setVisibilityFilter] = useState('');
  const [includeForks, setIncludeForks] = useState(false);
  const [includeArchived, setIncludeArchived] = useState(false);
  const [questionCategory, setQuestionCategory] = useState('');
  const [questionDifficulty, setQuestionDifficulty] = useState('');

  // Active job polling
  const [activeJob, setActiveJob] = useState(null);
  const pollTimerRef = useRef(null);

  const [expandedQ, setExpandedQ] = useState({});
  const [copiedBullet, setCopiedBullet] = useState(null);
  const [disconnecting, setDisconnecting] = useState(false);
  const [syncing, setSyncing] = useState(false);

  const loadAll = useCallback(async () => {
    try {
      const [st, repoList, qs] = await Promise.all([
        githubApi.getStatus(),
        githubApi.listRepos({
          includeForks,
          includeArchived
        }),
        githubApi.listQuestions()
      ]);
      setStatus(st);
      setRepos(repoList || []);
      setAllQuestions(qs || []);
      if (st?.active_job && ['queued', 'running'].includes(st.active_job.status)) {
        setActiveJob(st.active_job);
      } else if (st?.active_job) {
        setActiveJob(st.active_job);
      }
      if (st?.needs_repo_consent) {
        const params = new URLSearchParams(window.location.search);
        if (params.get('onboarding') === 'github') {
          setShowConsentModal(true);
        }
      }
      setError('');
    } catch (err) {
      setError(err.message || 'Could not load GitHub projects.');
    } finally {
      setLoading(false);
    }
  }, [includeForks, includeArchived]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  // Poll DB-backed job progress while active
  useEffect(() => {
    if (!activeJob?.id || !['queued', 'running'].includes(activeJob.status)) {
      if (pollTimerRef.current) clearInterval(pollTimerRef.current);
      return undefined;
    }

    pollTimerRef.current = setInterval(async () => {
      try {
        const updated = await githubApi.getJob(activeJob.id);
        setActiveJob(updated);
        if (!['queued', 'running'].includes(updated.status)) {
          clearInterval(pollTimerRef.current);
          await loadAll();
          if (selectedRepoId) {
            githubApi.getRepoDetail(selectedRepoId).then(setRepoDetail).catch(() => {});
          }
        }
      } catch {
        clearInterval(pollTimerRef.current);
      }
    }, 2000);

    return () => {
      if (pollTimerRef.current) clearInterval(pollTimerRef.current);
    };
  }, [activeJob?.id, activeJob?.status, loadAll, selectedRepoId]);

  const openRepoDetail = async (repoId) => {
    setSelectedRepoId(repoId);
    setDetailLoading(true);
    setDetailTab('improvements');
    try {
      const detail = await githubApi.getRepoDetail(repoId);
      setRepoDetail(detail);
    } catch (err) {
      setError(err.message || 'Could not load repository details.');
    } finally {
      setDetailLoading(false);
    }
  };

  const handleAnalyzeRepo = async (repoId, force = false) => {
    try {
      const job = await githubApi.analyzeRepo(repoId, force);
      setActiveJob(job);
      setRepos((prev) =>
        prev.map((r) => (r.id === repoId ? { ...r, analysis_status: 'queued' } : r))
      );
    } catch (err) {
      setError(err.message || 'Failed to queue analysis.');
    }
  };

  const handleSyncNow = async () => {
    setSyncing(true);
    setError('');
    try {
      const job = await githubApi.triggerSync({ autoAnalyze: true, maxAnalyze: 5 });
      setActiveJob(job);
    } catch (err) {
      setError(err.message || 'Failed to start sync.');
    } finally {
      setSyncing(false);
    }
  };

  const handleDisconnect = async (deleteData = false) => {
    setDisconnecting(true);
    try {
      await githubApi.disconnect(deleteData);
      setSelectedRepoId(null);
      setRepoDetail(null);
      await loadAll();
    } catch (err) {
      setError(err.message || 'Failed to disconnect GitHub.');
    } finally {
      setDisconnecting(false);
    }
  };

  const handleCopy = (id, text) => {
    navigator.clipboard.writeText(text);
    setCopiedBullet(id);
    setTimeout(() => setCopiedBullet(null), 1800);
  };

  const handlePracticeRepo = (repoId) => {
    navigate(`/interview-setup?repo=${encodeURIComponent(repoId)}`);
  };

  const languages = Array.from(new Set(repos.map((r) => r.primary_language).filter(Boolean))).sort();
  const filteredRepos = repos.filter((r) => {
    if (search && !`${r.name} ${r.description || ''}`.toLowerCase().includes(search.toLowerCase())) return false;
    if (languageFilter && r.primary_language !== languageFilter) return false;
    if (visibilityFilter && r.visibility !== visibilityFilter) return false;
    return true;
  });

  const filteredQuestions = allQuestions.filter((q) => {
    if (questionCategory && q.category !== questionCategory) return false;
    if (questionDifficulty && q.difficulty !== questionDifficulty) return false;
    return true;
  });

  const isJobRunning = activeJob && ['queued', 'running'].includes(activeJob.status);

  if (loading) {
    return (
      <div className="max-w-6xl mx-auto p-8 text-center space-y-3">
        <Loader2 className="w-7 h-7 animate-spin mx-auto text-emerald-700" />
        <p className="text-sm text-[var(--theme-text-muted,#70685E)]">Loading GitHub projects workspace...</p>
      </div>
    );
  }

  return (
    <div className="max-w-6xl mx-auto space-y-6 pb-16">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-[var(--theme-border,#E5E0D5)] pb-5">
        <div>
          <div className="flex items-center gap-2 mb-1">
            <span className="text-xs font-mono font-bold uppercase tracking-wider text-emerald-700">
              GitHub Portfolio • Autonomous Review Agent
            </span>
          </div>
          <h1 className="text-3xl font-serif font-bold text-[var(--theme-text,#1F1B16)] tracking-tight flex items-center gap-2.5">
            <GitHubIcon className="w-7 h-7" />
            <span>GitHub Projects &amp; Code Review</span>
          </h1>
          <p className="text-sm text-[var(--theme-text-muted,#70685E)] mt-1">
            Acquire your repositories, run read-only project quality reviews, and practice implementation-based interview questions tailored to {user?.targetRole || 'your target role'}.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {status?.connected ? (
            <>
              <button
                type="button"
                onClick={handleSyncNow}
                disabled={syncing || isJobRunning}
                className="inline-flex items-center gap-2 px-3.5 py-2 rounded-lg border border-[var(--theme-border,#E5E0D5)] bg-white hover:bg-slate-50 text-xs font-semibold text-slate-800 disabled:opacity-50 cursor-pointer"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${isJobRunning ? 'animate-spin' : ''}`} />
                <span>Sync &amp; Review Top 5</span>
              </button>
              <button
                type="button"
                onClick={() => setShowConsentModal(true)}
                className="inline-flex items-center gap-2 px-3.5 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold cursor-pointer"
              >
                {status.include_private ? <Lock className="w-3.5 h-3.5" /> : <Globe className="w-3.5 h-3.5" />}
                <span>{status.include_private ? 'Private + Public' : 'Upgrade to Private'}</span>
              </button>
            </>
          ) : (
            <GradientButton
              variant="primary"
              size="md"
              icon={GitHubIcon}
              onClick={() => setShowConsentModal(true)}
            >
              Connect GitHub Repositories
            </GradientButton>
          )}
        </div>
      </div>

      {error && (
        <div className="p-3.5 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-800 flex items-center gap-2">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Live DB-backed job progress banner */}
      {activeJob && (isJobRunning || activeJob.status === 'partial' || activeJob.status === 'failed') && (
        <GlassCard className="p-4 border-emerald-300 bg-emerald-50/40 space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="flex items-center gap-2 font-semibold text-slate-900">
              {isJobRunning ? (
                <Loader2 className="w-4 h-4 animate-spin text-emerald-700" />
              ) : (
                <AlertCircle className="w-4 h-4 text-amber-600" />
              )}
              <span>
                Project Review Agent: {activeJob.current_stage || activeJob.status}
              </span>
              {activeJob.current_repo && (
                <span className="font-mono text-[11px] text-emerald-800 bg-emerald-100 px-2 py-0.5 rounded">
                  {activeJob.current_repo}
                </span>
              )}
            </div>
            <span className="font-mono text-[11px] text-slate-600">
              {activeJob.processed_repos}/{activeJob.total_repos} processed ({activeJob.progress_percent}%)
            </span>
          </div>
          <ProgressBar value={activeJob.progress_percent} height="h-2" />
          {activeJob.error_summary && (
            <p className="text-[11px] text-amber-800">{activeJob.error_summary}</p>
          )}
        </GlassCard>
      )}

      {/* Onboarding card when not connected */}
      {!status?.connected && (
        <GlassCard className="p-8 text-center space-y-5 border-dashed border-2 border-[var(--theme-border,#E5E0D5)]">
          <div className="w-14 h-14 mx-auto rounded-2xl bg-slate-900 text-white flex items-center justify-center">
            <GitHubIcon className="w-7 h-7" />
          </div>
          <div className="max-w-xl mx-auto space-y-2">
            <h2 className="text-xl font-serif font-bold text-[var(--theme-text,#1F1B16)]">
              Turn Your Real GitHub Code Into Interview Prep
            </h2>
            <p className="text-sm text-[var(--theme-text-muted,#70685E)] leading-relaxed">
              Once you allow access, TalentPath catalogs every repository on your account, automatically launches a safe read-only review agent on your top 5 active projects, highlights concrete code/testing/security improvements, and suggests implementation-grounded interview questions.
            </p>
          </div>
          <div className="flex flex-wrap items-center justify-center gap-3 text-xs text-slate-600">
            <span className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-emerald-50 border border-emerald-200 text-emerald-800 font-medium">
              <Globe className="w-3.5 h-3.5" /> Public repos by default (read-only)
            </span>
            <span className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-indigo-50 border border-indigo-200 text-indigo-800 font-medium">
              <Lock className="w-3.5 h-3.5" /> Private repos optional
            </span>
            <span className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-slate-100 border border-slate-200 text-slate-700 font-medium">
              <ShieldCheck className="w-3.5 h-3.5" /> Never clones or executes code
            </span>
          </div>
          <div>
            <GradientButton variant="primary" size="md" icon={Sparkles} onClick={() => setShowConsentModal(true)}>
              Allow Access &amp; Launch Review Agent
            </GradientButton>
          </div>
        </GlassCard>
      )}

      {/* KPI Summary & Tabs when connected or has repos */}
      {(status?.connected || repos.length > 0) && (
        <>
          <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
            <GlassCard className="p-4 text-center">
              <span className="text-[10px] font-mono uppercase text-slate-500 font-bold">Total Repos</span>
              <p className="text-2xl font-serif font-bold text-slate-900 mt-1">{status?.total_repos ?? repos.length}</p>
            </GlassCard>
            <GlassCard className="p-4 text-center">
              <span className="text-[10px] font-mono uppercase text-slate-500 font-bold">Reviewed</span>
              <p className="text-2xl font-serif font-bold text-emerald-700 mt-1">{status?.analyzed_repos ?? 0}</p>
            </GlassCard>
            <GlassCard className="p-4 text-center">
              <span className="text-[10px] font-mono uppercase text-slate-500 font-bold">Avg Health</span>
              <p className="text-2xl font-serif font-bold text-slate-900 mt-1">
                {status?.avg_health_score != null ? `${status.avg_health_score}` : '—'}
                {status?.avg_health_score != null && <span className="text-xs text-slate-500">/100</span>}
              </p>
            </GlassCard>
            <GlassCard className="p-4 text-center">
              <span className="text-[10px] font-mono uppercase text-slate-500 font-bold">Questions Ready</span>
              <p className="text-2xl font-serif font-bold text-indigo-700 mt-1">{status?.total_questions ?? allQuestions.length}</p>
            </GlassCard>
            <GlassCard className="p-4 text-center col-span-2 lg:col-span-1">
              <span className="text-[10px] font-mono uppercase text-slate-500 font-bold">Access Scope</span>
              <p className="text-xs font-semibold text-slate-800 mt-2 inline-flex items-center gap-1 justify-center">
                {status?.include_private ? <Lock className="w-3.5 h-3.5 text-indigo-600" /> : <Globe className="w-3.5 h-3.5 text-emerald-600" />}
                {status?.include_private ? 'Public + Private' : 'Public Only'}
              </p>
            </GlassCard>
          </div>

          {/* Primary Tab Switcher */}
          <div className="flex items-center gap-2 border-b border-[var(--theme-border,#E5E0D5)]">
            {[
              { id: 'repos', label: `Repositories (${repos.length})`, icon: FileCode2 },
              { id: 'questions', label: `Project Interview Questions (${allQuestions.length})`, icon: HelpCircle },
              { id: 'connection', label: 'Connection & Privacy', icon: ShieldCheck }
            ].map((t) => {
              const Icon = t.icon;
              return (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => setActiveTab(t.id)}
                  className={`inline-flex items-center gap-2 px-4 py-2.5 text-xs font-semibold border-b-2 transition-colors cursor-pointer ${
                    activeTab === t.id
                      ? 'border-emerald-700 text-emerald-800'
                      : 'border-transparent text-slate-500 hover:text-slate-800'
                  }`}
                >
                  <Icon className="w-3.5 h-3.5" />
                  <span>{t.label}</span>
                </button>
              );
            })}
          </div>

          {/* TAB 1: REPOSITORIES */}
          {activeTab === 'repos' && (
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
              <div className={`${selectedRepoId ? 'lg:col-span-5' : 'lg:col-span-12'} space-y-4`}>
                {/* Filter controls */}
                <div className="flex flex-wrap items-center gap-2">
                  <div className="relative flex-1 min-w-[200px]">
                    <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                    <input
                      type="text"
                      value={search}
                      onChange={(e) => setSearch(e.target.value)}
                      placeholder="Filter repositories..."
                      className="w-full pl-8 pr-3 py-2 rounded-lg border border-[var(--theme-border,#E5E0D5)] bg-white text-xs focus:outline-none focus:border-emerald-600"
                    />
                  </div>
                  <select
                    value={languageFilter}
                    onChange={(e) => setLanguageFilter(e.target.value)}
                    className="px-2.5 py-2 rounded-lg border border-[var(--theme-border,#E5E0D5)] bg-white text-xs"
                  >
                    <option value="">All languages</option>
                    {languages.map((lang) => (
                      <option key={lang} value={lang}>{lang}</option>
                    ))}
                  </select>
                  <select
                    value={visibilityFilter}
                    onChange={(e) => setVisibilityFilter(e.target.value)}
                    className="px-2.5 py-2 rounded-lg border border-[var(--theme-border,#E5E0D5)] bg-white text-xs"
                  >
                    <option value="">All visibility</option>
                    <option value="public">Public</option>
                    <option value="private">Private</option>
                  </select>
                  <label className="inline-flex items-center gap-1.5 text-[11px] text-slate-600 cursor-pointer px-2">
                    <input type="checkbox" checked={includeForks} onChange={(e) => setIncludeForks(e.target.checked)} />
                    Forks
                  </label>
                  <label className="inline-flex items-center gap-1.5 text-[11px] text-slate-600 cursor-pointer px-2">
                    <input type="checkbox" checked={includeArchived} onChange={(e) => setIncludeArchived(e.target.checked)} />
                    Archived
                  </label>
                </div>

                {filteredRepos.length === 0 ? (
                  <GlassCard className="p-8 text-center text-xs text-slate-500">
                    No repositories match the current filters.
                  </GlassCard>
                ) : (
                  <div className={`grid gap-3 ${selectedRepoId ? 'grid-cols-1' : 'grid-cols-1 md:grid-cols-2'}`}>
                    {filteredRepos.map((repo) => {
                      const isSelected = repo.id === selectedRepoId;
                      return (
                        <GlassCard
                          key={repo.id}
                          className={`p-4 space-y-3 transition-all border ${
                            isSelected ? 'border-emerald-600 ring-2 ring-emerald-500/15' : 'border-[var(--theme-border,#E5E0D5)] hover:border-slate-300'
                          }`}
                        >
                          <div className="flex items-start justify-between gap-2">
                            <div className="min-w-0">
                              <button
                                type="button"
                                onClick={() => openRepoDetail(repo.id)}
                                className="font-serif font-bold text-sm text-slate-900 hover:text-emerald-700 truncate block text-left cursor-pointer"
                              >
                                {repo.name}
                              </button>
                              <div className="flex flex-wrap items-center gap-1.5 mt-1 text-[10px] text-slate-500">
                                {repo.primary_language && (
                                  <span className="px-1.5 py-0.5 rounded bg-slate-100 text-slate-700 font-mono">
                                    {repo.primary_language}
                                  </span>
                                )}
                                <span className="inline-flex items-center gap-0.5">
                                  {repo.visibility === 'private' ? <Lock className="w-2.5 h-2.5" /> : <Globe className="w-2.5 h-2.5" />}
                                  {repo.visibility}
                                </span>
                                {repo.is_fork && (
                                  <span className="inline-flex items-center gap-0.5"><GitFork className="w-2.5 h-2.5" /> fork</span>
                                )}
                                {repo.is_archived && (
                                  <span className="inline-flex items-center gap-0.5"><Archive className="w-2.5 h-2.5" /> archived</span>
                                )}
                                <span className="inline-flex items-center gap-0.5"><Star className="w-2.5 h-2.5" /> {repo.stars_count}</span>
                              </div>
                            </div>
                            <div className="shrink-0 text-right">
                              {repo.health_score != null ? (
                                <span className={`px-2 py-0.5 rounded font-mono text-xs font-bold border ${
                                  repo.health_score >= 75
                                    ? 'bg-emerald-50 border-emerald-200 text-emerald-800'
                                    : repo.health_score >= 50
                                      ? 'bg-amber-50 border-amber-200 text-amber-800'
                                      : 'bg-rose-50 border-rose-200 text-rose-800'
                                }`}>
                                  {repo.health_score}/100
                                </span>
                              ) : (
                                <Badge variant="neutral" size="sm">{repo.analysis_status}</Badge>
                              )}
                            </div>
                          </div>

                          {repo.description && (
                            <p className="text-xs text-slate-600 line-clamp-2">{repo.description}</p>
                          )}

                          {repo.analysis_status === 'completed' && (
                            <div className="flex flex-wrap items-center gap-2 text-[11px]">
                              <span className="text-amber-800 font-medium">{repo.improvements_count} improvement(s)</span>
                              <span className="text-slate-300">•</span>
                              <span className="text-indigo-700 font-medium">{repo.questions_count} question(s)</span>
                              <GenerationSourceBadge
                                usedExternalApi={repo.used_external_api}
                                generationSource={repo.generation_source}
                                generationNotice={repo.generation_notice}
                              />
                            </div>
                          )}

                          <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-slate-100">
                            <button
                              type="button"
                              onClick={() => openRepoDetail(repo.id)}
                              className="px-2.5 py-1.5 rounded-md bg-slate-100 hover:bg-slate-200 text-[11px] font-semibold text-slate-800 cursor-pointer"
                            >
                              {repo.analysis_status === 'completed' ? 'View Report' : 'Open'}
                            </button>
                            <button
                              type="button"
                              onClick={() => handleAnalyzeRepo(repo.id, repo.analysis_status === 'completed')}
                              disabled={repo.analysis_status === 'analyzing' || repo.analysis_status === 'queued'}
                              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md bg-emerald-700 hover:bg-emerald-800 disabled:opacity-50 text-white text-[11px] font-semibold cursor-pointer"
                            >
                              {['analyzing', 'queued'].includes(repo.analysis_status) ? (
                                <Loader2 className="w-3 h-3 animate-spin" />
                              ) : (
                                <Sparkles className="w-3 h-3" />
                              )}
                              <span>{repo.analysis_status === 'completed' ? 'Re-analyze' : 'Analyze'}</span>
                            </button>
                            {repo.analysis_status === 'completed' && (
                              <button
                                type="button"
                                onClick={() => handlePracticeRepo(repo.id)}
                                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-indigo-200 bg-indigo-50 hover:bg-indigo-100 text-indigo-800 text-[11px] font-semibold cursor-pointer"
                              >
                                <Mic className="w-3 h-3" />
                                <span>Practice</span>
                              </button>
                            )}
                            <a
                              href={repo.html_url}
                              target="_blank"
                              rel="noreferrer"
                              className="ml-auto text-slate-400 hover:text-slate-700"
                              title="Open on GitHub"
                            >
                              <ExternalLink className="w-3.5 h-3.5" />
                            </a>
                          </div>
                        </GlassCard>
                      );
                    })}
                  </div>
                )}
              </div>

              {/* Detail Panel */}
              {selectedRepoId && (
                <div className="lg:col-span-7">
                  <GlassCard className="p-5 sm:p-6 space-y-5 sticky top-4">
                    {detailLoading ? (
                      <div className="py-12 text-center">
                        <Loader2 className="w-6 h-6 animate-spin mx-auto text-emerald-700" />
                      </div>
                    ) : !repoDetail ? (
                      <p className="text-xs text-slate-500">Select a repository to inspect.</p>
                    ) : (
                      <>
                        <div className="flex items-start justify-between gap-3 border-b border-slate-100 pb-4">
                          <div>
                            <h2 className="text-xl font-serif font-bold text-slate-900">{repoDetail.repository.full_name}</h2>
                            <p className="text-xs text-slate-600 mt-1">{repoDetail.analysis?.project_summary || repoDetail.repository.description || 'Not yet analyzed by the review agent.'}</p>
                          </div>
                          <button
                            type="button"
                            onClick={() => { setSelectedRepoId(null); setRepoDetail(null); }}
                            className="text-xs text-slate-500 hover:text-slate-800 cursor-pointer"
                          >
                            Close
                          </button>
                        </div>

                        {repoDetail.analysis ? (
                          <>
                            <GenerationSourceBadge
                              variant="banner"
                              usedExternalApi={repoDetail.analysis.used_external_api}
                              isLocalFallback={repoDetail.analysis.is_local_fallback}
                              generationSource={repoDetail.analysis.generation_source}
                              providerName={repoDetail.analysis.provider_name}
                              providerLabel={repoDetail.analysis.provider_label}
                              generationNotice={repoDetail.analysis.generation_notice}
                            />

                            {/* Health Breakdown */}
                            <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
                              {repoDetail.analysis.readiness_breakdown.map((b, i) => (
                                <div key={i} className="p-2.5 rounded-lg bg-slate-50 border border-slate-200 text-center">
                                  <span className="text-[10px] font-mono text-slate-500 block truncate">{b.label}</span>
                                  <span className="text-sm font-bold text-slate-900">{b.score}/{b.max}</span>
                                </div>
                              ))}
                            </div>

                            {/* Detail Sub-tabs */}
                            <div className="flex flex-wrap gap-1.5 border-b border-slate-200 pb-2">
                              {[
                                { id: 'improvements', label: `Improvements (${repoDetail.analysis.improvements.length})`, icon: Wrench },
                                { id: 'questions', label: `Questions (${repoDetail.questions.length})`, icon: HelpCircle },
                                { id: 'overview', label: 'Architecture & Checks', icon: FileCode2 },
                                { id: 'bullets', label: 'Resume Bullets', icon: CheckCircle2 }
                              ].map((dt) => {
                                const Icon = dt.icon;
                                return (
                                  <button
                                    key={dt.id}
                                    type="button"
                                    onClick={() => setDetailTab(dt.id)}
                                    className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-[11px] font-semibold cursor-pointer ${
                                      detailTab === dt.id ? 'bg-slate-900 text-white' : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
                                    }`}
                                  >
                                    <Icon className="w-3 h-3" />
                                    {dt.label}
                                  </button>
                                );
                              })}
                              <button
                                type="button"
                                onClick={() => handlePracticeRepo(repoDetail.repository.id)}
                                className="ml-auto inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-[11px] font-semibold cursor-pointer"
                              >
                                <Mic className="w-3 h-3" />
                                Practice This Project
                              </button>
                            </div>

                            {detailTab === 'improvements' && (
                              <div className="space-y-2.5 max-h-[420px] overflow-y-auto pr-1">
                                {repoDetail.analysis.improvements.length === 0 ? (
                                  <p className="text-xs text-emerald-700 font-medium">No major gaps detected in deterministic checks.</p>
                                ) : repoDetail.analysis.improvements.map((im, idx) => (
                                  <div key={idx} className="p-3.5 rounded-xl border border-slate-200 bg-white space-y-1.5 text-xs">
                                    <div className="flex flex-wrap items-center gap-1.5">
                                      <span className={`px-2 py-0.5 rounded border text-[10px] font-bold uppercase ${SEVERITY_STYLES[im.severity] || SEVERITY_STYLES.medium}`}>
                                        {im.severity}
                                      </span>
                                      <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-700 text-[10px] font-mono">{im.category}</span>
                                      {im.evidence_file && (
                                        <span className="text-[10px] font-mono text-slate-500 truncate">{im.evidence_file}</span>
                                      )}
                                    </div>
                                    <p className="font-semibold text-slate-900">{im.title}</p>
                                    <p className="text-slate-600">{im.issue}</p>
                                    <p className="text-emerald-800 bg-emerald-50/70 p-2 rounded-lg border border-emerald-100">
                                      <strong>Fix:</strong> {im.recommendation}
                                    </p>
                                  </div>
                                ))}
                              </div>
                            )}

                            {detailTab === 'questions' && (
                              <div className="space-y-2.5 max-h-[420px] overflow-y-auto pr-1">
                                {repoDetail.questions.map((q) => {
                                  const open = !!expandedQ[q.id];
                                  return (
                                    <div key={q.id} className="p-3.5 rounded-xl border border-slate-200 bg-white space-y-2 text-xs">
                                      <div className="flex flex-wrap items-center gap-1.5">
                                        <Badge variant="navy" size="sm">{q.category}</Badge>
                                        <Badge variant="neutral" size="sm">{q.difficulty}</Badge>
                                        {q.evidence_file && (
                                          <span className="text-[10px] font-mono text-slate-500">{q.evidence_file}</span>
                                        )}
                                      </div>
                                      <p className="font-semibold text-slate-900 leading-relaxed">{q.question_text}</p>
                                      <button
                                        type="button"
                                        onClick={() => setExpandedQ((prev) => ({ ...prev, [q.id]: !prev[q.id] }))}
                                        className="inline-flex items-center gap-1 text-[11px] font-semibold text-indigo-700 cursor-pointer"
                                      >
                                        {open ? <ChevronUp className="w-3 h-3" /> : <ChevronDown className="w-3 h-3" />}
                                        {open ? 'Hide guidance' : 'Show why asked & expected points'}
                                      </button>
                                      {open && (
                                        <div className="p-2.5 rounded-lg bg-slate-50 border border-slate-200 space-y-1.5 text-[11px] text-slate-700">
                                          {q.why_asked && <p><strong>Why asked:</strong> {q.why_asked}</p>}
                                          {q.evidence_detail && <p><strong>Grounded in:</strong> {q.evidence_detail}</p>}
                                          {q.expected_points?.length > 0 && (
                                            <ul className="list-disc pl-4 space-y-0.5">
                                              {q.expected_points.map((pt, i) => <li key={i}>{pt}</li>)}
                                            </ul>
                                          )}
                                          {q.follow_up_hint && <p className="text-indigo-800"><strong>Follow-up:</strong> {q.follow_up_hint}</p>}
                                        </div>
                                      )}
                                    </div>
                                  );
                                })}
                              </div>
                            )}

                            {detailTab === 'overview' && (
                              <div className="space-y-4 text-xs">
                                <div className="p-3 rounded-lg bg-slate-50 border border-slate-200">
                                  <strong className="block mb-1 text-slate-900">Architecture Overview</strong>
                                  <p className="text-slate-700 leading-relaxed">{repoDetail.analysis.architecture_overview}</p>
                                </div>
                                <div>
                                  <strong className="block mb-1.5 text-slate-900">Detected Tech Stack</strong>
                                  <div className="flex flex-wrap gap-1.5">
                                    {repoDetail.analysis.tech_stack.map((t, i) => (
                                      <span key={i} className="px-2 py-0.5 rounded bg-indigo-50 border border-indigo-200 text-indigo-800 font-mono text-[10px]">{t}</span>
                                    ))}
                                  </div>
                                </div>
                                <div>
                                  <strong className="block mb-1.5 text-slate-900">Static Health Checks</strong>
                                  <div className="space-y-1">
                                    {repoDetail.analysis.deterministic_findings.map((f, i) => (
                                      <div key={i} className="flex items-center justify-between gap-2 p-2 rounded bg-white border border-slate-200">
                                        <span className="font-medium text-slate-800">{f.passed ? '✓' : '✗'} {f.check}</span>
                                        <span className="text-[11px] text-slate-500 truncate">{f.detail}</span>
                                      </div>
                                    ))}
                                  </div>
                                </div>
                                {repoDetail.analysis.files_inspected?.length > 0 && (
                                  <div>
                                    <strong className="block mb-1 text-slate-900">Files Inspected (Read-Only)</strong>
                                    <p className="font-mono text-[10px] text-slate-500 break-words">
                                      {repoDetail.analysis.files_inspected.join(', ')}
                                    </p>
                                  </div>
                                )}
                              </div>
                            )}

                            {detailTab === 'bullets' && (
                              <div className="space-y-2.5 text-xs">
                                <p className="text-[11px] text-slate-500">
                                  Grounded strictly in verified project structure. Replace bracketed placeholders with real measured metrics before adding to your resume.
                                </p>
                                {repoDetail.analysis.resume_bullets.map((b, i) => (
                                  <div key={i} className="p-3 rounded-lg bg-slate-50 border border-slate-200 flex items-start justify-between gap-3">
                                    <p className="text-slate-800 leading-relaxed">{b}</p>
                                    <button
                                      type="button"
                                      onClick={() => handleCopy(i, b)}
                                      className="p-1.5 rounded bg-white border border-slate-200 text-slate-600 hover:text-emerald-700 shrink-0 cursor-pointer"
                                      title="Copy bullet"
                                    >
                                      {copiedBullet === i ? <Check className="w-3.5 h-3.5 text-emerald-700" /> : <Copy className="w-3.5 h-3.5" />}
                                    </button>
                                  </div>
                                ))}
                              </div>
                            )}
                          </>
                        ) : (
                          <div className="py-8 text-center space-y-3">
                            <p className="text-xs text-slate-600">This repository has not been analyzed yet.</p>
                            <GradientButton
                              variant="primary"
                              size="sm"
                              icon={Sparkles}
                              onClick={() => handleAnalyzeRepo(repoDetail.repository.id, false)}
                            >
                              Launch Project Review Agent
                            </GradientButton>
                          </div>
                        )}
                      </>
                    )}
                  </GlassCard>
                </div>
              )}
            </div>
          )}

          {/* TAB 2: ALL INTERVIEW QUESTIONS */}
          {activeTab === 'questions' && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center gap-2">
                <select
                  value={questionCategory}
                  onChange={(e) => setQuestionCategory(e.target.value)}
                  className="px-3 py-2 rounded-lg border border-[var(--theme-border,#E5E0D5)] bg-white text-xs"
                >
                  <option value="">All categories</option>
                  {['architecture', 'implementation', 'tradeoff', 'debugging', 'testing', 'scaling', 'security'].map((c) => (
                    <option key={c} value={c}>{c}</option>
                  ))}
                </select>
                <select
                  value={questionDifficulty}
                  onChange={(e) => setQuestionDifficulty(e.target.value)}
                  className="px-3 py-2 rounded-lg border border-[var(--theme-border,#E5E0D5)] bg-white text-xs"
                >
                  <option value="">All difficulties</option>
                  {['Beginner', 'Intermediate', 'Advanced'].map((d) => (
                    <option key={d} value={d}>{d}</option>
                  ))}
                </select>
              </div>
              {filteredQuestions.length === 0 ? (
                <GlassCard className="p-8 text-center text-xs text-slate-500">
                  No project interview questions generated yet. Analyze a repository to populate questions.
                </GlassCard>
              ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  {filteredQuestions.map((q) => (
                    <GlassCard key={q.id} className="p-4 space-y-2 text-xs">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <Badge variant="forest" size="sm">{q.repo_name || 'Project'}</Badge>
                          <Badge variant="navy" size="sm">{q.category}</Badge>
                          <Badge variant="neutral" size="sm">{q.difficulty}</Badge>
                        </div>
                        <GenerationSourceBadge usedExternalApi={q.used_external_api} generationSource={q.generation_source} />
                      </div>
                      <p className="font-semibold text-slate-900 leading-relaxed">{q.question_text}</p>
                      {q.evidence_file && (
                        <p className="text-[10px] font-mono text-slate-500">Evidence: {q.evidence_file}</p>
                      )}
                      {q.why_asked && <p className="text-[11px] text-slate-600">{q.why_asked}</p>}
                      <button
                        type="button"
                        onClick={() => handlePracticeRepo(q.repo_id)}
                        className="inline-flex items-center gap-1 text-[11px] font-semibold text-indigo-700 hover:underline cursor-pointer"
                      >
                        <Mic className="w-3 h-3" /> Practice in Mock Interview
                      </button>
                    </GlassCard>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* TAB 3: CONNECTION & PRIVACY */}
          {activeTab === 'connection' && (
            <GlassCard className="p-6 space-y-4 text-xs">
              <div className="space-y-1">
                <h3 className="text-base font-serif font-bold text-slate-900">GitHub Access &amp; Token Security</h3>
                <p className="text-slate-600">
                  Connected account: <strong>{status?.github_username || 'None'}</strong> • Mode: <strong>{status?.connection_mode || 'none'}</strong>
                  {status?.last_synced_at && ` • Last synced: ${new Date(status.last_synced_at).toLocaleString()}`}
                </p>
                <p className="text-slate-500">
                  OAuth tokens are encrypted at rest with Fernet authenticated encryption and never sent to the browser. We perform strictly read-only GitHub API calls and never clone or execute repository code.
                </p>
              </div>
              <div className="flex flex-wrap gap-2.5 pt-2">
                <button
                  type="button"
                  onClick={() => setShowConsentModal(true)}
                  className="px-3.5 py-2 rounded-lg bg-slate-900 text-white font-semibold cursor-pointer"
                >
                  Change Access Scope
                </button>
                <button
                  type="button"
                  disabled={disconnecting}
                  onClick={() => handleDisconnect(false)}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-amber-300 bg-amber-50 text-amber-900 font-semibold cursor-pointer disabled:opacity-50"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                  Revoke Token (Keep Reports)
                </button>
                <button
                  type="button"
                  disabled={disconnecting}
                  onClick={() => handleDisconnect(true)}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-rose-300 bg-rose-50 text-rose-800 font-semibold cursor-pointer disabled:opacity-50"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                  Revoke &amp; Delete All Repo Data
                </button>
              </div>
            </GlassCard>
          )}
        </>
      )}

      <GitHubConsentModal
        isOpen={showConsentModal}
        onClose={() => setShowConsentModal(false)}
        githubUsername={status?.github_username || user?.githubUsername || ''}
        oauthConfigured={Boolean(status?.oauth_configured)}
        onJobStarted={(job) => setActiveJob(job)}
      />
    </div>
  );
}
