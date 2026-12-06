# BoardVerse AI — REST & SSE API Documentation

Base Prefix: `/api/v1` (OpenAPI spec available at `/docs` and `/openapi.json`).

## Authentication & Users
- `POST /api/v1/auth/register` — Register with email & password (allocates 20 starter credits).
- `POST /api/v1/auth/login` — Authenticate with email & password; returns JWT access & refresh tokens.
- `POST /api/v1/auth/otp/request` — Request mobile OTP code.
- `POST /api/v1/auth/otp/verify` — Verify mobile OTP and issue JWT session.
- `POST /api/v1/auth/google` — Verify Google ID token (`oauth2.googleapis.com/tokeninfo`) when `GOOGLE_CLIENT_ID` is configured.
- `POST /api/v1/auth/firebase` — Verify Firebase ID token when `FIREBASE_PROJECT_ID` is configured.
- `POST /api/v1/auth/refresh` — Exchange valid refresh token for new access token.
- `GET /api/v1/users/me` — Current authenticated user and profile.
- `PATCH /api/v1/users/me/profile` — Update user profile, preferred language, default extraction mode, and theme.
- `GET /api/v1/users/me/usage` — View credit balance, video minutes, OCR/VLM counts, and credit transaction ledger.
- `DELETE /api/v1/users/me` — Delete account and owned data.

## Lectures & Authorized Ingestion
- `POST /api/v1/lectures/validate` — Validate YouTube video/Shorts/playlist or cloud URL (SSRF-checked), extract video ID, and fetch metadata & credit estimate.
- `POST /api/v1/uploads` — Multi-file upload (`MP4`, `MKV`, `WebM`, `MOV`) with magic-byte validation, FFprobe inspection, and explicit permission confirmation.
- `POST /api/v1/lectures` — Create lecture record linked to uploaded source or validated external source.
- `GET /api/v1/lectures` — Search and filter user lectures (favorites, trash, project, folder).
- `GET /api/v1/lectures/{id}` — Retrieve full lecture details.
- `POST /api/v1/lectures/{id}/process` — Launch asynchronous extraction job.

## Jobs & Real-Time Streaming
- `GET /api/v1/jobs/{id}` — Retrieve real job stage, progress percentage, frame/block/equation counts, chunk checkpoints, cost, and partial blocks.
- `GET /api/v1/jobs/{id}/events` — Server-Sent Events (`text/event-stream`) streaming real-time progress until terminal state.
- `POST /api/v1/jobs/{id}/cancel` — Request cancellation at next chunk/frame boundary.
- `POST /api/v1/jobs/{id}/retry` — Retry failed or resume interrupted job from saved chunk checkpoint.
- `GET /api/v1/jobs/{id}/frames/{frame_id}/image` — Stream original or enhanced keyframe image for split-screen verification.

## Documents, Verification & Exports
- `GET /api/v1/documents/{id}` — Retrieve structured blocks, equations, diagrams, board events, versions, and quality metrics (requires owner or valid `share_token`).
- `PATCH /api/v1/documents/{id}` — Save user block edits or TipTap HTML edits and append an immutable `DocumentVersion`.
- `POST /api/v1/documents/{id}/verify` — Run second-pass verification + optional SymPy equation check.
- `POST /api/v1/documents/{id}/reextract-region` — Re-recognize a single board region crop without reprocessing the entire lecture.
- `POST /api/v1/documents/{id}/export` — Render `pdf`, `docx`, `md`, `txt`, or `json` and return a short-lived HMAC-signed download URL.
- `GET /api/v1/exports/{id}/download` — Verify signed token + ownership; enforce page-limit preview slicing when document is locked.

## Billing, Plans & Admin
- `GET /api/v1/plans` — List active database-driven pricing plans.
- `POST /api/v1/payments/orders` — Create server-side Razorpay order.
- `POST /api/v1/payments/verify` — Verify Razorpay checkout signature and fulfill credits/unlock.
- `POST /api/v1/payments/webhook` — Idempotent HMAC-verified Razorpay webhook endpoint.
- `GET /api/v1/admin/*` — Role-restricted Admin Console endpoints (`admin`, `super_admin`).
