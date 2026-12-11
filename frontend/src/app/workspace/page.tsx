"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  AlertTriangle,
  BookOpen,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Clock,
  CreditCard,
  Download,
  FileText,
  Folder,
  FolderKanban,
  HelpCircle,
  History,
  LayoutDashboard,
  Link2,
  Loader2,
  LogOut,
  Moon,
  PanelRightClose,
  PanelRightOpen,
  Plus,
  RefreshCw,
  Search,
  Settings,
  Share2,
  Sparkles,
  Star,
  Sun,
  Trash2,
  Upload,
  XCircle,
  Youtube,
} from "lucide-react";
import { BoardVerseLogo } from "@/components/BoardVerseLogo";
import { useTheme } from "@/components/ThemeProvider";
import {
  apiFetch,
  AUTH_EXPIRED_EVENT,
  buildApiUrl,
  clearAuthSession,
  getAuthToken,
  getStoredUser,
  HttpStatusError,
  setStoredUser,
  uploadLectureFiles,
  UploadProgressState,
} from "@/lib/api";

const EXTRACTION_MODES = [
  {
    id: "board_exact",
    badge: "Default",
    title: "Mode A · Board Exact",
    desc: "Preserves only visible board writing, every math step, symbol, language, and sequence.",
  },
  {
    id: "smart_board_notes",
    badge: "Formatted",
    title: "Mode B · Smart Board Notes",
    desc: "Enhances headings, math spacing, and tables without dropping or inventing content.",
  },
  {
    id: "complete_lecture",
    badge: "Board + Audio",
    title: "Mode C · Complete Lecture",
    desc: "Combines visible board blocks with clearly labeled spoken audio transcription.",
  },
  {
    id: "original_snapshots",
    badge: "Visual",
    title: "Mode D · Original Snapshots",
    desc: "Deduplicated chronological board captures with timestamps and optional hybrid text.",
  },
] as const;

const PIPELINE_STAGES = [
  "validating",
  "preparing",
  "detecting_board",
  "extracting_frames",
  "recognizing_content",
  "reconstructing_math",
  "extracting_diagrams",
  "verifying_content",
  "organizing_notes",
  "generating_pdf",
];

const TERMINAL_JOB_STATUSES = ["completed", "failed", "cancelled", "paused_credit_limit"];

function inferUrlSourceType(rawUrl: string): string {
  const lower = rawUrl.toLowerCase();
  if (lower.includes("list=") && !lower.includes("v=")) return "youtube_playlist";
  if (lower.includes("/shorts/")) return "youtube_shorts";
  if (lower.includes("youtu.be") || lower.includes("youtube.com")) return "youtube_video";
  return "cloud_url";
}

type SidebarView =
  | "new"
  | "dashboard"
  | "notes"
  | "recent"
  | "projects"
  | "folders"
  | "favorites"
  | "uploads"
  | "shared"
  | "downloads"
  | "trash"
  | "settings"
  | "support";

