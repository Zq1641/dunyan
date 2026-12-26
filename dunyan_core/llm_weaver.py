"""
遁言（Dunyan）通用自定义 LLM 命理润色编织器（零外部依赖）：
- 不限厂商，100% 支持用户自由配置任意大模型：
  * openai     : 标准 OpenAI 兼容协议（DeepSeek / OpenAI / 通义千问 / Kimi / 智谱 / OpenRouter / 本地 Ollama 等）
  * anthropic  : Anthropic Messages 协议（Claude 等）
  * gemini     : Google Gemini 原生 generateContent 协议
- 不在本地硬性拦截任何模型名称，始终直连用户配置的接口并返回真实服务端诊断信息。
- 零明文外发铁律：仅向 LLM 发送纯汉字命理锚点词、所选宫名与八字，绝不外发英文明文或密钥。
- 双阶段防撞词自愈闭环：模型过渡句若意外撞到 4096 词海中的其他词，自动定位并局部替换修正。
"""

from __future__ import annotations

import json
import os
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple


@dataclass
class LLMConfig:
    mode: str = "offline"          # "offline"（纯本地无大模型） | "llm"（自定义大模型润色）
    protocol: str = "openai"       # "openai" | "anthropic" | "gemini"
    base_url: str = ""
    api_key: str = ""
    model: str = ""
    timeout_sec: int = 60

    def is_ready(self) -> bool:
        return (
            self.mode == "llm"
            and bool(self.base_url.strip())
            and bool(self.model.strip())
        )


_SYSTEM_PROMPT = (
    "你是一位精通子平八字与传统命理的国学批命大师。"
    "用户会提供一批按严格先后顺序排列的二字命理核心词，你需要将它们自然流畅地融入一篇典雅、通顺、像真人大师手笔的纯汉字命理解读散文中。\n"
    "必须严格遵守以下五条铁律：\n"
    "1. 必须按原始先后顺序、一字不改地保留全部给定的二字核心词，严禁遗漏、严禁改字、严禁调换顺序；\n"
    "2. 在输出时，请将每一个给定的二字核心词用书名号《》包裹（例如：此造观之，《勋峻》之象已显，复得《朋契》相辅），程序会在展示前自动去除《》；\n"
    "3. 除《》与常规中文标点（，。；：）外，全文只能使用纯汉字，严禁出现任何英文、数字、Markdown 符号或解释说明；\n"
    "4. 连接过渡句要自然流畅，多用常见白话或虚词（如：观其命局、细推流年、大抵、可见、若能、宜顺势、切莫急躁、自当渐佳、久则有成），尽量少用生僻古风二字术语；\n"
    "5. 分成 4 个自然段（可使用【总论】【运势】【详批】【寄语】作为段首），总字数控制在 350~550 汉字左右。"
)


def _build_ssl_context() -> ssl.SSLContext:
    """严格校验证书链，兼容 macOS 系统根证书路径（绝不降级为跳过证书校验）。"""
    for ca in ("/etc/ssl/cert.pem", "/private/etc/ssl/cert.pem"):
        if os.path.exists(ca):
            try:
                return ssl.create_default_context(cafile=ca)
            except Exception:
                pass
    return ssl.create_default_context()


def _validate_http_url(url: str) -> str:
    """严格限制仅允许 http/https 协议，防止非预期协议访问本地文件。"""
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"非法 API 地址（仅允许 http/https）: {url}")
    return url.strip()


def _is_local_url(url: str) -> bool:
    """判断目标 URL 是否指向本机回环地址（用于本地 Ollama / LM Studio / llama.cpp 等）。"""
    try:
        parsed = urllib.parse.urlparse(url.strip())
        host = (parsed.hostname or "").strip().lower()
        return host in ("127.0.0.1", "localhost", "::1", "0.0.0.0")
    except Exception:
        return False


def _open_url(req: urllib.request.Request, timeout: float, ctx: ssl.SSLContext, url: str):
    """本机回环地址强制绕过系统代理直连，避免 macOS 代理劫持 127.0.0.1/localhost。"""
    if _is_local_url(url):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        return opener.open(req, timeout=timeout)
    return urllib.request.urlopen(req, timeout=timeout, context=ctx)


def _resolve_openai_url(base_url: str) -> str:
    base = base_url.strip().rstrip("/")
    if base.endswith("/chat/completions") or base.endswith("/api/chat"):
        return base
    parsed = urllib.parse.urlparse(base)
    if _is_local_url(base) and (parsed.path or "").strip("/") == "":
        return base + "/v1/chat/completions"
    return base + "/chat/completions"


def _resolve_anthropic_url(base_url: str) -> str:
    base = base_url.strip().rstrip("/")
    if base.endswith("/messages"):
        return base
    if base.endswith("/v1"):
        return base + "/messages"
    return base + "/v1/messages"


def _resolve_gemini_url(base_url: str, model: str, api_key: str) -> str:
    base = base_url.strip().rstrip("/")
    if ":generateContent" in base:
        url = base
    else:
        url = f"{base}/models/{urllib.parse.quote(model.strip())}:generateContent"
    if api_key.strip():
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}key={urllib.parse.quote(api_key.strip())}"
    return url


def _http_call(
    config: LLMConfig,
    messages: List[dict],
    temperature: float = 0.35,
    timeout_override: Optional[float] = None,
) -> str:
    proto = (config.protocol or "openai").strip().lower()
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "DunyanApp/1.0",
    }

    fallback_payload: Optional[dict] = None
    if proto == "anthropic":
        url = _resolve_anthropic_url(config.base_url)
        sys_parts = [m["content"] for m in messages if m["role"] == "system"]
        chat_msgs = [m for m in messages if m["role"] != "system"]
        payload = {
            "model": config.model.strip(),
            "max_tokens": 1200,
            "temperature": temperature,
            "messages": chat_msgs,
        }
        if sys_parts:
            payload["system"] = "\n".join(sys_parts)
        headers["anthropic-version"] = "2023-06-01"
        if config.api_key.strip():
            headers["x-api-key"] = config.api_key.strip()
    elif proto == "gemini":
        url = _resolve_gemini_url(config.base_url, config.model, config.api_key)
        sys_parts = [m["content"] for m in messages if m["role"] == "system"]
        contents = []
        for m in messages:
            if m["role"] == "system":
                continue
            role = "model" if m["role"] == "assistant" else "user"
            contents.append({"role": role, "parts": [{"text": m["content"]}]})
        payload = {
            "contents": contents,
            "generationConfig": {"temperature": temperature},
        }
        if sys_parts:
            payload["systemInstruction"] = {"parts": [{"text": "\n".join(sys_parts)}]}
    else:
        url = _resolve_openai_url(config.base_url)
        payload = {
            "model": config.model.strip(),
            "temperature": temperature,
            "stream": False,
            "messages": messages,
        }
        if _is_local_url(url):
            # 抑制本地 Ollama/vLLM 思考模型的冗长推理链并限制最大输出长度
            fallback_payload = {
                "model": config.model.strip(),
                "temperature": temperature,
                "stream": False,
                "max_tokens": 2048,
                "messages": messages,
            }
            payload["max_tokens"] = 2048
            payload["think"] = False
            payload["reasoning_effort"] = "none"
        if config.api_key.strip():
            headers["Authorization"] = f"Bearer {config.api_key.strip()}"

    safe_url = _validate_http_url(url)
    effective_timeout = (
        float(timeout_override)
        if timeout_override is not None
        else (max(config.timeout_sec, 90) if _is_local_url(safe_url) else config.timeout_sec)
    )
    ctx = _build_ssl_context()

    def _send(body_dict: dict) -> str:
        req = urllib.request.Request(
            safe_url,
            data=json.dumps(body_dict, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with _open_url(req, timeout=effective_timeout, ctx=ctx, url=safe_url) as resp:
            raw = resp.read().decode("utf-8")
            data = json.loads(raw)
            if proto == "anthropic":
                blocks = data.get("content", [])
                return "".join(b.get("text", "") for b in blocks if b.get("type") == "text").strip()
            if proto == "gemini":
                parts = data["candidates"][0]["content"]["parts"]
                return "".join(p.get("text", "") for p in parts).strip()
            msg = data["choices"][0]["message"]
            content = (msg.get("content") or "").strip()
            reasoning = (msg.get("reasoning") or msg.get("reasoning_content") or "").strip()
            if not content and reasoning:
                raise RuntimeError(
                    "模型将全部输出消耗在内部思考中，未生成正文（如 qwen3-vl:2b 等默认思考模型）；"
                    "建议切换为 gemma4:e4b 或 qwen2.5:7b 等非思考指令模型"
                )
            return content

    try:
        try:
            return _send(payload)
        except urllib.error.HTTPError as e:
            if e.code == 400 and fallback_payload is not None:
                # 兼容不支持 think / reasoning_effort 参数的本地服务
                return _send(fallback_payload)
            raise
    except urllib.error.HTTPError as e:
        err_body = ""
        try:
            err_body = e.read().decode("utf-8", errors="ignore")[:260]
        except Exception:
            pass
        hint = {
            400: "请求参数被拒",
            401: "API Key 无效或鉴权失败",
            402: "账户余额不足",
            403: "无访问权限或地区受限",
            404: "接口路径或模型 ID 不存在",
            429: "触发速率限制",
        }.get(e.code, "服务端返回错误")
        raise RuntimeError(f"HTTP {e.code}（{hint}）| {err_body}") from e
    except (TimeoutError, socket.timeout) as e:
        raise RuntimeError(
            f"请求超时（>{int(effective_timeout)}s），模型响应过慢或处于深度思考循环"
        ) from e
    except urllib.error.URLError as e:
        if isinstance(e.reason, (TimeoutError, socket.timeout)):
            raise RuntimeError(
                f"请求超时（>{int(effective_timeout)}s），模型响应过慢或处于深度思考循环"
            ) from e
        raise RuntimeError(f"网络/TLS 连接失败：{e.reason}") from e
    except (KeyError, IndexError, json.JSONDecodeError) as e:
        raise RuntimeError(f"响应解析失败：{e}") from e


def test_llm_connection(config: LLMConfig) -> Tuple[bool, str]:
    """直连测试用户自定义的 LLM 接口，返回真实连通结果或精准报错。"""
    if not config.base_url.strip():
        return False, "请先填写 API Base URL"
    if not config.model.strip():
        return False, "请先填写模型 ID"
    try:
        reply = _http_call(
            config,
            [{"role": "user", "content": "请只回复两个字：连通"}],
            temperature=0.0,
        )
        return True, f"连接成功（{config.model} 回复：{reply[:16]}）"
    except Exception as exc:
        return False, str(exc)


def discover_llm_models(config: LLMConfig) -> Tuple[bool, List[str], str]:
    """自动探测并拉取可用模型列表（兼容 OpenAI /v1/models 与本地 Ollama /api/tags）。"""
    base = config.base_url.strip().rstrip("/")
    if not base:
        return False, [], "请先填写 API Base URL"
    try:
        _validate_http_url(base)
    except ValueError as exc:
        return False, [], str(exc)

    proto = (config.protocol or "openai").strip().lower()
    if proto in ("anthropic", "gemini"):
        return False, [], "当前协议暂不支持自动拉取列表，请直接填写模型 ID"

    parsed = urllib.parse.urlparse(base)
    candidates: List[str] = []
    if base.endswith("/chat/completions"):
        candidates.append(base[: -len("/chat/completions")] + "/models")
    elif _is_local_url(base) and (parsed.path or "").strip("/") == "":
        candidates.append(base + "/v1/models")
    else:
        candidates.append(base + "/models")

    if _is_local_url(base) and parsed.scheme and parsed.netloc:
        ollama_tags = f"{parsed.scheme}://{parsed.netloc}/api/tags"
        if ollama_tags not in candidates:
            candidates.append(ollama_tags)

    headers = {
        "Accept": "application/json",
        "User-Agent": "DunyanApp/1.0",
    }
    if config.api_key.strip():
        headers["Authorization"] = f"Bearer {config.api_key.strip()}"

    ctx = _build_ssl_context()
    last_error = "未能获取到可用模型列表"
    for candidate_url in candidates:
        try:
            safe_url = _validate_http_url(candidate_url)
            req = urllib.request.Request(safe_url, headers=headers, method="GET")
            with _open_url(req, timeout=10, ctx=ctx, url=safe_url) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            found: List[str] = []
            if isinstance(data, dict):
                if isinstance(data.get("data"), list):
                    for item in data["data"]:
                        if isinstance(item, dict) and item.get("id"):
                            found.append(str(item["id"]).strip())
                if isinstance(data.get("models"), list):
                    for item in data["models"]:
                        if isinstance(item, dict):
                            name = item.get("name") or item.get("model")
                            if name:
                                found.append(str(name).strip())
            deduped = list(dict.fromkeys(m for m in found if m))
            if deduped:
                return True, deduped, f"已发现 {len(deduped)} 个可用模型"
            last_error = "接口已连通，但未返回任何模型"
        except urllib.error.HTTPError as e:
            last_error = f"HTTP {e.code}（{candidate_url}）"
        except urllib.error.URLError as e:
            last_error = f"连接失败：{e.reason}"
        except Exception as exc:
            last_error = str(exc)

    return False, [], last_error


def _strip_markers(text: str) -> str:
    # 剥离本地思考模型（DeepSeek-R1 / Qwen3 / QwQ 等）的 <think>...</think> 推理段
    cleaned = re.sub(r"<think>[\s\S]*?</think>", "", text, flags=re.IGNORECASE)
    if re.search(r"<think>", cleaned, flags=re.IGNORECASE):
        parts = re.split(r"<think>", cleaned, maxsplit=1, flags=re.IGNORECASE)
        cleaned = parts[0] if parts[0].strip() else parts[1]
    return cleaned.replace("《", "").replace("》", "").strip()


def _find_extra_collisions(extracted: List[str], expected: List[str]) -> Tuple[bool, List[str]]:
    extras: List[str] = []
    j = 0
    for w in extracted:
        if j < len(expected) and w == expected[j]:
            j += 1
        else:
            extras.append(w)
    return (j == len(expected)), extras


_DEFAULT_HEADINGS = ["命局", "时序", "观象", "总诀"]
_DEFAULT_OPENINGS = [
    "观此造之象",
    "细察其局",
    "再推其理",
    "由是观之",
    "若逢此时",
    "流转之际",
]
_DEFAULT_BRIDGES = ["共映", "互为表里", "自有其序", "亦主", "复见", "终归"]
_DEFAULT_CLOSINGS = [
    "大抵顺势而行，守正持中，久则自见分晓。",
    "凡此种种，宜静观其变，切莫急躁冒进。",
    "若能谨言慎行，蓄力待时，日后自当渐佳。",
    "守正持中，顺势而为，终得所期。",
]


def _parse_slot_pack(raw_text: str, extract_fn: Callable[[str], List[str]]) -> Tuple[dict, int]:
    """解析 LLM 返回的 4 行古风过渡短语，并确定性剔除任何撞入 4096 词海的短语。"""
    cleaned = _strip_markers(raw_text)
    raw_lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]

    def _split_clean(line: str, min_len: int, max_len: int) -> List[str]:
        s = re.sub(r"^(?:\d+[.、\s]+)?(?:段首|起句|衔接|收束|过渡|结语)[:：\s]*", "", line)
        parts = re.split(r"[，,、；;|/]+", s)
        out: List[str] = []
        for p in parts:
            hanzi = "".join(ch for ch in p if "\u4e00" <= ch <= "\u9fff")
            if min_len <= len(hanzi) <= max_len and not extract_fn(hanzi):
                if hanzi not in out:
                    out.append(hanzi)
        return out

    specs = [
        ("headings", 2, 4, _DEFAULT_HEADINGS),
        ("openings", 3, 8, _DEFAULT_OPENINGS),
        ("bridges", 2, 6, _DEFAULT_BRIDGES),
        ("closings", 6, 20, _DEFAULT_CLOSINGS),
    ]
    pack: dict = {}
    used_llm_count = 0
    for idx, (key, min_l, max_l, fallback_list) in enumerate(specs):
        parsed_items = _split_clean(raw_lines[idx], min_l, max_l) if idx < len(raw_lines) else []
        if parsed_items:
            used_llm_count += len(parsed_items)
            pack[key] = parsed_items
        else:
            pack[key] = list(fallback_list)
    return pack, used_llm_count


def _assemble_slot_prose(
    anchors: List[str], pack: dict, extract_fn: Callable[[str], List[str]]
) -> str:
    """用锚点锁定槽位方式组装 4 段古风散文，确保每个锚点零遗漏、零撞词。"""
    headings = pack["headings"]
    openings = pack["openings"]
    bridges = pack["bridges"]
    closings = pack["closings"]

    n = len(anchors)
    base, rem = divmod(n, 4)
    groups: List[List[str]] = []
    pos = 0
    for g in range(4):
        size = base + (1 if g < rem else 0)
        groups.append(anchors[pos : pos + size])
        pos += size

    paragraphs: List[str] = []
    op_idx = 0
    br_idx = 0

    for g_idx, group in enumerate(groups):
        heading = headings[g_idx % len(headings)]
        closing = closings[g_idx % len(closings)]
        if extract_fn(heading):
            heading = _DEFAULT_HEADINGS[g_idx % len(_DEFAULT_HEADINGS)]
        if extract_fn(closing):
            closing = _DEFAULT_CLOSINGS[g_idx % len(_DEFAULT_CLOSINGS)]
        if not closing.endswith(("。", "！")):
            closing = closing + "。"

        clauses: List[str] = []
        i = 0
        while i < len(group):
            chunk = group[i : i + 4]
            i += len(chunk)
            op = openings[op_idx % len(openings)]
            op_idx += 1
            if extract_fn(op):
                op = _DEFAULT_OPENINGS[op_idx % len(_DEFAULT_OPENINGS)]

            # 先尝试带古风衔接语拼装；若单句边界意外撞词，则该衔接位回退为 "、"
            if len(chunk) == 4:
                b1 = bridges[br_idx % len(bridges)]
                b2 = bridges[(br_idx + 1) % len(bridges)]
                br_idx += 2
                cand = f"{op}，{chunk[0]}与{chunk[1]}{b1}，{b2}{chunk[2]}、{chunk[3]}。"
                if extract_fn(cand) != chunk:
                    cand = f"{op}，{chunk[0]}、{chunk[1]}，{chunk[2]}、{chunk[3]}。"
            elif len(chunk) == 3:
                b1 = bridges[br_idx % len(bridges)]
                br_idx += 1
                cand = f"{op}，{chunk[0]}与{chunk[1]}{b1}，{chunk[2]}。"
                if extract_fn(cand) != chunk:
                    cand = f"{op}，{chunk[0]}、{chunk[1]}、{chunk[2]}。"
            elif len(chunk) == 2:
                b1 = bridges[br_idx % len(bridges)]
                br_idx += 1
                cand = f"{op}，{chunk[0]}与{chunk[1]}{b1}。"
                if extract_fn(cand) != chunk:
                    cand = f"{op}，{chunk[0]}、{chunk[1]}。"
            else:
                cand = f"{op}，{chunk[0]}。"
                if extract_fn(cand) != chunk:
                    cand = f"{chunk[0]}。"
            clauses.append(cand)

        paragraphs.append(f"【{heading}】" + "".join(clauses) + closing)

    return "\n".join(paragraphs)


def _weave_via_slot_pack(
    config: LLMConfig,
    anchors: List[str],
    entry_name: str,
    bazi_text: str,
    extract_fn: Callable[[str], List[str]],
    timeout_sec: float,
    diagnostics_out: Optional[dict] = None,
) -> str:
    """锚点锁定槽位润色：只让模型创作 4 行古风过渡短语，本地确定性安全嵌词，零漏词、零撞词。"""
    prompt = (
        f"请为「{entry_name}」命理批注（八字：{bazi_text}）创作古风文言过渡短语，"
        "严格按如下 4 行格式输出，每项用逗号隔开，不要任何解释、不要标序号：\n"
        "段首：命局,时序,观象,总诀\n"
        "起句：观此造之象,细察其局,再推其理,由是观之,若逢此时,流转之际\n"
        "衔接：共映,互为表里,自有其序,亦主,复见,终归\n"
        "收束：顺势而行守正持中久则自见分晓,凡此种种宜静观其变切莫急躁,谨言慎行蓄力待时日后自当渐佳,守正持中顺天应人终成大器\n"
        "请替换成你原创且契合本局的古风表达（保持同样格式，只输出这4行）："
    )
    raw_reply = _http_call(
        config,
        [{"role": "user", "content": prompt}],
        temperature=0.65,
        timeout_override=max(4.0, timeout_sec),
    )
    pack, used_llm = _parse_slot_pack(raw_reply, extract_fn)
    if used_llm < 2:
        if diagnostics_out is not None:
            diagnostics_out["error"] = "模型未返回可用的古风过渡短语，已自动回退纯本地排盘"
        return ""

    assembled = _assemble_slot_prose(anchors, pack, extract_fn)
    extracted = extract_fn(assembled)
    if extracted == anchors:
        if diagnostics_out is not None:
            diagnostics_out["status"] = "ok_slot_pack"
            diagnostics_out["slot_phrases"] = used_llm
        return assembled

    if diagnostics_out is not None:
        diagnostics_out["error"] = (
            f"槽位润色校核未通过（需要 {len(anchors)} 词，提取 {len(extracted)} 词）"
        )
    return ""


def make_smart_llm_weaver(
    config: LLMConfig,
    extract_fn: Callable[[str], List[str]],
    diagnostics_out: Optional[dict] = None,
    total_budget_sec: float = 42.0,
):
    """构建带锚点锁定槽位润色与总耗时预算控制的通用自定义 LLM 命理编织器（严控在 WKWebView 60s 超时前返回）。"""

    def _weave(anchors: List[str], entry_name: str, bazi_text: str) -> str:
        deadline = time.monotonic() + max(5.0, float(total_budget_sec))
        is_local = _is_local_url(config.base_url)

        # 本地模型优先走“锚点锁定槽位润色”：一次轻量调用（~3-10s），零漏词、零撞词
        if is_local:
            return _weave_via_slot_pack(
                config,
                anchors,
                entry_name,
                bazi_text,
                extract_fn,
                timeout_sec=min(35.0, max(4.0, deadline - time.monotonic())),
                diagnostics_out=diagnostics_out,
            )

        user_prompt = (
            f"测算主题：{entry_name}\n"
            f"四柱八字：{bazi_text}\n"
            f"请将以下 {len(anchors)} 个二字核心词，按严格原顺序用《》包裹并自然融入 4 段流畅典雅的批命解读中：\n"
            + " ".join(f"《{w}》" for w in anchors)
        )
        messages = [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ]

        first_timeout = min(float(config.timeout_sec), max(4.0, deadline - time.monotonic()))
        raw_reply = _http_call(config, messages, temperature=0.35, timeout_override=first_timeout)
        clean = _strip_markers(raw_reply)
        extracted = extract_fn(clean)
        if extracted == anchors:
            if diagnostics_out is not None:
                diagnostics_out["status"] = "ok_first_try"
            return clean

        remaining = deadline - time.monotonic()
        if remaining >= 10.0:
            # 云端全篇润色未对齐时，优先降级到锚点锁定槽位润色保证成功率
            slot_out = _weave_via_slot_pack(
                config,
                anchors,
                entry_name,
                bazi_text,
                extract_fn,
                timeout_sec=remaining,
                diagnostics_out=diagnostics_out,
            )
            if slot_out:
                return slot_out

        if diagnostics_out is not None and "error" not in diagnostics_out:
            diagnostics_out["error"] = (
                f"模型输出未能对齐全部 {len(anchors)} 个词（最终提取 {len(extracted)} 词），"
                "建议使用 7B+ 非思考指令模型（如 qwen2.5:7b）"
            )
        return ""

    return _weave
