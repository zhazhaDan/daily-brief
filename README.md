# 每日经济简报（Daily Econ Brief）

每天北京时间 **08:35** 自动生成一份经济简报，推送（邮件 / Telegram / 飞书 / 企业微信），并可部署到 GitHub Pages 留档。

- 统计窗口：**昨天 15:00 ～ 今天 08:30**（Asia/Shanghai，**左闭右开**）
- 按**新闻发布时间**（非抓取时间）过滤；海外源正确换算时区
- 内容：① 隔夜新闻（5 分类）② 今日国内日程预告（仅 08:30 前已公开预告的国内事件）
- LLM 做摘要/分类/重要度（失败自动降级为原标题）
- 幂等：同一天重复运行只推一次
- 容错：单源失败只记日志，不影响整体

---

## 目录结构

```
daily-brief/
├── run.py                    # CLI 入口（--dry-run / --selftest / --fetch-check / --as-of）
├── sources.yaml              # RSS 源清单（可配置：增删改、启用停用、权威度）
├── requirements.txt          # 依赖（feedparser/requests/pyyaml/python-dotenv）
├── .env.example              # 全部环境变量模板
├── brief/
│   ├── config.py             # 环境变量 + yaml 装配 Settings；时间窗口定义
│   ├── timeutil.py           # 时间解析/时区换算（核心：一切统一到 Asia/Shanghai）
│   ├── fetch.py              # RSS 抓取（单源失败容错）
│   ├── llm.py                # LLM 摘要/分类/重要度 + 规则降级
│   ├── dedup.py              # 去重合并（URL + 标题 Jaccard，主来源按权威度）
│   ├── schedule.py           # 今日国内日程预告（仅 08:30 前公开的国内事件）
│   ├── render.py             # Markdown / 纯文本 / HTML 三格式渲染
│   ├── push.py               # 四渠道推送（各自独立容错）
│   ├── state.py              # 幂等标记 + 存档（data/<date>.marker.json）
│   └── pipeline.py           # 主管线串联
├── scripts/
│   └── build_site.py         # archive → 静态站点（GitHub Pages 用，零依赖）
├── .github/workflows/
│   └── daily-brief.yml       # cron 00:35 UTC + Pages 部署 + marker 回存
└── data/                     # 运行产物（gitignore；CI 上单独 job 回存）
    ├── <date>.marker.json    # 幂等标记
    └── archive/<date>.md     # 每日简报存档
```

## 实测可用的 RSS 源（2026-11-27 验证）

| 源 | 状态 | 说明 |
|---|---|---|
| 华尔街见闻 | ✅ | 60 条/次，更新频繁，覆盖隔夜窗口的主力 |
| 美联储 press_all | ✅ | UTC，央行政策第一手 |
| 欧央行 press | ✅ | UTC |
| CNBC Economy / TopNews / Asia | ✅ | UTC，三个频道 |
| MarketWatch | ✅ | UTC |
| 新浪财经/一财/界面/36氪 | ❌ | 空壳/反爬/404，已留占位配置 |

源全部在 `sources.yaml` 配置，改文件即可增删，无需动代码。国内源目前大面积失效是现实情况（反爬），主力靠华尔街见闻 + 海外源；后续可自行加入可用的国内源。

## 本地运行

```bash
cd daily-brief
python3.11 -m venv .venv && source .venv/bin/activate   # 可选
pip install -r requirements.txt

cp .env.example .env     # 填入至少一个推送渠道 + LLM key

# 1) 自测时间窗口（见下节）
python run.py --selftest

# 2) 检查各源连通性
python run.py --fetch-check

# 3) 试运行：生成不推送、不写幂等标记，正文打印到终端
python run.py --dry-run

# 4) 正式运行
python run.py
```

## 第一次运行怎么验证时间窗口过滤是否正确（自测方法）

**第一步：跑内置边界自测（硬证据）**

```bash
python run.py --selftest
```

输出 8 个断言，必须全 PASS。核心五条（设今天=T）：

| 输入发布时间 | 期望 |
|---|---|
| T-1日 14:59:00 | **排除**（早于窗口起点） |
| T-1日 15:00:00 | **保留**（左闭边界） |
| T-1日 15:01:00 | **保留** |
| T日 08:29:00 | **保留** |
| T日 08:30:00 | **排除**（右开边界） |

