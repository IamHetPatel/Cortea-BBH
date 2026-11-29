import React from 'react';
import { createPortal } from 'react-dom';
import { GripVertical, Trash2 } from 'lucide-react';
import { useDragToBin } from './useDragToBin';

export interface VerdictCardItem {
  id: string;
  name: string;
  subtitle: string;
  eligible: boolean;
  ineligibleKind?: 'already_accused' | 'clean' | 'unproven';
  ineligibleReason?: string;
}

interface Props {
  item: VerdictCardItem;
  binRef: React.RefObject<HTMLElement | null>;
  phase: 'idle' | 'crumpling' | 'spitting';
  onProximityChange: (near: boolean) => void;
  onTriggerBin: (item: VerdictCardItem) => void;
}

/** Draggable verdict card wrapper using Pointer Events + viewport drag ghost + keyboard "Send to bin" button. */
export const DraggableVerdictWrapper: React.FC<Props> = ({
  item,
  binRef,
  phase,
  onProximityChange,
  onTriggerBin,
}) => {
  const { dragState, reducedMotion, bindHandle } = useDragToBin({
    binRef,
    onProximityChange,
    onDropInBin: () => onTriggerBin(item),
  });

  return (
    <>
      <div
        {...bindHandle}
        className={`bin-handle flex cursor-grab items-center justify-between gap-3 rounded-xl border bg-white px-3.5 py-2.5 text-xs shadow-xs active:cursor-grabbing ${
          dragState.dragging
            ? 'border-dashed border-stone-400 opacity-35'
            : item.eligible
              ? 'border-stone-300 hover:border-stone-900'
              : 'border-stone-200 bg-stone-50/70 hover:border-stone-400'
        } ${phase === 'crumpling' ? 'bin-crumple' : phase === 'spitting' ? 'bin-spit' : ''}`}
        title="Drag this card into the Audit Bin (lower right)"
      >
        <div className="flex min-w-0 flex-1 items-center gap-2">
          <GripVertical className="h-4 w-4 shrink-0 text-stone-400" aria-hidden="true" />
          <div className="min-w-0">
            <div className="truncate font-semibold text-stone-900">{item.name}</div>
            <div className="truncate text-[11px] text-stone-500">{item.subtitle}</div>
          </div>
        </div>

        <button
          type="button"
          onClick={() => onTriggerBin(item)}
          className={`inline-flex shrink-0 items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] font-medium ${
            item.eligible
              ? 'border-stone-900 bg-stone-900 text-white hover:bg-stone-800'
              : 'border-stone-300 bg-white text-stone-700 hover:border-stone-500'
          }`}
        >
          <Trash2 className="h-3 w-3" aria-hidden="true" />
          Send to bin
        </button>
      </div>

      {/* Viewport-pinned lifted drag ghost so dragging works smoothly across any scroll position */}
      {dragState.dragging &&
        typeof document !== 'undefined' &&
        createPortal(
          <div
            style={{
              position: 'fixed',
              left: dragState.clientX,
              top: dragState.clientY,
              transform: reducedMotion
                ? 'translate(-50%, -50%)'
                : `translate(-50%, -50%) scale(1.04) rotate(${dragState.rotation.toFixed(1)}deg)`,
              zIndex: 100,
              pointerEvents: 'none',
            }}
            className="w-72 rounded-xl border-2 border-stone-900 bg-white px-3.5 py-2.5 text-xs shadow-2xl"
          >
            <div className="flex items-center gap-2">
              <GripVertical className="h-4 w-4 shrink-0 text-stone-500" aria-hidden="true" />
              <div className="min-w-0">
                <div className="truncate font-semibold text-stone-900">{item.name}</div>
                <div className="truncate text-[11px] text-stone-500">
                  {dragState.nearBin ? 'Release to drop in Audit Bin' : item.subtitle}
                </div>
              </div>
            </div>
          </div>,
          document.body,
        )}
    </>
  );
};
