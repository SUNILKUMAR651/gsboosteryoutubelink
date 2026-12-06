"use client";

import React, { useMemo } from "react";
import katex from "katex";

export function KatexSpan({
  latex,
  fallback,
  displayMode = false,
  className = "",
}: {
  latex: string;
  fallback?: string;
  displayMode?: boolean;
  className?: string;
}) {
  const html = useMemo(() => {
    try {
      return katex.renderToString(latex, {
        displayMode,
        throwOnError: false,
        strict: false,
      });
    } catch {
      return "";
    }
  }, [latex, displayMode]);

  if (!html) {
    return <span className={className}>{fallback || latex}</span>;
  }

  return (
    <span
      className={className}
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
}