另三条验证海外 UTC 换算：UTC T-1日 06:59 = 北京 14:59 → 排除；UTC 07:01 = 北京 15:01 → 保留。

**第二步：端到端窗口验证（模拟时刻）**

用 `--as-of` 把运行时刻固定到当天 07:30，模拟真实 cron 场景：

```bash
# 假设今天是 2026-11-27
python run.py --dry-run --as-of "2026-11-27T08:35:00+08:00"
```

然后人工检查终端打印的简报：

1. `窗口=[2026-11-26 15:00:00+08:00, 2026-11-27 07:00:00+08:00)` —— 日志第一行就是这个
2. 每条新闻的「发布 xx-xx HH:MM」都落在 `[11-26 15:00, 11-27 07:00)`
3. 抽查边界：找一条发布时间是 `11-26 15:0x` 的条目 → 点开原文，原文页面的发布时间应是 26 日 15:0x（左闭生效）；不应出现任何 `11-27 07:00` 及之后的条目（右开生效）

**第三步：14:59 / 15:01 对照（最直接的验证方式）**

造两条假新闻直接测过滤函数（这步可以做成永久回归测试）：

```bash
python3 - <<'EOF'
import datetime as dt, sys; sys.path.insert(0, '.')
from brief.timeutil import parse_datetime, in_window, SHANGHAI_TZ
from brief.config import Window

w = Window()
start, end = w.range_for(dt.datetime(2026, 11, 27, 7, 30, tzinfo=SHANGHAI_TZ))

t1459 = parse_datetime("2026-11-26 14:59:00", "shanghai")   # 昨天 14:59
t1501 = parse_datetime("2026-11-26 15:01:00", "shanghai")   # 昨天 15:01
assert in_window(t1459, start, end) is False, "14:59 必须被排除"
assert in_window(t1501, start, end) is True,  "15:01 必须被保留"
print("PASS: 14:59 被排除 / 15:01 被保留")
EOF
```

## 部署（GitHub Actions + Pages）

1. **建仓库**：把 `daily-brief/` 目录内容推到 GitHub 仓库（main 分支）
2. **配 Secrets**（仓库 Settings → Secrets and variables → Actions），至少配一个渠道 + LLM：
   `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL`（可选）
   `SMTP_*` + `MAIL_TO`，或 `TELEGRAM_*`，或 `FEISHU_WEBHOOK_URL`，或 `WECOM_WEBHOOK_URL`
   （变量名与 `.env.example` 一一对应）
3. **开 Pages**：Settings → Pages → Source 选 **GitHub Actions**
4. **首次触发**：Actions → daily-brief → Run workflow 手动跑一次
5. 之后每天 `23:30 UTC = 北京 07:30` 自动运行。

> 注意 GitHub cron 有 5~15 分钟延迟，属平台行为。若要严格 07:30，可把 cron 提前到 `15 23 * * *`。

产物：
- 推送四渠道（配了的）
- `https://<user>.github.io/<repo>/` —— 简报网页存档，每条含可点击的原文链接
- `data/*.marker.json` 由 `commit-marker` job 回存到仓库 → **跨天幂等**

## 幂等说明

- 标记文件 `data/<date>.marker.json` 存在 → 当天跳过
- CI 上标记随 git 提交持久化；本地运行靠 `data/` 目录
- `--dry-run` 不写标记；`--force` 可强制重跑（会覆盖存档，但正常路径不会重复推送，因为标记在推送后写入）
- 极端情况：推送渠道全部失败也会写标记（避免网络故障时反复轰炸）；如需重推，删掉当天 marker 文件再跑

## 验收自查

| 验收项 | 满足方式 |
|---|---|
| 14:59 排除 / 15:01 保留 | `python run.py --selftest` 第 1、3 条断言；README「第三步」可直接复制运行 |
| 同一天跑两次只收一条 | 第二次运行读到 `data/<date>.marker.json` 直接 skip（已实测：第二次输出 `[幂等] 2026-11-27 已推送过，跳过`） |
| 某源 500 其余正常 | `fetch.py` 每源独立 try/except，失败记 warning 返回空列表；`sources.yaml` 里还有 enabled:false 的占位源证明整体不受影响 |
| 每条可回溯原文 | 渲染时每条输出 `[原文](link)`；`fetch.py` 里 `link` 不以 http 开头的条目直接丢弃；站点版是可点击超链接 |
