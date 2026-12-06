from __future__ import annotations

import hashlib
import hmac
import ipaddress
import secrets
import socket
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
from urllib.parse import urlparse

import bleach
from jose import JWTError, jwt
from passlib.context import CryptContext

from services.api.app.core.config import get_settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

ALLOWED_HTML_TAGS = [
    "h1", "h2", "h3", "h4", "p", "br", "hr", "strong", "em", "u", "s",
    "code", "pre", "blockquote", "ul", "ol", "li", "table", "thead",
    "tbody", "tr", "th", "td", "span", "div", "img", "mark", "sup", "sub",
]
ALLOWED_HTML_ATTRS = {
    "*": ["class", "data-block-id", "data-timestamp"],
    "img": ["src", "alt", "width", "height"],
    "span": ["style"],
    "td": ["colspan", "rowspan"],
    "th": ["colspan", "rowspan"],
}


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)


def create_access_token(subject: str, role: str, extra: Optional[Dict[str, Any]] = None) -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload: Dict[str, Any] = {
        "sub": subject,
        "role": role,
        "type": "access",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)).timestamp()),
    }
    if extra:
        payload.update(extra)
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def create_refresh_token(subject: str) -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload: Dict[str, Any] = {
        "sub": subject,
        "type": "refresh",
        "jti": secrets.token_hex(12),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)).timestamp()),
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def decode_token(token: str) -> Dict[str, Any]:
    settings = get_settings()
    try:
        return jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
    except JWTError as exc:
        raise ValueError("Invalid or expired authentication token") from exc


def sign_download_token(resource_id: str, user_id: str, ttl_seconds: Optional[int] = None) -> tuple[str, int]:
    settings = get_settings()
    ttl = ttl_seconds or settings.SIGNED_URL_TTL_SECONDS
    expires_at = int(datetime.now(timezone.utc).timestamp()) + ttl
    message = f"{resource_id}:{user_id}:{expires_at}".encode("utf-8")
    sig = hmac.new(settings.SECRET_KEY.encode("utf-8"), message, hashlib.sha256).hexdigest()
    return sig, expires_at


def verify_download_token(resource_id: str, user_id: str, expires_at: int, signature: str) -> bool:
    now_ts = int(datetime.now(timezone.utc).timestamp())
    if expires_at < now_ts:
        return False
    settings = get_settings()
    message = f"{resource_id}:{user_id}:{expires_at}".encode("utf-8")
    expected = hmac.new(settings.SECRET_KEY.encode("utf-8"), message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def verify_razorpay_signature(order_id: str, payment_id: str, signature: str, secret: str) -> bool:
    message = f"{order_id}|{payment_id}".encode("utf-8")
    expected = hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def verify_razorpay_webhook_signature(body: bytes, signature: str, webhook_secret: str) -> bool:
    expected = hmac.new(webhook_secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def sanitize_html(raw_html: str) -> str:
    return bleach.clean(
        raw_html,
        tags=ALLOWED_HTML_TAGS,
        attributes=ALLOWED_HTML_ATTRS,
        strip=True,
    )


def validate_safe_external_url(url: str) -> str:
    """Prevent SSRF by disallowing non-HTTP(S) schemes, localhost, link-local, and private IPs."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Only public HTTP/HTTPS URLs are permitted.")

    hostname = parsed.hostname.lower()
    if hostname in {"localhost", "localhost.localdomain", "metadata.google.internal"}:
        raise ValueError("Internal or loopback hosts are not permitted.")

    try:
        ip_obj = ipaddress.ip_address(hostname)
        if _is_disallowed_ip(ip_obj):
            raise ValueError("Private, loopback, or link-local IP addresses are not permitted.")
    except ValueError as exc:
        if "not permitted" in str(exc):
            raise
        # Resolve DNS to verify none of the resolved addresses are internal
        try:
            infos = socket.getaddrinfo(hostname, None)
            for info in infos:
                addr = info[4][0]
                ip_resolved = ipaddress.ip_address(addr.split("%")[0])
                if _is_disallowed_ip(ip_resolved):
                    raise ValueError("Target domain resolves to a disallowed internal network address.")
        except socket.gaierror:
            # Allow syntactic URL validation when offline; actual network fetch will re-verify
            pass

    return url.strip()


def _is_disallowed_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )
