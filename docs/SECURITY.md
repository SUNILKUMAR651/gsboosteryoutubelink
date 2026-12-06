# BoardVerse AI — Security, Privacy, and Compliance

1. **Authentication & RBAC**: Bcrypt password hashing, signed JWT access/refresh tokens, optional Google OAuth / Firebase Admin verification, and server-side `require_roles` authorization checks on every protected route.
2. **Resource Ownership & Private Exports**: Every lecture, job, frame image, diagram crop, and document export verifies `owner_id` (or explicit `share_token`). Locked PDFs are sliced server-side into preview-only PDFs via `pypdf` before streaming—full locked files never reach the client.
3. **Signed Short-Lived Downloads**: `/api/v1/exports/{id}/download` requires an unexpired HMAC-SHA256 signature bound to `(export_id, user_id, expires_at)`.
4. **SSRF & Upload Hardening**: External URLs are checked against private, loopback, link-local, and cloud metadata IPs (`169.254.169.254`, `127.0.0.0/8`, RFC1918). Local video uploads enforce extension allowlists, container magic bytes, and size limits (`MAX_UPLOAD_SIZE_MB`).
5. **Untrusted Content & XSS/HTML Sanitization**: OCR text, AI outputs, and user TipTap HTML are sanitized via `bleach.clean` before PDF rendering or storage.
6. **Payment Webhook Security**: Razorpay orders are created server-side; checkout signatures and webhooks verify HMAC-SHA256 signatures and enforce database uniqueness on `webhook_event_id` and `provider_payment_id` for strict idempotency.
7. **Copyright & Permission Compliance**: Users must explicitly confirm ownership or processing permission; BoardVerse AI never circumvents DRM, paywalls, or private video restrictions.
