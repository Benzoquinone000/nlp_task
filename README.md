# Douyin NLP Crawler

面向 NLP 舆情分析课程任务的抖音文本数据爬虫。当前阶段从参考项目 `BettaFish/MindSpider/MediaCrawler` 中提取了抖音爬取核心，只保留抖音相关入口、登录、搜索、视频详情、评论、回复、创作者和文件/数据库存储能力。

> 仅用于课程学习与科研实验。运行时请控制频率和规模，只采集公开可见数据，不要用于商业、攻击、骚扰或绕过平台限制的用途。

## 当前能力

- 关键词搜索视频：抓取视频文案、作者、发布时间、IP 属地、互动数等。
- 指定视频深挖：按视频 URL、短链或视频 ID 抓取详情和评论。
- 创作者主页：按创作者主页 URL 或 `sec_user_id` 抓取作者信息和公开视频。
- 评论数据：支持一级评论、二级回复和回复关系字段。
- 数据保存：默认 JSONL，也支持 CSV、SQLite、MySQL、PostgreSQL、MongoDB。
- 原始响应：默认保存 `raw_data`，便于后续补字段和复现实验。
- 稳定性：请求限速、瞬时错误重试、分页保护和断点续爬。

## 快速运行

```bash
cd D:\NLP_proj\douyin_nlp_crawler
uv sync --frozen
uv run playwright install chromium
```

关键词搜索，默认会保存到 `data/douyin/jsonl/`：

```bash
uv run python main.py --type search --keywords "人工智能,校园生活" --lt qrcode --save_data_option json --get_comment true --get_sub_comment true --headless false
```

指定视频深挖：

```bash
uv run python main.py --type detail --specified_id "https://www.douyin.com/video/7525538910311632128" --lt qrcode --save_data_option json --get_comment true --get_sub_comment true --headless false
```

创作者主页：

```bash
uv run python main.py --type creator --creator_id "https://www.douyin.com/user/SEC_USER_ID" --lt qrcode --save_data_option json --get_comment true --headless false
```

Cookie 登录：

```bash
DOUYIN_COOKIE="your_cookie_string" uv run python main.py --type search --keywords "某个话题" --lt cookie --save_data_option json
```

Cookie 属于登录凭证，不要写入代码、日志或提交到版本库。

## Docker 运行

Docker 内部同样使用 `uv` 管理 Python 项目环境。

```bash
cd D:\NLP_proj\douyin_nlp_crawler
copy .env.example .env
docker compose build
docker compose run --rm douyin-crawler uv run python main.py --help
```

Docker 中推荐使用 Cookie 登录：

```bash
docker compose run --rm --no-deps -e DOUYIN_COOKIE douyin-crawler uv run python main.py --type search --keywords "人工智能,校园生活" --lt cookie --save_data_option json --get_comment true --get_sub_comment true --headless true
```

PowerShell 中先设置 `$env:DOUYIN_COOKIE`，Cookie 只通过环境变量传入，不会出现在命令参数和控制台配置中。

## Web 控制台

```bash
docker compose up -d --build crawler-ui
```

浏览器打开 `http://127.0.0.1:8000`。控制台支持关键词、指定视频和创作者模式，可配置登录方式、评论与回复，并查看实时日志和结果文件。

二维码首次登录步骤：

1. 在控制台选择“二维码”并启动任务。
2. 点击“打开登录浏览器”，进入 `http://127.0.0.1:7900` 提供的可见浏览器。
3. 在浏览器中扫码或手动完成交互验证码。
4. 登录状态会保存到 `browser_data/cdp_dy_user_data_dir/`，后续任务优先直接复用。

这种方式与参考项目一致：CDP 浏览器使用持久化用户目录。验证码由用户在可见浏览器中完成，项目不会自动绕过。

完整 Cookie 状态同时保存在 `browser_data/douyin_login_state.json`。Cookie 失效或需要切换账号时，点击控制台中的“重置登录状态”后重新登录。

指定视频深挖示例：

```bash
docker compose run --rm --no-deps -e DOUYIN_COOKIE douyin-crawler uv run python main.py --type detail --specified_id "https://www.douyin.com/video/7525538910311632128" --lt cookie --save_data_option json --get_comment true --get_sub_comment true --headless true
```

Cookie 登录仍可作为首次初始化或登录失效后的备用方式；成功写入的登录状态同样会保存在 CDP 用户目录中。

## 数据位置

默认 JSONL 文件：

- `data/douyin/jsonl/search_contents_YYYYMMDD_HHMMSS.jsonl`
- `data/douyin/jsonl/search_comments_YYYYMMDD_HHMMSS.jsonl`
- `data/douyin/jsonl/creator_creators_YYYYMMDD_HHMMSS.jsonl`

未完成任务的断点保存在 `data/checkpoints/`，任务正常完成后会自动删除。

核心字段包括：

- 视频：`aweme_id`, `title`, `desc`, `create_time`, `nickname`, `ip_location`, `liked_count`, `comment_count`, `share_count`, `source_keyword`, `raw_data`
- 评论：`comment_id`, `aweme_id`, `content`, `create_time`, `nickname`, `ip_location`, `like_count`, `parent_comment_id`, `reply_to_comment_id`, `reply_to_user_nickname`, `source_keyword`, `raw_data`
- 作者：`user_id`, `nickname`, `desc`, `ip_location`, `fans`, `follows`, `videos_count`, `raw_data`

## 重要配置

主要配置在 `config/base_config.py` 和 `config/dy_config.py`：

- `CRAWLER_MAX_NOTES_COUNT`：搜索模式最大视频数。
- `CRAWLER_MAX_COMMENTS_COUNT_SINGLENOTES`：单视频最大一级评论数。
- `ENABLE_GET_SUB_COMMENTS`：是否抓取二级回复。
- `CRAWLER_MAX_SLEEP_SEC`：请求间隔。
- `SAVE_LOGIN_STATE`：是否保存登录态到 `browser_data/`。
- `SAVE_RAW_DATA`：是否保留平台原始响应。
- `REQUEST_MAX_RETRIES`：网络错误、429 和 5xx 的最大尝试次数。
- `REQUEST_MIN_INTERVAL_SEC`：API 请求启动的最小间隔。
- `ENABLE_CHECKPOINT`：是否启用断点续爬。

## 后续计划

- 独立任务配置文件，避免手改 Python 配置。
- 独立清洗脚本，把 JSONL 转成 NLP 训练/分析表。
- 视频字幕/ASR 与弹幕采集。
- 接入情感分析、观点抽取和舆情预警模块。
