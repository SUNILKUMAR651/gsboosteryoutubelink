"use client";

import React, { useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { ArrowRight, KeyRound, Mail, Phone, Shield } from "lucide-react";
import { BoardVerseLogo } from "@/components/BoardVerseLogo";
import { apiFetch, setAuthSession } from "@/lib/api";

export default function AuthPage() {
  const router = useRouter();
  const [authTab, setAuthTab] = useState<"email" | "otp">("email");
  const [isRegister, setIsRegister] = useState(false);

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");

  const [phone, setPhone] = useState("+91");
  const [otpSent, setOtpSent] = useState(false);
  const [otpCode, setOtpCode] = useState("");
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const handleEmailSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    setLoading(true);
    try {
      const endpoint = isRegister ? "/auth/register" : "/auth/login";
      const body = isRegister ? { email, password, full_name: fullName } : { email, password };
      const res = await apiFetch(endpoint, { method: "POST", body: JSON.stringify(body) });
      setAuthSession(res.access_token, res.refresh_token, res.user);
      router.push("/workspace");
    } catch (err: any) {
      setErrorMsg(err.message || "Authentication failed");
    } finally {
      setLoading(false);
    }
  };

  const handleRequestOtp = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    setLoading(true);
    try {
      const res = await apiFetch("/auth/otp/request", { method: "POST", body: JSON.stringify({ phone }) });
      setOtpSent(true);
      setStatusMsg(res.dev_otp_hint || "Verification code sent to your phone.");
    } catch (err: any) {
      setErrorMsg(err.message);
    } finally {
      setLoading(false);
    }
  };

  const handleVerifyOtp = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    setLoading(true);
    try {
      const res = await apiFetch("/auth/otp/verify", {
        method: "POST",
        body: JSON.stringify({ phone, otp_code: otpCode, full_name: fullName || undefined }),
      });
      setAuthSession(res.access_token, res.refresh_token, res.user);
      router.push("/workspace");
    } catch (err: any) {
      setErrorMsg(err.message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-[var(--bv-bg)] px-4 py-12">
      <div className="grid w-full max-w-4xl overflow-hidden rounded-2xl border border-[var(--bv-border)] bg-[var(--bv-surface)] shadow-lg md:grid-cols-5">
        {/* Left Brand Visual */}
        <div className="flex flex-col justify-between bg-emerald-950 p-7 text-emerald-50 md:col-span-2">
          <div>
            <Link href="/" className="inline-block">
              <div className="rounded-lg bg-white/10 p-2 backdrop-blur-sm">
                <BoardVerseLogo size={28} />
              </div>
            </Link>
            <h1 className="mt-6 text-2xl font-bold leading-snug">
              Save Hours. Preserve Every Board Step.
            </h1>
            <p className="mt-3 text-sm text-emerald-200/90">
              Extract math derivations, Hindi & English handwriting, and diagrams into verified study PDFs.
            </p>
          </div>
          <div className="mt-8 space-y-2 rounded-xl border border-emerald-800/60 bg-emerald-900/40 p-4 text-xs text-emerald-100">
            <div className="flex items-center gap-2 font-semibold">
              <Shield className="h-4 w-4 text-emerald-400" />
              20 Free Starter Credits Included
            </div>
            <p className="text-emerald-200/80">
              Start with real video uploads and board verification immediately after signing in.
            </p>
          </div>
        </div>

        {/* Right Form */}
        <div className="p-7 sm:p-9 md:col-span-3">
          <div className="mb-6 flex gap-2 rounded-xl bg-[var(--bv-surface-muted)] p-1">
            <button
              type="button"
              onClick={() => {
                setAuthTab("email");
                setErrorMsg(null);
              }}
              className={`flex flex-1 items-center justify-center gap-1.5 rounded-lg py-2 text-xs font-semibold transition ${
                authTab === "email" ? "bg-[var(--bv-surface)] shadow-sm text-emerald-700 dark:text-emerald-400" : "text-[var(--bv-muted)]"
              }`}
            >
              <Mail className="h-3.5 w-3.5" />
              Email & Password
            </button>
            <button
              type="button"
              onClick={() => {
                setAuthTab("otp");
                setErrorMsg(null);
              }}
              className={`flex flex-1 items-center justify-center gap-1.5 rounded-lg py-2 text-xs font-semibold transition ${
                authTab === "otp" ? "bg-[var(--bv-surface)] shadow-sm text-emerald-700 dark:text-emerald-400" : "text-[var(--bv-muted)]"
              }`}
            >
              <Phone className="h-3.5 w-3.5" />
              Phone OTP
            </button>
          </div>

          {errorMsg && (
            <div className="mb-4 rounded-lg border border-red-300 bg-red-50 px-3.5 py-2.5 text-xs text-red-700 dark:border-red-900 dark:bg-red-950/50 dark:text-red-300">
              {errorMsg}
            </div>
          )}
          {statusMsg && (
            <div className="mb-4 rounded-lg border border-emerald-300 bg-emerald-50 px-3.5 py-2.5 text-xs text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-300">
              {statusMsg}
            </div>
          )}

          {authTab === "email" ? (
            <form onSubmit={handleEmailSubmit} className="space-y-4">
              {isRegister && (
                <div>
                  <label className="block text-xs font-medium text-[var(--bv-muted)]">Full Name</label>
                  <input
                    type="text"
                    required
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                    placeholder="e.g. Aarav Sharma"
                    className="mt-1 w-full rounded-lg border border-[var(--bv-border)] bg-[var(--bv-bg)] px-3 py-2.5 text-sm outline-none focus:border-emerald-600"
                  />
                </div>
              )}
              <div>
                <label className="block text-xs font-medium text-[var(--bv-muted)]">Email Address</label>
                <input
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="you@example.com"
                  className="mt-1 w-full rounded-lg border border-[var(--bv-border)] bg-[var(--bv-bg)] px-3 py-2.5 text-sm outline-none focus:border-emerald-600"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-[var(--bv-muted)]">Password</label>
                <input
                  type="password"
                  required
                  minLength={8}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Minimum 8 characters"
                  className="mt-1 w-full rounded-lg border border-[var(--bv-border)] bg-[var(--bv-bg)] px-3 py-2.5 text-sm outline-none focus:border-emerald-600"
                />
              </div>
              <button
                type="submit"
                disabled={loading}
                className="flex w-full items-center justify-center gap-2 rounded-xl bg-emerald-800 py-2.5 text-sm font-semibold text-white transition hover:bg-emerald-700 disabled:opacity-60"
              >
                {loading ? "Processing..." : isRegister ? "Create Account" : "Sign In"}
                <ArrowRight className="h-4 w-4" />
              </button>
              <div className="text-center text-xs text-[var(--bv-muted)]">
                {isRegister ? "Already have an account?" : "New to BoardVerse AI?"}{" "}
                <button
                  type="button"
                  onClick={() => setIsRegister(!isRegister)}
                  className="font-semibold text-emerald-700 hover:underline dark:text-emerald-400"
                >
                  {isRegister ? "Sign in instead" : "Create a free account"}
                </button>
              </div>
            </form>
          ) : (
            <form onSubmit={otpSent ? handleVerifyOtp : handleRequestOtp} className="space-y-4">
              <div>
                <label className="block text-xs font-medium text-[var(--bv-muted)]">Mobile Number</label>
                <input
                  type="tel"
                  required
                  value={phone}
                  onChange={(e) => setPhone(e.target.value)}
                  placeholder="+91 98765 43210"
                  className="mt-1 w-full rounded-lg border border-[var(--bv-border)] bg-[var(--bv-bg)] px-3 py-2.5 text-sm outline-none focus:border-emerald-600"
                />
              </div>
              {otpSent && (
                <div>
                  <label className="block text-xs font-medium text-[var(--bv-muted)]">6-Digit OTP Code</label>
                  <div className="relative mt-1">
                    <KeyRound className="absolute left-3 top-3 h-4 w-4 text-[var(--bv-muted)]" />
                    <input
                      type="text"
                      required
                      value={otpCode}
                      onChange={(e) => setOtpCode(e.target.value)}
                      placeholder="Enter OTP"
                      className="w-full rounded-lg border border-[var(--bv-border)] bg-[var(--bv-bg)] py-2.5 pl-9 pr-3 text-sm outline-none focus:border-emerald-600"
                    />
                  </div>
                </div>
              )}
              <button
                type="submit"
                disabled={loading}
                className="flex w-full items-center justify-center gap-2 rounded-xl bg-emerald-800 py-2.5 text-sm font-semibold text-white transition hover:bg-emerald-700 disabled:opacity-60"
              >
                {loading ? "Please wait..." : otpSent ? "Verify & Continue" : "Get Verification Code"}
                <ArrowRight className="h-4 w-4" />
              </button>
            </form>
          )}
        </div>
      </div>
    </div>
  );
}
