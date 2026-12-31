"""锁住字幕筛选依赖的 yt-dlp 接口。字段改名或含义变化时，这些用例应失败。"""

import inspect

import pytest
import yt_dlp

from yt.downloader import OPTIONS, _YoutubeDL, _bilibili_subtitle_tracks
from yt.subtitles import (
    ORIGINAL_AUDIO_PREFERENCE,
    original_language,
    select_bilibili_subtitles,
    select_youtube_subtitles,
)

YOUTUBE_JA = "https://www.youtube.com/watch?v=lN4JphW0u9I"
YOUTUBE_DUBBED = "https://www.youtube.com/watch?v=aircAruvnKk"
BILIBILI_AI = "https://www.bilibili.com/video/BV1Tct1ztE26/"
BILIBILI_HUMAN = "https://www.bilibili.com/video/BV1GJ411x7h7"


def _extract(url: str) -> dict:
    opts = {
        **OPTIONS["video"],
        "skip_download": True,
        "quiet": True,
        "no_warnings": True,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        return ydl.extract_info(url, download=False)


def test_ytdlp_subtitle_hooks_keep_the_signature_we_override():
    assert list(inspect.signature(yt_dlp.YoutubeDL.process_subtitles).parameters) == [
        "self",
        "video_id",
        "normal_subtitles",
        "automatic_captions",
    ]
    assert list(inspect.signature(yt_dlp.YoutubeDL.process_video_result).parameters) == [
        "self",
        "info_dict",
        "download",
    ]


def test_ytdlp_still_parses_the_subtitle_options_we_pass():
    opts = yt_dlp.parse_options(
        ["--write-subs", "--write-auto-subs", "--sub-langs", "all", "--convert-subs", "srt"]
    ).ydl_opts
    assert opts["writesubtitles"] is True
    assert opts["writeautomaticsub"] is True
    assert opts["subtitleslangs"] == ["all"]
    converters = [
        pp
        for pp in opts.get("postprocessors") or []
        if pp.get("key") == "FFmpegSubtitlesConvertor"
    ]
    assert converters and converters[0]["format"] == "srt"


@pytest.fixture(scope="module")
def youtube_ja():
    return _extract(YOUTUBE_JA)


@pytest.fixture(scope="module")
def youtube_dubbed():
    return _extract(YOUTUBE_DUBBED)


@pytest.fixture(scope="module")
def bilibili_ai():
    return _extract(BILIBILI_AI)


@pytest.fixture(scope="module")
def bilibili_human():
    return _extract(BILIBILI_HUMAN)


def test_youtube_marks_original_auto_captions_with_orig_suffix(youtube_ja):
    automatic = youtube_ja.get("automatic_captions") or {}
    manual = {
        lang: tracks
        for lang, tracks in (youtube_ja.get("subtitles") or {}).items()
        if lang != "live_chat"
    }
    assert "ja-orig" in automatic
    assert any(lang != "ja-orig" and not lang.endswith("-orig") for lang in automatic)
    assert manual == {}
    assert original_language(youtube_ja) == "ja"
    selected_manual, selected_auto = select_youtube_subtitles(
        youtube_ja.get("subtitles"), automatic, original_language(youtube_ja)
    )
    assert selected_manual == {}
    assert set(selected_auto) == {"ja-orig"}


def test_youtube_marks_original_audio_and_lists_translated_manual_subtitles(youtube_dubbed):
    audio = [
        fmt
        for fmt in youtube_dubbed.get("formats") or []
        if fmt.get("acodec") not in (None, "none")
    ]
    original = [
        fmt for fmt in audio if fmt.get("language_preference") == ORIGINAL_AUDIO_PREFERENCE
    ]
    manual = youtube_dubbed.get("subtitles") or {}
    automatic = youtube_dubbed.get("automatic_captions") or {}

    assert original, "原声音轨缺少 language_preference=10"
    assert original_language(youtube_dubbed) == original[0]["language"]
    assert any(str(lang).endswith("-orig") for lang in automatic)
    assert "en" in manual
    assert any(lang != "en" and not str(lang).startswith("en") for lang in manual)

    selected_manual, selected_auto = select_youtube_subtitles(
        manual, automatic, original_language(youtube_dubbed)
    )
    assert set(selected_manual) == {"en"}
    assert selected_auto == {}


def test_bilibili_ai_tracks_stay_in_subtitles_and_expose_ai_type(bilibili_ai):
    manual = bilibili_ai.get("subtitles") or {}
    assert "danmaku" in manual
    assert "ai-zh" in manual
    assert any(lang.startswith("ai-") and lang != "ai-zh" for lang in manual)
    assert not bilibili_ai.get("automatic_captions")
    assert bilibili_ai.get("language") is None

    with yt_dlp.YoutubeDL({**OPTIONS["video"], "quiet": True}) as ydl:
        tracks = _bilibili_subtitle_tracks(ydl, bilibili_ai)
    assert tracks, "B 站播放器接口没有返回字幕轨"
    by_lang = {track["lan"]: track for track in tracks}
    assert by_lang["ai-zh"]["type"] == 1
    assert by_lang["ai-zh"]["ai_type"] == 0
    translated = [track for track in tracks if track.get("ai_type") == 1]
    assert translated
    assert set(select_bilibili_subtitles(manual, tracks)) == {"ai-zh"}

    opts = {**OPTIONS["video"], "skip_download": True, "quiet": True, "no_warnings": True}
    with _YoutubeDL(opts) as ydl:
        selected = ydl.extract_info(BILIBILI_AI, download=False)
    assert set(selected.get("requested_subtitles") or {}) == {"ai-zh"}


def test_bilibili_human_translations_have_no_original_marker(bilibili_human):
    manual = bilibili_human.get("subtitles") or {}
    langs = {lang for lang in manual if lang != "danmaku"}
    assert "en-US" in langs
    assert len({lang.split("-")[0] for lang in langs}) > 1

    with yt_dlp.YoutubeDL({**OPTIONS["video"], "quiet": True}) as ydl:
        tracks = _bilibili_subtitle_tracks(ydl, bilibili_human)
    assert tracks
    assert all(track.get("type") == 0 for track in tracks)
    assert all(track.get("ai_type") != 1 for track in tracks)
    # 多语人工字幕没有原文标记，筛选结果应为空，而不是把翻译一起留下
    assert select_bilibili_subtitles(manual, tracks) == {}


def test_service_selects_original_subtitles_through_overridden_ytdlp():
    opts = {**OPTIONS["video"], "skip_download": True, "quiet": True, "no_warnings": True}
    with _YoutubeDL(opts) as ydl:
        info = ydl.extract_info(YOUTUBE_DUBBED, download=False)
    assert set(info.get("requested_subtitles") or {}) == {"en"}
