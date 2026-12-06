"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { motion } from "framer-motion";
import {
  ArrowRight,
  BookOpen,
  CheckCircle2,
  Eye,
  FileText,
  Layers,
  Lock,
  Moon,
  ShieldCheck,
  Sparkles,
  Sun,
  Video,
} from "lucide-react";
import { BoardVerseLogo } from "@/components/BoardVerseLogo";
import { KatexSpan } from "@/components/KatexSpan";
import { useTheme } from "@/components/ThemeProvider";
import { apiFetch } from "@/lib/api";

interface PlanItem {
  id: string;
  slug: string;
  name: string;
  description: string;
  price_inr: number;
  credits_included: number;
  features: string[];
  is_featured: boolean;
}

const DEMO_TABS = [
  {
    id: "math",
    label: "5-Step Algebra",
    boardTitle: "Blackboard — Linear Equations (04:12)",
    boardLines: [
      "Q1. Solve for x:",
      "2x + 5 = 15",
      "2x = 15 − 5",
      "2x = 10",
      "x = 10 / 2",
      "x = 5",
    ],
    pdfBlocks: [
      { kind: "q", text: "Q1. Solve for x:" },
      { kind: "math", tex: "2x + 5 = 15", ts: "04:12" },
      { kind: "math", tex: "2x = 15 - 5", ts: "04:19" },
      { kind: "math", tex: "2x = 10", ts: "04:25" },
      { kind: "math", tex: "x = \\frac{10}{2}", ts: "04:31" },
      { kind: "math", tex: "x = 5", ts: "04:37" },
    ],
    note: "All 5 intermediate steps preserved chronologically — never collapsed to just x = 5.",
  },
  {
    id: "hindi",
    label: "Hindi + English",
    boardTitle: "Smart Board — Physics & Mechanics (11:40)",
    boardLines: [
      "अध्याय 2: न्यूटन के गति के नियम",
      "1st Law (जड़त्व का नियम):",
      "यदि F_net = 0 ⇒ a = 0",
      "F = m × a  (SI Unit: Newton)",
    ],
    pdfBlocks: [
      { kind: "h", text: "अध्याय 2: न्यूटन के गति के नियम" },
      { kind: "p", text: "1st Law (जड़त्व का नियम):" },
      { kind: "math", tex: "F_{\\text{net}} = 0 \\Rightarrow a = 0", ts: "11:45" },
      { kind: "math", tex: "F = m \\times a \\quad (\\text{SI Unit: Newton})", ts: "11:58" },
    ],
    note: "Original Devanagari + English text preserved verbatim without silent translation.",
  },
  {
    id: "erasure",
    label: "Board Erasure Recovery",
    boardTitle: "Whiteboard — Erased at 08:15, Preserved in Ledger",
    boardLines: [
      "[07:50] Step 1: Area = πr²",
      "[08:15] BOARD_CLEARED detected",
      "[08:22] Step 2: r = 7 cm ⇒ Area = (22/7) × 7² = 154 cm²",
    ],
    pdfBlocks: [
      { kind: "math", tex: "\\text{Area} = \\pi r^{2}", ts: "07:50" },
      { kind: "p", text: "Board cleared before next substitution (preserved in timeline)." },
      { kind: "math", tex: "r = 7\\text{ cm} \\Rightarrow \\text{Area} = \\frac{22}{7} \\times 7^{2} = 154\\text{ cm}^{2}", ts: "08:22" },
    ],
    note: "Pre-erasure frames are captured right before clearing so earlier formulas remain intact.",
  },
];

const SUPPORTED_ENVIRONMENTS = [
  "Digital Smart Boards",
  "Interactive Flat Panels",
  "Traditional Blackboards",
  "Classroom Whiteboards",
  "Handwritten Tablet Lectures",
  "Screen-Recorded Classes",
  "PowerPoint Teaching Slides",
  "Maths & Calculus Derivations",
  "Physics & Chemistry Equations",
  "Programming Tutorials",
  "Competitive Exam Coaching",
  "Bilingual Hindi + English Boards",
];

