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
import ssl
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


def _http_call(config: LLMConfig, messages: List[dict], temperature: float = 0.35) -> str:
    proto = (config.protocol or "openai").strip().lower()
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "DunyanApp/1.0",
    }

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
        if config.api_key.strip():
            headers["Authorization"] = f"Bearer {config.api_key.strip()}"

    safe_url = _validate_http_url(url)
    effective_timeout = max(config.timeout_sec, 150) if _is_local_url(safe_url) else config.timeout_sec
    req = urllib.request.Request(
        safe_url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    ctx = _build_ssl_context()
    try:
        with urllib.request.urlopen(req, timeout=effective_timeout, context=ctx) as resp:
            raw = resp.read().decode("utf-8")
            data = json.loads(raw)
            if proto == "anthropic":
                blocks = data.get("content", [])
                return "".join(b.get("text", "") for b in blocks if b.get("type") == "text").strip()
            if proto == "gemini":
                parts = data["candidates"][0]["content"]["parts"]
                return "".join(p.get("text", "") for p in parts).strip()
            return (data["choices"][0]["message"].get("content") or "").strip()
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
    except urllib.error.URLError as e:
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
            with urllib.request.urlopen(req, timeout=10, context=ctx) as resp:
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


def make_smart_llm_weaver(
    config: LLMConfig,
    extract_fn: Callable[[str], List[str]],
    diagnostics_out: Optional[dict] = None,
):
    """构建带撞词自愈修复的通用自定义 LLM 命理编织器。"""

    def _weave(anchors: List[str], entry_name: str, bazi_text: str) -> str:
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

        raw_reply = _http_call(config, messages, temperature=0.35)
        clean = _strip_markers(raw_reply)
        extracted = extract_fn(clean)
        if extracted == anchors:
            if diagnostics_out is not None:
                diagnostics_out["status"] = "ok_first_try"
            return clean

        for attempt in range(2):
            all_present, extras = _find_extra_collisions(extracted, anchors)
            if all_present and extras:
                unique_extras = list(dict.fromkeys(extras))
                fix_prompt = (
                    "你刚才生成的批命文非常自然，所有核心词都在正确位置，"
                    f"但过渡语句中意外出现了以下禁用二字组合：{', '.join(unique_extras)}。\n"
                    "请只修改这些过渡句，用其他简单白话替换掉上述禁用组合（不要拆出新的生僻二字词），"
                    "务必保证所有《》内的核心词一字不动、顺序不变，直接输出修改后的全文。"
                )
            else:
                marked = re.findall(r"《([\u4e00-\u9fff]{2})》", raw_reply)
                missing = [w for w in anchors if w not in marked][:12]
                fix_prompt = (
                    f"校验发现核心词序列未完全对齐（需要 {len(anchors)} 词，当前提取到 {len(extracted)} 词"
                    + (f"，疑似缺失：{'、'.join(missing)}" if missing else "")
                    + "）。\n"
                    "请重新输出 4 段流畅的批命文：严格按原顺序保留全部《》核心词，一个不漏、一个不改，"
                    "过渡句尽量简短平实（只用常见虚词如：观之、又见、亦主、然则、可见、宜、须、而、之、也）。"
                )

            messages.append({"role": "assistant", "content": raw_reply})
            messages.append({"role": "user", "content": fix_prompt})
            raw_reply = _http_call(config, messages, temperature=0.2)
            clean = _strip_markers(raw_reply)
            extracted = extract_fn(clean)
            if extracted == anchors:
                if diagnostics_out is not None:
                    diagnostics_out["status"] = f"ok_repaired_{attempt + 1}"
                return clean

        if diagnostics_out is not None:
            diagnostics_out["error"] = (
                f"模型输出未能对齐全部 {len(anchors)} 个词（最终提取 {len(extracted)} 词）"
            )
        return ""

    return _weave
