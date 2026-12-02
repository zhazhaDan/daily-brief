"""LLM 摘要/分类/重要度。失败降级为原标题 + 规则分类。

接口约定：OpenAI 兼容 /chat/completions（base_url 可指向任意兼容网关）。
无 API Key 或调用失败 → 降级模式，简报照常生成。
"""
from __future__ import annotations

import json
import logging
import re

import requests

log = logging.getLogger("brief.llm")

CATEGORIES = ["宏观数据", "货币与政策", "市场与行情", "行业与公司", "国际市场"]

SYSTEM_PROMPT = """你是经济新闻编辑。对输入的新闻列表逐条输出 JSON：
{"items":[{"idx":0,"category":"宏观数据|货币与政策|市场与行情|行业与公司|国际市场",
"summary":"不超过60字的中文客观摘要","importance":1-5,"is_econ":true}]}
规则：
- importance：央行利率决议/重磅宏观数据/重大政策=5；常规宏观数据=4；重要公司/市场动向=3；一般行业=2；边缘=1
- 国常会/政治局/央行决议这类政策新闻：summary 必须包含具体措施内容（如"部署X项措施，涉及…""通过《…》"），不能只复述"召开了会议"
- is_econ=false 的情形（将被过滤，从严判定）：
  * 纯行情快照："A股收盘/午盘收盘/期货收盘/涨跌数据罗列/某指数涨X%"这类无分析无事件的价格播报
  * 单条小国数据快讯：仅一句"土耳其GDP+3%"式播报，无背景无影响分析
  * 纯广告、标题党、社会新闻
- 长文报道(华尔街见闻文章类)与碎快讯要区分：快讯默认 importance 不超过 2，除非是重磅事件首发
- summary 只陈述事实，优先使用 deep_text(原文正文)里的细节；不用惊叹号、不夸张、不使用"重磅/震惊"等词
- 严格输出 JSON，不要 markdown 代码块"""


