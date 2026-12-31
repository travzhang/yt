import os
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

import yt_dlp

SUPPORTED_DOMAINS = ("youtube.com", "youtu.be", "bilibili.com", "b23.tv")
# 弹幕和直播聊天不是字幕
_SKIP_SUB_LANGS = {"danmaku", "live_chat"}
_SUBTITLE_EXTS = {".srt", ".vtt", ".ass"}

Mode = Literal["video", "audio"]


class _YoutubeDL(yt_dlp.YoutubeDL):
    """有人工字幕时下载全部人工字幕；否则只下载原始语言的自动字幕。"""

    def process_subtitles(self, video_id, normal_subtitles, automatic_captions):
        manual = {
            lang: tracks
            for lang, tracks in (normal_subtitles or {}).items()
            if lang not in _SKIP_SUB_LANGS
        }
        automatic = {}
        if not manual:
            automatic = {
                lang: tracks
                for lang, tracks in (automatic_captions or {}).items()
                if lang.endswith("-orig")
            }
        return super().process_subtitles(video_id, manual, automatic)


class UnsupportedVideoError(Exception):
    pass


def is_supported_host(host: str) -> bool:
    return any(host == d or host.endswith(f".{d}") for d in SUPPORTED_DOMAINS)


def _cookies_args() -> list[str]:
    if cookie_file := os.getenv("YT_DLP_COOKIES", "").strip():
        return ["--cookies", cookie_file]
    browser = os.getenv("YT_DLP_COOKIES_FROM_BROWSER", "chrome").strip()
    if browser.lower() in ("", "0", "false", "off", "none"):
        return []
    return ["--cookies-from-browser", browser]


def _build_options() -> dict[Mode, dict[str, Any]]:
    """下载参数与 memshare 的 services/worker/src/lib/yt-dlp.ts 保持一致。

    用 CLI 参数经 parse_options 转换，而不是直接写 API 选项：
    两边可以逐项对照，并且能带上 CLI 的默认值（如重试 10 次，API 默认不重试）。
    """
    max_res = int(os.getenv("YT_DLP_MAX_RES", "720"))
    common = [
        *_cookies_args(),
        "--no-playlist",
        "--abort-on-error",  # CLI 默认只打印下载错误，这里需要抛出异常
        "--write-thumbnail",
        "--convert-thumbnails", "jpg",
        "--write-subs",
        "--write-auto-subs",
        "--sub-langs", "all",
        "--convert-subs", "srt",
        "--quiet",
        "--no-progress",
        "--color", "never",
        "-o", "%(title).180B [%(id)s].%(ext)s",
    ]  # fmt: skip
    video = [
        # res 按短边计算，横竖屏通用。不加 -f 的 height<= 限制：
        # 竖屏 720x1280 会被它排除，只能选到 360x640
        "-S", f"res:{max_res},vcodec:h264,acodec:aac,ext:mp4",
        "-f", "bv*+ba/b",
        "--merge-output-format", "mp4",
    ]  # fmt: skip
    audio = ["-f", "bestaudio/best", "--extract-audio", "--audio-format", "mp3"]
    return {
        "video": yt_dlp.parse_options([*common, *video]).ydl_opts,
        "audio": yt_dlp.parse_options([*common, *audio]).ydl_opts,
    }


# 导入时构建：环境变量写错会让服务启动失败，而不是等到下载时才报错
OPTIONS = _build_options()


def download(
    url: str,
    mode: Mode,
    dest_dir: Path,
    temp_dir: Path,
    on_progress: Callable[[dict[str, Any]], None],
) -> tuple[str, Path, list[Path]]:
    """下载单个视频到 dest_dir，返回 (标题, 文件路径, 字幕路径)。

    temp_dir 必须每次调用独占：同一视频并发下载时，yt-dlp 的 .part 文件名相同，会互相写坏。
    """
    options = {
        **OPTIONS[mode],
        "paths": {"home": str(dest_dir), "temp": str(temp_dir)},
        "progress_hooks": [on_progress],
    }
    temp_dir.mkdir(parents=True)
    try:
        if cookie_file := options.get("cookiefile"):
            # yt-dlp 退出时会回写 cookies 文件，并发任务共用一个文件会互相覆盖
            options["cookiefile"] = shutil.copy(cookie_file, temp_dir / "cookies.txt")
        with _YoutubeDL(options) as ydl:
            info = _resolve_single_video(ydl, url)
            info = ydl.process_ie_result(info, download=True)
            media = Path(info["requested_downloads"][0]["filepath"])
            return info["title"], media, _subtitle_files(media)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def _subtitle_files(media: Path) -> list[Path]:
    prefix = f"{media.stem}."
    return sorted(
        path
        for path in media.parent.iterdir()
        if path.name.startswith(prefix) and path.suffix.lower() in _SUBTITLE_EXTS
    )


def _resolve_single_video(ydl: yt_dlp.YoutubeDL, url: str) -> dict[str, Any]:
    # process=False 不会展开播放列表，避免频道/合集链接触发批量下载
    info = ydl.extract_info(url, download=False, process=False)
    while info.get("_type") in ("url", "url_transparent"):
        info = ydl.extract_info(
            info["url"], download=False, ie_key=info.get("ie_key"), process=False
        )

    if info.get("_type", "video") != "video":
        raise UnsupportedVideoError("只支持单个视频链接，不支持播放列表、合集或频道")
    if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming"):
        raise UnsupportedVideoError("不支持正在直播或尚未开始的视频")
    return info
