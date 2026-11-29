import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';

const MOTION_STORAGE_KEY = 'forensicpulse_motion_enabled';

interface MotionContextValue {
  motionEnabled: boolean;
  setMotionEnabled: (next: boolean) => void;
  toggleMotion: () => void;
  reducedMotionSystem: boolean;
}

const MotionContext = createContext<MotionContextValue>({
  motionEnabled: true,
  setMotionEnabled: () => {},
  toggleMotion: () => {},
  reducedMotionSystem: false,
});

function getSystemReducedMotion(): boolean {
  if (typeof window === 'undefined' || !window.matchMedia) return false;
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

export const MotionProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [reducedMotionSystem, setReducedMotionSystem] = useState<boolean>(getSystemReducedMotion);
  const [motionEnabled, setMotionEnabledState] = useState<boolean>(() => {
    if (getSystemReducedMotion()) return false;
    try {
      const raw = localStorage.getItem(MOTION_STORAGE_KEY);
      if (raw !== null) return raw === 'true';
    } catch {
      // ignore storage errors
    }
    return true;
  });

  useEffect(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return;
    const mq = window.matchMedia('(prefers-reduced-motion: reduce)');
    const onChange = (e: MediaQueryListEvent) => {
      setReducedMotionSystem(e.matches);
      if (e.matches) setMotionEnabledState(false);
    };
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);

  useEffect(() => {
    document.documentElement.dataset.motion = motionEnabled ? 'on' : 'off';
  }, [motionEnabled]);

  const setMotionEnabled = useCallback((next: boolean) => {
    setMotionEnabledState(next);
    try {
      localStorage.setItem(MOTION_STORAGE_KEY, String(next));
    } catch {
      // ignore
    }
  }, []);

  const toggleMotion = useCallback(() => {
    setMotionEnabled(!motionEnabled);
  }, [motionEnabled, setMotionEnabled]);

  return (
    <MotionContext.Provider value={{ motionEnabled, setMotionEnabled, toggleMotion, reducedMotionSystem }}>
      {children}
    </MotionContext.Provider>
  );
};

export function useMotion(): MotionContextValue {
  return useContext(MotionContext);
}

/** Feature-detected View Transitions API helper with plain synchronous fallback. */
export function runViewTransition(update: () => void, motionEnabled: boolean): void {
  const doc = document as Document & {
    startViewTransition?: (cb: () => void) => { finished: Promise<void> };
  };
  if (motionEnabled && typeof doc.startViewTransition === 'function') {
    try {
      doc.startViewTransition(update);
      return;
    } catch {
      // fallback below
    }
  }
  update();
}
