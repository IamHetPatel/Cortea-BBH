import React, { useEffect } from 'react';
import { Bot, Check, Hand, ShieldCheck, SlidersHorizontal, X, Zap } from 'lucide-react';
import type { AutonomyMode, AutonomySettings } from '../types';

interface Props {
  open: boolean;
  settings: AutonomySettings;
  onChange: (next: AutonomySettings) => void;
  onClose: () => void;
}

const MODES: {
  id: AutonomyMode;
  title: string;
  tag: string;
  summary: string;
  details: string;
  icon: React.FC<{ className?: string }>;
}[] = [
  {
    id: 'manual',
    title: 'Manual Co-Pilot',
    tag: 'Full control',
    summary: 'Proposes the next 1-unit document with its evidence chain. You click to load each document and file accusations.',
    details: '0 automatic PBC pulls · 0 automatic accusations',
    icon: Hand,
  },
  {
    id: 'assisted',
    title: 'Assisted Investigation',
    tag: 'Recommended',
    summary: 'Automatically loads 1-unit documents and clears verified look-alikes, then pauses with the full evidence chain for you to approve every accusation.',
    details: 'Auto-loads docs within budget · Human approves every accusation API call',
    icon: ShieldCheck,
  },
  {
    id: 'autonomous',
    title: 'Full Autopilot',
    tag: 'End-to-end',
    summary: 'Automatically loads documents, clears innocent look-alikes, and submits high-confidence accusations that pass strict safety guardrails.',
    details: 'Auto-loads docs & auto-files Strong Suspects · Pauses on disclosures or uncertain cases',
    icon: Zap,
  },
];

const BUDGET_OPTIONS = [5, 10, 15, 25];

export const AutonomySettingsModal: React.FC<Props> = ({ open, settings, onChange, onClose }) => {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-stone-900/35 p-4 backdrop-blur-[1px]"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-label="Autonomy Settings"
        className="w-full max-w-xl overflow-hidden rounded-xl border border-stone-200 bg-white shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between border-b border-stone-200 px-5 py-4">
          <div className="flex items-center gap-2.5">
            <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-stone-100 text-stone-800">
              <SlidersHorizontal className="h-3.5 w-3.5" />
            </span>
            <div>
              <h2 className="text-sm font-semibold text-stone-900">Autonomy Settings</h2>
              <p className="text-xs text-stone-500">
                Choose how much ForensicPulse executes automatically vs. asks you to approve.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close Autonomy Settings"
            className="rounded-lg p-1.5 text-stone-500 hover:bg-stone-100 hover:text-stone-900"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Body */}
        <div className="space-y-4 p-5">
          {/* 3 Autonomy Mode Cards */}
          <div className="space-y-2.5" role="radiogroup" aria-label="Autonomy level">
            {MODES.map((m) => {
              const Icon = m.icon;
              const active = settings.mode === m.id;
              return (
                <button
                  key={m.id}
                  type="button"
                  role="radio"
                  aria-checked={active}
                  onClick={() => onChange({ ...settings, mode: m.id })}
                  className={`flex w-full items-start gap-3 rounded-xl border p-3.5 text-left transition ${
                    active
                      ? 'border-stone-900 bg-stone-50/90 ring-1 ring-stone-900'
                      : 'border-stone-200 bg-white hover:border-stone-400'
                  }`}
                >
                  <span
                    className={`mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg ${
                      active ? 'bg-stone-900 text-white' : 'bg-stone-100 text-stone-600'
                    }`}
                  >
                    <Icon className="h-3.5 w-3.5" />
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <span className="text-sm font-semibold text-stone-900">{m.title}</span>
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                            m.id === 'assisted'
                              ? 'bg-emerald-50 text-emerald-800'
                              : m.id === 'autonomous'
                                ? 'bg-amber-50 text-amber-800'
                                : 'bg-stone-100 text-stone-600'
                          }`}
                        >
                          {m.tag}
                        </span>
                      </div>
                      {active && (
                        <span className="flex h-4 w-4 items-center justify-center rounded-full bg-stone-900 text-white">
                          <Check className="h-2.5 w-2.5" />
                        </span>
                      )}
                    </div>
                    <p className="mt-1 text-xs leading-relaxed text-stone-600">{m.summary}</p>
                    <div className="mt-1.5 font-mono text-[11px] text-stone-400">{m.details}</div>
                  </div>
                </button>
              );
            })}
          </div>

          {/* Safety Guardrails for Assisted & Autonomous */}
          {settings.mode !== 'manual' && (
            <div className="rounded-xl border border-stone-200 bg-stone-50/70 p-4 space-y-3">
              <div className="flex items-center gap-1.5 text-xs font-semibold text-stone-700">
                <Bot className="h-3.5 w-3.5 text-stone-500" />
                Run Budget &amp; Safety Guardrails
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs text-stone-600">Max metered units per run</span>
                <div className="flex rounded-lg border border-stone-200 bg-white p-0.5 text-xs">
                  {BUDGET_OPTIONS.map((n) => (
                    <button
                      key={n}
                      type="button"
                      onClick={() => onChange({ ...settings, maxUnitsPerRun: n })}
                      className={`rounded-md px-2.5 py-1 font-mono font-medium transition ${
                        settings.maxUnitsPerRun === n
                          ? 'bg-stone-900 text-white'
                          : 'text-stone-600 hover:text-stone-900'
                      }`}
                    >
                      {n}u
                    </button>
                  ))}
                </div>
              </div>

              <label className="flex cursor-pointer items-center justify-between gap-3 text-xs text-stone-700">
                <span>Automatically clear verified innocent look-alikes</span>
                <input
                  type="checkbox"
                  checked={settings.autoClearLookalikes}
                  onChange={(e) => onChange({ ...settings, autoClearLookalikes: e.target.checked })}
                  className="h-4 w-4 accent-stone-900"
                />
              </label>

              {settings.mode === 'autonomous' && (
                <label className="flex cursor-pointer items-center justify-between gap-3 text-xs text-stone-700">
                  <span>Require ≥2 independent document types &amp; zero disclosures before auto-accusing</span>
                  <input
                    type="checkbox"
                    checked={settings.requireMultiDocForAutoAccuse}
                    onChange={(e) =>
                      onChange({ ...settings, requireMultiDocForAutoAccuse: e.target.checked })
                    }
                    className="h-4 w-4 accent-stone-900"
                  />
                </label>
              )}
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="flex items-center justify-between border-t border-stone-100 bg-stone-50/50 px-5 py-3">
          <span className="text-xs text-stone-500">Saved locally · applies immediately</span>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg bg-stone-900 px-4 py-1.5 text-xs font-medium text-white transition hover:bg-stone-800"
          >
            Done
          </button>
        </div>
      </div>
    </div>
  );
};
