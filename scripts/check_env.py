"""外部能力连通性检查。不打印完整密钥，不写业务库。"""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.app.config import settings  # noqa: E402
from src.app.db.session import create_all  # noqa: E402
from src.app.llm.adapters import DeepSeekClient, get_vlm  # noqa: E402
from src.app.llm.prompts import PROMPT_VERSION  # noqa: E402
from src.app.ocr.adapters import AliyunOCRClient  # noqa: E402
from src.app.parsing.pdf import render_page  # noqa: E402


async def check_db() -> tuple[bool, str]:
    try:
        await create_all()
        return True, "PostgreSQL 连接与建表成功"
    except Exception as exc:  # noqa: BLE001
        return False, f"PostgreSQL 失败：{exc}"


async def check_deepseek() -> tuple[bool, str]:
    if not settings.deepseek_api_key:
        return False, "DEEPSEEK_API_KEY 未配置"
    try:
        client = DeepSeekClient()
        started = time.perf_counter()
        result = await client.complete_json(
            "只输出 JSON：{\"ok\":true}",
            "ping",
            prompt_version=PROMPT_VERSION,
            node="check_env",
            max_tokens=20,
            timeout=15,
        )
        return True, f"DeepSeek 成功，{int((time.perf_counter()-started)*1000)}ms，cached={result.cached}"
    except Exception as exc:  # noqa: BLE001
        return False, f"DeepSeek 失败：{exc}"


async def check_ocr() -> tuple[bool, str]:
    if not settings.aliyun_access_key_id:
        return False, "ALIYUN_ACCESS_KEY_ID 未配置"
    sample = ROOT / "data" / "demo" / "PR-2026-0001" / "id_card_v1.pdf"
    if not sample.exists():
        return False, "缺少样例扫描件，请先运行 scripts/seed_demo.py"
    image = render_page(sample.read_bytes(), 0, dpi=150)
    from src.app.ocr.preprocess import np_to_png

    try:
        client = AliyunOCRClient()
        started = time.perf_counter()
        page = await client.recognize(np_to_png(image), page=1)
        return True, f"阿里云 OCR 成功，{len(page.blocks)} 个文字块，{int((time.perf_counter()-started)*1000)}ms"
    except Exception as exc:  # noqa: BLE001
        return False, f"阿里云 OCR 失败：{exc}"


async def check_vlm() -> tuple[bool, str]:
    if not settings.dashscope_api_key:
        return False, "DASHSCOPE_API_KEY 未配置"
    sample = ROOT / "data" / "demo" / "PR-2026-0001" / "id_card_v1.pdf"
    if not sample.exists():
        return False, "缺少样例扫描件，请先运行 scripts/seed_demo.py"
    image = render_page(sample.read_bytes(), 0, dpi=150)
    from src.app.ocr.preprocess import np_to_png

    try:
        started = time.perf_counter()
        page = await get_vlm().ocr_page(
            np_to_png(image), page=1, width=image.shape[1], height=image.shape[0]
        )
        return True, f"Qwen-VL 主 OCR 成功，{len(page.blocks)} 行，{int((time.perf_counter()-started)*1000)}ms"
    except Exception as exc:  # noqa: BLE001
        return False, f"Qwen-VL 主 OCR 失败：{exc}"


async def main() -> None:
    results = []
    checks = (
        ("database", check_db()),
        ("deepseek", check_deepseek()),
        ("qwen_vl", check_vlm()),
        ("aliyun_ocr", check_ocr()),
    )
    for name, coro in checks:
        ok, message = await coro
        results.append((name, ok, message))
        print(f"[{'OK' if ok else 'FAIL'}] {name}: {message}")
    status = dict((name, ok) for name, ok, _ in results)
    ocr_ok = status.get("aliyun_ocr") or status.get("qwen_vl")
    failed = [name for name, ok, _ in results if not ok and name not in {"aliyun_ocr", "qwen_vl"}]
    if not ocr_ok:
        failed.append("ocr")
    elif not status.get("aliyun_ocr"):
        print("\n提示：当前主 OCR 为 Qwen-VL（bbox 近似、confidence=null）；阿里云 OCR 未开通，仅作备用。")
    if failed:
        print(f"\n失败项：{', '.join(failed)}。演示可先使用 EXTERNAL_MODE=replay 或文本层降级。")
        raise SystemExit(1)
    print("\n对外能力可用。")


if __name__ == "__main__":
    asyncio.run(main())
