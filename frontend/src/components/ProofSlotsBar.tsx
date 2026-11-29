import React, { useState } from 'react';
import { Check, FileText, ShieldAlert, ShieldCheck } from 'lucide-react';
import type { EngineSlotDetail, EngineVetoDetail } from '../types';

const SLOT_KEYS = ['S1', 'S2', 'S3', 'S4', 'S5'] as const;
type SlotKey = (typeof SLOT_KEYS)[number];

const SHORT_NAMES: Record<SlotKey, string> = {
  S1: 'Acted',
  S2: 'Benefit',
  S3: 'Contradiction',
  S4: 'Innocents',
  S5: 'Citable',
};

interface CompactProps {
  slots: Record<SlotKey, boolean>;
  vetoes: number;
  status?: string;
}

/** Compact 5-segment proof meter inspired by the editorial design system, matched to ForensicPulse stone tones. */
export const ProofSlotsCompact: React.FC<CompactProps> = ({ slots, vetoes, status }) => {
  const filled = SLOT_KEYS.filter((k) => slots[k]).length;
  const isAccusable = status === 'accusable' || (filled === 5 && vetoes === 0);
  const isVetoed = status === 'vetoed' || vetoes > 0;

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-md border px-1.5 py-0.5 text-[11px] font-medium whitespace-nowrap ${
        isVetoed
          ? 'border-emerald-200 bg-emerald-50/70 text-emerald-800'
          : isAccusable
            ? 'border-rose-200 bg-rose-50/80 text-rose-800'
            : 'border-stone-200 bg-stone-50 text-stone-600'
      }`}
    >
      <span className="inline-flex items-center gap-0.5" aria-hidden="true">
        {SLOT_KEYS.map((key) => {
          const on = slots[key];
          return (
            <span
              key={key}
              className={`h-2 w-2 rounded-[2px] ${
                isVetoed
                  ? 'bg-emerald-300'
                  : on
                    ? isAccusable
                      ? 'bg-rose-600'
                      : 'bg-stone-800'
                    : 'bg-stone-200'
              }`}
            />
          );
        })}
      </span>
      <span className="font-mono text-[10px] tabular-nums">
        {isVetoed ? 'Vetoed' : `${filled}/5`}
      </span>
    </span>
  );
};

interface DetailedProps {
  slots: Record<SlotKey, boolean>;
  slotDetails?: Record<SlotKey, EngineSlotDetail>;
  vetoDetails?: EngineVetoDetail[];
  onSelectDocument?: (docId: string) => void;
  onSelectEntry?: (entryId: string) => void;
}

/** Clickable S1–S5 proof strip with inline field provenance inspection. */
export const ProofSlotsInteractive: React.FC<DetailedProps> = ({
  slots,
  slotDetails,
  vetoDetails = [],
  onSelectDocument,
  onSelectEntry,
}) => {
  const [activeSlot, setActiveSlot] = useState<SlotKey | null>(null);
  const filledCount = SLOT_KEYS.filter((k) => slots[k]).length;
  const activeDetail = activeSlot && slotDetails ? slotDetails[activeSlot] : null;

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-1.5">
        {SLOT_KEYS.map((key) => {
          const on = slots[key];
          const isActive = activeSlot === key;
          const label = slotDetails?.[key]?.label || SHORT_NAMES[key];
          return (
            <button
              key={key}
              type="button"
              onClick={() => setActiveSlot(isActive ? null : key)}
              title={slotDetails?.[key]?.desc || `${key}: ${label}`}
              className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-[11px] font-medium transition ${
                on
                  ? isActive
                    ? 'border-stone-900 bg-stone-900 text-white'
                    : filledCount === 5 && vetoDetails.length === 0
                      ? 'border-rose-200 bg-white text-rose-900 hover:border-rose-400'
                      : 'border-stone-300 bg-white text-stone-800 hover:border-stone-600'
                  : isActive
                    ? 'border-stone-500 bg-stone-200 text-stone-900'
                    : 'border-stone-200 bg-stone-50/80 text-stone-400 hover:border-stone-400 hover:text-stone-700'
              }`}
            >
              <span className="font-mono text-[10px] font-semibold">{key}</span>
              <span>{label}</span>
              {on && <Check className="h-3 w-3 shrink-0" />}
            </button>
          );
        })}

        {vetoDetails.length > 0 && (
          <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-[11px] font-medium text-emerald-800">
            <ShieldCheck className="h-3 w-3" />
            {vetoDetails.length} {vetoDetails.length === 1 ? 'Veto' : 'Vetoes'}
          </span>
        )}
      </div>

      {vetoDetails.length > 0 && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50/70 px-3 py-2 text-xs text-emerald-950 space-y-1">
          {vetoDetails.map((v) => (
            <div key={v.id} className="flex items-start gap-1.5">
              <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-700" />
              <span>
                <strong className="font-mono text-[11px]">{v.kind.replace(/^veto_/, '').replace(/_/g, ' ')}</strong>
                {v.note ? `: ${v.note}` : ''}
              </span>
            </div>
          ))}
        </div>
      )}

      {activeSlot && activeDetail && (
        <div className="rounded-lg border border-stone-200 bg-white px-3.5 py-2.5 text-xs space-y-2">
          <div className="flex items-center justify-between gap-2">
            <div>
              <span className="font-mono font-semibold text-stone-900">{activeSlot}</span>{' '}
              <span className="font-semibold text-stone-800">{activeDetail.label}</span>
              <span className="ml-2 text-stone-500">— {activeDetail.desc}</span>
            </div>
            <span
              className={`rounded-full px-2 py-0.5 font-mono text-[10px] font-medium ${
                activeDetail.filled ? 'bg-stone-900 text-white' : 'bg-stone-100 text-stone-500'
              }`}
            >
              {activeDetail.filled ? `${activeDetail.count} cited` : 'empty'}
            </span>
          </div>

          {activeDetail.items.length > 0 ? (
            <ul className="space-y-1.5 border-t border-stone-100 pt-2">
              {activeDetail.items.map((item) => (
                <li key={item.id} className="flex flex-wrap items-start justify-between gap-2 text-[11px]">
                  <div className="min-w-0 flex-1 text-stone-700">
                    <span className="font-mono font-medium text-stone-900">
                      {item.kind.replace(/_/g, ' ')}
                    </span>
                    {item.field_label && (
                      <span className="ml-1.5 text-stone-600">
                        · <span className="font-medium text-stone-800">{item.field_label}:</span>{' '}
                        <span className="font-mono">{item.field_value}</span>
                      </span>
                    )}
                    {item.note && <p className="mt-0.5 text-stone-500">{item.note}</p>}
                  </div>
                  <div className="flex shrink-0 items-center gap-1.5">
                    {item.entry_number && onSelectEntry && (
                      <button
                        type="button"
                        onClick={() => onSelectEntry(item.entry_number!)}
                        className="rounded border border-stone-200 bg-stone-50 px-1.5 py-0.5 font-mono text-[10px] text-stone-700 hover:border-stone-900"
                      >
                        {item.entry_number}
                      </button>
                    )}
                    {item.document_id && onSelectDocument && (
                      <button
                        type="button"
                        onClick={() => onSelectDocument(item.document_id!)}
                        className="inline-flex items-center gap-1 rounded border border-stone-200 bg-stone-50 px-1.5 py-0.5 font-mono text-[10px] text-stone-700 hover:border-stone-900"
                      >
                        <FileText className="h-2.5 w-2.5" />
                        {item.document_id.slice(0, 14)}
                      </button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <p className="border-t border-stone-100 pt-2 text-[11px] text-stone-500">
              No held document satisfies this proof slot yet. Check the Engine Planner in the Pipeline Inspector for the cheapest 1-unit request to fill it.
            </p>
          )}
        </div>
      )}
    </div>
  );
};
