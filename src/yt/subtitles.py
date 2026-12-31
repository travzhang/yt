"""挑选原版语言字幕，丢掉翻译轨。"""

from typing import Any

# 弹幕和直播聊天不是字幕
SKIP_SUB_LANGS = {"danmaku", "live_chat"}
# yt-dlp 给 YouTube 原声音轨的 language_preference
ORIGINAL_AUDIO_PREFERENCE = 10
_LANGUAGE_ALIASES = {"iw": "he", "in": "id", "ji": "yi"}


def language_family(code: str) -> str:
    """把字幕或音轨代码收成同一种语言。en-US、en、en-orig、ai-zh 分别得到 en 和 zh。"""
    normalized = code.lower().replace("_", "-")
    if normalized.endswith("-orig"):
        normalized = normalized[: -len("-orig")]
    if normalized.startswith("ai-"):
        normalized = normalized[3:]
    primary = normalized.split("-", 1)[0]
    return _LANGUAGE_ALIASES.get(primary, primary)


def original_language(info: dict[str, Any]) -> str | None:
    """从 YouTube 音轨和 -orig 自动字幕判断原片语言。判断不了时返回 None。"""
    audio = [
        fmt
        for fmt in info.get("formats") or []
        if fmt.get("acodec") not in (None, "none") and fmt.get("language")
        and fmt.get("language_preference") != -10
        and not str(fmt["language"]).endswith("-desc")
    ]
    marked = [
        fmt["language"]
        for fmt in audio
        if fmt.get("language_preference") == ORIGINAL_AUDIO_PREFERENCE
    ]
    if marked:
        return marked[0]

    languages = {fmt["language"] for fmt in audio}
    if len(languages) == 1:
        return next(iter(languages))

    for lang in info.get("automatic_captions") or {}:
        if lang.endswith("-orig"):
            return lang[: -len("-orig")]
    return None


def select_youtube_subtitles(
    manual: dict[str, Any] | None,
    automatic: dict[str, Any] | None,
    language: str | None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """留下原版语言的上传字幕；没有这种上传字幕时，改留 -orig 自动字幕。"""
    manual = _without_skipped(manual)
    automatic = automatic or {}
    orig_auto = {
        lang: tracks for lang, tracks in automatic.items() if lang.endswith("-orig")
    }

    if language:
        manual_orig = {
            lang: tracks
            for lang, tracks in manual.items()
            if language_family(lang) == language_family(language)
        }
        if manual_orig:
            return manual_orig, {}
        return {}, {
            lang: tracks
            for lang, tracks in orig_auto.items()
            if language_family(lang) == language_family(language)
        }

    if orig_auto:
        return {}, orig_auto
    if _language_families(manual) <= 1:
        return manual, {}
    return {}, {}


def select_bilibili_subtitles(
    manual: dict[str, Any] | None,
    tracks: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    """留下原版语言字幕。

    tracks 是 B 站播放器接口里的字幕列表。yt-dlp 目前不保留 type 和 ai_type，
    所以翻译轨要靠这份原始数据识别：type 1 且 ai_type 0 是语音识别原文，
    ai_type 1 是机器翻译。人工上传的字幕没有原文标记。
    """
    manual = _without_skipped(manual)
    # None 表示没读到标记。只有一种语言时可以留下，多种语言时无法排除翻译。
    if not tracks:
        return manual if _language_families(manual) <= 1 else {}

    by_lang = {track["lan"]: track for track in tracks if track.get("lan")}
    asr = [
        lang
        for lang, track in by_lang.items()
        if track.get("type") == 1 and track.get("ai_type") == 0 and lang in manual
    ]
    translated = {
        lang for lang, track in by_lang.items() if track.get("ai_type") == 1
    }
    human = {
        lang: data
        for lang, data in manual.items()
        if lang not in translated and by_lang.get(lang, {}).get("type") != 1
    }

    language = language_family(asr[0]) if asr else None
    if language is None and _language_families(human) == 1:
        language = language_family(next(iter(human)))

    if language is None:
        return {}

    human_orig = {
        lang: data
        for lang, data in human.items()
        if language_family(lang) == language
    }
    if human_orig:
        return human_orig
    return {lang: manual[lang] for lang in asr if lang in manual}


def _without_skipped(subtitles: dict[str, Any] | None) -> dict[str, Any]:
    return {
        lang: tracks
        for lang, tracks in (subtitles or {}).items()
        if lang not in SKIP_SUB_LANGS
    }


def _language_families(subtitles: dict[str, Any]) -> int:
    return len({language_family(lang) for lang in subtitles})
