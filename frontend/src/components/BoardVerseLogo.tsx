import React from "react";

export function BoardVerseLogo({ size = 32 }: { size?: number }) {
  return (
    <div className="inline-flex items-center gap-2.5 select-none">
      <svg
        width={size}
        height={size}
        viewBox="0 0 36 36"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        className="shrink-0"
      >
        <rect width="36" height="36" rx="9" fill="#064E3B" />
        <rect x="6" y="8" width="24" height="16" rx="2.5" stroke="#34D399" strokeWidth="2" />
        <path d="M10 14H20M10 18.5H16.5" stroke="#ECFDF5" strokeWidth="1.8" strokeLinecap="round" />
        <path d="M22.5 14L25 18.5L27.5 14" stroke="#34D399" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
        <path d="M12 28H24" stroke="#34D399" strokeWidth="2" strokeLinecap="round" />
      </svg>
      <div className="flex flex-col leading-none">
        <span className="font-bold tracking-tight text-slate-900 dark:text-white text-base">
          BoardVerse <span className="text-emerald-600 dark:text-emerald-400">AI</span>
        </span>
      </div>
    </div>
  );
}
