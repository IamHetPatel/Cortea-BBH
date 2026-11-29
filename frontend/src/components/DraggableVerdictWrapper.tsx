import React from 'react';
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

/** Draggable verdict card wrapper using Pointer Events + keyboard-accessible "Send to bin" button. */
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

  const dragStyle: React.CSSProperties = dragState.dragging
    ? {
        transform: reducedMotion
          ? `translate3d(${dragState.dx}px, ${dragState.dy}px, 0)`
          : `translate3d(${dragState.dx}px, ${dragState.dy}px, 0) scale(1.04) rotate(${dragState.rotation.toFixed(1)}deg)`,
        zIndex: 60,
        position: 'relative',
      }
    : {};

  return (
    <div
      style={dragStyle}
      className={`flex items-center justify-between gap-3 rounded-xl border bg-white px-3.5 py-2.5 text-xs shadow-xs ${
        dragState.dragging
          ? 'border-stone-900 shadow-xl'
          : item.eligible
            ? 'border-stone-300'
            : 'border-stone-200 bg-stone-50/70'
      } ${phase === 'crumpling' ? 'bin-crumple' : phase === 'spitting' ? 'bin-spit' : ''}`}
    >
      <div
        {...bindHandle}
        className="bin-handle flex min-w-0 flex-1 cursor-grab items-center gap-2 active:cursor-grabbing"
        title="Drag into the Audit Bin (lower right)"
      >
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
  );
};
