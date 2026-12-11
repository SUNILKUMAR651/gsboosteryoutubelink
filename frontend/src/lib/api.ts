"use client";

const DEFAULT_PROD_API = process.env.NEXT_PUBLIC_VERCEL_ENV
  ? "https://gsbooster-backend.onrender.com"
  : "";
const RAW_API_BASE = (process.env.NEXT_PUBLIC_API_BASE_URL || DEFAULT_PROD_API)
  .trim()
  .replace(/\/+$/, "");
export const API_BASE_URL = RAW_API_BASE;
export const API_PREFIX = RAW_API_BASE ? `${RAW_API_BASE}/api/v1` : "/api/v1";

const CHUNK_SIZE_BYTES = 1024 * 1024 * 2; // 2 MB chunks uploaded in parallel for fast throughput
const UPLOAD_CONCURRENCY = 4;
const TRANSIENT_HTTP_STATUSES = new Set([502, 503, 504, 520, 522, 524]);

export interface UploadProgressState {
  phase: "waking" | "uploading" | "inspecting";
  percent: number;
  loadedBytes: number;
  totalBytes: number;
  filename?: string;
  message: string;
}

export function buildApiUrl(path: string): string {
  if (/^https?:\/\//i.test(path)) {
    return path;
  }
  const normalized = path.startsWith("/") ? path : `/${path}`;
  if (normalized === "/api/v1" || normalized.startsWith("/api/v1/")) {
    return RAW_API_BASE ? `${RAW_API_BASE}${normalized}` : normalized;
  }
  return `${API_PREFIX}${normalized}`;
}

export function getAuthToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem("bv_access_token");
}

export function getRefreshToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem("bv_refresh_token");
}

export function setAuthSession(accessToken: string, refreshToken: string, user: any) {
  if (typeof window === "undefined") return;
  window.localStorage.setItem("bv_access_token", accessToken);
  window.localStorage.setItem("bv_refresh_token", refreshToken);
  window.localStorage.setItem("bv_user", JSON.stringify(user));
}

export function clearAuthSession() {
  if (typeof window === "undefined") return;
  window.localStorage.removeItem("bv_access_token");
  window.localStorage.removeItem("bv_refresh_token");
  window.localStorage.removeItem("bv_user");
}

export function getStoredUser(): any | null {
  if (typeof window === "undefined") return null;
  const raw = window.localStorage.getItem("bv_user");
  if (!raw) return null;
  try {
    return JSON.parse(raw);
  } catch {
    return null;
  }
}

export function setStoredUser(user: any): void {
  if (typeof window === "undefined") return;
  window.localStorage.setItem("bv_user", JSON.stringify(user));
}

export const AUTH_EXPIRED_EVENT = "bv-auth-expired";

function notifyAuthExpired(): void {
  clearAuthSession();
  if (typeof window !== "undefined") {
    window.dispatchEvent(new Event(AUTH_EXPIRED_EVENT));
  }
}

function isNetworkFailureError(err: unknown): boolean {
  if (!(err instanceof Error)) return false;
  const msg = err.message.toLowerCase();
  return (
    err.name === "TypeError" ||
    msg.includes("failed to fetch") ||
    msg.includes("networkerror") ||
    msg.includes("load failed") ||
    msg.includes("network request failed")
  );
}

