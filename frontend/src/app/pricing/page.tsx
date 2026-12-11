"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowLeft, CheckCircle2, CreditCard, ShieldCheck } from "lucide-react";
import { BoardVerseLogo } from "@/components/BoardVerseLogo";
import { apiFetch, getAuthToken, setStoredUser } from "@/lib/api";

interface PlanItem {
  id: string;
  slug: string;
  name: string;
  description: string;
  billing_type: string;
  price_inr: number;
  credits_included: number;
  duration_days: number;
  max_video_minutes: number;
  features: string[];
  is_featured: boolean;
}

export default function PricingPage() {
  const [plans, setPlans] = useState<PlanItem[]>([]);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [busySlug, setBusySlug] = useState<string | null>(null);
  const [claimingTestCredits, setClaimingTestCredits] = useState(false);

  useEffect(() => {
    apiFetch<{ items: PlanItem[] }>("/plans")
      .then((res) => setPlans(res.items || []))
      .catch((e) => setErrorMsg(e.message));
  }, []);

  const handleClaimTestCredits = async () => {
    setErrorMsg(null);
    setStatusMsg(null);
    if (!getAuthToken()) {
      setErrorMsg("Please sign in first to add testing credits to your account.");
      return;
    }
    setClaimingTestCredits(true);
    try {
      const res = await apiFetch<{ granted: number; credit_balance: number; user: any }>("/users/me/test-credits", {
        method: "POST",
        body: JSON.stringify({}),
      });
      if (res.user) setStoredUser(res.user);
      setStatusMsg(
        `Added ${Number(res.granted || 0).toLocaleString("en-IN")} testing credits! Current balance: ${Number(res.credit_balance || 0).toLocaleString("en-IN")} credits.`
      );
    } catch (err: any) {
      setErrorMsg(err.message);
    } finally {
      setClaimingTestCredits(false);
    }
  };

  const handleCheckout = async (plan: PlanItem) => {
    setErrorMsg(null);
    setStatusMsg(null);
    if (!getAuthToken()) {
      setErrorMsg("Please sign in first to purchase credits or upgrade your plan.");
      return;
    }
    if (plan.price_inr <= 0) {
      setStatusMsg("Your account already includes starter Free credits.");
      return;
    }
    setBusySlug(plan.slug);
    try {
      const order = await apiFetch("/payments/orders", {
        method: "POST",
        body: JSON.stringify({ plan_slug: plan.slug }),
      });

      if (order.mode === "test_simulation") {
        setStatusMsg(
          `Test-mode Razorpay order created (${order.provider_order_id}) for ₹${order.amount_inr}. Configure RAZORPAY_KEY_ID / SECRET in .env for live Razorpay checkout modal.`
        );
      } else {
        setStatusMsg(`Razorpay order ${order.provider_order_id} initialized for ₹${order.amount_inr}.`);
      }
    } catch (err: any) {
      setErrorMsg(err.message);
    } finally {
      setBusySlug(null);
    }
  };

  return (
    <div className="min-h-screen bg-[var(--bv-bg)] text-[var(--bv-text)]">
      <header className="border-b border-[var(--bv-border)] bg-[var(--bv-surface)]">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-3.5">
          <Link href="/">
            <BoardVerseLogo />
          </Link>
          <div className="flex items-center gap-3">
            <Link href="/workspace" className="inline-flex items-center gap-1.5 text-sm font-medium text-emerald-700 dark:text-emerald-400">
              <ArrowLeft className="h-4 w-4" />
              Back to Workspace
            </Link>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-4 py-12">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="max-w-2xl">
            <h1 className="text-3xl font-bold tracking-tight">Plans & Processing Credits</h1>
            <p className="mt-2 text-sm text-[var(--bv-muted)]">
              Honest, duration-based credit billing with per-lecture cost guardrails and Razorpay server-side order verification.
            </p>
          </div>
          <button
            type="button"
            onClick={handleClaimTestCredits}
            disabled={claimingTestCredits}
            className="rounded-xl border border-emerald-600 bg-emerald-700 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-emerald-600 disabled:opacity-60"
          >
            {claimingTestCredits ? "Adding Credits..." : "Claim +2,000 Lakh Free Test Credits"}
          </button>
        </div>

        {statusMsg && (
          <div className="mt-6 rounded-xl border border-emerald-300 bg-emerald-50 p-4 text-sm text-emerald-900 dark:border-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-200">
            {statusMsg}
          </div>
        )}
        {errorMsg && (
          <div className="mt-6 rounded-xl border border-red-300 bg-red-50 p-4 text-sm text-red-800 dark:border-red-900 dark:bg-red-950/50 dark:text-red-300">
            {errorMsg}
          </div>
        )}

        <div className="mt-8 grid gap-5 md:grid-cols-2 lg:grid-cols-3">
          {plans.map((p) => (
            <div
              key={p.id}
              className={`flex flex-col justify-between rounded-2xl border p-6 ${
                p.is_featured
                  ? "border-emerald-600 bg-emerald-50/40 dark:bg-emerald-950/30"
                  : "border-[var(--bv-border)] bg-[var(--bv-surface)]"
              }`}
            >
              <div>
                <div className="flex items-center justify-between">
                  <h2 className="text-lg font-bold">{p.name}</h2>
                  {p.is_featured && (
                    <span className="rounded-full bg-emerald-700 px-2.5 py-0.5 text-xs font-semibold text-white">
                      Recommended
                    </span>
                  )}
                </div>
                <p className="mt-1.5 text-xs text-[var(--bv-muted)]">{p.description}</p>
                <div className="mt-4 flex items-baseline gap-1.5">
                  <span className="text-3xl font-bold">{p.price_inr === 0 ? "Free" : `₹${p.price_inr}`}</span>
                  {p.price_inr > 0 && (
                    <span className="text-xs text-[var(--bv-muted)]">
                      / {p.billing_type === "single_pdf" ? "document" : `${p.duration_days} days`}
                    </span>
                  )}
                </div>
                <div className="mt-1 text-xs font-medium text-emerald-700 dark:text-emerald-400">
                  {Number(p.credits_included || 0).toLocaleString("en-IN")} processing credits · Up to {p.max_video_minutes} min/lecture
                </div>
                <ul className="mt-5 space-y-2.5 text-sm">
                  {p.features.map((feat, i) => (
                    <li key={i} className="flex items-start gap-2">
                      <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
                      <span className="text-xs">{feat}</span>
                    </li>
                  ))}
                </ul>
              </div>

              <button
                onClick={() => handleCheckout(p)}
                disabled={busySlug === p.slug}
                className="mt-6 flex w-full items-center justify-center gap-2 rounded-xl bg-emerald-800 py-2.5 text-sm font-semibold text-white transition hover:bg-emerald-700 disabled:opacity-60"
              >
                <CreditCard className="h-4 w-4" />
                {busySlug === p.slug ? "Creating Order..." : p.price_inr === 0 ? "Included by Default" : `Pay ₹${p.price_inr}`}
              </button>
            </div>
          ))}
        </div>

        <div className="mt-10 flex items-center gap-3 rounded-xl border border-[var(--bv-border)] bg-[var(--bv-surface)] p-4 text-xs text-[var(--bv-muted)]">
          <ShieldCheck className="h-5 w-5 shrink-0 text-emerald-600" />
          <span>
            Payments are verified server-side using HMAC-SHA256 signatures and idempotent Razorpay webhooks. Test mode is active during local development.
          </span>
        </div>
      </main>
    </div>
  );
}
