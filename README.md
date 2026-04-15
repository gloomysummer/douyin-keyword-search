# 🎬 抖音关键词搜索采集技能 - 零基础教程

> 📦 技能版本：v1.0  
> 📅 更新时间：2026-03-11  
> 👥 适合人群：Python 初学者、数据采集新手

---

## 📌 一、这个技能能做什么？

✅ **自动化采集抖音视频数据**：输入关键词（如"理财票"），自动采集视频标题、发布者、发布时间  
✅ **自动处理验证码**：遇到验证码自动识别，无需人工干预  
✅ **登录态可恢复**：首次扫码登录后会额外导出 `browser_state.json`，即使 profile 损坏也可恢复  
✅ **支持批量任务**：可以一次性提交几十个关键词，自动排队采集  
✅ **数据自动保存**：采集结果自动保存到文件，随时查询
✅ **作者画像补抓**：可额外获取名称、粉丝数量、性别、地域、简介，并按“简介手机号优先、否则拼接置顶 3 个作品封面再 OCR”的规则识别手机号

---

## 📦 二、快速开始（5 分钟上手）

### 前置要求
- Python 3.8+（推荐 3.11）
- 能访问外网（需要下载浏览器）
- 一个抖音账号（首次登录用）

### Step 1：解压文件
```bash
# 把压缩包解压到任意目录
unzip douyin-keyword-search.zip
cd douyin-keyword-search
```

### Step 2：安装依赖
```bash
# 安装 Python 库
pip install -r requirements.txt

# 安装 Playwright 浏览器（会自动下载 Chromium）
playwright install chromium
```

### Step 3：配置验证码 API
1. 访问 http://www.jfbym.com 注册账号
2. 充值后获取 Token（一般 10 元够用很久）
3. 编辑 `.env` 文件：
```bash
vi .env
```
修改这一行：
```env
CAPTCHA_TOKEN=你的_token_填在这里
```

### Step 4：首次登录（仅第一次！）
```bash
python scripts/server_login.py
```

**关键步骤**：
1. 脚本会使用 `browser_data/` 启动 Playwright Chromium
2. 在浏览器中**手动登录你的抖音账号**
3. 登录成功后脚本会自动导出 `browser_state.json`
4. 后续服务启动时会优先使用现有 profile，若 Cookies 库损坏则回退到 `browser_state.json` 恢复

✅ 登录成功！后续无需重复扫码。

### Step 5：切换到无头模式（可选）
编辑 `.env` 文件：
```env
BROWSER_HEADLESS=true
```

### Step 6：开始采集！
```bash
# 重新启动服务（后台运行）
python run.py &

# 提交搜索任务
curl -X POST http://localhost:8010/search \
  -H "Content-Type: application/json" \
  -d '{"keyword": "理财票"}'

# 提交搜索任务并补抓作者画像
curl -X POST http://localhost:8010/search \
  -H "Content-Type: application/json" \
  -d '{"keyword": "理财票", "include_author_profile": true, "include_author_ip_location": true}'

# 查看采集结果
curl "http://localhost:8010/results/search?keyword=理财票&limit=100"
```

---

## 🚀 三、常用命令速查

### 提交任务
```bash
# 单个关键词
curl -X POST http://localhost:8010/search \
  -H "Content-Type: application/json" \
  -d '{"keyword": "商业承兑汇票"}'

# 单个关键词 + 作者画像补抓
curl -X POST http://localhost:8010/search \
  -H "Content-Type: application/json" \
  -d '{"keyword": "商业承兑汇票", "include_author_profile": true, "include_author_ip_location": true}'

# 多个关键词（循环提交）
for kw in "理财票" "商票贴现" "票据中介"; do
  curl -X POST http://localhost:8010/search \
    -H "Content-Type: application/json" \
    -d "{\"keyword\": \"$kw\"}"
done
```

### 查询结果
```bash
# 按关键词查询
curl "http://localhost:8010/results/search?keyword=理财票&limit=100"

# 查看所有采集过的关键词
curl "http://localhost:8010/results/keywords?limit=200"
```

### 任务管理
```bash
# 查看队列状态
curl http://localhost:8010/queue/status

# 暂停队列
curl -X POST http://localhost:8010/queue/pause

# 恢复队列
curl -X POST http://localhost:8010/queue/resume
```

### 前端面板（推荐新手使用）
访问 http://localhost:8010/ui
- 可视化界面，无需记命令
- 支持 Excel 批量导入关键词
- 可查看历史采集结果

---

## 📊 四、返回数据格式

每条采集结果包含：
```json
{
  "title": "视频标题文本",
  "nickname": "发布者昵称",
  "published_at": "3天前",
  "author_nickname": "作者昵称",
  "author_followers_count": "3.4万",
  "author_gender": "女",
  "author_region": "浙江",
  "author_bio": "作者简介",
  "author_phone_number": "13800138000"
}
```

