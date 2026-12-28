import React, { useState, useEffect } from 'react';
import { KeyRound, ShieldCheck, Trash2, CheckCircle2, AlertCircle } from 'lucide-react';
import GlassCard from './GlassCard';
import Badge from './Badge';
import { byokApi } from '../services/byokApi';

const PROVIDERS = [
  { id: 'gemini', label: 'Google Gemini', placeholder: 'Paste your free Google AI Studio key', help: 'ai.google.dev' },
  { id: 'groq', label: 'Groq Cloud', placeholder: 'gsk_...', help: 'console.groq.com' }
];

export default function BYOKSettingsCard() {
  const [statuses, setStatuses] = useState({});
  const [inputs, setInputs] = useState({ gemini: '', groq: '' });
  const [busy, setBusy] = useState({ gemini: false, groq: false });
  const [feedback, setFeedback] = useState(null);

  const refresh = async () => {
    try {
      const rows = await byokApi.listKeys();
      const map = {};
      rows.forEach((r) => { map[r.provider] = r; });
      setStatuses(map);
    } catch {
      // Unauthenticated or offline — leave empty quietly
    }
  };

  useEffect(() => { refresh(); }, []);

  const handleSave = async (provider) => {
    const key = (inputs[provider] || '').trim();
    if (!key) return;
    setBusy((p) => ({ ...p, [provider]: true }));
    setFeedback(null);
    try {
      const res = await byokApi.saveKey(provider, key);
      setStatuses((p) => ({ ...p, [provider]: res }));
      setInputs((p) => ({ ...p, [provider]: '' }));
      setFeedback({ type: 'success', text: `${provider.toUpperCase()} key encrypted and saved (${res.key_hint}).` });
    } catch (err) {
      setFeedback({ type: 'error', text: err.message });
    } finally {
      setBusy((p) => ({ ...p, [provider]: false }));
    }
  };

  const handleRemove = async (provider) => {
    setBusy((p) => ({ ...p, [provider]: true }));
    setFeedback(null);
    try {
      await byokApi.deleteKey(provider);
      setStatuses((p) => ({ ...p, [provider]: { provider, configured: false, key_hint: null } }));
      setFeedback({ type: 'success', text: `${provider.toUpperCase()} key removed.` });
    } catch (err) {
      setFeedback({ type: 'error', text: err.message });
    } finally {
      setBusy((p) => ({ ...p, [provider]: false }));
    }
  };

  return (
    <GlassCard className="p-6 space-y-5">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 border-b border-[#E5E0D5] pb-3">
        <div className="flex items-center gap-2.5">
          <div className="w-8 h-8 rounded-md bg-[#EBF4EE] border border-[#C2E0C6] flex items-center justify-center text-[#235E3B]">
            <KeyRound className="w-4 h-4" />
          </div>
          <div>
            <h3 className="text-base font-serif font-bold text-[#1F1B16]">
              V-B. Personal AI API Keys (Optional BYOK — $0 Quota Sharing)
            </h3>
            <p className="text-xs text-[#70685E]">
              Use your own free Gemini or Groq key for dedicated rate limits. Keys are encrypted at rest and never shown back.
            </p>
          </div>
        </div>
        <Badge variant="success" size="sm">Encrypted</Badge>
      </div>

      {feedback && (
        <div className={`p-3 rounded-md text-xs flex items-center gap-2 border ${
          feedback.type === 'success'
            ? 'bg-[#EBF4EE] border-[#C2E0C6] text-[#235E3B]'
            : 'bg-[#FDF2E9] border-[#F0D5C0] text-[#9A421A]'
        }`}>
          {feedback.type === 'success' ? <CheckCircle2 className="w-4 h-4 shrink-0" /> : <AlertCircle className="w-4 h-4 shrink-0" />}
          <span>{feedback.text}</span>
        </div>
      )}

      <div className="space-y-3">
        {PROVIDERS.map(({ id, label, placeholder, help }) => {
          const st = statuses[id];
          return (
            <div key={id} className="p-4 rounded-md bg-[#FAF8F3] border border-[#E5E0D5] space-y-2">
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <div className="flex items-center gap-2">
                  <span className="text-sm font-bold text-[#1F1B16]">{label}</span>
                  <span className="text-[11px] text-[#70685E]">({help})</span>
                </div>
                {st?.configured ? (
                  <span className="inline-flex items-center gap-1.5 text-[11px] font-semibold px-2 py-0.5 rounded bg-[#EBF4EE] border border-[#C2E0C6] text-[#235E3B]">
                    <ShieldCheck className="w-3.5 h-3.5" />
                    Active ({st.key_hint})
                  </span>
                ) : (
                  <span className="text-[11px] text-[#70685E]">Using shared server key</span>
                )}
              </div>

              <div className="flex flex-col sm:flex-row gap-2">
                <input
                  type="password"
                  autoComplete="off"
                  value={inputs[id]}
                  onChange={(e) => setInputs((p) => ({ ...p, [id]: e.target.value }))}
                  placeholder={placeholder}
                  className="flex-1 p-2 rounded-md bg-[#FFFDF9] border border-[#E5E0D5] text-[#1F1B16] text-xs focus:outline-none focus:border-[#1A365D]"
                />
                <button
                  type="button"
                  disabled={busy[id] || !inputs[id].trim()}
                  onClick={() => handleSave(id)}
                  className="px-4 py-2 rounded-md bg-[#1A365D] hover:bg-[#152C4E] text-white text-xs font-semibold disabled:opacity-50 cursor-pointer"
                >
                  {busy[id] ? 'Saving...' : st?.configured ? 'Update Key' : 'Save Key'}
                </button>
                {st?.configured && (
                  <button
                    type="button"
                    disabled={busy[id]}
                    onClick={() => handleRemove(id)}
                    className="px-3 py-2 rounded-md bg-[#FDF2E9] border border-[#F0D5C0] text-[#9A421A] text-xs font-semibold hover:bg-[#FAE6D5] disabled:opacity-50 inline-flex items-center gap-1 cursor-pointer"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                    Remove
                  </button>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </GlassCard>
  );
}