function formatNetworkError(url: string): Error {
  if (RAW_API_BASE) {
    return new Error(
      `Could not reach the backend server (${RAW_API_BASE}). It may be waking up, temporarily unreachable, or the upload connection timed out. Please try again in a few seconds.`
    );
  }
  return new Error(
    `Could not reach the local backend API (${url}). Make sure the FastAPI backend is running on http://127.0.0.1:8000.`
  );
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

let refreshInFlight: Promise<string | null> | null = null;

async function refreshAccessToken(): Promise<string | null> {
  if (typeof window === "undefined") return null;
  const rt = getRefreshToken();
  if (!rt) return null;
  if (refreshInFlight) return refreshInFlight;

  refreshInFlight = (async () => {
    try {
      const resp = await fetch(
        buildApiUrl(`/auth/refresh?refresh_token=${encodeURIComponent(rt)}`),
        { method: "POST" }
      );
      if (!resp.ok) {
        if (resp.status === 401) {
          notifyAuthExpired();
        }
        return null;
      }
      const data = await resp.json();
      if (data?.access_token) {
        window.localStorage.setItem("bv_access_token", data.access_token);
        return data.access_token as string;
      }
      return null;
    } catch {
      return null;
    } finally {
      refreshInFlight = null;
    }
  })();

  return refreshInFlight;
}

async function parseErrorMessage(resp: Response): Promise<string> {
  let message = `Request failed (${resp.status})`;
  try {
    const errData = await resp.json();
    message = errData.message || errData.detail || message;
  } catch {
    // ignore JSON parse failure for non-JSON proxy errors
  }
  return message;
}

export async function apiFetch<T = any>(path: string, init: RequestInit = {}): Promise<T> {
  const url = buildApiUrl(path);
  const method = (init.method || "GET").toUpperCase();
  const isSafeRetryable = method === "GET" || method === "HEAD";

  const execute = async (tokenOverride?: string | null): Promise<Response> => {
    const token = tokenOverride !== undefined ? tokenOverride : getAuthToken();
    const headers = new Headers(init.headers || {});
    if (!(init.body instanceof FormData) && !headers.has("Content-Type")) {
      headers.set("Content-Type", "application/json");
    }
    if (token && !headers.has("Authorization")) {
      headers.set("Authorization", `Bearer ${token}`);
    }
    return fetch(url, { ...init, headers });
  };

  let resp: Response;
  try {
    resp = await execute();
  } catch (err) {
    if (isSafeRetryable && isNetworkFailureError(err)) {
      await sleep(1200);
      try {
        resp = await execute();
      } catch (retryErr) {
        if (isNetworkFailureError(retryErr)) {
          throw formatNetworkError(url);
        }
        throw retryErr;
      }
    } else if (isNetworkFailureError(err)) {
      throw formatNetworkError(url);
    } else {
      throw err;
    }
  }

  if (resp.status === 401 && !path.startsWith("/auth/")) {
    const freshToken = await refreshAccessToken();
    if (freshToken) {
      try {
        resp = await execute(freshToken);
      } catch (retryErr) {
        if (isNetworkFailureError(retryErr)) {
          throw formatNetworkError(url);
        }
        throw retryErr;
      }
    }
    if (resp.status === 401) {
      notifyAuthExpired();
      throw new HttpStatusError(401, "Your session has expired. Please sign in again.");
    }
  }

  if (!resp.ok) {
    if (!RAW_API_BASE && resp.status === 500) {
      const cloned = resp.clone();
      const rawText = await cloned.text().catch(() => "");
      if (rawText.trim() === "Internal Server Error") {
        throw new Error(
          "Local backend server is offline or unreachable on http://127.0.0.1:8000. Start the backend API and try again."
        );
      }
    }
    throw new HttpStatusError(resp.status, await parseErrorMessage(resp));
  }
  return resp.json() as Promise<T>;
}

export async function wakeUpBackend(): Promise<void> {
  const probeUrl = RAW_API_BASE ? `${RAW_API_BASE}/health` : buildApiUrl("/plans");
  let lastError: unknown = null;

  for (let attempt = 0; attempt < 3; attempt++) {
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), 25000);
    try {
      const resp = await fetch(probeUrl, {
        method: "GET",
        signal: controller.signal,
      });
      if (resp.ok) {
        return;
      }
      if (!RAW_API_BASE && resp.status === 500) {
        throw new Error(
          "Local backend server is offline or unreachable on http://127.0.0.1:8000. Start the backend API and try again."
        );
      }
      if (!TRANSIENT_HTTP_STATUSES.has(resp.status)) {
        return;
      }
      lastError = new Error(`Backend warm-up returned HTTP ${resp.status}`);
    } catch (err) {
      if (err instanceof Error && err.message.includes("Local backend server")) {
        throw err;
      }
      lastError = err;
    } finally {
      window.clearTimeout(timer);
    }
    if (attempt < 2) {
      await sleep(1500 * (attempt + 1));
    }
  }

  if (lastError instanceof Error && !isNetworkFailureError(lastError) && lastError.name !== "AbortError") {
    throw lastError;
  }
  throw formatNetworkError(probeUrl);
}

export class HttpStatusError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

function sendXhrFormUpload(
  url: string,
  formData: FormData,
  token: string | null,
  onUploadBytes?: (loaded: number, total: number) => void
): Promise<any> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", url, true);
    xhr.timeout = 600000;
    if (token) {
      xhr.setRequestHeader("Authorization", `Bearer ${token}`);
    }

    xhr.upload.onprogress = (evt) => {
      if (evt.lengthComputable && onUploadBytes) {
        onUploadBytes(evt.loaded, evt.total);
      }
    };

    xhr.onload = () => {
      let data: any = null;
      try {
        data = JSON.parse(xhr.responseText || "{}");
      } catch {
        data = null;
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(data);
        return;
      }
      if (!RAW_API_BASE && xhr.status === 500 && (xhr.responseText || "").trim() === "Internal Server Error") {
        reject(
          new HttpStatusError(
            500,
            "Local backend server is offline or unreachable on http://127.0.0.1:8000. Start the backend API and try again."
          )
        );
        return;
      }
      const msg = data?.message || data?.detail || `Upload failed (${xhr.status})`;
      reject(new HttpStatusError(xhr.status, msg));
    };

    xhr.onerror = () => {
      reject(formatNetworkError(url));
    };

    xhr.ontimeout = () => {
      reject(new Error("Upload timed out while transferring video data. Please check your connection and try again."));
    };

    xhr.send(formData);
  });
}