说明：
- `author_*` 字段需要在请求体中设置 `include_author_profile=true`
- `author_phone_number` 优先来自简介；如果简介没有手机号，则退回到“置顶 3 个作品封面横向拼接后 OCR”

完整响应示例：
```json
{
  "keyword": "理财票",
  "count": 25,
  "data": [
    {
      "title": "商票贴现流程详解",
      "nickname": "票据圈老炮儿",
      "published_at": "2 天前"
    },
    {
      "title": "理财票避坑指南",
      "nickname": "金融小课堂",
      "published_at": "1 周前"
    }
  ]
}
```

---

## ⚠️ 五、常见问题（必看！）

### Q1：浏览器启动失败
**错误信息**：`Executable doesn't exist at ...`  
**解决方法**：
```bash
playwright install chromium
```

### Q2：一直提示需要登录
**原因**：`browser_data/` 目录被删除或损坏  
**解决方法**：
1. 修改 `.env`：`BROWSER_HEADLESS=false`
2. 重启服务：`python run.py`
3. 在浏览器中重新登录抖音
4. 登录成功后停止服务，改回 `headless=true`

### Q3：验证码处理失败
**原因**：Token 余额不足或网络问题  
**解决方法**：
1. 登录 jfbym.com 检查余额
2. 确保服务器能访问外网
3. 检查 `.env` 中 Token 是否正确

### Q4：采集结果为空
**可能原因**：
- 抖音页面改版，CSS 选择器失效
- 关键词太冷门，确实没有结果
- 账号被抖音风控

**解决方法**：
1. 查看日志：`tail -f douyin_search.log`
2. 尝试更换关键词
3. 降低采集频率

### Q5：端口被占用
**错误信息**：`Address already in use`  
**解决方法**：
```bash
# 查找占用端口的进程
lsof -i :8010

# 杀掉进程
kill -9 <PID>
```

---

## 🔧 六、配置项说明

编辑 `.env` 文件：

| 配置项 | 默认值 | 说明 |
|--------|--------|------|
| `CAPTCHA_TOKEN` | 必填 | jfbym 验证码 API Token |
| `BROWSER_HEADLESS` | `false` | 无头模式（首次登录用 false） |
| `MAX_PAGES` | `3` | 每次搜索最多采集几页 |
| `API_PORT` | `8010` | API 服务端口 |

---

## 📁 七、目录结构

```
douyin-keyword-search/
├── README.md                  # 本教程
├── SKILL.md                   # 技能详细说明
├── .env                       # 配置文件（自己填 Token）
├── .env.example               # 配置模板
├── requirements.txt           # Python 依赖
├── run.py                     # 启动脚本
├── app/                       # 核心代码
│   ├── main.py                # API 服务入口
│   └── services/              # 服务层
│       ├── browser_manager.py # 浏览器管理
│       ├── captcha_solver.py  # 验证码处理
│       └── douyin_scraper.py  # 抖音爬虫
├── scripts/                   # 工具脚本
│   └── search_cli.py          # 命令行采集脚本
├── static/                    # 前端文件
│   └── index.html             # Web 面板
├── data/                      # 数据存储
│   └── search_results.jsonl   # 采集结果
└── browser_data/              # 浏览器数据（⚠️ 重要！别删）
```

---

## 💡 八、使用建议

1. **首次使用**：务必在有图形界面的环境登录（`headless=false`）
2. **Token 充值**：jfbym 验证码 API 需要付费，建议先充 10 元测试
3. **采集频率**：不要短时间内采集太多关键词，容易被抖音风控
4. **数据备份**：定期备份 `data/search_results.jsonl` 文件
5. **不要删除**：`browser_data/` 目录保存登录态，删除后需重新登录

---

## 🆘 九、获取帮助

遇到问题？
1. 查看日志：`tail -f douyin_search.log`
2. 检查配置：`cat .env`
3. 重启服务：先 `Ctrl+C` 停止，再 `python run.py` 启动

---

## 📝 十、更新日志

- **v1.0 (2026-03-11)**：初始版本
  - 支持关键词搜索采集
  - 自动处理验证码
  - 登录态持久化
  - REST API + Web 面板

---

**祝你使用愉快！** 🎉

有问题随时联系技能提供者～


### 登录态巡检
```bash
curl http://localhost:8010/login/status
curl -X POST http://localhost:8010/login/snapshot
```

- `GET /login/status`：返回当前是否判定为已登录、cookie 数量、快照文件路径
- `POST /login/snapshot`：强制导出一次 `browser_state.json`，建议在手动确认登录后执行
