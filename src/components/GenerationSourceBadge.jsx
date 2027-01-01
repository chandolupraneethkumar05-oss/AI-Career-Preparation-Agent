import React from 'react';
import { Cloud, Cpu, Database, Info } from 'lucide-react';

const LOCAL_PATTERN = /(local|grounded|deterministic|heuristic|fallback|guardrail|knowledge)/i;

/**
 * Explicitly discloses whether AI/scored output came from an external LLM API key
 * or from the local grounded LLM / local knowledge base / deterministic rubric.
 */
export default function GenerationSourceBadge({
  usedExternalApi,
  isLocalFallback,
  generationSource,
  providerName,
  providerLabel,
  generationNotice,
  variant = 'pill', // 'pill' | 'banner'
  className = ''
}) {
  const inferredLocal =
    isLocalFallback === true ||
    usedExternalApi === false ||
    (usedExternalApi == null && LOCAL_PATTERN.test(String(providerName || providerLabel || generationSource || '')));

  const isExternal = usedExternalApi === true && !inferredLocal;

  const label = isExternal
    ? providerLabel || `Cloud LLM API (${providerName || 'configured key'})`
    : providerLabel ||
      (generationSource === 'local_grounded_llm'
        ? 'Local Grounded LLM / Knowledge Base'
        : 'Local Knowledge Base & Deterministic Rubric');

  const noticeText =
    generationNotice ||
    (isExternal
      ? `Enhanced via ${label}.`
      : 'Generated using the local grounded LLM / local knowledge base (no external LLM API key used).');

  const Icon = isExternal ? Cloud : generationSource === 'local_grounded_llm' ? Cpu : Database;

  if (variant === 'banner') {
    return (
      <div
        role="note"
        className={`flex items-start gap-2.5 px-3.5 py-2.5 rounded-lg border text-xs leading-relaxed ${
          isExternal
            ? 'bg-emerald-50/90 border-emerald-200 text-emerald-900'
            : 'bg-amber-50/95 border-amber-300/90 text-amber-950'
        } ${className}`}
      >
        <Icon className={`w-4 h-4 shrink-0 mt-0.5 ${isExternal ? 'text-emerald-700' : 'text-amber-700'}`} />
        <div className="space-y-0.5">
          <div className="flex flex-wrap items-center gap-1.5 font-semibold">
            <span>{isExternal ? 'Generated via External API Key' : 'Local Grounded Mode (No API Key Used)'}</span>
            <span
              className={`px-1.5 py-0.5 rounded text-[10px] font-mono font-bold border ${
                isExternal
                  ? 'bg-white border-emerald-300 text-emerald-800'
                  : 'bg-white border-amber-300 text-amber-900'
              }`}
            >
              {label}
            </span>
          </div>
          <p className={`text-[11px] ${isExternal ? 'text-emerald-800' : 'text-amber-900/90'}`}>
            {noticeText}
            {!isExternal && (
              <>
                {' '}
                <a
                  href="/settings"
                  className="font-semibold underline underline-offset-2 text-amber-950 hover:text-indigo-700"
                >
                  Add your free Gemini/Groq API key in Settings →
                </a>
              </>
            )}
          </p>
        </div>
      </div>
    );
  }

  return (
    <span
      title={noticeText}
      className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full border text-[10px] font-semibold whitespace-nowrap ${
        isExternal
          ? 'bg-emerald-50 border-emerald-200 text-emerald-800'
          : 'bg-amber-50 border-amber-300 text-amber-900'
      } ${className}`}
    >
      <Icon className={`w-3 h-3 shrink-0 ${isExternal ? 'text-emerald-600' : 'text-amber-700'}`} />
      <span>{isExternal ? label : 'Local Grounded / KB (No API Key)'}</span>
      {!isExternal && <Info className="w-2.5 h-2.5 text-amber-600 shrink-0" />}
    </span>
  );
}