def _chat(settings, messages: list[dict]) -> str:
    resp = requests.post(
        f"{settings.llm_base_url.rstrip('/')}/chat/completions",
        headers={"Authorization": f"Bearer {settings.llm_api_key}"},
        json={
            "model": settings.llm_model,
            "messages": messages,
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
        },
        timeout=90,
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"]


def _strip_fences(s: str) -> str:
    s = s.strip()
    m = re.search(r"```(?:json)?\s*(.+?)```", s, re.S)
    if m:
        s = m.group(1).strip()
    return s


# 纯行情快照特征(不进简报)
_MARKET_SNAPSHOT_RE = re.compile(
    r"(A股收盘|A股午盘|午盘收盘|收盘.*涨|收盘.*跌|期货收盘|涨跌互现|"
    r"三大指数|沪指.*[+\x2d－]\d|收盘报|开盘报|盘中.*%|"
    r"环比.*前值|同比.*预期.*前值|"
    r"^【?商品期货|^【?股指期货)"
)


def _is_market_snapshot(title: str) -> bool:
    """纯行情/数据快照:收盘播报、单条小数据。这些不进简报。

    注意区分: 公司业绩新闻(含公司主体词)不是快照。
    """
    t = title.strip()
    # 公司/机构主体 → 不是快照(是业绩/公司新闻)
    if re.search(r"公司|科技|集团|银行|证券|企业|有限|股份", t):
        return False
    # 单句数据播报(含"环比/同比"且很短)
    if len(t) < 40 and re.search(r"环比|同比", t) and re.search(r"[\d.]+%", t):
        return True
    return bool(_MARKET_SNAPSHOT_RE.search(t))


def enrich(items: list[dict], settings, batch_size: int = 30) -> list[dict]:
    """批量做摘要/分类/重要度。降级时保留原 title，分类走规则。

    items: fetch 出的标准化条目（已过窗口过滤）
    返回：附加 category / summary / importance / is_econ 字段的列表
    分批调用(每批30条),避免单次请求过大/超时。
    """
    if not items:
        return []
    if not settings.llm_api_key:
        log.info("未配置 LLM_API_KEY，走降级模式（原标题+规则分类）")
        return [_fallback(i) for i in items]

    # 规则预过滤: 纯行情快照不浪费 LLM 调用
    filtered = [i for i in items if not _is_market_snapshot(i["title"])]
    dropped = len(items) - len(filtered)
    if dropped:
        log.info("预过滤纯行情快照: 丢弃 %d 条", dropped)
    items = filtered

    out: list[dict] = []
    for start in range(0, len(items), batch_size):
        batch = items[start : start + batch_size]
        out.extend(_enrich_batch(batch, settings, start))
        log.info("LLM 批次完成: %d/%d", min(start + batch_size, len(items)), len(items))
    return out


def _enrich_batch(items: list[dict], settings, idx_offset: int) -> list[dict]:
    payload = [
        {
            "idx": i,
            "title": it["title"],
            "text": it["summary_raw"][:800],
            "deep_text": it.get("deep_text", "")[:1500],  # 重点新闻的原文正文
            "source": it["source"],
        }
        for i, it in enumerate(items)
    ]
    try:
        content = _chat(
            settings,
            [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": json.dumps({"news": payload}, ensure_ascii=False)},
            ],
        )
        data = json.loads(_strip_fences(content))
        got: dict[int, dict] = {int(x["idx"]): x for x in data.get("items", [])}
    except Exception as e:
        log.warning("LLM 调用/解析失败，全部降级: %s", e)
        return [_fallback(i) for i in items]

    out = []
    for i, it in enumerate(items):
        g = got.get(i)
        if not g or g.get("summary") is None:
            out.append(_fallback(it))
            continue
        cat = str(g.get("category", "")).strip()
        if cat not in CATEGORIES:
            cat = _rule_category(it)
        try:
            imp = int(g.get("importance", 2))
        except (TypeError, ValueError):
            imp = 2
        out.append(
            {
                **it,
                "category": cat,
                "summary": str(g.get("summary", "")).strip()[:80] or it["title"],
                "importance": max(1, min(5, imp)),
                "is_econ": bool(g.get("is_econ", True)),
            }
        )
    return out


# ---------- 降级：规则分类 ----------

_KW = {
    "宏观数据": ["GDP", "CPI", "PPI", "PMI", "社会融资", "社融", "进出口", "出口", "进口", "失业率", "就业", "规模以上工业", "消费", "固定资产投资", "统计局", "宏观数据", "贸易数据", "财政收支"],
    "货币与政策": ["央行", "人民银行", "美联储", "降息", "加息", "利率", "LPR", "MLF", "逆回购", "存款准备金", "降准", "货币政策", "财政部", "国务院", "发改委", "证监会", "监管", "政策", "税"],
    "市场与行情": ["A股", "港股", "美股", "恒生", "道琼斯", "纳斯达克", "标普", "国债", "汇率", "离岸人民币", "美元指数", "原油", "黄金", "期货", "收盘", "指数"],
    "国际市场": ["美国", "欧洲", "欧元区", "日本", "英国", "欧央行", "国际", "G7", "世贸", "IMF", "全球"],
    "行业与公司": ["公司", "集团", "股份", "发布", "财报", "营收", "利润", "收购", "融资", "IPO", "上市", "芯片", "汽车", "地产", "新能源", "银行", "保险", "科技"],
}


def _rule_category(item: dict) -> str:
    text = item["title"] + " " + item.get("summary_raw", "")
    scores = {c: 0 for c in CATEGORIES}
    for cat, kws in _KW.items():
        for kw in kws:
            if kw in text:
                scores[cat] += 1
    best = max(scores, key=scores.get)
    return best if scores[best] > 0 else "行业与公司"


def _fallback(item: dict) -> dict:
    return {
        **item,
        "category": _rule_category(item),
        "summary": item["title"],
        "importance": 2,
        "is_econ": True,
    }
