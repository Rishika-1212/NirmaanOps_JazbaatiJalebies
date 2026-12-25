'use client';

import type { MouseEvent } from 'react';

export function ScrollHint({
  axis = 'both',
  label = 'SCROLL',
}: {
  axis?: 'vertical' | 'horizontal' | 'both';
  label?: string;
}) {
  const scrollTarget = (e: MouseEvent<HTMLButtonElement>, dx: number, dy: number) => {
    const panel = e.currentTarget.closest('.sticky-first-col') ?? e.currentTarget.parentElement?.parentElement;
    if (!panel) return;
    if (dx !== 0) {
      const hBox = panel.querySelector('.overflow-x-auto') as HTMLElement | null;
      if (hBox) hBox.scrollBy({ left: dx, behavior: 'smooth' });
    }
    if (dy !== 0) {
      const candidates = Array.from(panel.querySelectorAll('*')) as HTMLElement[];
      const vBox = candidates.find((el) => el.scrollHeight > el.clientHeight + 4);
      if (vBox) vBox.scrollBy({ top: dy, behavior: 'smooth' });
    }
  };

  return (
    <div className="pointer-events-auto flex items-center gap-2.5 rounded-full bg-[#E85D4A] px-3.5 py-1.5 text-white shadow-md select-none">
      {(axis === 'horizontal' || axis === 'both') && (
        <span className="flex items-center gap-1">
          <button
            type="button"
            aria-label="Scroll left"
            onClick={(e) => scrollTarget(e, -220, 0)}
            className="rounded p-0.5 hover:bg-white/20"
          >
            <svg width="8" height="12" viewBox="0 0 8 12" fill="none">
              <path d="M6.5 1.5L2 6L6.5 10.5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </button>
          <span className="relative flex h-5 w-3.5 items-start justify-center rounded-full border-[1.6px] border-white pt-1">
            <span className="h-1.5 w-0.5 rounded-full bg-white" />
          </span>
          <button
            type="button"
            aria-label="Scroll right"
            onClick={(e) => scrollTarget(e, 220, 0)}
            className="rounded p-0.5 hover:bg-white/20"
          >
            <svg width="8" height="12" viewBox="0 0 8 12" fill="none">
              <path d="M1.5 1.5L6 6L1.5 10.5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </button>
        </span>
      )}

      {(axis === 'vertical' || axis === 'both') && (
        <button
          type="button"
          aria-label="Scroll down"
          onClick={(e) => scrollTarget(e, 0, 180)}
          className="flex items-center gap-1.5 rounded px-0.5 hover:bg-white/20"
        >
          <span className="relative flex h-5 w-3.5 items-start justify-center rounded-full border-[1.6px] border-white pt-1">
            <span className="animate-coral-wheel h-1.5 w-1 rounded-full bg-white" />
          </span>
          <span className="text-[10px] font-semibold tracking-[0.2em] uppercase">{label}</span>
          <svg width="10" height="7" viewBox="0 0 10 7" fill="none">
            <path d="M1.5 1.5L5 5.5L8.5 1.5" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </button>
      )}
    </div>
  );
}
