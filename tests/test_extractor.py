"""Tests for YouTube URL and ID extraction."""

from __future__ import annotations

import pytest

from bot.extractor import extract_items

VIDEO_ID = "dQw4w9WgXcQ"
CHANNEL_ID = "UCuAXFkgsw1L7xaCfnd5JJOw"
PLAYLIST_ID = "PLFgquLnL59alCl_2TQvOiD5Vgm1hCaGSI"


def kinds_and_values(text: str) -> list[tuple[str, str]]:
    return [(item.kind, item.value) for item in extract_items(text)]


@pytest.mark.parametrize(
    "url",
    [
        f"https://www.youtube.com/watch?v={VIDEO_ID}",
        f"https://youtube.com/watch?v={VIDEO_ID}",
        f"https://m.youtube.com/watch?v={VIDEO_ID}&t=42s",
        f"https://music.youtube.com/watch?v={VIDEO_ID}",
        f"https://youtu.be/{VIDEO_ID}",
        f"https://youtu.be/{VIDEO_ID}?si=abc",
        f"https://www.youtube.com/shorts/{VIDEO_ID}",
        f"https://www.youtube.com/live/{VIDEO_ID}",
        f"https://www.youtube.com/embed/{VIDEO_ID}",
        f"https://www.youtube-nocookie.com/embed/{VIDEO_ID}",
        f"youtube.com/watch?v={VIDEO_ID}",
    ],
)
def test_video_urls(url: str) -> None:
    items = extract_items(url)
    assert len(items) == 1
    assert items[0].kind == "video"
    assert VIDEO_ID in items[0].value


@pytest.mark.parametrize(
    "url",
    [
        f"https://www.youtube.com/playlist?list={PLAYLIST_ID}",
        f"https://youtube.com/playlist?list={PLAYLIST_ID}&si=xyz",
    ],
)
def test_playlist_urls(url: str) -> None:
    items = extract_items(url)
    assert len(items) == 1
    assert items[0].kind == "playlist"


def test_watch_url_with_list_is_video() -> None:
    items = extract_items(f"https://www.youtube.com/watch?v={VIDEO_ID}&list={PLAYLIST_ID}")
    assert len(items) == 1
    assert items[0].kind == "video"


@pytest.mark.parametrize(
    "url",
    [
        f"https://www.youtube.com/channel/{CHANNEL_ID}",
        "https://www.youtube.com/@SomeHandle",
        "https://www.youtube.com/@SomeHandle/videos",
        "https://www.youtube.com/c/SomeName",
        "https://www.youtube.com/user/SomeUser",
    ],
)
def test_channel_urls(url: str) -> None:
    items = extract_items(url)
    assert len(items) == 1
    assert items[0].kind == "channel"


def test_bare_video_id() -> None:
    assert kinds_and_values(f"please download {VIDEO_ID}") == [("video", VIDEO_ID)]


def test_bare_channel_and_playlist_ids() -> None:
    assert kinds_and_values(CHANNEL_ID) == [("channel", CHANNEL_ID)]
    assert kinds_and_values(PLAYLIST_ID) == [("playlist", PLAYLIST_ID)]


def test_plain_words_are_not_video_ids() -> None:
    assert extract_items("hello world this is a normal sentence") == []
    assert extract_items("12345678901") == []


def test_multiple_items_and_dedupe() -> None:
    text = (
        f"https://youtu.be/{VIDEO_ID} and "
        f"https://www.youtube.com/watch?v={VIDEO_ID} plus "
        f"https://www.youtube.com/playlist?list={PLAYLIST_ID}"
    )
    items = extract_items(text)
    assert [(item.kind, item.value) for item in items] == [
        ("video", f"https://youtu.be/{VIDEO_ID}"),
        ("playlist", f"https://www.youtube.com/playlist?list={PLAYLIST_ID}"),
    ]


def test_trailing_punctuation_is_stripped() -> None:
    items = extract_items(f"Watch this: https://youtu.be/{VIDEO_ID}.")
    assert len(items) == 1
    assert items[0].value == f"https://youtu.be/{VIDEO_ID}"


def test_non_youtube_urls_ignored() -> None:
    assert extract_items("https://example.com/watch?v=dQw4w9WgXcQ") == []
    assert extract_items("https://notyoutube.com/watch?v=dQw4w9WgXcQ") == []


def test_empty_text() -> None:
    assert extract_items("") == []
