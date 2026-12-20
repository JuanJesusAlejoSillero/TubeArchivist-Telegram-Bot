"""Extract YouTube URLs and bare IDs from free-form text."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal
from urllib.parse import parse_qs, urlsplit

ItemKind = Literal["video", "playlist", "channel"]


@dataclass(frozen=True, slots=True)
class ExtractedItem:
    """A single YouTube item found in a message."""

    kind: ItemKind
    value: str
    source: str
    key: str = ""


_URL_RE = re.compile(
    r"(?<![A-Za-z0-9_.-])"
    r"(?P<url>(?:https?://)?(?:www\.|m\.|music\.)?"
    r"(?:youtube\.com|youtu\.be|youtube-nocookie\.com)/[^\s<>\"']+)",
    re.IGNORECASE,
)

_ANY_URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>\"']+", re.IGNORECASE)

_TRAILING_PUNCTUATION = ".,;:!?)]}>\"'"

_BARE_CHANNEL_RE = re.compile(r"(?<![A-Za-z0-9_-])(UC[A-Za-z0-9_-]{22})(?![A-Za-z0-9_-])")
_BARE_PLAYLIST_RE = re.compile(
    r"(?<![A-Za-z0-9_-])((?:PL|UU|OL)[A-Za-z0-9_-]{10,}|LL|WL)(?![A-Za-z0-9_-])"
)
_BARE_VIDEO_RE = re.compile(r"(?<![A-Za-z0-9_-])([A-Za-z0-9_-]{11})(?![A-Za-z0-9_-])")

_VIDEO_ID_RE = re.compile(r"[A-Za-z0-9_-]{11}")
_CHANNEL_ID_RE = re.compile(r"UC[A-Za-z0-9_-]{22}")


def _is_video_id(token: str) -> bool:
    return bool(_VIDEO_ID_RE.fullmatch(token))


def _looks_like_bare_video_id(token: str) -> bool:
    """Reject plain words and phone numbers when scanning bare tokens."""
    if not _is_video_id(token):
        return False
    has_letter = any(char.isalpha() for char in token)
    has_digit_or_upper = any(char.isdigit() or char.isupper() for char in token)
    return has_letter and has_digit_or_upper


def _classify_url(url: str) -> tuple[ItemKind, str, str] | None:
    """Return ``(kind, normalized_url, dedupe_key)`` or ``None``."""
    normalized = url if re.match(r"https?://", url, re.IGNORECASE) else f"https://{url}"
    try:
        parts = urlsplit(normalized)
    except ValueError:
        return None

    host = parts.netloc.lower()
    for prefix in ("www.", "m.", "music."):
        if host.startswith(prefix):
            host = host[len(prefix) :]
    if host not in {"youtube.com", "youtu.be", "youtube-nocookie.com"}:
        return None

    query = parse_qs(parts.query)
    segments = [segment for segment in parts.path.split("/") if segment]

    if host == "youtu.be":
        if segments and _is_video_id(segments[0]):
            return "video", normalized, segments[0]
        return None

    if not segments:
        if query.get("list"):
            return "playlist", normalized, query["list"][0]
        return None

    first = segments[0].lower()

    if first == "watch":
        if query.get("v"):
            video_id = query["v"][0]
            if _is_video_id(video_id):
                return "video", normalized, video_id
            return None
        if query.get("list"):
            return "playlist", normalized, query["list"][0]
        return None

    if first == "playlist":
        if query.get("list"):
            return "playlist", normalized, query["list"][0]
        return None

    if first in {"shorts", "live", "embed", "v"}:
        if len(segments) >= 2 and _is_video_id(segments[1]):
            return "video", normalized, segments[1]
        return None

    if first == "channel":
        if len(segments) >= 2 and _CHANNEL_ID_RE.fullmatch(segments[1]):
            return "channel", normalized, segments[1]
        return None

    if first in {"c", "user"}:
        if len(segments) >= 2:
            return "channel", normalized, segments[1]
        return None

    if first.startswith("@"):
        return "channel", normalized, first

    return None


def extract_items(text: str) -> list[ExtractedItem]:
    """Extract YouTube items from ``text``, preserving order and removing duplicates."""
    if not text:
        return []

    items: list[ExtractedItem] = []
    seen: set[tuple[ItemKind, str]] = set()

    def add(kind: ItemKind, value: str, source: str, key: str) -> None:
        dedupe_key = (kind, key)
        if dedupe_key in seen:
            return
        seen.add(dedupe_key)
        items.append(ExtractedItem(kind=kind, value=value, source=source, key=key))

    spans: list[tuple[int, int]] = []
    for match in _URL_RE.finditer(text):
        raw = match.group("url")
        spans.append((match.start(), match.end()))
        cleaned = raw.rstrip(_TRAILING_PUNCTUATION)
        if not cleaned:
            continue
        classified = _classify_url(cleaned)
        if classified is None:
            continue
        kind, value, key = classified
        add(kind, value, raw, key)

    # Mask every URL (YouTube or not) so bare-ID scanning never picks IDs out of links.
    for match in _ANY_URL_RE.finditer(text):
        spans.append((match.start(), match.end()))

    if spans:
        chars = list(text)
        for start, end in spans:
            for index in range(start, end):
                chars[index] = " "
        remainder = "".join(chars)
    else:
        remainder = text

    for match in _BARE_CHANNEL_RE.finditer(remainder):
        token = match.group(1)
        add("channel", token, token, token)

    for match in _BARE_PLAYLIST_RE.finditer(remainder):
        token = match.group(1)
        add("playlist", token, token, token)

    for match in _BARE_VIDEO_RE.finditer(remainder):
        token = match.group(1)
        if _looks_like_bare_video_id(token):
            add("video", token, token, token)

    return items
