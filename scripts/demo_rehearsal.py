"""端到端彩排：登录 → 缺件申报 → 人工裁决 → 恢复 → 报告。

用法：先启动服务，再运行
    python scripts/demo_rehearsal.py --base http://127.0.0.1:8000
"""

from __future__ import annotations

import argparse
import time

import httpx


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8010")
    parser.add_argument("--username", default="reviewer")
    parser.add_argument("--password", default="demo123")
    args = parser.parse_args()
    base = args.base.rstrip("/")

    with httpx.Client(base_url=base, timeout=30) as client:
        health = client.get("/healthz")
        health.raise_for_status()
        login = client.post("/api/auth/login", json={"username": args.username, "password": args.password})
        login.raise_for_status()
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        apps = client.get("/api/applications", headers=headers).json()
        target = next((app for app in apps if app["app_no"] == "PR-2026-0002"), None)
        if target is None:
            raise SystemExit("找不到 PR-2026-0002，请先运行 scripts/seed_demo.py --reset")

        started = time.perf_counter()
        response = client.post(
            f"/api/applications/{target['id']}/review",
            headers=headers,
            json={"query": "帮我预审这份人才补贴申请"},
        )
        response.raise_for_status()
        task_id = response.json()["task_id"]

        status = "running"
        for _ in range(60):
            task = client.get(f"/api/tasks/{task_id}", headers=headers).json()
            status = task["status"]
            if status in {"awaiting_human", "finished", "failed"}:
                break
            time.sleep(0.5)
        if status != "awaiting_human":
            raise SystemExit(f"任务未进入人工复核，当前状态：{status}，错误：{task.get('error')}")

        doubts = client.get(f"/api/applications/{target['id']}/doubts", headers=headers).json()
        if not doubts:
            raise SystemExit("缺件场景没有产生疑点")
        doubt = doubts[0]
        decision = client.post(
            f"/api/doubts/{doubt['id']}/decision",
            headers=headers,
            json={"action": "needs_correction", "note": "彩排：缺少社保，通知补正"},
        )
        decision.raise_for_status()
        resumed = client.post(f"/api/tasks/{task_id}/resume", headers=headers)
        resumed.raise_for_status()
        report = client.get(f"/api/applications/{target['id']}/report", headers=headers)
        report.raise_for_status()

        elapsed = time.perf_counter() - started
        print(f"任务 {task_id}：{status} → {resumed.json().get('verdict')}")
        print(f"疑点 {len(doubts)} 条；报告 {len(report.text)} 字符；耗时 {elapsed:.1f}s")
        if "需补正" not in report.text:
            raise SystemExit("报告结论不是需补正")
        print("彩排通过。")


if __name__ == "__main__":
    main()
