import json
import os
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal
from urllib.parse import parse_qs, urlparse

import yt_dlp

from yt.subtitles import (
    original_language,
    select_bilibili_subtitles,
    select_youtube_subtitles,
)

SUPPORTED_DOMAINS = ("youtube.com", "youtu.be", "bilibili.com", "b23.tv")
_SUBTITLE_EXTS = {".srt", ".vtt", ".ass"}

Mode = Literal["video", "audio"]


class _YoutubeDL(yt_dlp.YoutubeDL):
    """只下载原版语言字幕。"""

    def process_video_result(self, info_dict, download=True):
        # process_subtitles 拿不到完整 info，原片语言要从这里的音轨读取
        self._subtitle_info = info_dict
        return super().process_video_result(info_dict, download=download)

    def process_subtitles(self, video_id, normal_subtitles, automatic_captions):
        info = getattr(self, "_subtitle_info", None) or {}
        if _is_bilibili(info):
            manual = select_bilibili_subtitles(
                normal_subtitles, _bilibili_subtitle_tracks(self, info)
            )
            automatic = {}
        else:
            manual, automatic = select_youtube_subtitles(
                normal_subtitles,
                automatic_captions,
                original_language({**info, "automatic_captions": automatic_captions}),
            )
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
            selected = set(info.get("requested_subtitles") or {})
            return info["title"], media, _subtitle_files(media, selected)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def _subtitle_files(media: Path, languages: set[str] | None = None) -> list[Path]:
    """返回该视频的字幕。languages 给定时，删掉这次没有选中的旧字幕。"""
    found: list[Path] = []
    prefix = f"{media.stem}."
    for path in media.parent.iterdir():
        if not path.name.startswith(prefix) or path.suffix.lower() not in _SUBTITLE_EXTS:
            continue
        lang = path.name[len(prefix) : -len(path.suffix)]
        if languages is not None and lang not in languages:
            path.unlink()
            continue
        found.append(path)
    return sorted(found)


def _is_bilibili(info: dict[str, Any]) -> bool:
    key = f"{info.get('extractor_key') or ''} {info.get('extractor') or ''}".lower()
    return "bili" in key


def _bilibili_subtitle_tracks(
    ydl: yt_dlp.YoutubeDL, info: dict[str, Any]
) -> list[dict[str, Any]] | None:
    """读取 B 站字幕轨的 type 和 ai_type。yt-dlp 的字幕结果里没有这两项。"""
    url = info.get("webpage_url") or info.get("original_url") or ""
    if "/bangumi/" in url:
        return None
    bvid = _bilibili_bvid(info, url)
    if not bvid:
        return None
    try:
        view = _read_json(ydl, f"https://api.bilibili.com/x/web-interface/view?bvid={bvid}")
        data = view["data"]
        part = _bilibili_part(info, url)
        pages = data.get("pages") or []
        cid = pages[part - 1]["cid"] if pages else data["cid"]
        player = _read_json(
            ydl,
            "https://api.bilibili.com/x/player/wbi/v2"
            f"?aid={data['aid']}&cid={cid}",
        )
        return list(((player.get("data") or {}).get("subtitle") or {}).get("subtitles") or [])
    except Exception:
        # 读不到标记时，由筛选逻辑只保留能确定不是翻译的字幕
        return None


def _bilibili_bvid(info: dict[str, Any], url: str) -> str | None:
    for value in (info.get("id"), url):
        if not value:
            continue
        text = str(value)
        start = text.upper().find("BV")
        if start >= 0:
            return text[start : start + 12]
    return None


def _bilibili_part(info: dict[str, Any], url: str) -> int:
    query_part = parse_qs(urlparse(url).query).get("p", [None])[-1]
    if query_part and str(query_part).isdigit():
        return int(query_part)
    video_id = str(info.get("id") or "")
    if "_p" in video_id:
        suffix = video_id.rsplit("_p", 1)[-1]
        if suffix.isdigit():
            return int(suffix)
    return 1


def _read_json(ydl: yt_dlp.YoutubeDL, url: str) -> dict[str, Any]:
    return json.loads(ydl.urlopen(url).read())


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
