"""生成并加载演示数据。用法：python scripts/seed_demo.py --reset"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.app.db.init_db import init_db  # noqa: E402
from src.app.db.session import drop_all  # noqa: E402
from src.app.seed.generate_materials import generate_all  # noqa: E402
from src.app.services.demo_service import load_demo  # noqa: E402


async def main(reset: bool, regenerate: bool = False) -> None:
    manifest = ROOT / "data" / "demo" / "manifest.json"
    if regenerate or not manifest.exists():
        generate_all(ROOT / "data" / "demo")
    else:
        print("复用已有 data/demo 材料（哈希不变，回放缓存有效）；需要重生成请加 --regenerate")
    if reset:
        await drop_all()
    await init_db()
    summaries = await load_demo(reset=False)
    print(json.dumps(summaries, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true", help="清空并重建演示数据")
    parser.add_argument("--regenerate", action="store_true", help="重新生成 PDF（会改变哈希，需重录回放缓存）")
    args = parser.parse_args()
    asyncio.run(main(args.reset, args.regenerate))
