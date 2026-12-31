from yt.subtitles import (
    language_family,
    original_language,
    select_bilibili_subtitles,
    select_youtube_subtitles,
)


def test_language_family_treats_region_and_orig_as_the_same_language():
    assert language_family("en-US") == "en"
    assert language_family("en") == "en"
    assert language_family("en-orig") == "en"
    assert language_family("zh-Hans") == "zh"
    assert language_family("ai-zh") == "zh"
    assert language_family("iw") == "he"


def test_original_language_prefers_the_marked_original_audio_track():
    info = {
        "formats": [
            {"acodec": "opus", "language": "es", "language_preference": -1},
            {"acodec": "mp4a", "language": "en-US", "language_preference": 10},
            {"acodec": "none", "language": None},
        ],
        "automatic_captions": {"en-orig": [{}], "es": [{}]},
    }
    assert original_language(info) == "en-US"


def test_original_language_uses_the_only_audio_language_when_unmarked():
    info = {
        "formats": [
            {"acodec": "mp4a", "language": "ja", "language_preference": -1},
            {"acodec": "mp4a", "language": "ja", "language_preference": -1},
        ]
    }
    assert original_language(info) == "ja"


def test_youtube_keeps_original_manual_subtitles_and_drops_translations():
    manual = {"en": [{}], "zh-CN": [{}], "ja": [{}], "live_chat": [{}]}
    automatic = {"en-orig": [{}], "zh-Hans": [{}]}
    selected_manual, selected_auto = select_youtube_subtitles(manual, automatic, "en-US")
    assert set(selected_manual) == {"en"}
    assert selected_auto == {}


def test_youtube_uses_original_auto_captions_when_manual_tracks_are_translations():
    manual = {"zh-CN": [{}], "en": [{}]}
    automatic = {"ja-orig": [{}], "ja": [{}], "zh-Hans": [{}]}
    selected_manual, selected_auto = select_youtube_subtitles(manual, automatic, "ja")
    assert selected_manual == {}
    assert set(selected_auto) == {"ja-orig"}


def test_youtube_without_manual_subtitles_keeps_only_orig_auto_captions():
    automatic = {"ja-orig": [{}], "ja": [{}], "en": [{}], "zh-Hans": [{}]}
    selected_manual, selected_auto = select_youtube_subtitles({}, automatic, "ja")
    assert selected_manual == {}
    assert set(selected_auto) == {"ja-orig"}


def test_bilibili_keeps_asr_original_and_drops_machine_translations():
    manual = {
        "danmaku": [{}],
        "ai-zh": [{}],
        "ai-en": [{}],
        "ai-ja": [{}],
    }
    tracks = [
        {"lan": "ai-zh", "type": 1, "ai_type": 0},
        {"lan": "ai-en", "type": 1, "ai_type": 1},
        {"lan": "ai-ja", "type": 1, "ai_type": 1},
    ]
    assert set(select_bilibili_subtitles(manual, tracks)) == {"ai-zh"}


def test_bilibili_prefers_original_human_subtitles_over_ai_and_translations():
    manual = {"zh-CN": [{}], "en-US": [{}], "ai-zh": [{}], "ai-en": [{}]}
    tracks = [
        {"lan": "zh-CN", "type": 0, "ai_type": 0},
        {"lan": "en-US", "type": 0, "ai_type": 0},
        {"lan": "ai-zh", "type": 1, "ai_type": 0},
        {"lan": "ai-en", "type": 1, "ai_type": 1},
    ]
    assert set(select_bilibili_subtitles(manual, tracks)) == {"zh-CN"}


def test_bilibili_keeps_a_single_human_language_when_original_is_unmarked():
    manual = {"danmaku": [{}], "ja": [{}]}
    tracks = [{"lan": "ja", "type": 0, "ai_type": 0}]
    assert set(select_bilibili_subtitles(manual, tracks)) == {"ja"}


def test_bilibili_drops_multilingual_human_subtitles_when_original_is_unknown():
    manual = {"ja": [{}], "zh-TW": [{}], "en-US": [{}]}
    tracks = [
        {"lan": "ja", "type": 0, "ai_type": 0},
        {"lan": "zh-TW", "type": 0, "ai_type": 0},
        {"lan": "en-US", "type": 0, "ai_type": 0},
    ]
    assert select_bilibili_subtitles(manual, tracks) == {}
