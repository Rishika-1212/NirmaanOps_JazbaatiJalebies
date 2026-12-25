'use client';

export function ScrollHint({
  axis = 'both',
  label = 'SCROLL',
}: {
  axis?: 'vertical' | 'horizontal' | 'both';
  label?: string;
}) {
  return (
    <div
      aria-hidden="true"
      className="pointer-events-none flex items-center gap-3 rounded-full bg-[#E85D4A] px-3.5 py-1.5 text-white shadow-md select-none"
    >
      {(axis === 'horizontal' || axis === 'both') && (
        <span className="flex items-center gap-1">
          <svg width="8" height="12" viewBox="0 0 8 12" fill="none">
            <path d="M6.5 1.5L2 6L6.5 10.5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
          <span className="relative flex h-5 w-3.5 items-start justify-center rounded-full border-[1.6px] border-white pt-1">
            <span className="h-1.5 w-0.5 rounded-full bg-white" />
          </span>
          <svg width="8" height="12" viewBox="0 0 8 12" fill="none">
            <path d="M1.5 1.5L6 6L1.5 10.5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </span>
      )}

      {(axis === 'vertical' || axis === 'both') && (
        <span className="flex items-center gap-1.5">
          <span className="flex flex-col items-center">
            <span className="relative flex h-5 w-3.5 items-start justify-center rounded-full border-[1.6px] border-white pt-1">
              <span className="animate-coral-wheel h-1.5 w-1 rounded-full bg-white" />
            </span>
          </span>
          <span className="text-[10px] font-semibold tracking-[0.2em] uppercase">{label}</span>
          <svg width="10" height="7" viewBox="0 0 10 7" fill="none">
            <path d="M1.5 1.5L5 5.5L8.5 1.5" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </span>
      )}
    </div>
  );
}
