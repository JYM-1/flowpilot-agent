from __future__ import annotations

import argparse
import json
import os
import sys
import time

import httpx

for stream in (sys.stdout, sys.stderr):
    try:
        stream.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

TERMINAL = {"completed", "failed", "rejected"}
WAITING = {"awaiting_plan_approval", "awaiting_approval"}
OPERATOR = {"X-User-Id": "alice", "X-Role": "operator"}
APPROVER = {"X-User-Id": "bob", "X-Role": "approver"}


def main() -> int:
    parser = argparse.ArgumentParser(description="FlowPilot 端到端演示脚本")
    parser.add_argument(
        "--goal",
        default="查询客户 C001 的订单 O1001 并退款，然后通知客户",
        help="业务目标",
    )
    parser.add_argument(
        "--fault",
        action="append",
        default=[],
        metavar="TOOL=PATTERN",
        help="故障注入，可重复，例如 --fault order.query_order=error_always",
    )
    parser.add_argument(
        "--plan-approval", action="store_true", help="要求先审批执行计划"
    )
    parser.add_argument("--reject", action="store_true", help="驳回第一个审批请求")
    parser.add_argument(
        "--base-url",
        default=os.getenv("FLOWPILOT_URL", "http://127.0.0.1:8000"),
        help="服务地址",
    )
    parser.add_argument("--timeout", type=float, default=30.0, help="等待秒数")
    args = parser.parse_args()

    faults: dict[str, str] = {}
    for item in args.fault:
        if "=" not in item:
            parser.error(f"--fault 需要 TOOL=PATTERN 格式: {item}")
        tool, pattern = item.split("=", 1)
        faults[tool.strip()] = pattern.strip()

    with httpx.Client(base_url=args.base_url.rstrip("/"), timeout=10.0) as client:
        try:
            health = client.get("/api/v1/healthz").json()
        except Exception as exc:  # noqa: BLE001
            print(f"无法连接 {args.base_url}: {exc}")
            print("请先启动服务：docker compose up --build 或 uvicorn app.main:app")
            return 2

        print(
            f"服务状态: {health['status']} · checkpoint={health['checkpoint']} · redis={health['redis']}"
        )
        response = client.post(
            "/api/v1/runs",
            headers=OPERATOR,
            json={
                "goal": args.goal,
                "require_plan_approval": args.plan_approval,
                "faults": faults,
            },
        )
        if response.status_code != 201:
            print(f"创建运行失败 ({response.status_code}): {response.text}")
            return 1
        run = response.json()
        run_id = run["id"]
        print(f"已创建运行 {run_id}")
        print(f"目标: {run['goal']}")

        deadline = time.time() + args.timeout
        last_status = None
        last_step_signature = None
        while time.time() < deadline:
            run = client.get(f"/api/v1/runs/{run_id}").json()
            if run["status"] != last_status:
                print(f"状态: {run['status']}")
                last_status = run["status"]

            steps = (run.get("plan") or {}).get("steps", [])
            signature = tuple((step["id"], step["status"]) for step in steps)
            if steps and signature != last_step_signature:
                last_step_signature = signature
                for step in steps:
                    print(
                        f"  [{step['status']}] {step['id']}: {step['title']} ({step['tool']})"
                    )

            if run["status"] in TERMINAL:
                break

            if run["status"] in WAITING:
                approvals = client.get(
                    "/api/v1/approvals", params={"status": "pending"}
                ).json()
                approval = next(
                    (item for item in approvals if item["run_id"] == run_id), None
                )
                if approval is not None:
                    print(
                        f"审批请求: {approval['kind']} · "
                        f"{approval.get('tool') or '执行计划'} · {approval['id']}"
                    )
                    approved = not args.reject
                    decision = client.post(
                        f"/api/v1/runs/{run_id}/approvals/{approval['id']}/decision",
                        headers=APPROVER,
                        json={
                            "approved": approved,
                            "note": "demo.py 自动审批"
                            if approved
                            else "demo.py 演示驳回",
                        },
                    )
                    if decision.status_code != 200:
                        print(f"审批失败 ({decision.status_code}): {decision.text}")
                        return 1
                    print(
                        f"审批结果: {'已批准' if approved else '已驳回'}（bob / approver）"
                    )
            time.sleep(0.4)
        else:
            print(f"等待超时，最后状态: {run['status']}")
            return 1

        print()
        print(f"最终状态: {run['status']}")
        if run.get("error"):
            print(f"错误: {run['error']}")
        if run.get("result"):
            print(f"摘要: {run['result'].get('summary')}")
        for step in (run.get("plan") or {}).get("steps", []):
            print(
                f"- {step['id']} [{step['status']}] 尝试 {step.get('attempts', 0)} 次"
            )
            if step.get("result"):
                payload = json.dumps(step["result"], ensure_ascii=False)
                print(f"  {payload[:220]}{'…' if len(payload) > 220 else ''}")
            if step.get("error"):
                print(f"  错误: {step['error']}")

        audit = client.get(f"/api/v1/runs/{run_id}/audit").json()
        print()
        print(
            f"审计记录: {len(audit['events'])} 条 · "
            f"哈希链{'完整' if audit['chain_valid'] else '异常'} · "
            f"/api/v1/runs/{run_id}/audit"
        )
        return 0 if run["status"] == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
