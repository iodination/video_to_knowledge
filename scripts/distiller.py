# -*- coding: utf-8 -*-
"""
蒸馏中间件 distiller.py

职责：
- 接收 text（corrected.txt 内容）+ prompt（提示词）
- 调用 LLM 返回结构化蒸馏结果
- 仅负责调用 LLM 并返回结构化结果，不负责文件读写

支持多种 LLM 提供方（通过 config.LLM_PROVIDER 切换）：
- "ollama"  : 本地 Ollama（默认，POST http://localhost:11434/api/generate）
- "openai"  : OpenAI 兼容接口（含 DeepSeek / Moonshot 等兼容协议的服务）
- "qwen"    : 阿里通义千问 DashScope
- "zhipu"   : 智谱 GLM

接口：
    def distill(text: str, prompt: str) -> Dict[str, Any]

返回：
    {
        "success": True/False,
        "summary": "极简概括（一句话，不超过30字）",
        "full_text": "LLM返回的完整蒸馏结果",
        "prompt": "本次使用的提示词（回显）",
        "error": "错误信息（仅当 success=False 时存在）"
    }

调用方式（被 distillation_service.py 通过 importlib 加载）：
    import importlib.util
    spec = importlib.util.spec_from_file_location("distiller", "scripts/distiller.py")
    distiller_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(distiller_module)
    result = distiller_module.distill(text, prompt)

API 接口说明：
    本脚本通过 HTTP 调用各 LLM 服务的接口：
    - Ollama : POST {OLLAMA_URL}/api/generate
    - OpenAI : POST {LLM_API_URL}（/v1/chat/completions 兼容格式）
    - 通义千问: POST {LLM_API_URL}（DashScope 兼容格式）
    - 智谱 GLM: POST {LLM_API_URL}（/api/paas/v4/chat/completions）
"""
import json
import time
import logging
import requests

logger = logging.getLogger(__name__)

# ==============================================================================
# 配置加载（优先读取 config.py，缺失时使用默认值）
# ==============================================================================
try:
    import config as _cfg
    LLM_PROVIDER = getattr(_cfg, "LLM_PROVIDER", "ollama")

    # Ollama 配置
    OLLAMA_URL = getattr(_cfg, "OLLAMA_URL", "http://localhost:11434")
    OLLAMA_MODEL = getattr(_cfg, "OLLAMA_MODEL", "qwen2:7b")
    OLLAMA_TIMEOUT = getattr(_cfg, "OLLAMA_TIMEOUT", 60)
    OLLAMA_MAX_RETRIES = getattr(_cfg, "OLLAMA_MAX_RETRIES", 1)
    OLLAMA_RETRY_DELAY = getattr(_cfg, "OLLAMA_RETRY_DELAY", 2)
    OLLAMA_TEMPERATURE = getattr(_cfg, "OLLAMA_TEMPERATURE", 0.3)
    OLLAMA_NUM_PREDICT = getattr(_cfg, "OLLAMA_NUM_PREDICT", 2048)
    OLLAMA_HEALTH_TIMEOUT = getattr(_cfg, "OLLAMA_HEALTH_TIMEOUT", 5)

    # 外接 API 通用配置
    LLM_API_KEY = getattr(_cfg, "LLM_API_KEY", "")
    LLM_API_URL = getattr(_cfg, "LLM_API_URL", "")
    LLM_API_MODEL = getattr(_cfg, "LLM_API_MODEL", "")
    LLM_API_TIMEOUT = getattr(_cfg, "LLM_API_TIMEOUT", 60)
    LLM_API_MAX_RETRIES = getattr(_cfg, "LLM_API_MAX_RETRIES", 1)
    LLM_API_RETRY_DELAY = getattr(_cfg, "LLM_API_RETRY_DELAY", 2)
    LLM_API_TEMPERATURE = getattr(_cfg, "LLM_API_TEMPERATURE", 0.3)
    LLM_API_MAX_TOKENS = getattr(_cfg, "LLM_API_MAX_TOKENS", 2048)
