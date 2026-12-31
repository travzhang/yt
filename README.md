# yt

传入 YouTube 或 B 站视频链接，用 [yt-dlp](https://github.com/yt-dlp/yt-dlp) 下载到本地磁盘的 HTTP 服务（FastAPI）。

## 启动

需要 [uv](https://docs.astral.sh/uv/) 和 ffmpeg（`brew install ffmpeg`）。Python 依赖和 YouTube 解析所需的 Deno 由 uv 安装。

```bash
uv sync
uv run yt
```

服务监听 `http://127.0.0.1:8000`，交互式文档在 <http://127.0.0.1:8000/docs>。接口没有鉴权，只监听本机。

默认会读取 Chrome 的登录 cookies，首次下载时 macOS 可能弹出钥匙串授权。不需要登录态时可以关掉：

```bash
YT_DLP_COOKIES_FROM_BROWSER=none uv run yt
```

## 使用

自己试用可以直接跑脚本，它会提交任务、显示进度并打印文件路径（服务要先启动）：

```bash
uv run scripts/download.py                 # 运行后粘贴链接
uv run scripts/download.py '<链接>' --audio # 只要 mp3，链接要加引号
```

直接调接口：下载耗时较长，所以提交后立即返回任务，再用任务 `id` 查询结果。

```bash
# 下载视频
curl -X POST http://127.0.0.1:8000/downloads \
  -H 'Content-Type: application/json' \
  -d '{"url": "https://www.bilibili.com/video/BV1GJ411x7h7"}'

# 只要音频（mp3）
curl -X POST http://127.0.0.1:8000/downloads \
  -H 'Content-Type: application/json' \
  -d '{"url": "https://www.youtube.com/watch?v=jNQXAC9IVRw", "mode": "audio"}'

# 查询任务
curl http://127.0.0.1:8000/downloads/<id>
```

任务字段：

| 字段       | 说明                                                                     |
| ---------- | ------------------------------------------------------------------------ |
| `status`   | `queued` → `downloading` → `done` 或 `failed`                            |
| `progress` | 当前流的下载百分比。视频流和音频流分开下载，所以会从 0 到 100 走两遍     |
| `title`    | 视频标题，完成后才有                                                     |
| `file`     | 文件的绝对路径，完成后才有                                               |
| `subtitles` | 已保存的字幕文件绝对路径。没有字幕时为空列表                             |
| `error`    | 失败原因                                                                 |

支持 `youtube.com`、`youtu.be`、`bilibili.com`、`b23.tv` 及其子域名的单个视频。播放列表、合集、频道和直播会失败并给出原因；其他站点返回 422。

## 配置

通过环境变量设置，也可以写进文件后用 `uv run --env-file .env yt` 启动。

| 变量                          | 默认值        | 说明                                                                              |
| ----------------------------- | ------------- | --------------------------------------------------------------------------------- |
| `YT_DOWNLOAD_DIR`             | `./downloads` | 保存目录                                                                          |
| `YT_DLP_MAX_RES`              | `720`         | 分辨率上限，按短边计算，横竖屏通用                                                |
| `YT_DLP_COOKIES_FROM_BROWSER` | `chrome`      | 从哪个浏览器读取登录 cookies，`none` 表示不用                                     |
| `YT_DLP_COOKIES`              | 无            | Netscape 格式的 cookies 文件，设置后优先于浏览器                                  |
| `HTTPS_PROXY`                 | 无            | 代理地址，例如 Clash 的 `http://127.0.0.1:7890`                                   |

## 下载参数

参数定义在 `src/yt/downloader.py`，沿用 memshare 的 `services/worker/src/lib/yt-dlp.ts`。

| 模式    | 参数                                                                                               | 结果                                       |
| ------- | -------------------------------------------------------------------------------------------------- | ------------------------------------------ |
| `video` | `-S res:720,vcodec:h264,acodec:aac,ext:mp4 -f bv*+ba/b --merge-output-format mp4`                  | mp4，优先 H.264/AAC，QuickTime 可直接打开  |
| `audio` | `-f bestaudio/best --extract-audio --audio-format mp3`                                             | mp3                                        |
| 通用    | `--no-playlist --write-thumbnail --convert-thumbnails jpg --write-subs --write-auto-subs --sub-langs all --convert-subs srt` | 同名 `.jpg` 封面；有字幕时再写同名 `.srt` |

与 worker 的差异：

- YouTube 默认下载视频。worker 只取音频做转写，这里对应 `"mode": "audio"`。
- 去掉了 `-f` 里的 `height<=720` 限制。它会排除竖屏的 720x1280，只能选到 360x640；`-S res:720` 按短边计算，没有这个问题。
- 不写 `.info.json`，标题直接从 yt-dlp 的返回值读取。

## 行为说明

- 文件名为 `标题 [视频ID].mp4`。同名文件已存在时直接复用，所以调高 `YT_DLP_MAX_RES` 后要先删掉旧文件再下载。
- 字幕只保留原版语言，翻译轨不下载。字幕转成 `.srt`，文件名形如 `标题 [视频ID].ja-orig.srt`。B 站弹幕不下载。视频已经在本地时，再次下载仍会补上缺失的字幕，并去掉以前留下的翻译字幕。
- YouTube 用原声音轨或 `-orig` 自动字幕判断原片语言。有同语言的上传字幕时用上传字幕，否则用该语言的 `-orig` 自动字幕。
- B 站 AI 字幕里，语音识别原文会留下，机器翻译会丢掉。同语言的人工字幕优先于 AI 字幕。只有多语人工字幕、又没有 AI 原文轨时，接口不标明原片语言，这时不下载字幕。
- 最多同时下载 3 个，其余排队。
- 下载中的文件放在保存目录的 `.tmp` 里，完成后才移出来，所以保存目录里的都是完整文件。
- 任务记录只在内存里，重启后清空，已下载的文件不受影响。
- 停止服务会中断正在进行的下载。

## 常见问题

**YouTube 报 `Connection reset by peer`**：当前网络连不上视频服务器 `*.googlevideo.com`（网页能打开也可能如此）。设置 `HTTPS_PROXY`。

**YouTube 报 `Sign in to confirm you're not a bot`**：YouTube 要求这个 IP 登录，常见于代理出口。在 Chrome 登录 YouTube 并保持默认的 `YT_DLP_COOKIES_FROM_BROWSER=chrome`，或用 `YT_DLP_COOKIES` 指定导出的 cookies 文件。

**B 站报 `HTTP Error 412`**：触发了 B 站风控，通常是短时间请求太多。等一会儿再试，或换一个网络出口。

**YouTube 突然解析失败**：多半是站点改版，升级 yt-dlp：`uv lock --upgrade-package yt-dlp && uv sync`。

## 测试

```bash
uv run pytest
```

`tests/test_ytdlp_contract.py` 会访问 YouTube 和 B 站，确认字幕筛选依赖的字段还在：`-orig`、原声音轨的 `language_preference`，以及 B 站字幕的 `lan`、`type`、`ai_type`。这些字段变了，测试会失败。

GitHub Actions 使用官方的 `ubuntu-latest` runner，跑的也是这套真实测试，不用 mock。runner 上没有 Chrome，工作流会设置 `YT_DLP_COOKIES_FROM_BROWSER=none`。B 站字幕需要登录，把 Netscape 格式的 cookies 文件内容存进仓库 secret `YT_DLP_COOKIES`。没有这个 secret 时，B 站字幕测试会失败。来自 fork 的 pull request 读不到这个 secret。