async function uploadSingleFileDirect(
  file: File,
  permissionConfirmed: boolean,
  offsetBytes: number,
  totalBatchBytes: number,
  onProgress?: (state: UploadProgressState) => void
): Promise<any> {
  const url = buildApiUrl("/uploads");
  let token = getAuthToken();

  for (let attempt = 0; attempt < 3; attempt++) {
    const fd = new FormData();
    fd.append("files", file);
    fd.append("permission_confirmed", String(permissionConfirmed));

    try {
      const res = await sendXhrFormUpload(url, fd, token, (loaded, total) => {
        const clamped = Math.min(loaded, file.size);
        const batchLoaded = offsetBytes + clamped;
        const pct = totalBatchBytes > 0 ? Math.min(99, Math.round((batchLoaded / totalBatchBytes) * 100)) : 0;
        const phase = loaded >= total ? "inspecting" : "uploading";
        onProgress?.({
          phase,
          percent: pct,
          loadedBytes: batchLoaded,
          totalBytes: totalBatchBytes,
          filename: file.name,
          message:
            phase === "inspecting"
              ? `Inspecting '${file.name}' via FFprobe...`
              : `Uploading '${file.name}' (${pct}%)...`,
        });
      });
      return res.sources?.[0];
    } catch (err) {
      if (err instanceof HttpStatusError) {
        if (err.status === 401) {
          if (attempt === 0) {
            const fresh = await refreshAccessToken();
            if (fresh) {
              token = fresh;
              continue;
            }
          }
          notifyAuthExpired();
          throw new HttpStatusError(401, "Your session has expired. Please sign in again.");
        }
        if (!TRANSIENT_HTTP_STATUSES.has(err.status) || attempt === 2) {
          throw err;
        }
      } else if (attempt === 2) {
        throw err;
      }
      await sleep(1500 * (attempt + 1));
    }
  }
  throw new Error(`Upload failed for '${file.name}'.`);
}

async function uploadFileViaChunks(
  file: File,
  permissionConfirmed: boolean,
  offsetBytes: number,
  totalBatchBytes: number,
  onProgress?: (state: UploadProgressState) => void
): Promise<any | null> {
  const totalChunks = Math.max(1, Math.ceil(file.size / CHUNK_SIZE_BYTES));

  let initRes: { upload_id: string; chunk_size_bytes: number; total_chunks: number };
  try {
    initRes = await apiFetch("/uploads/chunked/init", {
      method: "POST",
      body: JSON.stringify({
        filename: file.name,
        file_size_bytes: file.size,
        total_chunks: totalChunks,
        content_type: file.type || "video/mp4",
        permission_confirmed: permissionConfirmed,
      }),
    });
  } catch (err) {
    if (err instanceof HttpStatusError && (err.status === 404 || err.status === 405)) {
      return null; // Fallback cleanly when talking to a backend without chunked upload support
    }
    throw err;
  }

  const uploadedPerChunk = new Array<number>(totalChunks).fill(0);
  let nextChunk = 0;

  const reportAggregateProgress = () => {
    const uploadedBytes = uploadedPerChunk.reduce((acc, v) => acc + v, 0);
    const completedChunks = uploadedPerChunk.filter((v, i) => {
      const start = i * CHUNK_SIZE_BYTES;
      const expected = Math.min(file.size, start + CHUNK_SIZE_BYTES) - start;
      return v >= expected;
    }).length;
    const batchLoaded = offsetBytes + uploadedBytes;
    const pct = totalBatchBytes > 0 ? Math.min(98, Math.round((batchLoaded / totalBatchBytes) * 100)) : 0;
    onProgress?.({
      phase: "uploading",
      percent: pct,
      loadedBytes: batchLoaded,
      totalBytes: totalBatchBytes,
      filename: file.name,
      message: `Uploading '${file.name}' (${pct}% · ${completedChunks}/${totalChunks} chunks)...`,
    });
  };

  const worker = async () => {
    while (nextChunk < totalChunks) {
      const idx = nextChunk++;
      const start = idx * CHUNK_SIZE_BYTES;
      const end = Math.min(file.size, start + CHUNK_SIZE_BYTES);
      const chunkLen = end - start;
      await uploadSingleChunkWithRetry(initRes.upload_id, idx, file.slice(start, end), file.name, () => {
        uploadedPerChunk[idx] = chunkLen;
        reportAggregateProgress();
      });
    }
  };

  const workerCount = Math.min(UPLOAD_CONCURRENCY, totalChunks);
  await Promise.all(Array.from({ length: workerCount }, () => worker()));

  onProgress?.({
    phase: "inspecting",
    percent: 99,
    loadedBytes: offsetBytes + file.size,
    totalBytes: totalBatchBytes,
    filename: file.name,
    message: `Inspecting '${file.name}' via FFprobe...`,
  });

  const completed = await apiFetch<{ sources: any[] }>(`/uploads/chunked/${initRes.upload_id}/complete`, {
    method: "POST",
  });
  return completed.sources?.[0];
}