except ImportError:
    # 直接运行 distiller.py 时使用默认值（默认 Ollama）
    LLM_PROVIDER = "ollama"
    OLLAMA_URL = "http://localhost:11434"
    OLLAMA_MODEL = "qwen2:7b"
    OLLAMA_TIMEOUT = 60
    OLLAMA_MAX_RETRIES = 1
    OLLAMA_RETRY_DELAY = 2
    OLLAMA_TEMPERATURE = 0.3
    OLLAMA_NUM_PREDICT = 2048
    OLLAMA_HEALTH_TIMEOUT = 5
    LLM_API_KEY = ""
    LLM_API_URL = ""
    LLM_API_MODEL = ""
    LLM_API_TIMEOUT = 60
    LLM_API_MAX_RETRIES = 1
    LLM_API_RETRY_DELAY = 2
    LLM_API_TEMPERATURE = 0.3
    LLM_API_MAX_TOKENS = 2048


def distill(text: str, prompt: str) -> dict:
    """
    调用 LLM 进行文本蒸馏

    参数:
        text:   单个 corrected.txt 的完整内容
        prompt: 给 LLM 的要求性提示词（已包含蒸馏维度和格式要求，
                若包含 {text} 占位符则替换为 text）

    返回:
        {
            "success": True/False,
            "summary": "极简概括（一句话，不超过30字）",
            "full_text": "LLM返回的完整蒸馏结果",
            "prompt": "本次使用的提示词（回显）",
            "error": "错误信息（仅当 success=False 时存在）"
        }

    职责边界:
        - 仅负责调用 LLM 并返回结构化结果
        - 不负责文件读写
        - 不关心编号或文件路径
    """
    # 处理 prompt：若包含 {text} 占位符则替换，否则拼接
    if "{text}" in prompt:
        full_prompt = prompt.replace("{text}", text)
    else:
        full_prompt = f"{prompt}\n\n以下是待分析的文本：\n{text}"

    # 根据 provider 选择调用方式
    result = _call_llm_with_retry(full_prompt)

    if not result.get("success"):
        return {
            "success": False,
            "summary": "",
            "full_text": "",
            "prompt": prompt,
            "error": result.get("error", "未知错误"),
        }

    # 解析 LLM 输出，提取 summary
    response_text = result["response"]
    summary, full_text = _parse_response(response_text)

    return {
        "success": True,
        "summary": summary,
        "full_text": full_text,
        "prompt": prompt,
    }


def _call_llm_with_retry(prompt: str) -> dict:
    """
    根据 LLM_PROVIDER 分发到对应 provider 的调用函数，失败自动重试
    """
    provider = (LLM_PROVIDER or "ollama").lower()

    if provider == "ollama":
        call_fn = _call_ollama
        max_retries = OLLAMA_MAX_RETRIES
        retry_delay = OLLAMA_RETRY_DELAY
    elif provider == "openai":
        call_fn = _call_openai
        max_retries = LLM_API_MAX_RETRIES
        retry_delay = LLM_API_RETRY_DELAY
    elif provider == "qwen":
        call_fn = _call_qwen
        max_retries = LLM_API_MAX_RETRIES
        retry_delay = LLM_API_RETRY_DELAY
    elif provider == "zhipu":
        call_fn = _call_zhipu
        max_retries = LLM_API_MAX_RETRIES
        retry_delay = LLM_API_RETRY_DELAY
    else:
        return {"success": False, "error": f"不支持的 LLM_PROVIDER: {provider}"}

    last_error = None
    for attempt in range(max_retries + 1):
        try:
            result = call_fn(prompt)
            if result.get("success"):
                return result
            last_error = result.get("error", "未知错误")
            logger.warning(f"LLM 调用失败 (尝试 {attempt + 1}, provider={provider}): {last_error}")
        except Exception as e:
            last_error = str(e)
            logger.warning(f"LLM 调用异常 (尝试 {attempt + 1}, provider={provider}): {e}")

        if attempt < max_retries:
            time.sleep(retry_delay)

    return {
        "success": False,
        "error": f"重试 {max_retries + 1} 次后仍失败: {last_error}",
    }


