import React, { useState } from 'react';
import { Target, CheckCircle2 } from 'lucide-react';
import SelectDropdown from './SelectDropdown';
import { CANONICAL_ROLES_WITH_OTHER, CUSTOM_ROLE_OPTION_VALUE } from '../constants/roles';

/**
 * Shown automatically after login when the user's account has no target role selected yet.
 * Prevents silently defaulting to Machine Learning Engineer.
 */
export default function TargetRoleModal({ isOpen, onSave, initialRole = '' }) {
  const [selectedRole, setSelectedRole] = useState(initialRole || '');
  const [isCustomRole, setIsCustomRole] = useState(false);
  const [customRoleInput, setCustomRoleInput] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  if (!isOpen) return null;

  const effectiveRole = isCustomRole ? customRoleInput.trim() : selectedRole.trim();

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!effectiveRole) {
      setError('Please select a target role or enter your custom job role.');
      return;
    }
    setError('');
    setSaving(true);
    try {
      await onSave(effectiveRole);
    } catch (err) {
      setError(err?.message || 'Could not save your target role. Please try again.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 backdrop-blur-xs p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="target-role-modal-title"
    >
      <div className="w-full max-w-md rounded-2xl bg-white border border-slate-200 shadow-2xl p-6 space-y-5 animate-in fade-in zoom-in-95 duration-150">
        <div className="flex items-start gap-3">
          <div className="w-10 h-10 rounded-xl bg-emerald-100 border border-emerald-200 flex items-center justify-center shrink-0 text-emerald-700">
            <Target className="w-5 h-5" />
          </div>
          <div>
            <h2 id="target-role-modal-title" className="text-lg font-bold text-slate-900">
              Select Your Target Job Role
            </h2>
            <p className="text-xs text-slate-600 mt-0.5">
              Choose the role you are preparing for so your dashboard, skill gaps, and mock interviews match your goal.
            </p>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          <SelectDropdown
            label="Target Job Role"
            value={isCustomRole ? CUSTOM_ROLE_OPTION_VALUE : selectedRole}
            onChange={(val) => {
              setError('');
              if (val === CUSTOM_ROLE_OPTION_VALUE) {
                setIsCustomRole(true);
              } else {
                setIsCustomRole(false);
                setSelectedRole(val);
              }
            }}
            options={CANONICAL_ROLES_WITH_OTHER}
            placeholder="Choose a target role..."
            icon={Target}
            isCustom={isCustomRole}
            customValue={customRoleInput}
            onCustomChange={(val) => {
              setError('');
              setCustomRoleInput(val);
            }}
            customPlaceholder="e.g., Site Reliability Engineer, Product Manager..."
          />

          {error && (
            <p className="text-xs text-rose-600 font-medium">{error}</p>
          )}

          <button
            type="submit"
            disabled={saving || !effectiveRole}
            className="w-full py-2.5 px-4 rounded-xl bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white text-sm font-semibold flex items-center justify-center gap-2 transition-colors cursor-pointer"
          >
            <CheckCircle2 className="w-4 h-4" />
            <span>{saving ? 'Saving...' : 'Continue to Dashboard'}</span>
          </button>
        </form>
      </div>
    </div>
  );
}
