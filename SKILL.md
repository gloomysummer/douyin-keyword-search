---
name: douyin-keyword-search
description: 抖音关键词搜索自动化采集工具，支持验证码自动处理、分页采集、结果持久化，适合批量采集"理财票"等关键词的抖音内容信息
---

# 抖音关键词搜索采集 Skill

基于 Playwright 浏览器自动化的抖音 PC 端搜索采集工具。支持验证码自动识别（点击型 + 旋转拼图型）、"最新发布"筛选、多页滚动加载、结果去重与持久化；开启作者补抓后，还可以补齐用户名称、粉丝数、性别、地域、简介，并按“简介手机号优先、否则拼接置顶 3 个作品封面再 OCR”的规则识别手机号。

---

## 一、环境配置（首次使用必读）

### 1. 安装 Python 依赖

```bash
cd /path/to/this/skill
pip install -r requirements.txt
```

### 2. 安装 Playwright 浏览器

```bash
playwright install chromium
```

### 3. 配置环境变量

```bash
cp .env.example .env
vi .env
```

| 环境变量 | 必填 | 用途 | 说明 |
|----------|------|------|------|
| `CAPTCHA_TOKEN` | ✅ | jfbym 验证码识别 API Token | 从 [jfbym.com](http://www.jfbym.com) 获取 |
| `CAPTCHA_API_URL` | 否 | 验证码 API 地址 | 默认 `http://api.jfbym.com/api/YmServer/customApi` |
| `BROWSER_HEADLESS` | 否 | 是否无头模式 | 默认 `false`（首次需手动登录，后续可改为 `true`） |
| `MAX_PAGES` | 否 | 每次搜索最多采集页数 | 默认 `3` |
| `API_PORT` | 否 | API 服务端口 | 默认 `8010` |

---

## 二、核心能力

### 能力 1：搜索采集

对指定关键词在抖音搜索页执行自动化采集，返回视频标题、发布者昵称、发布时间。

### 能力 1.1：作者画像补抓

当请求中设置 `include_author_profile=true` 时，会额外进入作者搜索页/主页补抓以下公开信息：
- 作者昵称、抖音号、粉丝数、获赞数、简介
- 性别、地域/IP 属地
- 如果简介里直接包含手机号，优先直接使用
- 如果简介里没有手机号，再截取主页置顶的 3 个作品封面，横向拼接成一张图后做 OCR；命中 11 位手机号则返回

### 能力 2：验证码处理

自动检测并处理抖音的两种验证码：
- **点击型验证码**（type 30101）：截图 → jfbym API 识别坐标 → 自动点击
- **旋转拼图验证码**（type 90015）：提取内外圈图片 → API 识别角度 → 自动拖动滑块

### 能力 3：登录态持久化

浏览器用户数据保存在 `browser_data/` 目录，首次手动登录后，后续重启服务无需重新登录。

### 能力 4：结果持久化与查询

采集结果以 JSONL 格式存储在 `data/search_results.jsonl`，支持按关键词模糊查询。

---

## 三、使用方式

### 方式 A：通过 API 服务（推荐，适合批量任务）

**关键规则（必须遵守）**：
- 不要把中文关键词直接拼进 `/results/search?keyword=...` URL
- 查询结果优先用 `python scripts/query_saved_results.py "<关键词>"`
- 提交并等待完成优先用 `python scripts/submit_and_wait.py "<关键词>" --timeout 120`
- 只有在必须手工调 HTTP 时，才用 `curl --get --data-urlencode`

#### 1. 启动服务

```bash
cd /path/to/this/skill
python run.py
```

服务启动后，浏览器会自动打开并预加载抖音首页。

#### 2. 首次登录（仅第一次）

服务启动后，在弹出的浏览器中**手动登录抖音账号**。登录态会自动保存，后续无需重复登录。

#### 3. 提交搜索任务

```bash
# 提交单个关键词
curl -X POST http://localhost:8010/search \
  -H "Content-Type: application/json" \
  -d '{"keyword": "青岛胶州湾 理财票"}'

# 提交关键词并补抓作者画像
curl -X POST http://localhost:8010/search \
  -H "Content-Type: application/json" \
  -d '{"keyword": "青岛胶州湾 理财票", "include_author_profile": true, "include_author_ip_location": true}'

# 返回：{"success": true, "message": "任务已添加到队列", "request_id": "req_20260310_..."}
```

推荐给 Agent 或需要稳定等待结果的场景：

```bash
python scripts/submit_and_wait.py "青岛胶州湾 理财票" --timeout 120
```

#### 4. 查询任务状态

```bash
curl http://localhost:8010/task/{request_id}
```

#### 5. 查询采集结果

```bash
# 通过辅助脚本查询（推荐，自动处理 URL 编码并输出摘要）
python scripts/query_saved_results.py "理财票"

# 按关键词模糊搜索（直接调 API 时必须使用 --data-urlencode）
curl --get "http://localhost:8010/results/search" \
  --data-urlencode "keyword=理财票" \
  --data-urlencode "limit=100"

# 列出所有已采集的关键词
curl "http://localhost:8010/results/keywords?limit=200"
```

#### 6. 队列管理

```bash
# 查看队列状态
curl http://localhost:8010/queue/status

# 暂停队列
curl -X POST http://localhost:8010/queue/pause

# 恢复队列
curl -X POST http://localhost:8010/queue/resume
```

### 方式 B：通过命令行脚本（适合单次使用）

```bash
cd /path/to/this/skill
python scripts/search_cli.py "理财票" --max-pages 3

# 补抓作者画像 + IP 属地
python scripts/search_cli.py "理财票" --max-pages 3 --include-author-profile --include-author-ip-location
```

脚本会启动浏览器、执行搜索、输出 JSON 结果到标准输出，同时追加到 `data/search_results.jsonl`。

### 方式 B2：通过辅助脚本（推荐给 Agent）

```bash
cd /path/to/this/skill
python scripts/submit_and_wait.py "理财票" --timeout 120
python scripts/query_saved_results.py "理财票"
```

这组脚本适合在其他 Skill 中串联调用：
- `submit_and_wait.py` 负责提交任务并轮询到完成
- `query_saved_results.py` 负责查询已落盘结果并输出摘要
- 避免中文关键词直接拼接到 URL 中，减少 `Invalid HTTP request received` 异常

### 方式 C：通过前端面板

启动服务后访问 `http://localhost:8010/ui`，提供：
- 关键词输入 + 提交
- Excel 批量导入关键词
- 已采集关键词列表（双击可查看历史结果）
- 历史结果搜索

---

## 四、API 接口速览

| 方法 | 路径 | 说明 |
|------|------|------|
| `POST` | `/search` | 提交搜索任务，body: `{"keyword": "xxx"}` |
| `GET` | `/task/{request_id}` | 查询任务状态与结果 |
| `GET` | `/queue/status` | 队列概况（队列大小、是否在处理、是否暂停） |
| `POST` | `/queue/pause` | 暂停任务队列 |
| `POST` | `/queue/resume` | 恢复任务队列 |
| `GET` | `/results/search?keyword=&limit=` | 按关键词模糊查询持久化结果 |
| `GET` | `/results/keywords?keyword=&limit=` | 列出已采集关键词 |
| `GET` | `/ui` | 前端操作面板 |
| `GET` | `/health` | 健康检查 |
| `GET` | `/docs` | Swagger API 文档 |

---

## 五、结果数据格式

每条采集结果包含以下字段：

```json
{
  "title": "视频标题文本",
  "nickname": "发布者昵称",
  "published_at": "发布时间（如：3天前、2025-01-15）",
  "author_nickname": "作者昵称",
  "author_followers_count": "粉丝数",
  "author_gender": "女",
  "author_region": "浙江",
  "author_bio": "作者简介",
  "author_phone_number": "13800138000"
}
```

说明：
- `author_*` 字段仅在 `include_author_profile=true` 时返回
- `author_phone_number` 优先来自简介；如果简介无手机号，则退回到“置顶 3 个作品封面横向拼接后 OCR”

完整任务记录（JSONL 中每行）：

```json
{
  "request_id": "req_20260310_145900_123456",
  "keyword": "理财票",
  "status": "completed",
  "created_at": "2026-03-10T14:59:00",
  "started_at": "2026-03-10T14:59:01",
  "completed_at": "2026-03-10T14:59:30",
  "result": {
    "keyword": "理财票",
    "count": 25,
    "data": [
      {"title": "...", "nickname": "...", "published_at": "..."}
    ]
  },
  "error": null,
  "saved_at": "2026-03-10T06:59:30"
}
```

---

## 六、工作流程（Agent 使用指南）

当需要采集"理财票"相关信息时，按以下步骤操作：

### Step 1：启动服务

```bash
cd <skill_directory>
# 安装依赖（首次）
pip install -r requirements.txt
playwright install chromium

# 启动服务
python run.py
```

### Step 2：等待浏览器就绪

服务启动后等待日志输出"浏览器初始化完成"。  
⚠️ **首次使用**需在弹出的浏览器窗口中手动登录抖音账号。

### Step 3：提交采集任务

```bash
# 单个关键词
curl -X POST http://localhost:8010/search \
  -H "Content-Type: application/json" \
  -d '{"keyword": "理财票"}'

# 也可以提交更具体的关键词
curl -X POST http://localhost:8010/search \
  -H "Content-Type: application/json" \
  -d '{"keyword": "商业承兑汇票 理财"}'
```

### Step 4：查询结果

```bash
# 等待任务完成后查询（推荐）
python scripts/query_saved_results.py "理财票"

# 如果必须直连 HTTP，务必 URL 编码
curl --get "http://localhost:8010/results/search" \
  --data-urlencode "keyword=理财票" \
  --data-urlencode "limit=100"
```

### Step 5：分析结果

拿到 JSON 结果后，可以：
- 提取高频标题关键词
- 统计发布者分布
- 分析发布时间趋势
- 整理为结构化报告

---

## 七、配置项说明

所有配置在 `app/core/config.py` 中，可通过 `.env` 覆盖：

| 配置项 | 默认值 | 说明 |
|--------|--------|------|
| `BROWSER_HEADLESS` | `false` | 无头模式（首次需 false 以便登录） |
| `BROWSER_TIMEOUT` | `30000` | 浏览器操作超时（毫秒） |
| `BROWSER_WIDTH` / `HEIGHT` | `1920` / `1080` | 浏览器窗口尺寸 |
| `MIN_DELAY` / `MAX_DELAY` | `2` / `5` | 操作间随机延迟（秒） |
| `MAX_RETRY_COUNT` | `3` | 最大重试次数 |
| `CAPTCHA_MAX_RETRY` | `3` | 验证码最大重试次数 |
| `MAX_PAGES` | `3` | 每次搜索最多采集页数 |
| `SCROLL_DELAY` | `2` | 翻页滚动延迟（秒） |
| `QUEUE_MAX_SIZE` | `100` | 队列最大任务数 |
| `PROCESSING_TIMEOUT` | `300` | 单任务处理超时（秒） |
| `API_PORT` | `8010` | API 服务端口 |

---

## 八、项目结构

```
douyin-keyword-search/
├── SKILL.md                     # 本文件：Skill 指令
├── _meta.json                   # Skill 元数据
├── .env.example                 # 环境变量模板
├── .env                         # 实际配置（不提交）
├── .gitignore                   # Git 忽略规则
├── requirements.txt             # Python 依赖
├── run.py                       # API 服务启动入口
├── app/
│   ├── __init__.py
│   ├── main.py                  # FastAPI 应用入口
│   ├── core/
│   │   ├── __init__.py
│   │   ├── config.py            # 全局配置
│   │   └── logging_config.py    # 日志配置
│   ├── api/
│   │   ├── __init__.py
│   │   └── routes.py            # API 路由
│   └── services/
│       ├── browser_manager.py   # Playwright 浏览器管理
│       ├── captcha_solver.py    # 验证码检测与处理
│       ├── douyin_scraper.py    # 抖音搜索爬虫逻辑
│       ├── storage.py           # JSONL 持久化
│       └── task_manager.py      # FIFO 任务队列
├── scripts/
│   └── search_cli.py            # 命令行单次搜索脚本
├── static/
│   └── index.html               # 前端操作面板
├── data/                        # 采集结果存储目录
│   └── search_results.jsonl     # 持久化结果（自动创建）
└── browser_data/                # 浏览器用户数据（登录态）
```

---

## 九、常见问题

| 问题 | 原因 | 解决 |
|------|------|------|
| 浏览器启动失败 | Playwright 浏览器未安装 | `playwright install chromium` |
| 需要登录 | 首次使用或登录态过期 | 在浏览器窗口手动登录，登录态保存在 `browser_data/` |
| 验证码处理失败 | Token 余额不足或网络问题 | 检查 `CAPTCHA_TOKEN` 余额，确保网络通畅 |
| 搜索结果为空 | 抖音页面改版导致选择器失效 | 检查日志，更新 `douyin_scraper.py` 中的 CSS 选择器 |
| 端口被占用 | 旧服务未关闭 | `lsof -i :8010` 找到进程并 kill |
| 服务器上无界面 | headless=false 但无 X Server | 设置 `BROWSER_HEADLESS=true`（需提前登录好） |

---

## 十、注意事项

1. **首次使用必须在有图形界面的环境中启动**（headless=false），手动登录抖音账号
2. 登录成功后，`browser_data/` 会保存登录态，后续可切换到 headless 模式
3. 验证码 API（jfbym）需要付费，请确保 Token 有余额
4. 抖音有反爬机制，建议控制采集频率（默认配置已做了随机延迟）
5. 抖音前端经常改版，如果采集失败请检查 CSS 选择器是否需要更新