# ==============================================================================
# Provider: Ollama（本地，默认）
# 接口: POST {OLLAMA_URL}/api/generate
# ==============================================================================
def _call_ollama(prompt: str) -> dict:
    """单次调用 Ollama /api/generate"""
    payload = {
        "model": OLLAMA_MODEL,
        "prompt": prompt,
        "stream": False,
        "options": {
            "temperature": OLLAMA_TEMPERATURE,
            "num_predict": OLLAMA_NUM_PREDICT,
        },
    }

    try:
        resp = requests.post(
            f"{OLLAMA_URL}/api/generate",
            json=payload,
            timeout=OLLAMA_TIMEOUT,
        )
        if resp.status_code != 200:
            return {"success": False, "error": f"HTTP {resp.status_code}: {resp.text[:200]}"}

        data = resp.json()
        if not data.get("done", False):
            return {"success": False, "error": "Ollama 返回 done=false，生成未完成"}

        response_text = data.get("response", "").strip()
        if not response_text:
            return {"success": False, "error": "Ollama 返回空响应"}

        return {
            "success": True,
            "response": response_text,
            "eval_count": data.get("eval_count", 0),
            "total_duration": data.get("total_duration", 0),
        }
    except requests.exceptions.Timeout:
        return {"success": False, "error": f"Ollama 调用超时（{OLLAMA_TIMEOUT}秒）"}
    except requests.exceptions.ConnectionError:
        return {"success": False, "error": "无法连接 Ollama 服务，请确认服务已启动"}
    except json.JSONDecodeError:
        return {"success": False, "error": "Ollama 返回的 JSON 格式异常"}
    except Exception as e:
        return {"success": False, "error": f"未知错误: {e}"}


# ==============================================================================
# Provider: OpenAI 兼容接口（OpenAI / DeepSeek / Moonshot 等）
# 接口: POST {LLM_API_URL}  (默认 /v1/chat/completions)
# 鉴权: Authorization: Bearer {LLM_API_KEY}
# ==============================================================================
def _call_openai(prompt: str) -> dict:
    """调用 OpenAI 兼容的 chat/completions 接口"""
    if not LLM_API_KEY or not LLM_API_URL or not LLM_API_MODEL:
        return {"success": False, "error": "OpenAI 兼容接口未配置：请填写 LLM_API_KEY / LLM_API_URL / LLM_API_MODEL"}

    headers = {
        "Authorization": f"Bearer {LLM_API_KEY}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": LLM_API_MODEL,
        "messages": [
            {"role": "system", "content": "你是一个专业的内容分析师，请严格按用户要求的格式输出。"},
            {"role": "user", "content": prompt},
        ],
        "temperature": LLM_API_TEMPERATURE,
        "max_tokens": LLM_API_MAX_TOKENS,
        "stream": False,
    }

    try:
        resp = requests.post(LLM_API_URL, headers=headers, json=payload, timeout=LLM_API_TIMEOUT)
        if resp.status_code != 200:
            return {"success": False, "error": f"HTTP {resp.status_code}: {resp.text[:200]}"}

        data = resp.json()
        choices = data.get("choices") or []
        if not choices:
            return {"success": False, "error": "OpenAI 兼容接口返回 choices 为空"}

        response_text = choices[0].get("message", {}).get("content", "").strip()
        if not response_text:
            return {"success": False, "error": "OpenAI 兼容接口返回空响应"}

        return {"success": True, "response": response_text}
    except requests.exceptions.Timeout:
        return {"success": False, "error": f"外接 API 调用超时（{LLM_API_TIMEOUT}秒）"}
    except requests.exceptions.ConnectionError:
        return {"success": False, "error": "无法连接外接 API 服务，请检查网络与 LLM_API_URL"}
    except json.JSONDecodeError:
        return {"success": False, "error": "外接 API 返回的 JSON 格式异常"}
    except Exception as e:
        return {"success": False, "error": f"未知错误: {e}"}


