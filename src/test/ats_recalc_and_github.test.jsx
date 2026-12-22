import React from 'react';
import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import GenerationSourceBadge from '../components/GenerationSourceBadge';
import GitHubConsentModal from '../components/github/GitHubConsentModal';
import AnalyzeResumeModal from '../components/resume-builder/AnalyzeResumeModal';
import { githubApi } from '../services/githubApi';
import { resumeBuilderApi } from '../services/resumeBuilderApi';
import { resumeApi } from '../services/resumeApi';

afterEach(() => {
  vi.restoreAllMocks();
});

describe('GenerationSourceBadge', () => {
  it('explicitly mentions local grounded LLM / knowledge base when no external API key was used', () => {
    render(
      <GenerationSourceBadge
        variant="banner"
        usedExternalApi={false}
        isLocalFallback={true}
        generationSource="local_knowledge_base"
        providerLabel="Local Deterministic Rubric & Knowledge Base"
      />
    );
    expect(screen.getByText(/Local Grounded Mode \(No API Key Used\)/i)).toBeInTheDocument();
    expect(screen.getByText(/local grounded llm \/ local knowledge base/i)).toBeInTheDocument();
  });

  it('shows external API provider label when generated via an API key', () => {
    render(
      <GenerationSourceBadge
        variant="banner"
        usedExternalApi={true}
        isLocalFallback={false}
        generationSource="external_api"
        providerLabel="OpenAI API (openai (gpt-4o-mini))"
        generationNotice="Enhanced via OpenAI API."
      />
    );
    expect(screen.getByText(/Generated via External API Key/i)).toBeInTheDocument();
    expect(screen.getAllByText(/OpenAI API/i).length).toBeGreaterThanOrEqual(1);
  });
});

describe('GitHubConsentModal', () => {
  it('defaults to Public Repositories Only and allows opting into Private + Public', async () => {
    const syncSpy = vi.spyOn(githubApi, 'syncPublicRepos').mockResolvedValue({
      id: 'ghjob_1',
      status: 'queued',
      progress_percent: 0
    });
    const onJobStarted = vi.fn();

    render(
      <GitHubConsentModal
        isOpen={true}
        onClose={() => {}}
        githubUsername="octocat"
        oauthConfigured={false}
        onJobStarted={onJobStarted}
      />
    );

    expect(screen.getByText(/Public Repositories Only/i)).toBeInTheDocument();
    expect(screen.getByText(/Recommended • Default/i)).toBeInTheDocument();
    expect(screen.getByText(/All Repositories \(Public \+ Private\)/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Import & Analyze Public Repos/i }));

    await waitFor(() => {
      expect(syncSpy).toHaveBeenCalledWith('octocat');
      expect(onJobStarted).toHaveBeenCalledWith(expect.objectContaining({ id: 'ghjob_1' }));
    });
  });
});

describe('AnalyzeResumeModal', () => {
  it('displays ats_score (not 0/100) and local provenance disclosure', async () => {
    vi.spyOn(resumeBuilderApi, 'compileText').mockResolvedValue({ plain_text: 'Python FastAPI Docker experience' });
    vi.spyOn(resumeApi, 'analyzeResume').mockResolvedValue({
      ats_score: 78,
      overallScore: 78,
      target_role: 'Backend Engineer',
      matched_skills: ['Python', 'FastAPI', 'Docker'],
      analysis_summary: 'Strong backend fundamentals.',
      used_external_api: false,
      is_local_fallback: true,
      generation_source: 'local_knowledge_base',
      provider_label: 'Local Deterministic Rubric & Knowledge Base'
    });

    render(
      <MemoryRouter>
        <AnalyzeResumeModal
          isOpen={true}
          onClose={() => {}}
          content={{ personal_info: { full_name: 'Jane Dev' }, skills: ['Python'] }}
          targetRole="Backend Engineer"
        />
      </MemoryRouter>
    );

    fireEvent.click(screen.getByRole('button', { name: /Run ATS Analysis/i }));

    await waitFor(() => {
      expect(screen.getByText('78')).toBeInTheDocument();
      expect(screen.getByText(/Local Grounded \/ KB/i)).toBeInTheDocument();
    });
  });
});