async function uploadSingleChunkWithRetry(
  uploadId: string,
  chunkIndex: number,
  blob: Blob,
  filename: string,
  onChunkDone: () => void
): Promise<void> {
  const url = buildApiUrl(`/uploads/chunked/${uploadId}/chunk`);
  let refreshed = false;

  for (let attempt = 0; attempt < 4; attempt++) {
    const token = getAuthToken();
    const fd = new FormData();
    fd.append("chunk_index", String(chunkIndex));
    fd.append("chunk", blob, `${filename}.part${chunkIndex}`);

    try {
      const headers = new Headers();
      if (token) {
        headers.set("Authorization", `Bearer ${token}`);
      }
      const resp = await fetch(url, { method: "POST", body: fd, headers });
      if (resp.status === 401) {
        if (!refreshed) {
          refreshed = true;
          if (await refreshAccessToken()) {
            continue;
          }
        }
        notifyAuthExpired();
        throw new HttpStatusError(401, "Your session has expired. Please sign in again.");
      }
      if (resp.ok) {
        onChunkDone();
        return;
      }
      if (!TRANSIENT_HTTP_STATUSES.has(resp.status) || attempt === 3) {
        throw new HttpStatusError(resp.status, await parseErrorMessage(resp));
      }
    } catch (err) {
      const isTransientStatus = err instanceof HttpStatusError && TRANSIENT_HTTP_STATUSES.has(err.status);
      if (attempt === 3 || (!isNetworkFailureError(err) && !isTransientStatus)) {
        throw isNetworkFailureError(err) ? formatNetworkError(url) : err;
      }
    }
    await sleep(1200 * (attempt + 1));
  }
}

export async function uploadLectureFiles(
  files: File[],
  permissionConfirmed: boolean,
  onProgress?: (state: UploadProgressState) => void
): Promise<{ sources: any[] }> {
  const totalBytes = files.reduce((acc, f) => acc + f.size, 0);
  onProgress?.({
    phase: "uploading",
    percent: 1,
    loadedBytes: 0,
    totalBytes,
    message: `Preparing upload (${files.length} file${files.length === 1 ? "" : "s"})...`,
  });

  const sources: any[] = [];
  let offsetBytes = 0;

  for (const file of files) {
    let source: any = null;
    if (file.size > CHUNK_SIZE_BYTES) {
      try {
        source = await uploadFileViaChunks(file, permissionConfirmed, offsetBytes, totalBytes, onProgress);
      } catch (err) {
        if (err instanceof HttpStatusError && err.status === 401) {
          throw err;
        }
        // If backend was cold-starting, wake it up once and retry chunked upload
        const isTransient =
          (err instanceof HttpStatusError && TRANSIENT_HTTP_STATUSES.has(err.status)) ||
          (err instanceof Error && err.message.includes("Could not reach"));
        if (isTransient) {
          onProgress?.({
            phase: "waking",
            percent: 0,
            loadedBytes: offsetBytes,
            totalBytes,
            filename: file.name,
            message: "Waking up backend server and retrying upload...",
          });
          await wakeUpBackend();
          source = await uploadFileViaChunks(file, permissionConfirmed, offsetBytes, totalBytes, onProgress);
        } else {
          throw err;
        }
      }
    }
    if (!source) {
      source = await uploadSingleFileDirect(file, permissionConfirmed, offsetBytes, totalBytes, onProgress);
    }
    if (source) {
      sources.push(source);
    }
    offsetBytes += file.size;
  }

  return { sources };
}