# ==============================================================================
# Provider: 阿里通义千问 DashScope
# 接口: POST {LLM_API_URL}  (默认 https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions)
# 鉴权: Authorization: Bearer {LLM_API_KEY}
# 说明: DashScope 提供 OpenAI 兼容模式，请求体与 OpenAI 一致
# ==============================================================================
def _call_qwen(prompt: str) -> dict:
    """调用通义千问 DashScope（OpenAI 兼容模式）"""
    # 通义千问 OpenAI 兼容模式下请求格式与 OpenAI 一致，复用实现
    return _call_openai(prompt)


# ==============================================================================
# Provider: 智谱 GLM
# 接口: POST {LLM_API_URL}  (默认 https://open.bigmodel.cn/api/paas/v4/chat/completions)
# 鉴权: Authorization: Bearer {LLM_API_KEY}
# 说明: GLM-4 同样采用 OpenAI 兼容格式
# ==============================================================================
def _call_zhipu(prompt: str) -> dict:
    """调用智谱 GLM（OpenAI 兼容格式）"""
    return _call_openai(prompt)


def _parse_response(response_text: str) -> tuple:
    """
    解析 LLM 返回文本，提取 summary 和 full_text

    返回: (summary, full_text)
      - summary: 第一行文本（极简概括，不超过30字）
      - full_text: 完整蒸馏结果（含 summary 行）
    """
    lines = response_text.strip().split("\n")
    summary = lines[0].strip() if lines else ""
    if len(summary) > 30:
        summary = summary[:27] + "..."
    full_text = response_text.strip()
    return summary, full_text


def check_ollama() -> dict:
    """
    检查 LLM 服务可用性（健康检查）
    - provider=ollama 时检测 Ollama /api/tags
    - 其他 provider 时检测配置完整性（不实际调用，避免消耗 token）
    """
    provider = (LLM_PROVIDER or "ollama").lower()

    if provider == "ollama":
        return _check_ollama_service()

    # 外接 API：校验配置完整性
    missing = []
    if not LLM_API_KEY:
        missing.append("LLM_API_KEY")
    if not LLM_API_URL:
        missing.append("LLM_API_URL")
    if not LLM_API_MODEL:
        missing.append("LLM_API_MODEL")

    if missing:
        return {
            "available": False,
            "provider": provider,
            "error": f"外接 API 配置不完整，缺少: {', '.join(missing)}",
        }

    return {
        "available": True,
        "provider": provider,
        "api_url": LLM_API_URL,
        "model": LLM_API_MODEL,
        "note": "外接 API，仅校验配置完整性，未实际调用",
    }


def _check_ollama_service() -> dict:
    """Ollama 服务健康检查（GET /api/tags）"""
    try:
        resp = requests.get(
            f"{OLLAMA_URL}/api/tags",
            timeout=OLLAMA_HEALTH_TIMEOUT,
        )
        if resp.status_code != 200:
            return {"available": False, "provider": "ollama", "error": f"HTTP {resp.status_code}"}

        data = resp.json()
        models = [m.get("name", "") for m in data.get("models", [])]
        model_available = OLLAMA_MODEL in models

        return {
            "available": True,
            "provider": "ollama",
            "models": models,
            "target_model": OLLAMA_MODEL,
            "model_available": model_available,
        }
    except requests.exceptions.ConnectionError:
        return {"available": False, "provider": "ollama", "error": "Ollama 服务未启动，请运行 ollama serve"}
    except requests.exceptions.Timeout:
        return {"available": False, "provider": "ollama", "error": "Ollama 响应超时"}
    except Exception as e:
        return {"available": False, "provider": "ollama", "error": str(e)}


# 命令行直接运行时支持 stdin/stdout 调用（备选 subprocess 方式）
if __name__ == "__main__":
    import sys
    try:
        input_data = json.loads(sys.stdin.read())
        result = distill(input_data.get("text", ""), input_data.get("prompt", ""))
        print(json.dumps(result, ensure_ascii=False))
    except Exception as e:
        print(json.dumps({"success": False, "error": str(e)}, ensure_ascii=False))