const FAQS = [
  {
    q: "How is BoardVerse AI different from audio transcript summarizers?",
    a: "Audio summarizers miss equations written silently on the board and often invent different solution methods. BoardVerse AI inspects the visual board frames first, tracks writing across erasures and teacher occlusions, and preserves the exact solving method shown on screen.",
  },
  {
    q: "Does BoardVerse AI invent missing steps or silently alter teacher calculations?",
    a: "No. In Board Exact mode, only visible board content is extracted in its original order. If an optional algebraic consistency warning is triggered by SymPy, the original teacher step is preserved and a separate warning badge is shown for manual verification.",
  },
  {
    q: "What happens if handwriting is blurry or partially hidden?",
    a: "If occlusion is temporary, BoardVerse recovers visible regions from clean adjacent frames. If a region remains unreadable, it is tagged as [UNCLEAR] along with its timestamp and original frame crop so you can inspect and edit it side-by-side.",
  },
  {
    q: "Which video sources are supported?",
    a: "Local MP4, MKV, WebM, and MOV recordings (including multi-file uploads), authorized cloud storage URLs, and YouTube URL/Shorts/Playlist metadata inspection with authorized upload fallback when direct media streams are restricted.",
  },
];

export default function LandingPage() {
  const { theme, toggleTheme } = useTheme();
  const [activeDemo, setActiveDemo] = useState(0);
  const [plans, setPlans] = useState<PlanItem[]>([]);

  useEffect(() => {
    apiFetch<{ items: PlanItem[] }>("/plans")
      .then((res) => setPlans(res.items || []))
      .catch(() => {
        // Fallback summary when API backend is not yet started during static inspection
        setPlans([]);
      });
  }, []);

  const demo = DEMO_TABS[activeDemo];

  return (
    <div className="min-h-screen bg-[var(--bv-bg)] text-[var(--bv-text)]">
      {/* Navigation */}
      <header className="sticky top-0 z-40 border-b border-[var(--bv-border)] bg-[var(--bv-bg)]/90 backdrop-blur-md">
        <div className="mx-auto flex max-w-7xl items-center justify-between px-4 py-3.5 sm:px-6">
          <Link href="/">
            <BoardVerseLogo />
          </Link>
          <nav className="hidden items-center gap-7 text-sm font-medium text-[var(--bv-muted)] md:flex">
            <a href="#features" className="hover:text-emerald-600 dark:hover:text-emerald-400">Features</a>
            <a href="#how-it-works" className="hover:text-emerald-600 dark:hover:text-emerald-400">How it works</a>
            <a href="#pricing" className="hover:text-emerald-600 dark:hover:text-emerald-400">Pricing</a>
            <a href="#faq" className="hover:text-emerald-600 dark:hover:text-emerald-400">FAQ</a>
          </nav>
          <div className="flex items-center gap-2.5">
            <button
              onClick={toggleTheme}
              aria-label="Toggle theme"
              className="rounded-lg border border-[var(--bv-border)] p-2 text-[var(--bv-muted)] hover:bg-[var(--bv-surface-muted)]"
            >
              {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
            </button>
            <Link
              href="/auth"
              className="rounded-lg px-3.5 py-2 text-sm font-medium text-[var(--bv-text)] hover:bg-[var(--bv-surface-muted)]"
            >
              Sign in
            </Link>
            <Link
              href="/workspace"
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-800 px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-emerald-700 dark:bg-emerald-600 dark:hover:bg-emerald-500"
            >
              Generate Your First Notes
              <ArrowRight className="h-4 w-4" />
            </Link>
          </div>
        </div>
      </header>

      {/* Hero Section */}
      <section className="mx-auto max-w-7xl px-4 pb-16 pt-14 sm:px-6 lg:pt-20">
        <div className="mx-auto max-w-3xl text-center">
          <div className="mb-5 inline-flex items-center gap-2 rounded-full border border-emerald-200 bg-emerald-50 px-3.5 py-1 text-xs font-semibold text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/60 dark:text-emerald-300">
            <Sparkles className="h-3.5 w-3.5" />
            Visual-First Board Reconstruction Engine
          </div>
          <motion.h1
            initial={{ opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.4 }}
            className="text-4xl font-bold tracking-tight text-slate-900 dark:text-white sm:text-5xl"
          >
            Every Lecture. Every Step. Perfectly Preserved.
          </motion.h1>
          <p className="mt-5 text-lg text-[var(--bv-muted)]">
            Convert digital board, blackboard, and handwritten video lectures into accurate, beautifully organized PDF notes with advanced visual AI.
          </p>
          <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
            <Link
              href="/workspace"
              className="inline-flex items-center gap-2 rounded-xl bg-emerald-800 px-6 py-3.5 text-sm font-semibold text-white shadow-md transition hover:bg-emerald-700 dark:bg-emerald-600 dark:hover:bg-emerald-500"
            >
              Generate Your First Notes
              <ArrowRight className="h-4 w-4" />
            </Link>
            <a
              href="#demo"
              className="inline-flex items-center gap-2 rounded-xl border border-[var(--bv-border)] bg-[var(--bv-surface)] px-5 py-3.5 text-sm font-semibold hover:bg-[var(--bv-surface-muted)]"
            >
              <Eye className="h-4 w-4 text-emerald-600" />
              Inspect Board-to-PDF Demo
            </a>
          </div>
        </div>

        {/* Interactive Board-to-PDF Demonstration */}
        <div id="demo" className="mt-14 rounded-2xl border border-[var(--bv-border)] bg-[var(--bv-surface)] p-5 shadow-sm sm:p-7">
          <div className="mb-5 flex flex-wrap items-center justify-between gap-3 border-b border-[var(--bv-border)] pb-4">
            <div>
              <h2 className="text-base font-semibold">Interactive Board-to-PDF Comparison</h2>
              <p className="text-xs text-[var(--bv-muted)]">Switch scenarios to see how BoardVerse AI preserves intermediate steps, Hindi script, and erased frames.</p>
            </div>
            <div className="flex flex-wrap gap-2">
              {DEMO_TABS.map((tab, idx) => (
                <button
                  key={tab.id}
                  onClick={() => setActiveDemo(idx)}
                  className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                    activeDemo === idx
                      ? "bg-emerald-800 text-white dark:bg-emerald-600"
                      : "bg-[var(--bv-surface-muted)] text-[var(--bv-muted)] hover:text-[var(--bv-text)]"
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>
          </div>

          <div className="grid gap-6 lg:grid-cols-2">
            {/* Simulated Original Teaching Board */}
            <div className="rounded-xl border border-emerald-900/30 bg-[#0d241c] p-5 text-emerald-50 shadow-inner">
              <div className="mb-3 flex items-center justify-between text-xs text-emerald-300">
                <span className="font-mono">{demo.boardTitle}</span>
                <span className="rounded bg-emerald-900/80 px-2 py-0.5">Original Source Frame</span>
              </div>
              <div className="space-y-2.5 font-mono text-sm leading-relaxed">
                {demo.boardLines.map((line, i) => (
                  <div key={i} className="border-l-2 border-emerald-500/40 pl-3">
                    {line}
                  </div>
                ))}
              </div>
            </div>

            {/* Reconstructed PDF Output */}
            <div className="rounded-xl border border-[var(--bv-border)] bg-[var(--bv-bg)] p-5">
              <div className="mb-3 flex items-center justify-between text-xs text-[var(--bv-muted)]">
                <span className="font-semibold text-emerald-700 dark:text-emerald-400">Board Exact PDF Output (KaTeX + Timestamps)</span>
                <span className="rounded bg-emerald-100 px-2 py-0.5 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300">
                  Chronological Order
                </span>
              </div>
              <div className="space-y-2.5">
                {demo.pdfBlocks.map((blk, i) => (
                  <div
                    key={i}
                    className="flex items-center justify-between rounded-lg border border-[var(--bv-border)] bg-[var(--bv-surface)] px-3.5 py-2 text-sm"
                  >
                    <div>
                      {blk.kind === "math" && blk.tex ? (
                        <KatexSpan latex={blk.tex} fallback={blk.tex} />
                      ) : blk.kind === "h" ? (
                        <strong className="text-emerald-800 dark:text-emerald-400">{blk.text}</strong>
                      ) : blk.kind === "q" ? (
                        <strong>{blk.text}</strong>
                      ) : (
                        <span>{blk.text}</span>
                      )}
                    </div>
                    {"ts" in blk && blk.ts && (
                      <span className="ml-3 shrink-0 rounded-full bg-emerald-50 px-2 py-0.5 font-mono text-[11px] text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300">
                        {blk.ts}
                      </span>
                    )}
                  </div>
                ))}
              </div>
              <p className="mt-3 text-xs text-[var(--bv-muted)]">{demo.note}</p>
            </div>
          </div>
        </div>
      </section>

      {/* Core Features */}
      <section id="features" className="border-t border-[var(--bv-border)] bg-[var(--bv-surface)] py-16">
        <div className="mx-auto max-w-7xl px-4 sm:px-6">
          <div className="max-w-2xl">
            <h2 className="text-2xl font-bold tracking-tight">Built for Visual Fidelity, Not Generic Summaries</h2>
            <p className="mt-2 text-sm text-[var(--bv-muted)]">
              Four specialized extraction modes backed by a 6-stage OpenCV pipeline, stateful temporal ledger, and split-screen verification.
            </p>
          </div>
          <div className="mt-10 grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
            {[
              {
                icon: Layers,
                title: "4 Extraction Modes",
                desc: "Board Exact (flagship), Smart Board Notes, Complete Lecture (board + Whisper audio clearly separated), and Original Board Snapshots.",
              },
              {
                icon: Video,
                title: "Erasure & Occlusion Recovery",
                desc: "Captures pre-erasure peaks before the board is wiped and recovers hidden patches from nearby unobstructed frames.",
              },
              {
                icon: BookOpen,
                title: "Multilingual & Math LaTeX",
                desc: "Native Hindi Devanagari, English, Hinglish, and Sanskrit preservation with KaTeX rendering and optional SymPy algebraic warnings.",
              },
              {
                icon: FileText,
                title: "Verify, Edit & Export PDF",
                desc: "Click any block to inspect its source frame & timestamp, edit in TipTap, and export searchable A4/Letter PDFs, DOCX, or Markdown.",
              },
            ].map((item) => (
              <div key={item.title} className="rounded-xl border border-[var(--bv-border)] bg-[var(--bv-bg)] p-5">
                <div className="mb-3 inline-flex rounded-lg bg-emerald-100 p-2.5 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300">
                  <item.icon className="h-5 w-5" />
                </div>
                <h3 className="font-semibold text-base">{item.title}</h3>
                <p className="mt-1.5 text-sm text-[var(--bv-muted)]">{item.desc}</p>
              </div>
            ))}
          </div>

          {/* Supported Lecture Types */}
          <div className="mt-12 rounded-xl border border-[var(--bv-border)] bg-[var(--bv-bg)] p-6">
            <h3 className="text-sm font-semibold uppercase tracking-wider text-emerald-700 dark:text-emerald-400">
              Supported Teaching Environments
            </h3>
            <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
              {SUPPORTED_ENVIRONMENTS.map((env) => (
                <div key={env} className="flex items-center gap-2 text-sm">
                  <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
                  <span>{env}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* How It Works */}
      <section id="how-it-works" className="mx-auto max-w-7xl px-4 py-16 sm:px-6">
        <h2 className="text-2xl font-bold tracking-tight">How BoardVerse AI Works</h2>
        <div className="mt-8 grid gap-5 md:grid-cols-4">
          {[
            { step: "01", title: "Upload or Validate", desc: "Upload MP4/MKV/WebM/MOV files or inspect YouTube/cloud metadata with explicit permission confirmation." },
            { step: "02", title: "Adaptive CV & Board ROI", desc: "FFprobe chunks long videos; OpenCV detects board perspective, scores frame sharpness, and recovers teacher occlusions." },
            { step: "03", title: "Temporal Reconstruction", desc: "Tracks incremental steps, corrections, and diagrams chronologically without discarding wiped boards." },
            { step: "04", title: "Verify & Download PDF", desc: "Review low-confidence blocks beside original frames, edit in TipTap, and export crisp KaTeX/Devanagari PDFs." },
          ].map((s) => (
            <div key={s.step} className="rounded-xl border border-[var(--bv-border)] bg-[var(--bv-surface)] p-5">
              <span className="font-mono text-xs font-bold text-emerald-600">STEP {s.step}</span>
              <h3 className="mt-2 font-semibold">{s.title}</h3>
              <p className="mt-1.5 text-sm text-[var(--bv-muted)]">{s.desc}</p>
            </div>
          ))}
        </div>
      </section>

      {/* Pricing */}
      <section id="pricing" className="border-t border-[var(--bv-border)] bg-[var(--bv-surface)] py-16">
        <div className="mx-auto max-w-7xl px-4 sm:px-6">
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <h2 className="text-2xl font-bold tracking-tight">Transparent Credit-Based Plans</h2>
              <p className="mt-1 text-sm text-[var(--bv-muted)]">
                Database-configured plans with honest usage accounting and per-lecture cost controls.
              </p>
            </div>
            <Link href="/pricing" className="text-sm font-semibold text-emerald-700 hover:underline dark:text-emerald-400">
              Compare all plans & checkout →
            </Link>
          </div>
          <div className="mt-8 grid gap-5 md:grid-cols-3 lg:grid-cols-5">
            {(plans.length > 0
              ? plans
              : [
                  { id: "free", slug: "free", name: "Free Starter", description: "Try short lectures", price_inr: 0, credits_included: 20, features: ["20 starter credits", "Board Exact & Smart modes"], is_featured: false },
                  { id: "single_pdf", slug: "single_pdf", name: "Single PDF", description: "Pay per unlock", price_inr: 15, credits_included: 10, features: ["Unlock one document", "All export formats"], is_featured: false },
                  { id: "student", slug: "student", name: "Student", description: "Daily study plan", price_inr: 99, credits_included: 150, features: ["150 monthly credits", "Hindi + Math LaTeX"], is_featured: false },
                  { id: "pro", slug: "pro", name: "Pro Scholar", description: "Priority vision queue", price_inr: 249, credits_included: 500, features: ["500 monthly credits", "SymPy + Region re-extract"], is_featured: true },
                  { id: "institute", slug: "institute", name: "Institute", description: "Bulk team queues", price_inr: 1499, credits_included: 4000, features: ["4,000 shared credits", "Team workspaces"], is_featured: false },
                ]
            ).map((p) => (
              <div
                key={p.id}
                className={`flex flex-col justify-between rounded-xl border p-5 ${
                  p.is_featured
                    ? "border-emerald-600 bg-emerald-50/50 dark:bg-emerald-950/30"
                    : "border-[var(--bv-border)] bg-[var(--bv-bg)]"
                }`}
              >
                <div>
                  <div className="flex items-center justify-between">
                    <h3 className="font-semibold">{p.name}</h3>
                    {p.is_featured && (
                      <span className="rounded-full bg-emerald-700 px-2 py-0.5 text-[10px] font-semibold text-white">Popular</span>
                    )}
                  </div>
                  <div className="mt-3 text-2xl font-bold">
                    {p.price_inr === 0 ? "Free" : `₹${p.price_inr}`}
                  </div>
                  <p className="mt-1 text-xs text-[var(--bv-muted)]">{p.credits_included} credits</p>
                  <ul className="mt-4 space-y-2 text-xs text-[var(--bv-muted)]">
                    {p.features.slice(0, 3).map((f, idx) => (
                      <li key={idx} className="flex items-start gap-1.5">
                        <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600" />
                        <span>{f}</span>
                      </li>
                    ))}
                  </ul>
                </div>
                <Link
                  href="/pricing"
                  className="mt-5 block rounded-lg border border-emerald-700/40 py-2 text-center text-xs font-semibold text-emerald-800 hover:bg-emerald-800 hover:text-white dark:text-emerald-300"
                >
                  Select Plan
                </Link>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Privacy & Compliance + FAQ */}
      <section id="faq" className="mx-auto max-w-7xl px-4 py-16 sm:px-6">
        <div className="mb-12 grid gap-6 rounded-2xl border border-[var(--bv-border)] bg-[var(--bv-surface)] p-6 md:grid-cols-2">
          <div className="flex items-start gap-3">
            <ShieldCheck className="mt-1 h-6 w-6 shrink-0 text-emerald-600" />
            <div>
              <h3 className="font-semibold">Privacy, Copyright & Creator Respect</h3>
              <p className="mt-1 text-sm text-[var(--bv-muted)]">
                BoardVerse AI processes only authorized recordings and permitted links. We never bypass DRM, private video gates, or platform controls, and your extracted notes stay private to your workspace.
              </p>
            </div>
          </div>
          <div className="flex items-start gap-3">
            <Lock className="mt-1 h-6 w-6 shrink-0 text-emerald-600" />
            <div>
              <h3 className="font-semibold">Server-Side Security & Short-Lived Links</h3>
              <p className="mt-1 text-sm text-[var(--bv-muted)]">
                Every lecture upload, frame image, PDF export, and payment webhook is protected with strict ownership authorization, SSRF validation, HTML sanitization, and HMAC-signed temporary URLs.
              </p>
            </div>
          </div>
        </div>

        <h2 className="text-2xl font-bold tracking-tight">Frequently Asked Questions</h2>
        <div className="mt-6 grid gap-4 md:grid-cols-2">
          {FAQS.map((item) => (
            <div key={item.q} className="rounded-xl border border-[var(--bv-border)] bg-[var(--bv-surface)] p-5">
              <h3 className="font-semibold text-sm">{item.q}</h3>
              <p className="mt-2 text-sm text-[var(--bv-muted)]">{item.a}</p>
            </div>
          ))}
        </div>
      </section>

      {/* Footer */}
      <footer className="border-t border-[var(--bv-border)] bg-[var(--bv-surface)] py-8">
        <div className="mx-auto flex max-w-7xl flex-col items-center justify-between gap-4 px-4 text-xs text-[var(--bv-muted)] sm:flex-row sm:px-6">
          <div className="flex items-center gap-3">
            <BoardVerseLogo size={24} />
            <span>Every Lecture. Every Step. Perfectly Preserved.</span>
          </div>
          <div className="flex items-center gap-5">
            <Link href="/workspace" className="hover:text-[var(--bv-text)]">Workspace</Link>
            <Link href="/pricing" className="hover:text-[var(--bv-text)]">Pricing</Link>
            <a href="#faq" className="hover:text-[var(--bv-text)]">Terms & Privacy</a>
            <Link href="/workspace?tab=support" className="hover:text-[var(--bv-text)]">Contact Support</Link>
          </div>
        </div>
      </footer>
    </div>
  );
}
