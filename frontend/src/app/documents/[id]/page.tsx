"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Download,
  Eye,
  FileText,
  History,
  Lock,
  Maximize2,
  Printer,
  RefreshCw,
  Share2,
  Sparkles,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { BoardVerseLogo } from "@/components/BoardVerseLogo";
import { KatexSpan } from "@/components/KatexSpan";
import { TipTapNotesEditor } from "@/components/TipTapNotesEditor";
import { apiFetch, buildApiUrl, getAuthToken } from "@/lib/api";

export default function DocumentStudioPage() {
  const params = useParams<{ id: string }>();
  const docId = params.id;

  const [doc, setDoc] = useState<any>(null);
  const [activeTab, setActiveTab] = useState<"verify" | "editor" | "pdf" | "timeline">("verify");
  const [selectedBlock, setSelectedBlock] = useState<any>(null);
  const [imageVariant, setImageVariant] = useState<"raw" | "enhanced">("raw");
  const [frameImageUrl, setFrameImageUrl] = useState<string | null>(null);

  const [editingText, setEditingText] = useState("");
  const [editingLatex, setEditingLatex] = useState("");
  const [saving, setSaving] = useState(false);
  const [reextracting, setReextracting] = useState(false);

  // PDF Preview state
  const [templateName, setTemplateName] = useState("academic_notes");
  const [pageSize, setPageSize] = useState("A4_PORTRAIT");
  const [hybridSnapshots, setHybridSnapshots] = useState(false);
  const [pdfBlobUrl, setPdfBlobUrl] = useState<string | null>(null);
  const [pdfPreviewKey, setPdfPreviewKey] = useState<string | null>(null);
  const [pdfMeta, setPdfMeta] = useState<any>(null);
  const [exportingFormat, setExportingFormat] = useState<string | null>(null);
  const [pdfZoom, setPdfZoom] = useState(100);
  const [fullscreenPdf, setFullscreenPdf] = useState(false);
  const [preferSvg, setPreferSvg] = useState(true);

  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const loadDocument = useCallback(async () => {
    try {
      const shareToken =
        typeof window !== "undefined"
          ? new URLSearchParams(window.location.search).get("share_token")
          : null;
      const query = shareToken ? `?share_token=${encodeURIComponent(shareToken)}` : "";
      const data = await apiFetch(`/documents/${docId}${query}`);
      setDoc(data);
      if (!selectedBlock && data.blocks?.length > 0) {
        setSelectedBlock(data.blocks[0]);
        setEditingText(data.blocks[0].original_text);
        setEditingLatex(data.blocks[0].latex || "");
      }
    } catch (err: any) {
      setErrorMsg(err.message);
    }
  }, [docId, selectedBlock]);

  useEffect(() => {
    loadDocument();
  }, [loadDocument]);

  // Fetch authorized source frame image when selectedBlock changes
  useEffect(() => {
    if (!selectedBlock || !doc?.job_id || !selectedBlock.source_frame_id || selectedBlock.source_frame_id === "audio") {
      setFrameImageUrl(null);
      return;
    }
    let revoked = false;
    let objectUrl: string | null = null;
    const token = getAuthToken();

    fetch(buildApiUrl(`/jobs/${doc.job_id}/frames/${selectedBlock.source_frame_id}/image?variant=${imageVariant}`), {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    })
      .then((r) => (r.ok ? r.blob() : null))
      .then((blob) => {
        if (!blob || revoked) return;
        objectUrl = URL.createObjectURL(blob);
        setFrameImageUrl(objectUrl);
      })
      .catch(() => setFrameImageUrl(null));

    return () => {
      revoked = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [selectedBlock, doc?.job_id, imageVariant]);

  const handleSelectBlock = (blk: any) => {
    setSelectedBlock(blk);
    setEditingText(blk.original_text || "");
    setEditingLatex(blk.latex || "");
  };

  const handleSaveBlockEdit = async (markVerified: boolean) => {
    if (!selectedBlock || !doc) return;
    setSaving(true);
    setErrorMsg(null);
    try {
      const updatedBlocks = doc.blocks.map((b: any) =>
        b.block_id === selectedBlock.block_id
          ? {
              ...b,
              original_text: editingText,
              latex: editingLatex || null,
              verified_by_user: markVerified ? true : b.verified_by_user,
            }
          : b
      );
      const updated = await apiFetch(`/documents/${docId}`, {
        method: "PATCH",
        body: JSON.stringify({
          blocks: updatedBlocks,
          change_summary: `Edited block ${selectedBlock.block_id}`,
        }),
      });
      setDoc(updated);
      const refreshed = updated.blocks.find((b: any) => b.block_id === selectedBlock.block_id);
      if (refreshed) handleSelectBlock(refreshed);
      setStatusMsg("Block saved & version recorded.");
    } catch (err: any) {
      setErrorMsg(err.message);
    } finally {
      setSaving(false);
    }
  };

  const handleReextractRegion = async () => {
    if (!selectedBlock) return;
    setReextracting(true);
    setErrorMsg(null);
    try {
      const res = await apiFetch(`/documents/${docId}/reextract-region`, {
        method: "POST",
        body: JSON.stringify({
          block_id: selectedBlock.block_id,
          frame_id: selectedBlock.source_frame_id,
          bounding_box: selectedBlock.bounding_box,
        }),
      });
      setEditingText(res.original_text);
      setEditingLatex(res.latex || "");
      await loadDocument();
      setStatusMsg(`Region re-extracted (confidence ${(res.confidence * 100).toFixed(0)}%).`);
    } catch (err: any) {
      setErrorMsg(err.message);
    } finally {
      setReextracting(false);
    }
  };

  const handleRunVerification = async () => {
    setErrorMsg(null);
    try {
      const res = await apiFetch(`/documents/${docId}/verify`, {
        method: "POST",
        body: JSON.stringify({ run_sympy_check: true }),
      });
      await loadDocument();
      setStatusMsg(`Verification completed. Measured average confidence: ${(res.measured_confidence * 100).toFixed(1)}%.`);
    } catch (err: any) {
      setErrorMsg(err.message);
    }
  };

  const handleSaveTipTap = async (html: string, summary: string) => {
    setSaving(true);
    try {
      const updated = await apiFetch(`/documents/${docId}`, {
        method: "PATCH",
        body: JSON.stringify({ content_html: html, change_summary: summary }),
      });
      setDoc(updated);
      setStatusMsg("Document version saved.");
    } finally {
      setSaving(false);
    }
  };

  const handleExport = async (format: "pdf" | "docx" | "md" | "txt" | "json", openPreview = false) => {
    setErrorMsg(null);
    setStatusMsg(null);
    const currentKey = `${templateName}|${pageSize}|${hybridSnapshots}|v${doc?.current_version ?? 1}|${Boolean(doc?.is_unlocked)}`;

    if (format === "pdf" && !openPreview && pdfBlobUrl && pdfPreviewKey === currentKey) {
      const a = document.createElement("a");
      a.href = pdfBlobUrl;
      a.download = `${(doc?.title || "boardverse_notes").replace(/\s+/g, "_")}.pdf`;
      a.click();
      return;
    }

    setExportingFormat(format);
    try {
      const exp = await apiFetch(`/documents/${docId}/export`, {
        method: "POST",
        body: JSON.stringify({
          export_format: format,
          template_name: templateName,
          page_size: pageSize,
          hybrid_snapshots: hybridSnapshots,
        }),
      });
      const token = getAuthToken();
      const resp = await fetch(buildApiUrl(exp.download_url), {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!resp.ok) throw new Error("Failed to download exported artifact.");
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);

      if (format === "pdf" && openPreview) {
        if (pdfBlobUrl) URL.revokeObjectURL(pdfBlobUrl);
        setPdfBlobUrl(url);
        setPdfPreviewKey(currentKey);
        setPdfMeta(exp);
      } else {
        const a = document.createElement("a");
        a.href = url;
        a.download = `${(doc?.title || "boardverse_notes").replace(/\s+/g, "_")}.${format}`;
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 5000);
      }
    } catch (err: any) {
      setErrorMsg(err.message);
    } finally {
      setExportingFormat(null);
    }
  };

  const handleShare = async () => {
    const res = await apiFetch(`/documents/${docId}/share`, { method: "POST" });
    const full = `${window.location.origin}${res.share_path}`;
    await navigator.clipboard?.writeText(full).catch(() => {});
    setStatusMsg(`Share link generated: ${full}`);
  };

  if (!doc) {
    return (
      <div className="flex h-screen items-center justify-center bg-[var(--bv-bg)] text-sm text-[var(--bv-muted)]">
        {errorMsg || "Loading document workspace..."}
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-[var(--bv-bg)] text-[var(--bv-text)]">
      {/* Header */}
      <header className="sticky top-0 z-30 border-b border-[var(--bv-border)] bg-[var(--bv-surface)] px-5 py-3">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <Link href="/workspace" className="rounded-lg border border-[var(--bv-border)] p-1.5 hover:bg-[var(--bv-surface-muted)]">
              <ArrowLeft className="h-4 w-4" />
            </Link>
            <BoardVerseLogo size={24} />
            <div>
              <h1 className="text-sm font-bold">{doc.title}</h1>
              <div className="text-[11px] text-[var(--bv-muted)]">
                v{doc.current_version} · {doc.extraction_mode} · Measured Confidence:{" "}
                {((doc.quality_summary?.measured_confidence || 0) * 100).toFixed(1)}%
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {(["verify", "editor", "pdf", "timeline"] as const).map((tab) => (
              <button
                key={tab}
                onClick={() => {
                  setActiveTab(tab);
                  if (tab === "pdf" && !pdfBlobUrl) handleExport("pdf", true);
                }}
                className={`rounded-lg px-3 py-1.5 text-xs font-semibold capitalize transition ${
                  activeTab === tab
                    ? "bg-emerald-800 text-white"
                    : "border border-[var(--bv-border)] bg-[var(--bv-bg)] text-[var(--bv-muted)]"
                }`}
              >
                {tab === "verify" ? "Split-Screen Verify" : tab === "editor" ? "TipTap Notes Editor" : tab === "pdf" ? "PDF Preview & Export" : "Board Timeline"}
              </button>
            ))}
            <button
              onClick={handleShare}
              className="inline-flex items-center gap-1 rounded-lg border border-[var(--bv-border)] px-3 py-1.5 text-xs font-semibold"
            >
              <Share2 className="h-3.5 w-3.5" />
              Share
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl p-5">
        {errorMsg && (
          <div className="mb-4 rounded-xl border border-red-300 bg-red-50 px-4 py-2.5 text-xs text-red-800 dark:border-red-900 dark:bg-red-950/50 dark:text-red-300">
            {errorMsg}
          </div>
        )}
        {statusMsg && (
          <div className="mb-4 rounded-xl border border-emerald-300 bg-emerald-50 px-4 py-2.5 text-xs text-emerald-900 dark:border-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-200">
            {statusMsg}
          </div>
        )}

        {/* TAB 1: SPLIT-SCREEN VERIFICATION */}
        {activeTab === "verify" && (
          <div className="grid gap-5 lg:grid-cols-12">
            {/* Left: Original Board Frame */}
            <div className="rounded-2xl border border-[var(--bv-border)] bg-[var(--bv-surface)] p-4 lg:col-span-5 lg:sticky lg:top-20 lg:self-start">
              <div className="flex items-center justify-between border-b border-[var(--bv-border)] pb-3">
                <div className="text-xs font-semibold">
                  Source Frame ·{" "}
                  {selectedBlock
                    ? `${Math.floor(selectedBlock.timestamp_start / 60)}:${String(Math.floor(selectedBlock.timestamp_start % 60)).padStart(2, "0")}`
                    : "--:--"}
                </div>
                <div className="flex gap-1 text-[11px]">
                  <button
                    onClick={() => setImageVariant("raw")}
                    className={`rounded px-2 py-1 ${imageVariant === "raw" ? "bg-emerald-800 text-white" : "bg-[var(--bv-surface-muted)]"}`}
                  >
                    Original
                  </button>
                  <button
                    onClick={() => setImageVariant("enhanced")}
                    className={`rounded px-2 py-1 ${imageVariant === "enhanced" ? "bg-emerald-800 text-white" : "bg-[var(--bv-surface-muted)]"}`}
                  >
                    Enhanced
                  </button>
                </div>
              </div>

              <div className="mt-3 relative overflow-hidden rounded-xl border border-[var(--bv-border)] bg-slate-950">
                {frameImageUrl ? (
                  <img src={frameImageUrl} alt="Source lecture frame" className="w-full object-contain max-h-[420px]" />
                ) : (
                  <div className="flex h-64 items-center justify-center text-xs text-slate-400">
                    Select a visual block to inspect its source frame image.
                  </div>
                )}
              </div>

              {selectedBlock && (
                <div className="mt-4 space-y-2.5 border-t border-[var(--bv-border)] pt-3 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="font-semibold">Selected Block ({selectedBlock.block_type})</span>
                    <button
                      onClick={handleReextractRegion}
                      disabled={reextracting}
                      className="inline-flex items-center gap-1 rounded-lg border border-emerald-700 px-2.5 py-1 text-[11px] font-semibold text-emerald-700 hover:bg-emerald-700 hover:text-white dark:text-emerald-400"
                    >
                      <RefreshCw className={`h-3 w-3 ${reextracting ? "animate-spin" : ""}`} />
                      Re-extract Region
                    </button>
                  </div>
                  <textarea
                    rows={3}
                    value={editingText}
                    onChange={(e) => setEditingText(e.target.value)}
                    className="w-full rounded-lg border border-[var(--bv-border)] bg-[var(--bv-bg)] p-2 font-mono text-xs"
                  />
                  {selectedBlock.block_type && ["equation", "solution_step", "correction"].includes(selectedBlock.block_type) && (
                    <div>
                      <label className="text-[11px] text-[var(--bv-muted)]">LaTeX Expression</label>
                      <input
                        value={editingLatex}
                        onChange={(e) => setEditingLatex(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-[var(--bv-border)] bg-[var(--bv-bg)] px-2.5 py-1.5 font-mono text-xs"
                      />
                    </div>
                  )}
                  <div className="flex gap-2">
                    <button
                      onClick={() => handleSaveBlockEdit(false)}
                      disabled={saving}
                      className="flex-1 rounded-lg border border-[var(--bv-border)] py-1.5 font-semibold hover:bg-[var(--bv-surface-muted)]"
                    >
                      Save Text
                    </button>
                    <button
                      onClick={() => handleSaveBlockEdit(true)}
                      disabled={saving}
                      className="flex-1 rounded-lg bg-emerald-800 py-1.5 font-semibold text-white hover:bg-emerald-700"
                    >
                      Mark Verified
                    </button>
                  </div>
                </div>
              )}
            </div>

            {/* Right: Chronological Extracted Blocks */}
            <div className="rounded-2xl border border-[var(--bv-border)] bg-[var(--bv-surface)] p-4 lg:col-span-7">
              <div className="flex items-center justify-between border-b border-[var(--bv-border)] pb-3">
                <div>
                  <h2 className="text-sm font-bold">Chronological Extracted Blocks ({doc.blocks?.length || 0})</h2>
                  <p className="text-[11px] text-[var(--bv-muted)]">Click any block to inspect its source frame & timestamp.</p>
                </div>
                <button
                  onClick={handleRunVerification}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-800 px-3 py-1.5 text-xs font-semibold text-white"
                >
                  <Sparkles className="h-3.5 w-3.5" />
                  Run Second-Pass Check
                </button>
              </div>

              <div className="mt-3 space-y-2.5">
                {doc.blocks?.map((blk: any) => {
                  const isSel = selectedBlock?.block_id === blk.block_id;
                  const lowConf = blk.confidence < 0.72 || blk.original_text.includes("[UNCLEAR");
                  return (
                    <div
                      key={blk.block_id}
                      onClick={() => handleSelectBlock(blk)}
                      className={`cursor-pointer rounded-xl border p-3.5 transition ${
                        isSel
                          ? "border-emerald-600 bg-emerald-50/60 dark:bg-emerald-950/30"
                          : "border-[var(--bv-border)] bg-[var(--bv-bg)] hover:border-emerald-600/40"
                      }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                        <div className="flex items-center gap-2">
                          <span className="rounded bg-slate-200 px-1.5 py-0.5 font-semibold uppercase text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                            {blk.block_type}
                          </span>
                          <span className="font-mono text-emerald-700 dark:text-emerald-400">
                            {Math.floor(blk.timestamp_start / 60)}:{String(Math.floor(blk.timestamp_start % 60)).padStart(2, "0")}
                          </span>
                          <span className="text-[var(--bv-muted)]">{(blk.confidence * 100).toFixed(0)}% conf</span>
                          {blk.verified_by_user && (
                            <span className="inline-flex items-center gap-0.5 text-emerald-700 dark:text-emerald-400 font-semibold">
                              <CheckCircle2 className="h-3 w-3" /> Verified
                            </span>
                          )}
                        </div>
                        {lowConf && (
                          <span className="inline-flex items-center gap-1 rounded bg-amber-100 px-2 py-0.5 text-amber-800">
                            <AlertTriangle className="h-3 w-3" /> Review Recommended
                          </span>
                        )}
                      </div>

                      <div className="mt-2 text-sm">
                        {blk.latex ? (
                          <div className="space-y-1">
                            <KatexSpan latex={blk.latex} fallback={blk.original_text} />
                            <div className="font-mono text-[11px] text-[var(--bv-muted)]">{blk.original_text}</div>
                          </div>
                        ) : (
                          <div>{blk.original_text}</div>
                        )}
                      </div>

                      {blk.math_warning && (
                        <div className="mt-2 rounded-lg border border-amber-300 bg-amber-50 px-2.5 py-1.5 text-[11px] text-amber-900">
                          SymPy Note: {blk.math_warning}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        )}

        {/* TAB 2: TIPTAP NOTES EDITOR */}
        {activeTab === "editor" && (
          <div className="grid gap-5 lg:grid-cols-12">
            <div className="lg:col-span-9">
              <TipTapNotesEditor
                initialHtml={doc.content_html}
                onSave={handleSaveTipTap}
                saving={saving}
              />
            </div>
            <div className="rounded-xl border border-[var(--bv-border)] bg-[var(--bv-surface)] p-4 text-xs lg:col-span-3">
              <div className="flex items-center gap-1.5 font-semibold">
                <History className="h-4 w-4 text-emerald-600" />
                Version History
              </div>
              <div className="mt-3 space-y-2">
                {doc.versions?.map((v: any) => (
                  <div key={v.version_number} className="rounded-lg border border-[var(--bv-border)] bg-[var(--bv-bg)] p-2.5">
                    <div className="font-semibold">v{v.version_number}</div>
                    <div className="text-[var(--bv-muted)]">{v.change_summary}</div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        )}

        {/* TAB 3: PDF PREVIEW & EXPORT */}
        {activeTab === "pdf" && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--bv-border)] bg-[var(--bv-surface)] p-4 text-xs">
              <div className="flex flex-wrap items-center gap-2.5">
                <select
                  value={templateName}
                  onChange={(e) => setTemplateName(e.target.value)}
                  className="rounded-lg border border-[var(--bv-border)] bg-[var(--bv-bg)] px-2.5 py-1.5"
                >
                  <option value="academic_notes">Academic Study Notes</option>
                  <option value="math_focused">Mathematics Focused</option>
                  <option value="single_column">Single Column</option>
                  <option value="two_column">Two Column</option>
                  <option value="compact_revision">Compact Revision</option>
                  <option value="original_snapshot">Original Board Snapshots</option>
                  <option value="hybrid_verification">Hybrid Source Verification</option>
                </select>
                <select
                  value={pageSize}
                  onChange={(e) => setPageSize(e.target.value)}
                  className="rounded-lg border border-[var(--bv-border)] bg-[var(--bv-bg)] px-2.5 py-1.5"
                >
                  <option value="A4_PORTRAIT">A4 Portrait</option>
                  <option value="A4_LANDSCAPE">A4 Landscape</option>
                  <option value="LETTER">US Letter</option>
                </select>
                <label className="inline-flex items-center gap-1.5">
                  <input type="checkbox" checked={hybridSnapshots} onChange={(e) => setHybridSnapshots(e.target.checked)} />
                  <span>Hybrid Snapshots</span>
                </label>
                <button
                  onClick={() => handleExport("pdf", true)}
                  disabled={exportingFormat !== null}
                  className="inline-flex items-center gap-1 rounded-lg bg-emerald-800 px-3 py-1.5 font-semibold text-white disabled:opacity-60"
                >
                  <Eye className="h-3.5 w-3.5" />
                  {exportingFormat === "pdf" ? "Rendering..." : "Refresh PDF Preview"}
                </button>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <button onClick={() => setPdfZoom((z) => Math.max(60, z - 15))} className="rounded border p-1.5" title="Zoom out">
                  <ZoomOut className="h-3.5 w-3.5" />
                </button>
                <span>{pdfZoom}%</span>
                <button onClick={() => setPdfZoom((z) => Math.min(180, z + 15))} className="rounded border p-1.5" title="Zoom in">
                  <ZoomIn className="h-3.5 w-3.5" />
                </button>
                <button onClick={() => setFullscreenPdf(!fullscreenPdf)} className="rounded border p-1.5" title="Fullscreen">
                  <Maximize2 className="h-3.5 w-3.5" />
                </button>
                <button
                  onClick={() => handleExport("pdf", false)}
                  disabled={exportingFormat !== null}
                  className="inline-flex items-center gap-1 rounded-lg bg-emerald-800 px-3 py-1.5 font-semibold text-white disabled:opacity-60"
                >
                  <Download className="h-3.5 w-3.5" />
                  {exportingFormat === "pdf" ? "Generating..." : "PDF"}
                </button>
                {(["docx", "md", "txt", "json"] as const).map((fmt) => (
                  <button
                    key={fmt}
                    onClick={() => handleExport(fmt, false)}
                    disabled={exportingFormat !== null}
                    className="rounded-lg border border-[var(--bv-border)] px-2.5 py-1.5 font-semibold uppercase hover:bg-[var(--bv-surface-muted)] disabled:opacity-60"
                  >
                    {exportingFormat === fmt ? `${fmt}...` : fmt}
                  </button>
                ))}
              </div>
            </div>

            {pdfMeta && !pdfMeta.is_unlocked && (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-300 bg-amber-50 p-4 text-xs text-amber-900">
                <div className="flex items-center gap-2">
                  <Lock className="h-4 w-4 shrink-0" />
                  <span>
                    Showing authorized preview ({pdfMeta.authorized_pages} of {pdfMeta.page_count} pages). Unlock this PDF to access all pages and exports.
                  </span>
                </div>
                <Link href="/pricing" className="rounded-lg bg-emerald-800 px-3.5 py-1.5 font-semibold text-white">
                  Unlock Full PDF
                </Link>
              </div>
            )}

            <div className={`overflow-auto rounded-2xl border border-[var(--bv-border)] bg-slate-200 dark:bg-slate-900 p-4 ${fullscreenPdf ? "fixed inset-4 z-50" : "h-[740px]"}`}>
              {fullscreenPdf && (
                <button onClick={() => setFullscreenPdf(false)} className="mb-2 rounded bg-slate-800 px-3 py-1 text-xs text-white">
                  Exit Fullscreen
                </button>
              )}
              {pdfBlobUrl ? (
                <iframe
                  src={pdfBlobUrl}
                  title="PDF Preview"
                  style={{ width: `${pdfZoom}%`, height: "100%", minHeight: "680px" }}
                  className="mx-auto rounded bg-white shadow"
                />
              ) : (
                <div className="flex h-full items-center justify-center text-sm text-[var(--bv-muted)]">
                  Click Refresh PDF Preview to generate an authorized preview.
                </div>
              )}
            </div>
          </div>
        )}

        {/* TAB 4: BOARD TIMELINE EVENTS & DIAGRAMS */}
        {activeTab === "timeline" && (
          <div className="grid gap-5 lg:grid-cols-2">
            <div className="rounded-2xl border border-[var(--bv-border)] bg-[var(--bv-surface)] p-5">
              <h2 className="text-sm font-bold">Temporal Board Events ({doc.board_events?.length || 0})</h2>
              <div className="mt-3 max-h-[540px] space-y-2 overflow-y-auto text-xs">
                {doc.board_events?.map((ev: any) => (
                  <div key={ev.event_index} className="rounded-lg border border-[var(--bv-border)] bg-[var(--bv-bg)] p-3">
                    <div className="flex items-center justify-between">
                      <span className="font-mono font-bold text-emerald-700 dark:text-emerald-400">{ev.event_type}</span>
                      <span className="font-mono text-[var(--bv-muted)]">{ev.timestamp_sec.toFixed(1)}s</span>
                    </div>
                    <div className="mt-1">{ev.recognized_content}</div>
                  </div>
                ))}
              </div>
            </div>

            <div className="rounded-2xl border border-[var(--bv-border)] bg-[var(--bv-surface)] p-5">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-bold">Extracted Diagrams ({doc.diagrams?.length || 0})</h2>
                <button
                  onClick={() => setPreferSvg(!preferSvg)}
                  className="rounded-lg border border-[var(--bv-border)] px-2.5 py-1 text-xs font-semibold"
                >
                  Mode: {preferSvg ? "SVG Reconstruction" : "Original Board Crop"}
                </button>
              </div>
              <div className="mt-3 space-y-3">
                {doc.diagrams?.map((dg: any) => (
                  <div key={dg.id} className="rounded-xl border border-[var(--bv-border)] bg-[var(--bv-bg)] p-4 text-xs">
                    <div className="mb-2 font-semibold">{dg.diagram_type.toUpperCase()} · {dg.timestamp_sec}s</div>
                    {preferSvg && dg.svg_markup ? (
                      <div className="max-h-48 overflow-hidden rounded bg-white p-2" dangerouslySetInnerHTML={{ __html: dg.svg_markup }} />
                    ) : (
                      <div className="text-[var(--bv-muted)]">Original crop available via export & verification view.</div>
                    )}
                  </div>
                ))}
                {(!doc.diagrams || doc.diagrams.length === 0) && (
                  <div className="py-10 text-center text-xs text-[var(--bv-muted)]">No non-text diagrams extracted for this lecture.</div>
                )}
              </div>
            </div>
          </div>
        )}
      </main>
    </div>
  );
}
