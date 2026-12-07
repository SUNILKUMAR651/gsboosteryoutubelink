from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

import httpx

from services.api.app.core.config import get_settings
from services.api.app.core.security import validate_safe_external_url

YOUTUBE_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "youtu.be",
    "music.youtube.com",
    "youtube-nocookie.com",
    "www.youtube-nocookie.com",
}


@dataclass
class SourceValidationResult:
    valid: bool
    source_type: str
    video_id: Optional[str] = None
    playlist_id: Optional[str] = None
    title: str = "Untitled Lecture"
    channel_name: Optional[str] = None
    thumbnail_url: Optional[str] = None
    duration_seconds: float = 0.0
    source_available: bool = False
    direct_stream_permitted: bool = False
    requires_authorized_upload_fallback: bool = False
    playlist_items: List[Dict[str, Any]] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


def parse_iso8601_duration(duration_str: str) -> float:
    """Convert YouTube ISO-8601 PT#H#M#S duration into seconds."""
    match = re.match(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$", duration_str or "")
    if not match:
        return 0.0
    hours = int(match.group(1) or 0)
    minutes = int(match.group(2) or 0)
    seconds = int(match.group(3) or 0)
    return float(hours * 3600 + minutes * 60 + seconds)


def extract_youtube_ids(url: str) -> tuple[Optional[str], Optional[str], str]:
    parsed = urlparse(url.strip())
    host = (parsed.hostname or "").lower()
    if host not in YOUTUBE_HOSTS:
        raise ValueError("URL is not a recognized YouTube domain.")

    qs = parse_qs(parsed.query)
    playlist_id = qs.get("list", [None])[0]
    video_id: Optional[str] = None
    detected_type = "youtube_video"

    if host == "youtu.be":
        segment = parsed.path.strip("/").split("/")[0]
        if segment:
            video_id = segment
    elif parsed.path.startswith("/shorts/"):
        parts = parsed.path.strip("/").split("/")
        if len(parts) >= 2:
            video_id = parts[1]
            detected_type = "youtube_shorts"
    elif parsed.path.startswith("/embed/") or parsed.path.startswith("/live/"):
        parts = parsed.path.strip("/").split("/")
        if len(parts) >= 2:
            video_id = parts[1]
    elif parsed.path == "/playlist" and playlist_id:
        detected_type = "youtube_playlist"
    else:
        video_id = qs.get("v", [None])[0]

    if video_id and not YOUTUBE_VIDEO_ID_RE.match(video_id):
        raise ValueError(f"Extracted YouTube video ID '{video_id}' is invalid.")
    if not video_id and not playlist_id:
        raise ValueError("Could not extract a valid YouTube video or playlist ID from the URL.")
    if playlist_id and not video_id:
        detected_type = "youtube_playlist"

    return video_id, playlist_id, detected_type


def validate_lecture_source_url(source_type: str, url: str) -> SourceValidationResult:
    settings = get_settings()
    clean_url = validate_safe_external_url(url)

    if source_type == "cloud_url":
        parsed = urlparse(clean_url)
        filename = parsed.path.split("/")[-1] or "Cloud Lecture Video"
        available = False
        duration = 0.0
        warnings: List[str] = []
        try:
            head = httpx.head(clean_url, follow_redirects=True, timeout=8.0)
            validate_safe_external_url(str(head.url))
            if head.status_code in {403, 405}:
                probe = httpx.get(
                    clean_url,
                    headers={"Range": "bytes=0-1023"},
                    follow_redirects=True,
                    timeout=8.0,
                )
                validate_safe_external_url(str(probe.url))
                available = probe.status_code < 400
                if not available:
                    warnings.append(f"Cloud storage returned HTTP {probe.status_code}.")
            else:
                available = head.status_code < 400
                if not available:
                    warnings.append(f"Cloud storage returned HTTP {head.status_code}.")
        except ValueError as exc:
            raise ValueError(str(exc)) from exc
        except httpx.HTTPError:
            warnings.append("Could not reach remote cloud storage URL directly from this host.")
        return SourceValidationResult(
            valid=True,
            source_type="cloud_url",
            title=filename,
            duration_seconds=duration,
            source_available=available,
            direct_stream_permitted=available,
            requires_authorized_upload_fallback=not available,
            warnings=warnings,
        )

    video_id, playlist_id, detected_type = extract_youtube_ids(clean_url)
    warnings = []
    title = f"YouTube Lecture ({video_id or playlist_id})"
    channel_name = None
    thumbnail_url = f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg" if video_id else None
    duration_seconds = 0.0
    available = False
    playlist_items: List[Dict[str, Any]] = []

    if settings.YOUTUBE_API_KEY:
        try:
            if video_id:
                resp = httpx.get(
                    "https://www.googleapis.com/youtube/v3/videos",
                    params={
                        "part": "snippet,contentDetails,status",
                        "id": video_id,
                        "key": settings.YOUTUBE_API_KEY,
                    },
                    timeout=10.0,
                )
                resp.raise_for_status()
                items = resp.json().get("items", [])
                if items:
                    item = items[0]
                    snippet = item.get("snippet", {})
                    content_details = item.get("contentDetails", {})
                    status_info = item.get("status", {})
                    privacy = status_info.get("privacyStatus", "public")
                    if privacy == "private":
                        warnings.append("Video is private; private YouTube content cannot be processed.")
                    else:
                        available = True
                    title = snippet.get("title", title)
                    channel_name = snippet.get("channelTitle")
                    thumbs = snippet.get("thumbnails", {})
                    thumbnail_url = (thumbs.get("high") or thumbs.get("medium") or thumbs.get("default") or {}).get("url", thumbnail_url)
                    duration_seconds = parse_iso8601_duration(content_details.get("duration", ""))
                else:
                    warnings.append("Video ID not found or unavailable via YouTube Data API.")

            if playlist_id:
                pl_resp = httpx.get(
                    "https://www.googleapis.com/youtube/v3/playlistItems",
                    params={
                        "part": "snippet,contentDetails",
                        "playlistId": playlist_id,
                        "maxResults": 25,
                        "key": settings.YOUTUBE_API_KEY,
                    },
                    timeout=10.0,
                )
                pl_resp.raise_for_status()
                for entry in pl_resp.json().get("items", []):
                    sn = entry.get("snippet", {})
                    vid = entry.get("contentDetails", {}).get("videoId")
                    if vid:
                        playlist_items.append({
                            "video_id": vid,
                            "title": sn.get("title", "Playlist Video"),
                            "thumbnail_url": f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg",
                        })
                if playlist_items:
                    available = True
                    if not video_id:
                        title = f"YouTube Playlist ({len(playlist_items)} lectures)"
        except httpx.HTTPError as exc:
            warnings.append(f"YouTube Data API request failed: {exc}")
    else:
        if settings.ALLOW_AUTHORIZED_YTDLP:
            warnings.append(
                "YOUTUBE_API_KEY not configured; using public YouTube oEmbed metadata lookup (duration will be probed from the media stream)."
            )
        else:
            warnings.append("YOUTUBE_API_KEY not configured; falling back to public YouTube oEmbed metadata lookup.")
        if video_id:
            try:
                oembed = httpx.get(
                    "https://www.youtube.com/oembed",
                    params={"url": f"https://www.youtube.com/watch?v={video_id}", "format": "json"},
                    timeout=8.0,
                )
                if oembed.status_code == 200:
                    data = oembed.json()
                    title = data.get("title", title)
                    channel_name = data.get("author_name")
                    thumbnail_url = data.get("thumbnail_url", thumbnail_url)
                    available = True
                else:
                    warnings.append(f"YouTube oEmbed returned HTTP {oembed.status_code}.")
            except httpx.HTTPError:
                warnings.append("YouTube oEmbed metadata lookup could not reach network.")

    direct_permitted = bool(settings.ALLOW_AUTHORIZED_YTDLP and available)
    if not direct_permitted and not settings.ALLOW_AUTHORIZED_YTDLP:
        warnings.append(
            "Direct stream download from YouTube is disabled unless authorized (ALLOW_AUTHORIZED_YTDLP=true). "
            "Upload your authorized local MP4/MKV/WebM/MOV recording or cloud storage file to process frames."
        )
    elif playlist_id and not video_id and not playlist_items:
        warnings.append(
            "Playlist URLs without a selected video require YOUTUBE_API_KEY or pasting an individual lecture video link."
        )

    return SourceValidationResult(
        valid=True,
        source_type=detected_type,
        video_id=video_id,
        playlist_id=playlist_id,
        title=title,
        channel_name=channel_name,
        thumbnail_url=thumbnail_url,
        duration_seconds=duration_seconds,
        source_available=available,
        direct_stream_permitted=direct_permitted,
        requires_authorized_upload_fallback=not direct_permitted,
        playlist_items=playlist_items,
        warnings=warnings,
    )