export default function WorkspacePage() {
  const router = useRouter();
  const { theme, toggleTheme } = useTheme();

  const [user, setUser] = useState<any>(null);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [rightPanelOpen, setRightPanelOpen] = useState(true);
  const [sidebarView, setSidebarView] = useState<SidebarView>("new");
  const [searchQuery, setSearchQuery] = useState("");

  // Workspace collections
  const [lectures, setLectures] = useState<any[]>([]);
  const [projects, setProjects] = useState<any[]>([]);
  const [folders, setFolders] = useState<any[]>([]);
  const [usage, setUsage] = useState<any>(null);
  const [newProjectName, setNewProjectName] = useState("");
  const [newFolderName, setNewFolderName] = useState("");

  // Mode dropdown
  const [modeMenuOpen, setModeMenuOpen] = useState(false);
  const [extractionMode, setExtractionMode] = useState<string>("board_exact");

  // Input source state
  const [inputTab, setInputTab] = useState<"upload" | "youtube">("upload");
  const [urlInput, setUrlInput] = useState("");
  const [validatedMeta, setValidatedMeta] = useState<any>(null);
  const [validatingUrl, setValidatingUrl] = useState(false);

  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [uploadedSources, setUploadedSources] = useState<any[]>([]);
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState<UploadProgressState | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const [title, setTitle] = useState("");
  const [subject, setSubject] = useState("Mathematics");
  const [chapterName, setChapterName] = useState("");
  const [language, setLanguage] = useState("auto");
  const [pdfTemplate, setPdfTemplate] = useState("academic_notes");
  const [qualityProfile, setQualityProfile] = useState("balanced");
  const [hybridSnapshots, setHybridSnapshots] = useState(false);
  const [permissionConfirmed, setPermissionConfirmed] = useState(true);

  // Active processing job & live SSE telemetry
  const [activeJob, setActiveJob] = useState<any>(null);
  const [selectedLecture, setSelectedLecture] = useState<any>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [claimingCredits, setClaimingCredits] = useState(false);

  // Support ticket state
  const [ticketSubject, setTicketSubject] = useState("");
  const [ticketDesc, setTicketDesc] = useState("");

  const loadWorkspaceData = useCallback(async () => {
    if (!getAuthToken()) return;
    try {
      const [me, lecRes, projRes, fldRes, usgRes] = await Promise.all([
        apiFetch("/users/me"),
        apiFetch(`/lectures${searchQuery ? `?q=${encodeURIComponent(searchQuery)}` : ""}`),
        apiFetch("/projects"),
        apiFetch("/folders"),
        apiFetch("/users/me/usage"),
      ]);
      setUser(me);
      setStoredUser(me);
      setLectures(lecRes.items || []);
      setProjects(projRes.items || []);
      setFolders(fldRes.items || []);
      setUsage(usgRes);
    } catch (err) {
      if (err instanceof HttpStatusError && err.status === 401) {
        setUser(null);
        setErrorMessage(err.message);
      }
    }
  }, [searchQuery]);

  useEffect(() => {
    const cached = getStoredUser();
    if (cached && getAuthToken()) setUser(cached);
    loadWorkspaceData();

    const onExpired = () => {
      setUser(null);
      setErrorMessage("Your session has expired. Please sign in again.");
    };
    window.addEventListener(AUTH_EXPIRED_EVENT, onExpired);
    return () => window.removeEventListener(AUTH_EXPIRED_EVENT, onExpired);
  }, [loadWorkspaceData]);

  // Connect real-time SSE stream whenever activeJob is in flight (with polling fallback)
  useEffect(() => {
    if (!activeJob?.job_id) return;
    if (TERMINAL_JOB_STATUSES.includes(activeJob.status)) return;

    const controller = new AbortController();
    const token = getAuthToken();
    let active = true;

    const pollTimer = window.setInterval(async () => {
      if (!active) return;
      try {
        const latest = await apiFetch(`/jobs/${activeJob.job_id}`);
        if (!active) return;
        setActiveJob(latest);
        if (latest.status === "completed") {
          loadWorkspaceData();
        }
      } catch {
        // ignore transient poll failure
      }
    }, 3000);

    (async () => {
      try {
        const resp = await fetch(buildApiUrl(`/jobs/${activeJob.job_id}/events`), {
          headers: token ? { Authorization: `Bearer ${token}` } : {},
          signal: controller.signal,
        });
        if (!resp.body) return;
        const reader = resp.body.getReader();
        const decoder = new TextDecoder();
        let buf = "";
        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buf += decoder.decode(value, { stream: true });
          const lines = buf.split("\n");
          buf = lines.pop() || "";
          for (const ln of lines) {
            if (ln.startsWith("data: ")) {
              try {
                const evt = JSON.parse(ln.slice(6));
                setActiveJob(evt);
                if (evt.status === "completed") {
                  loadWorkspaceData();
                }
              } catch {
                // ignore malformed line
              }
            }
          }
        }
      } catch {
        // SSE closed or aborted; polling fallback remains active until terminal status
      }
    })();

    return () => {
      active = false;
      window.clearInterval(pollTimer);
      controller.abort();
    };
  }, [activeJob?.job_id, activeJob?.status, loadWorkspaceData]);

  const validateAndLoadUrl = async (targetUrl: string) => {
    const clean = targetUrl.trim();
    if (!clean) return;
    setErrorMessage(null);
    setValidatingUrl(true);
    try {
      const sourceType = inferUrlSourceType(clean);
      const res = await apiFetch("/lectures/validate", {
        method: "POST",
        body: JSON.stringify({ source_type: sourceType, url: clean }),
      });
      setValidatedMeta(res);
      if (!title || res.source_type !== "youtube_playlist") setTitle(res.title);
    } catch (err: any) {
      setErrorMessage(err.message);
    } finally {
      setValidatingUrl(false);
    }
  };

  const handleValidateUrl = async () => {
    await validateAndLoadUrl(urlInput);
  };

  const handleUploadFiles = async (files: FileList | File[]) => {
    if (!getAuthToken()) {
      router.push("/auth");
      return;
    }
    const arr = Array.from(files);
    if (arr.length === 0) return;
    if (!permissionConfirmed) {
      setErrorMessage("Please confirm that you have permission to process this lecture content.");
      return;
    }
    const invalidFile = arr.find((f) => !/\.(mp4|mkv|webm|mov)$/i.test(f.name) || f.size <= 0);
    if (invalidFile) {
      setErrorMessage(`Unsupported or empty file '${invalidFile.name}'. Allowed formats: MP4, MKV, WebM, MOV.`);
      return;
    }

    setSelectedFiles(arr);
    setErrorMessage(null);
    setStatusMessage(null);
    setUploading(true);
    setUploadProgress(null);
    try {
      const res = await uploadLectureFiles(arr, permissionConfirmed, (progress) => {
        setUploadProgress(progress);
      });
      setUploadedSources(res.sources || []);
      if (res.sources?.[0] && !title) {
        setTitle(res.sources[0].title);
      }
      setStatusMessage(`Uploaded ${res.sources?.length || 0} authorized lecture file(s).`);
    } catch (err: any) {
      setErrorMessage(err.message || "Failed to upload lecture video.");
    } finally {
      setUploading(false);
      setUploadProgress(null);
    }
  };

  const handleGenerateNotes = async () => {
    if (!getAuthToken()) {
      router.push("/auth");
      return;
    }
    setErrorMessage(null);
    setStatusMessage(null);
    if (!permissionConfirmed) {
      setErrorMessage("Please confirm that you have permission to process this lecture content.");
      return;
    }

    setSubmitting(true);
    try {
      const sourcePayload =
        inputTab === "upload" && uploadedSources.length > 0
          ? {
              source_id: uploadedSources[0].source_id,
              source_type: "local_upload",
            }
          : {
              source_type: validatedMeta?.source_type || inferUrlSourceType(urlInput.trim()),
              source_url: urlInput.trim(),
            };

      const lec = await apiFetch("/lectures", {
        method: "POST",
        body: JSON.stringify({
          ...sourcePayload,
          title: title.trim() || "Untitled Lecture",
          subject,
          chapter_name: chapterName || undefined,
          extraction_mode: extractionMode,
          language,
          pdf_template: pdfTemplate,
          quality_profile: qualityProfile,
          permission_confirmed: permissionConfirmed,
        }),
      });
      setSelectedLecture(lec);

      const job = await apiFetch(`/lectures/${lec.id}/process`, {
        method: "POST",
        body: JSON.stringify({
          extraction_mode: extractionMode,
          language,
          quality_profile: qualityProfile,
          pdf_template: pdfTemplate,
          hybrid_snapshots: hybridSnapshots,
        }),
      });
      const initialStatus = await apiFetch(`/jobs/${job.job_id}`);
      setActiveJob(initialStatus);
      await loadWorkspaceData();
    } catch (err: any) {
      setErrorMessage(err.message);
    } finally {
      setSubmitting(false);
    }
  };

  const handleCancelJob = async () => {
    if (!activeJob?.job_id) return;
    await apiFetch(`/jobs/${activeJob.job_id}/cancel`, { method: "POST" });
    const updated = await apiFetch(`/jobs/${activeJob.job_id}`);
    setActiveJob(updated);
  };

  const handleRetryJob = async () => {
    if (!activeJob?.job_id) return;
    await apiFetch(`/jobs/${activeJob.job_id}/retry`, { method: "POST" });
    const updated = await apiFetch(`/jobs/${activeJob.job_id}`);
    setActiveJob(updated);
  };

  const handleClaimTestCredits = async (retryPausedJob = false) => {
    if (!getAuthToken()) {
      router.push("/auth");
      return;
    }
    setClaimingCredits(true);
    setErrorMessage(null);
    setStatusMessage(null);
    try {
      const res = await apiFetch<{ granted: number; credit_balance: number; user: any }>("/users/me/test-credits", {
        method: "POST",
        body: JSON.stringify({}),
      });
      if (res.user) {
        setUser(res.user);
        setStoredUser(res.user);
      }
      setStatusMessage(
        `Added ${Number(res.granted || 0).toLocaleString("en-IN")} testing credits. Available: ${Number(res.credit_balance || 0).toLocaleString("en-IN")}.`
      );
      await loadWorkspaceData();
      if (retryPausedJob && activeJob?.job_id && activeJob?.status === "paused_credit_limit") {
        await apiFetch(`/jobs/${activeJob.job_id}/retry`, { method: "POST" });
        const updated = await apiFetch(`/jobs/${activeJob.job_id}`);
        setActiveJob(updated);
      }
    } catch (err: any) {
      setErrorMessage(err.message || "Could not add testing credits.");
    } finally {
      setClaimingCredits(false);
    }
  };

  const toggleFavorite = async (lec: any) => {
    await apiFetch(`/lectures/${lec.id}?is_favorite=${!lec.is_favorite}`, { method: "PATCH" });
    await loadWorkspaceData();
  };

  const moveToTrash = async (lec: any) => {
    await apiFetch(`/lectures/${lec.id}?is_trashed=true`, { method: "PATCH" });
    await loadWorkspaceData();
  };

  const createProject = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newProjectName.trim()) return;
    await apiFetch("/projects", { method: "POST", body: JSON.stringify({ name: newProjectName, subject }) });
    setNewProjectName("");
    await loadWorkspaceData();
  };

  const createFolder = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newFolderName.trim()) return;
    await apiFetch("/folders", { method: "POST", body: JSON.stringify({ name: newFolderName }) });
    setNewFolderName("");
    await loadWorkspaceData();
  };

  const submitSupportTicket = async (e: React.FormEvent) => {
    e.preventDefault();
    await apiFetch("/support/tickets", {
      method: "POST",
      body: JSON.stringify({ subject: ticketSubject, description: ticketDesc }),
    });
    setTicketSubject("");
    setTicketDesc("");
    setStatusMessage("Support ticket submitted.");
  };

  const currentModeObj = EXTRACTION_MODES.find((m) => m.id === extractionMode) || EXTRACTION_MODES[0];

  const filteredLectures = lectures.filter((l) => {
    if (sidebarView === "favorites") return l.is_favorite;
    return true;
  });

  return (
    <div className="flex h-screen overflow-hidden bg-[var(--bv-bg)] text-[var(--bv-text)]">
      {/* LEFT SIDEBAR */}
      <aside
        className={`flex shrink-0 flex-col border-r border-[var(--bv-border)] bg-[var(--bv-surface)] transition-all duration-200 ${
          sidebarCollapsed ? "w-16" : "w-64"
        }`}
      >
        <div className="flex items-center justify-between border-b border-[var(--bv-border)] px-3.5 py-3">
          {!sidebarCollapsed && (
            <Link href="/">
              <BoardVerseLogo size={26} />
            </Link>
          )}
          <button
            onClick={() => setSidebarCollapsed(!sidebarCollapsed)}
            className="rounded-lg p-1.5 text-[var(--bv-muted)] hover:bg-[var(--bv-surface-muted)]"
            title={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}
          >
            {sidebarCollapsed ? <ChevronRight className="h-4 w-4" /> : <ChevronLeft className="h-4 w-4" />}
          </button>
        </div>

        <div className="p-2.5 space-y-2">
          <button
            onClick={() => {
              setSidebarView("new");
              setActiveJob(null);
            }}
            className="flex w-full items-center justify-center gap-2 rounded-xl bg-emerald-800 px-3 py-2 text-xs font-semibold text-white hover:bg-emerald-700"
          >
            <Plus className="h-4 w-4 shrink-0" />
            {!sidebarCollapsed && <span>New Lecture</span>}
          </button>

          {!sidebarCollapsed && (
            <div className="relative">
              <Search className="absolute left-2.5 top-2.5 h-3.5 w-3.5 text-[var(--bv-muted)]" />
              <input
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search lectures..."
                className="w-full rounded-lg border border-[var(--bv-border)] bg-[var(--bv-bg)] py-1.5 pl-8 pr-2.5 text-xs outline-none focus:border-emerald-600"
              />
            </div>
          )}
        </div>

        <nav className="flex-1 space-y-0.5 overflow-y-auto px-2 py-1 text-xs">
          {[
            { id: "dashboard", label: "Dashboard", icon: LayoutDashboard },
            { id: "notes", label: "My Notes", icon: FileText },
            { id: "recent", label: "Recent Lectures", icon: Clock },
            { id: "projects", label: "Projects", icon: FolderKanban },
            { id: "folders", label: "Subject Folders", icon: Folder },
            { id: "favorites", label: "Favorites", icon: Star },
            { id: "uploads", label: "Upload History", icon: History },
            { id: "shared", label: "Shared Documents", icon: Share2 },
            { id: "downloads", label: "Downloads", icon: Download },
            { id: "trash", label: "Trash", icon: Trash2 },
          ].map((nav) => (
            <button
              key={nav.id}
              onClick={() => setSidebarView(nav.id as SidebarView)}
              className={`flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left transition ${
                sidebarView === nav.id
                  ? "bg-emerald-50 font-semibold text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300"
                  : "text-[var(--bv-muted)] hover:bg-[var(--bv-surface-muted)] hover:text-[var(--bv-text)]"
              }`}
            >
              <nav.icon className="h-4 w-4 shrink-0" />
              {!sidebarCollapsed && <span className="truncate">{nav.label}</span>}
            </button>
          ))}
        </nav>

        <div className="border-t border-[var(--bv-border)] p-2 space-y-1 text-xs">
          <Link
            href="/pricing"
            className="flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[var(--bv-muted)] hover:bg-[var(--bv-surface-muted)]"
          >
            <CreditCard className="h-4 w-4 shrink-0 text-emerald-600" />
            {!sidebarCollapsed && <span>Subscription</span>}
          </Link>
          <button
            onClick={() => setSidebarView("settings")}
            className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-[var(--bv-muted)] hover:bg-[var(--bv-surface-muted)]"
          >
            <Settings className="h-4 w-4 shrink-0" />
            {!sidebarCollapsed && <span>Settings</span>}
          </button>
          <button
            onClick={() => setSidebarView("support")}
            className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-[var(--bv-muted)] hover:bg-[var(--bv-surface-muted)]"
          >
            <HelpCircle className="h-4 w-4 shrink-0" />
            {!sidebarCollapsed && <span>Help & Support</span>}
          </button>

          {!sidebarCollapsed && (
            <div className="mt-2 rounded-xl border border-[var(--bv-border)] bg-[var(--bv-bg)] p-2.5">
              {user ? (
                <div className="flex items-center justify-between gap-2">
                  <div className="min-w-0">
                    <div className="truncate font-semibold">{user.profile?.full_name || user.email || user.phone}</div>
                    <div className="text-[11px] text-emerald-700 dark:text-emerald-400">
                      {Number(user.credit_balance ?? 0).toLocaleString("en-IN")} credits
                    </div>
                    <button
                      type="button"
                      disabled={claimingCredits}
                      onClick={() => handleClaimTestCredits(false)}
                      className="mt-1 inline-flex items-center gap-1 rounded border border-emerald-300 bg-emerald-50 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-800 hover:bg-emerald-100 disabled:opacity-50 dark:border-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300"
                    >
                      {claimingCredits ? "Adding..." : "+2,000 Lakh Test Credits"}
                    </button>
                  </div>
                  <button
                    onClick={() => {
                      clearAuthSession();
                      setUser(null);
                    }}
                    title="Sign out"
                    className="rounded p-1 text-[var(--bv-muted)] hover:text-red-600"
                  >
                    <LogOut className="h-3.5 w-3.5" />
                  </button>
                </div>
              ) : (
                <Link href="/auth" className="block text-center font-semibold text-emerald-700 hover:underline dark:text-emerald-400">
                  Sign in / Register
                </Link>
              )}
            </div>
          )}
        </div>
      </aside>

      {/* MAIN WORKSPACE */}
      <div className="flex flex-1 flex-col overflow-hidden">
        {/* Top Bar */}
        <header className="flex items-center justify-between border-b border-[var(--bv-border)] bg-[var(--bv-surface)] px-5 py-2.5">
          {/* Extraction Mode Dropdown */}
          <div className="relative">
            <button
              onClick={() => setModeMenuOpen(!modeMenuOpen)}
              className="inline-flex items-center gap-2 rounded-xl border border-[var(--bv-border)] bg-[var(--bv-bg)] px-3 py-1.5 text-xs font-semibold hover:border-emerald-600"
            >
              <Sparkles className="h-3.5 w-3.5 text-emerald-600" />
              <span>{currentModeObj.title}</span>
              <ChevronDown className="h-3.5 w-3.5 text-[var(--bv-muted)]" />
            </button>

            {modeMenuOpen && (
              <div className="absolute left-0 top-11 z-50 w-80 rounded-2xl border border-[var(--bv-border)] bg-[var(--bv-surface)] p-2 shadow-xl">
                {EXTRACTION_MODES.map((m) => (
                  <button
                    key={m.id}
                    onClick={() => {
                      setExtractionMode(m.id);
                      setModeMenuOpen(false);
                    }}
                    className={`flex w-full items-start justify-between gap-2 rounded-xl p-2.5 text-left transition ${
                      extractionMode === m.id ? "bg-emerald-50 dark:bg-emerald-950/60" : "hover:bg-[var(--bv-surface-muted)]"
                    }`}
                  >
                    <div>
                      <div className="flex items-center gap-2 text-xs font-semibold">
                        <span>{m.title}</span>
                        <span className="rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] text-emerald-800 dark:bg-emerald-900 dark:text-emerald-300">
                          {m.badge}
                        </span>
                      </div>
                      <p className="mt-0.5 text-[11px] text-[var(--bv-muted)]">{m.desc}</p>
                    </div>
                    {extractionMode === m.id && <Check className="mt-1 h-4 w-4 shrink-0 text-emerald-600" />}
                  </button>
                ))}
              </div>
            )}
          </div>

          <div className="flex items-center gap-2.5">
            {user?.role && ["admin", "super_admin"].includes(user.role) && (
              <Link href="/admin" className="rounded-lg border border-emerald-600/40 px-2.5 py-1 text-xs font-semibold text-emerald-700 dark:text-emerald-400">
                Admin
              </Link>
            )}
            <button
              onClick={toggleTheme}
              className="rounded-lg border border-[var(--bv-border)] p-1.5 text-[var(--bv-muted)] hover:bg-[var(--bv-surface-muted)]"
              title="Toggle theme"
            >
              {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
            </button>
            <button
              onClick={() => setRightPanelOpen(!rightPanelOpen)}
              className="rounded-lg border border-[var(--bv-border)] p-1.5 text-[var(--bv-muted)] hover:bg-[var(--bv-surface-muted)]"
              title="Toggle context panel"
            >
              {rightPanelOpen ? <PanelRightClose className="h-4 w-4" /> : <PanelRightOpen className="h-4 w-4" />}
            </button>
            {!user && (
              <Link href="/auth" className="rounded-lg bg-emerald-800 px-3.5 py-1.5 text-xs font-semibold text-white">
                Sign in
              </Link>
            )}
          </div>
        </header>

        {/* Scrollable Workspace Content */}
        <main className="flex-1 overflow-y-auto p-6">
          <div className="mx-auto max-w-4xl space-y-6">
            {errorMessage && (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-300 bg-red-50 px-4 py-3 text-xs text-red-800 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
                <div className="flex items-center gap-2">
                  <XCircle className="h-4 w-4 shrink-0" />
                  <span>{errorMessage}</span>
                </div>
                {(!user || /sign in|session|authentication/i.test(errorMessage)) && (
                  <Link
                    href="/auth"
                    className="rounded-lg bg-emerald-800 px-3 py-1 text-[11px] font-semibold text-white hover:bg-emerald-700"
                  >
                    Sign in
                  </Link>
                )}
              </div>
            )}
            {statusMessage && (
              <div className="flex items-center gap-2 rounded-xl border border-emerald-300 bg-emerald-50 px-4 py-3 text-xs text-emerald-900 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-200">
                <CheckCircle2 className="h-4 w-4 shrink-0" />
                <span>{statusMessage}</span>
              </div>
            )}

            {/* NEW LECTURE / PROCESSING WORKSPACE */}
            {sidebarView === "new" && (
              <>
                <div className="rounded-2xl border border-[var(--bv-border)] bg-[var(--bv-surface)] p-6 shadow-sm">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div>
                      <h1 className="text-xl font-bold tracking-tight">Visual Lecture Board Extraction</h1>
                      <p className="text-xs text-[var(--bv-muted)]">
                        Upload an authorized recording or inspect a YouTube / cloud lecture URL.
                      </p>
                    </div>
                    <div className="flex rounded-xl bg-[var(--bv-surface-muted)] p-1 text-xs font-semibold">
                      <button
                        onClick={() => setInputTab("upload")}
                        className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 ${
                          inputTab === "upload" ? "bg-[var(--bv-surface)] text-emerald-700 shadow-sm dark:text-emerald-400" : "text-[var(--bv-muted)]"
                        }`}
                      >
                        <Upload className="h-3.5 w-3.5" />
                        Video Upload
                      </button>
                      <button
                        onClick={() => setInputTab("youtube")}
                        className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 ${
                          inputTab === "youtube" ? "bg-[var(--bv-surface)] text-emerald-700 shadow-sm dark:text-emerald-400" : "text-[var(--bv-muted)]"
                        }`}
                      >
                        <Youtube className="h-3.5 w-3.5" />
                        YouTube / Cloud URL
                      </button>
                    </div>
                  </div>

                  {inputTab === "upload" ? (
                    <div className="mt-5">
                      <div
                        onDragOver={(e) => e.preventDefault()}
                        onDrop={(e) => {
                          e.preventDefault();
                          if (e.dataTransfer.files?.length) handleUploadFiles(e.dataTransfer.files);
                        }}
                        onClick={() => fileInputRef.current?.click()}
                        className="cursor-pointer rounded-xl border-2 border-dashed border-emerald-600/35 bg-[var(--bv-bg)] p-7 text-center transition hover:border-emerald-600"
                      >
                        <input
                          ref={fileInputRef}
                          type="file"
                          multiple
                          accept=".mp4,.mkv,.webm,.mov,video/*"
                          className="hidden"
                          onChange={(e) => {
                            if (e.target.files) handleUploadFiles(e.target.files);
                            e.target.value = "";
                          }}
                        />
                        <Upload className="mx-auto h-7 w-7 text-emerald-600" />
                        <div className="mt-2 text-sm font-semibold">
                          {uploading
                            ? uploadProgress?.message || "Inspecting & Uploading via FFprobe..."
                            : "Drop MP4, MKV, WebM, or MOV lecture videos here"}
                        </div>
                        {uploading && uploadProgress && (
                          <div className="mx-auto mt-3 max-w-md">
                            <div className="h-2 w-full overflow-hidden rounded-full bg-[var(--bv-surface-muted)]">
                              <div
                                className="h-full rounded-full bg-emerald-600 transition-all duration-200"
                                style={{ width: `${uploadProgress.percent}%` }}
                              />
                            </div>
                          </div>
                        )}
                        <p className="mt-1 text-xs text-[var(--bv-muted)]">
                          Supports classroom recordings, smart boards, tablet handwriting, and multi-hour chunked uploads.
                        </p>
                      </div>

                      {uploadedSources.length > 0 && (
                        <div className="mt-3 space-y-2">
                          {uploadedSources.map((src) => (
                            <div
                              key={src.source_id}
                              className="flex items-center justify-between rounded-xl border border-emerald-200 bg-emerald-50/50 px-4 py-2.5 text-xs dark:border-emerald-900 dark:bg-emerald-950/30"
                            >
                              <div>
                                <div className="font-semibold">{src.original_filename}</div>
                                <div className="text-[var(--bv-muted)]">
                                  {src.width}×{src.height} · {src.duration_seconds.toFixed(1)}s · {src.fps} fps
                                </div>
                              </div>
                              <span className="rounded-full bg-emerald-700 px-2.5 py-0.5 text-[11px] font-semibold text-white">
                                Ready (~{src.estimated_credits} cr)
                              </span>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  ) : (
                    <div className="mt-5 space-y-3">
                      <div className="flex gap-2">
                        <div className="relative flex-1">
                          <Link2 className="absolute left-3 top-3 h-4 w-4 text-[var(--bv-muted)]" />
                          <input
                            value={urlInput}
                            onChange={(e) => setUrlInput(e.target.value)}
                            placeholder="https://www.youtube.com/watch?v=... or Shorts / Playlist / Cloud URL"
                            className="w-full rounded-xl border border-[var(--bv-border)] bg-[var(--bv-bg)] py-2.5 pl-9 pr-3 text-sm outline-none focus:border-emerald-600"
                          />
                        </div>
                        <button
                          type="button"
                          onClick={handleValidateUrl}
                          disabled={validatingUrl}
                          className="rounded-xl border border-emerald-700 px-4 text-xs font-semibold text-emerald-800 hover:bg-emerald-800 hover:text-white dark:text-emerald-300"
                        >
                          {validatingUrl ? "Checking..." : "Validate URL"}
                        </button>
                      </div>

                      {validatedMeta && (
                        <div className="flex flex-col gap-3 rounded-xl border border-[var(--bv-border)] bg-[var(--bv-bg)] p-4 sm:flex-row">
                          {validatedMeta.thumbnail_url && (
                            <img
                              src={validatedMeta.thumbnail_url}
                              alt={validatedMeta.title}
                              className="h-24 w-40 rounded-lg object-cover"
                            />
                          )}
                          <div className="flex-1 text-xs space-y-1">
                            <div className="font-semibold text-sm">{validatedMeta.title}</div>
                            <div className="text-[var(--bv-muted)]">
                              {validatedMeta.channel_name || "Channel"} · {validatedMeta.duration_seconds}s · Est. {validatedMeta.estimated_credits} credits
                            </div>
                            {validatedMeta.warnings?.map((w: string, idx: number) => (
                              <div key={idx} className="flex items-start gap-1.5 text-amber-700 dark:text-amber-400">
                                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                                <span>{w}</span>
                              </div>
                            ))}
                            {validatedMeta.playlist_items?.length > 0 && (
                              <div className="mt-2 space-y-1.5 border-t border-[var(--bv-border)] pt-2">
                                <div className="font-semibold text-[11px] text-[var(--bv-text)]">
                                  Select a lecture from this playlist:
                                </div>
                                <div className="max-h-40 space-y-1 overflow-y-auto">
                                  {validatedMeta.playlist_items.map((item: any) => (
                                    <button
                                      key={item.video_id}
                                      type="button"
                                      onClick={() => {
                                        const watchUrl = `https://www.youtube.com/watch?v=${item.video_id}`;
                                        setUrlInput(watchUrl);
                                        setTitle(item.title);
                                        validateAndLoadUrl(watchUrl);
                                      }}
                                      className="flex w-full items-center justify-between rounded-lg border border-[var(--bv-border)] bg-[var(--bv-surface)] px-2.5 py-1.5 text-left text-[11px] hover:border-emerald-600"
                                    >
                                      <span className="truncate font-medium">{item.title}</span>
                                      <span className="ml-2 shrink-0 text-emerald-700 dark:text-emerald-400">Select</span>
                                    </button>
                                  ))}
                                </div>
                              </div>
                            )}
                          </div>
                        </div>
                      )}
                    </div>
                  )}

                  {/* Lecture Options Grid */}
                  <div className="mt-6 grid gap-3.5 sm:grid-cols-2 lg:grid-cols-3">
                    <div>
                      <label className="text-[11px] font-medium text-[var(--bv-muted)]">Lecture Title</label>
                      <input
                        value={title}
                        onChange={(e) => setTitle(e.target.value)}
                        placeholder="e.g. Quadratic Equations Lecture 4"
                        className="mt-1 w-full rounded-lg border border-[var(--bv-border)] bg-[var(--bv-bg)] px-3 py-2 text-xs outline-none focus:border-emerald-600"
                      />
                    </div>
                    <div>
                      <label className="text-[11px] font-medium text-[var(--bv-muted)]">Subject</label>
                      <select
                        value={subject}
                        onChange={(e) => setSubject(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-[var(--bv-border)] bg-[var(--bv-bg)] px-3 py-2 text-xs"
                      >
                        {["Mathematics", "Physics", "Chemistry", "Computer Science", "Biology", "General"].map((s) => (
                          <option key={s} value={s}>{s}</option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <label className="text-[11px] font-medium text-[var(--bv-muted)]">Board Language</label>
                      <select
                        value={language}
                        onChange={(e) => setLanguage(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-[var(--bv-border)] bg-[var(--bv-bg)] px-3 py-2 text-xs"
                      >
                        <option value="auto">Auto Detect (Hindi / English / Mixed)</option>
                        <option value="en">English</option>
                        <option value="hi">Hindi (हिन्दी)</option>
                        <option value="hi-en">Hinglish (Hindi + English)</option>
                        <option value="sa">Sanskrit (संस्कृतम्)</option>
                      </select>
                    </div>
                    <div>
                      <label className="text-[11px] font-medium text-[var(--bv-muted)]">PDF Template</label>
                      <select
                        value={pdfTemplate}
                        onChange={(e) => setPdfTemplate(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-[var(--bv-border)] bg-[var(--bv-bg)] px-3 py-2 text-xs"
                      >
                        <option value="academic_notes">Academic Study Notes</option>
                        <option value="math_focused">Mathematics Focused</option>
                        <option value="single_column">Single-Column Clean</option>
                        <option value="two_column">Two-Column Revision</option>
                        <option value="compact_revision">Compact Revision</option>
                        <option value="original_snapshot">Original Board Snapshots</option>
                        <option value="hybrid_verification">Hybrid Source Verification</option>
                      </select>
                    </div>
                    <div>
                      <label className="text-[11px] font-medium text-[var(--bv-muted)]">Processing Quality</label>
                      <select
                        value={qualityProfile}
                        onChange={(e) => setQualityProfile(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-[var(--bv-border)] bg-[var(--bv-bg)] px-3 py-2 text-xs"
                      >
                        <option value="fast">Fast (0.75x credits)</option>
                        <option value="balanced">Balanced (1.0x credits)</option>
                        <option value="high_precision">High Precision (1.5x credits)</option>
                      </select>
                    </div>
                    <div className="flex items-end pb-1">
                      <label className="inline-flex items-center gap-2 text-xs cursor-pointer">
                        <input
                          type="checkbox"
                          checked={hybridSnapshots}
                          onChange={(e) => setHybridSnapshots(e.target.checked)}
                          className="rounded border-emerald-600 text-emerald-700"
                        />
                        <span>Include hybrid board snapshots</span>
                      </label>
                    </div>
                  </div>

                  <div className="mt-5 flex flex-wrap items-center justify-between gap-4 border-t border-[var(--bv-border)] pt-4">
                    <label className="inline-flex items-center gap-2 text-xs text-[var(--bv-muted)] cursor-pointer">
                      <input
                        type="checkbox"
                        checked={permissionConfirmed}
                        onChange={(e) => setPermissionConfirmed(e.target.checked)}
                      />
                      <span>I confirm I own or have authorized permission to process this lecture.</span>
                    </label>
                    <button
                      type="button"
                      disabled={submitting || (inputTab === "upload" ? uploadedSources.length === 0 : !urlInput.trim())}
                      onClick={handleGenerateNotes}
                      className="inline-flex items-center gap-2 rounded-xl bg-emerald-800 px-5 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-emerald-700 disabled:opacity-50"
                    >
                      {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />}
                      Generate Notes
                    </button>
                  </div>
                </div>

                {/* REAL-TIME PROCESSING MONITOR */}
                {activeJob && (
                  <div className="rounded-2xl border border-[var(--bv-border)] bg-[var(--bv-surface)] p-6 shadow-sm">
                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <div>
                        <div className="flex items-center gap-2">
                          <h2 className="text-base font-bold">Real-Time Extraction Pipeline</h2>
                          <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300">
                            {activeJob.status}
                          </span>
                        </div>
                        <p className="mt-0.5 text-xs text-[var(--bv-muted)]">{activeJob.stage_label}</p>
                      </div>
                      <div className="flex items-center gap-2">
                        {!["completed", "failed", "cancelled"].includes(activeJob.status) && (
                          <button
                            onClick={handleCancelJob}
                            className="rounded-lg border border-red-300 px-3 py-1.5 text-xs font-semibold text-red-700 hover:bg-red-50"
                          >
                            Cancel
                          </button>
                        )}
                        {["failed", "cancelled", "paused_credit_limit"].includes(activeJob.status) && (
                          <button
                            onClick={handleRetryJob}
                            className="inline-flex items-center gap-1 rounded-lg bg-emerald-800 px-3 py-1.5 text-xs font-semibold text-white"
                          >
                            <RefreshCw className="h-3.5 w-3.5" />
                            Retry / Resume
                          </button>
                        )}
                        {activeJob.status === "completed" && activeJob.document_id && (
                          <Link
                            href={`/documents/${activeJob.document_id}`}
                            className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-800 px-4 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700"
                          >
                            <BookOpen className="h-3.5 w-3.5" />
                            Open Notes & PDF Verification
                          </Link>
                        )}
                      </div>
                    </div>

                    {/* Progress bar */}
                    <div className="mt-4">
                      <div className="flex justify-between text-xs font-medium">
                        <span>Progress</span>
                        <span>{activeJob.progress_pct}%</span>
                      </div>
                      <div className="mt-1.5 h-2.5 w-full overflow-hidden rounded-full bg-[var(--bv-surface-muted)]">
                        <div
                          className="h-full rounded-full bg-emerald-600 transition-all duration-300"
                          style={{ width: `${activeJob.progress_pct}%` }}
                        />
                      </div>
                    </div>

                    {/* Stage Chips */}
                    <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-5">
                      {PIPELINE_STAGES.map((stg, idx) => {
                        const activeIdx = PIPELINE_STAGES.indexOf(activeJob.status);
                        const isDone = activeJob.status === "completed" || (activeIdx > idx);
                        const isCurr = activeJob.status === stg;
                        return (
                          <div
                            key={stg}
                            className={`rounded-lg border px-2.5 py-1.5 text-[11px] capitalize ${
                              isDone
                                ? "border-emerald-500/40 bg-emerald-50 text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300"
                                : isCurr
                                ? "border-emerald-600 bg-emerald-800 font-semibold text-white"
                                : "border-[var(--bv-border)] text-[var(--bv-muted)]"
                            }`}
                          >
                            {idx + 1}. {stg.replace(/_/g, " ")}
                          </div>
                        );
                      })}
                    </div>

                    {/* Real telemetry */}
                    <div className="mt-5 grid grid-cols-2 gap-3 sm:grid-cols-4 text-xs">
                      <div className="rounded-lg bg-[var(--bv-bg)] p-3">
                        <div className="text-[var(--bv-muted)]">Duration Processed</div>
                        <div className="mt-0.5 font-semibold">{activeJob.processed_duration_sec}s / {activeJob.total_duration_sec}s</div>
                      </div>
                      <div className="rounded-lg bg-[var(--bv-bg)] p-3">
                        <div className="text-[var(--bv-muted)]">Keyframes / Chunks</div>
                        <div className="mt-0.5 font-semibold">{activeJob.extracted_frame_count} frames · {activeJob.completed_chunks}/{activeJob.total_chunks} chunks</div>
                      </div>
                      <div className="rounded-lg bg-[var(--bv-bg)] p-3">
                        <div className="text-[var(--bv-muted)]">Blocks & Equations</div>
                        <div className="mt-0.5 font-semibold">{activeJob.detected_block_count} blocks · {activeJob.detected_equation_count} math</div>
                      </div>
                      <div className="rounded-lg bg-[var(--bv-bg)] p-3">
                        <div className="text-[var(--bv-muted)]">Elapsed / AI Cost</div>
                        <div className="mt-0.5 font-semibold">{activeJob.elapsed_sec}s · ₹{activeJob.estimated_cost_inr}</div>
                      </div>
                    </div>

                    {activeJob.error_message && (
                      <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-red-300 bg-red-50 p-3 text-xs text-red-700 dark:border-red-900 dark:bg-red-950/50 dark:text-red-300">
                        <span>{activeJob.error_message}</span>
                        {activeJob.status === "paused_credit_limit" && (
                          <button
                            type="button"
                            disabled={claimingCredits}
                            onClick={() => handleClaimTestCredits(true)}
                            className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-800 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-50"
                          >
                            {claimingCredits ? "Adding Credits..." : "Add 2,000 Lakh Test Credits & Retry"}
                          </button>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </>
            )}

            {/* LECTURES / NOTES / FAVORITES / DASHBOARD VIEWS */}
            {["dashboard", "notes", "recent", "favorites", "uploads", "shared", "downloads", "trash"].includes(sidebarView) && (
              <div className="rounded-2xl border border-[var(--bv-border)] bg-[var(--bv-surface)] p-6">
                <h2 className="text-lg font-bold capitalize">{sidebarView.replace("_", " ")}</h2>
                {sidebarView === "dashboard" && usage && (
                  <div className="mt-4 grid gap-3 sm:grid-cols-4 text-xs">
                    <div className="rounded-xl border border-[var(--bv-border)] bg-[var(--bv-bg)] p-3.5">
                      <div className="text-[var(--bv-muted)]">Available Credits</div>
                      <div className="mt-1 text-xl font-bold text-emerald-700 dark:text-emerald-400">
                        {Number(usage.credit_balance ?? 0).toLocaleString("en-IN")}
                      </div>
                    </div>
                    <div className="rounded-xl border border-[var(--bv-border)] bg-[var(--bv-bg)] p-3.5">
                      <div className="text-[var(--bv-muted)]">Video Minutes</div>
                      <div className="mt-1 text-xl font-bold">{usage.totals?.video_minutes ?? 0}</div>
                    </div>
                    <div className="rounded-xl border border-[var(--bv-border)] bg-[var(--bv-bg)] p-3.5">
                      <div className="text-[var(--bv-muted)]">OCR Calls</div>
                      <div className="mt-1 text-xl font-bold">{usage.totals?.ocr_calls ?? 0}</div>
                    </div>
                    <div className="rounded-xl border border-[var(--bv-border)] bg-[var(--bv-bg)] p-3.5">
                      <div className="text-[var(--bv-muted)]">Frames Analyzed</div>
                      <div className="mt-1 text-xl font-bold">{usage.totals?.frames_processed ?? 0}</div>
                    </div>
                  </div>
                )}

                <div className="mt-5 space-y-2.5">
                  {filteredLectures.map((lec) => (
                    <div
                      key={lec.id}
                      className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--bv-border)] bg-[var(--bv-bg)] p-4 text-xs"
                    >
                      <div>
                        <div className="font-semibold text-sm">{lec.title}</div>
                        <div className="mt-0.5 text-[var(--bv-muted)]">
                          {lec.subject} · {lec.extraction_mode} · {lec.duration_seconds}s · Status: {lec.latest_job_status || "ready"}
                        </div>
                      </div>
                      <div className="flex items-center gap-2">
                        <button
                          onClick={() => toggleFavorite(lec)}
                          className={`rounded-lg border p-1.5 ${lec.is_favorite ? "border-amber-400 text-amber-500" : "border-[var(--bv-border)] text-[var(--bv-muted)]"}`}
                          title="Favorite"
                        >
                          <Star className="h-3.5 w-3.5" />
                        </button>
                        <button
                          onClick={() => moveToTrash(lec)}
                          className="rounded-lg border border-[var(--bv-border)] p-1.5 text-[var(--bv-muted)] hover:text-red-600"
                          title="Move to trash"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                        {lec.document_id && (
                          <Link
                            href={`/documents/${lec.document_id}`}
                            className="rounded-lg bg-emerald-800 px-3 py-1.5 font-semibold text-white"
                          >
                            Open Notes
                          </Link>
                        )}
                      </div>
                    </div>
                  ))}
                  {filteredLectures.length === 0 && (
                    <div className="py-8 text-center text-xs text-[var(--bv-muted)]">
                      No lectures found in this view. Click <strong>New Lecture</strong> to upload and process a recording.
                    </div>
                  )}
                </div>
              </div>
            )}

            {/* PROJECTS & FOLDERS */}
            {(sidebarView === "projects" || sidebarView === "folders") && (
              <div className="rounded-2xl border border-[var(--bv-border)] bg-[var(--bv-surface)] p-6 space-y-5">
                <h2 className="text-lg font-bold">{sidebarView === "projects" ? "Projects" : "Subject Folders"}</h2>
                <form onSubmit={sidebarView === "projects" ? createProject : createFolder} className="flex gap-2">
                  <input
                    value={sidebarView === "projects" ? newProjectName : newFolderName}
                    onChange={(e) => (sidebarView === "projects" ? setNewProjectName(e.target.value) : setNewFolderName(e.target.value))}
                    placeholder={sidebarView === "projects" ? "New project name (e.g. JEE Calculus)" : "New subject folder"}
                    className="flex-1 rounded-lg border border-[var(--bv-border)] bg-[var(--bv-bg)] px-3 py-2 text-xs"
                  />
                  <button type="submit" className="rounded-lg bg-emerald-800 px-4 py-2 text-xs font-semibold text-white">
                    Create
                  </button>
                </form>
                <div className="grid gap-3 sm:grid-cols-2">
                  {(sidebarView === "projects" ? projects : folders).map((item) => (
                    <div key={item.id} className="rounded-xl border border-[var(--bv-border)] bg-[var(--bv-bg)] p-4 text-xs font-semibold">
                      {item.name}
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* SUPPORT */}
            {sidebarView === "support" && (
              <div className="rounded-2xl border border-[var(--bv-border)] bg-[var(--bv-surface)] p-6">
                <h2 className="text-lg font-bold">Help & Support</h2>
                <form onSubmit={submitSupportTicket} className="mt-4 space-y-3">
                  <input
                    required
                    value={ticketSubject}
                    onChange={(e) => setTicketSubject(e.target.value)}
                    placeholder="Subject"
                    className="w-full rounded-lg border border-[var(--bv-border)] bg-[var(--bv-bg)] px-3 py-2 text-xs"
                  />
                  <textarea
                    required
                    rows={4}
                    value={ticketDesc}
                    onChange={(e) => setTicketDesc(e.target.value)}
                    placeholder="Describe your question or lecture job issue..."
                    className="w-full rounded-lg border border-[var(--bv-border)] bg-[var(--bv-bg)] px-3 py-2 text-xs"
                  />
                  <button type="submit" className="rounded-lg bg-emerald-800 px-4 py-2 text-xs font-semibold text-white">
                    Submit Ticket
                  </button>
                </form>
              </div>
            )}

            {/* SETTINGS */}
            {sidebarView === "settings" && (
              <div className="rounded-2xl border border-[var(--bv-border)] bg-[var(--bv-surface)] p-6 text-xs space-y-3">
                <h2 className="text-lg font-bold">Workspace Settings</h2>
                <div className="text-[var(--bv-muted)]">
                  Signed in as: <strong>{user?.email || user?.phone || "Guest"}</strong> · Role: <strong>{user?.role || "guest"}</strong>
                </div>
                <div>Default Extraction Mode: <strong>{currentModeObj.title}</strong></div>
              </div>
            )}
          </div>
        </main>
      </div>

      {/* RIGHT CONTEXT PANEL */}
      {rightPanelOpen && (
        <aside className="hidden w-72 shrink-0 flex-col border-l border-[var(--bv-border)] bg-[var(--bv-surface)] p-4 text-xs lg:flex overflow-y-auto">
          <h3 className="font-semibold uppercase tracking-wider text-[11px] text-[var(--bv-muted)]">
            Context & Telemetry
          </h3>
          <div className="mt-4 space-y-4">
            <div className="rounded-xl border border-[var(--bv-border)] bg-[var(--bv-bg)] p-3 space-y-1.5">
              <div className="font-semibold">Selected Configuration</div>
              <div className="text-[var(--bv-muted)]">Mode: {currentModeObj.title}</div>
              <div className="text-[var(--bv-muted)]">Language: {language}</div>
              <div className="text-[var(--bv-muted)]">Template: {pdfTemplate}</div>
              <div className="text-[var(--bv-muted)]">Quality: {qualityProfile}</div>
            </div>

            {activeJob && (
              <div className="rounded-xl border border-[var(--bv-border)] bg-[var(--bv-bg)] p-3 space-y-2">
                <div className="font-semibold">Live Extraction Metrics</div>
                <div>Frames Extracted: {activeJob.extracted_frame_count}</div>
                <div>Blocks Detected: {activeJob.detected_block_count}</div>
                <div>Equations Detected: {activeJob.detected_equation_count}</div>
                <div>Diagrams Detected: {activeJob.detected_diagram_count}</div>
                {activeJob.quality_metrics?.warnings_summary?.length > 0 && (
                  <div className="mt-2 space-y-1 border-t border-[var(--bv-border)] pt-2 text-amber-700 dark:text-amber-400">
                    <div className="font-semibold">Quality Warnings</div>
                    {activeJob.quality_metrics.warnings_summary.map((w: string, i: number) => (
                      <div key={i}>• {w}</div>
                    ))}
                  </div>
                )}
              </div>
            )}

            {activeJob?.partial_blocks?.length > 0 && (
              <div className="rounded-xl border border-[var(--bv-border)] bg-[var(--bv-bg)] p-3 space-y-2">
                <div className="font-semibold">Extracted Outline Preview</div>
                {activeJob.partial_blocks.map((pb: any) => (
                  <div key={pb.block_id} className="truncate border-l-2 border-emerald-500 pl-2 text-[11px]">
                    <span className="font-mono text-[10px] text-emerald-700 dark:text-emerald-400">
                      {Math.floor(pb.timestamp_start / 60)}:{String(Math.floor(pb.timestamp_start % 60)).padStart(2, "0")}{" "}
                    </span>
                    {pb.original_text}
                  </div>
                ))}
              </div>
            )}
          </div>
        </aside>
      )}
    </div>
  );
}
