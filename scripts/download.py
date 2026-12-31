"""提交下载任务并等待完成。需要先在另一个终端启动服务: uv run yt

uv run scripts/download.py                 # 运行后粘贴链接
uv run scripts/download.py '<链接>'         # 链接要加引号，否则 zsh 会解析其中的 ? 和 &
uv run scripts/download.py '<链接>' --audio # 只要 mp3
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.request

BASE_URL = "http://127.0.0.1:8000"

# 访问本机服务，不走 HTTP_PROXY 或系统代理
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def call(path: str, body: dict | None = None) -> dict:
    request = urllib.request.Request(
        BASE_URL + path,
        data=json.dumps(body).encode() if body else None,
        headers={"Content-Type": "application/json"},
    )
    try:
        with opener.open(request, timeout=10) as response:
            return json.load(response)
    except urllib.error.HTTPError as e:
        detail = json.load(e)["detail"]
        sys.exit(
            f"请求被拒绝: {detail if isinstance(detail, str) else detail[0]['msg']}"
        )
    except urllib.error.URLError as e:
        sys.exit(f"连不上 {BASE_URL}，先启动服务: uv run yt ({e.reason})")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("url", nargs="?", help="YouTube 或 B 站视频链接")
    parser.add_argument("--audio", action="store_true", help="只下载音频 (mp3)")
    args = parser.parse_args()

    url = args.url or input("视频链接: ").strip()
    job = call("/downloads", {"url": url, "mode": "audio" if args.audio else "video"})
    print(f"任务 {job['id']}")

    while job["status"] in ("queued", "downloading"):
        print(f"\r{job['status']} {job['progress']:5.1f}%", end="", flush=True)
        time.sleep(0.5)
        job = call(f"/downloads/{job['id']}")
    print()

    if job["status"] == "failed":
        sys.exit(f"下载失败: {job['error']}")
    print(f"{job['title']}\n{job['file']}")
    for subtitle in job.get("subtitles") or []:
        print(subtitle)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\n已停止等待；已提交的任务会在服务端继续下载")
