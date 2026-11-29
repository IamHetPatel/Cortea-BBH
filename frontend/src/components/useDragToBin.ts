import { useCallback, useEffect, useRef, useState } from 'react';

export interface DragVisualState {
  dragging: boolean;
  dx: number;
  dy: number;
  rotation: number;
  nearBin: boolean;
}

interface Options {
  binRef: React.RefObject<HTMLElement | null>;
  onProximityChange: (near: boolean) => void;
  onDropInBin: () => void;
}

const PROXIMITY_PX = 160;
const TOUCH_LONG_PRESS_MS = 300;

/** Pointer Events drag hook with setPointerCapture, 300ms touch long-press, velocity tilt, and 160px bin proximity. */
export function useDragToBin({ binRef, onProximityChange, onDropInBin }: Options) {
  const [state, setState] = useState<DragVisualState>({
    dragging: false,
    dx: 0,
    dy: 0,
    rotation: 0,
    nearBin: false,
  });

  const startRef = useRef<{ x: number; y: number; lastX: number; pointerId: number } | null>(null);
  const timerRef = useRef<number | null>(null);
  const activeRef = useRef(false);
  const nearRef = useRef(false);

  const reducedMotion =
    typeof window !== 'undefined' &&
    window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

  const clearLongPress = () => {
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  };

  useEffect(() => () => clearLongPress(), []);

  const checkNear = useCallback(
    (clientX: number, clientY: number) => {
      const el = binRef.current;
      if (!el) return false;
      const rect = el.getBoundingClientRect();
      const cx = rect.left + rect.width / 2;
      const cy = rect.top + rect.height / 2;
      const dist = Math.hypot(clientX - cx, clientY - cy);
      return dist <= PROXIMITY_PX;
    },
    [binRef],
  );

  const beginDrag = (target: HTMLElement, pointerId: number, clientX: number, clientY: number) => {
    try {
      target.setPointerCapture(pointerId);
    } catch {
      // ignore if capture unavailable
    }
    activeRef.current = true;
    startRef.current = { x: clientX, y: clientY, lastX: clientX, pointerId };
    const near = checkNear(clientX, clientY);
    nearRef.current = near;
    onProximityChange(near);
    setState({ dragging: true, dx: 0, dy: 0, rotation: 0, nearBin: near });
  };

  const onPointerDown = (e: React.PointerEvent<HTMLElement>) => {
    if (e.button !== 0 && e.pointerType !== 'touch') return;
    const target = e.currentTarget;
    const { pointerId, clientX, clientY, pointerType } = e;

    if (pointerType === 'touch') {
      clearLongPress();
      timerRef.current = window.setTimeout(() => {
        beginDrag(target, pointerId, clientX, clientY);
      }, TOUCH_LONG_PRESS_MS);
    } else {
      e.preventDefault();
      beginDrag(target, pointerId, clientX, clientY);
    }
  };

  const onPointerMove = (e: React.PointerEvent<HTMLElement>) => {
    if (!activeRef.current || !startRef.current) return;
    const dx = e.clientX - startRef.current.x;
    const dy = e.clientY - startRef.current.y;
    const vx = e.clientX - startRef.current.lastX;
    startRef.current.lastX = e.clientX;
    const rotation = reducedMotion ? 0 : Math.max(-8, Math.min(8, vx * 0.45));
    const near = checkNear(e.clientX, e.clientY);
    if (near !== nearRef.current) {
      nearRef.current = near;
      onProximityChange(near);
    }
    setState({ dragging: true, dx, dy, rotation, nearBin: near });
  };

  const finishDrag = (e: React.PointerEvent<HTMLElement>, cancelled: boolean) => {
    clearLongPress();
    if (!activeRef.current) return;
    activeRef.current = false;
    const wasNear = !cancelled && checkNear(e.clientX, e.clientY);
    try {
      e.currentTarget.releasePointerCapture(e.pointerId);
    } catch {
      // ignore
    }
    startRef.current = null;
    nearRef.current = false;
    onProximityChange(false);
    setState({ dragging: false, dx: 0, dy: 0, rotation: 0, nearBin: false });
    if (wasNear) onDropInBin();
  };

  return {
    dragState: state,
    reducedMotion,
    bindHandle: {
      onPointerDown,
      onPointerMove,
      onPointerUp: (e: React.PointerEvent<HTMLElement>) => finishDrag(e, false),
      onPointerCancel: (e: React.PointerEvent<HTMLElement>) => finishDrag(e, true),
    },
  };
}
