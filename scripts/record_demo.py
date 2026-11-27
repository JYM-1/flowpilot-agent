from __future__ import annotations

import asyncio
import os
import shutil
import time
import traceback
from pathlib import Path

from playwright.async_api import Locator, Page, async_playwright

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
WORK = ROOT / "demo-work"
BASE_URL = os.getenv("DEMO_BASE_URL", "http://127.0.0.1:8100")
VIEWPORT = {"width": 1440, "height": 900}

OVERLAY_CSS = """
#demo-caption {
  position: fixed;
  left: 50%;
  bottom: 20px;
  transform: translateX(-50%);
  width: min(1120px, calc(100vw - 48px));
  z-index: 2147483000;
  display: flex;
  align-items: flex-start;
  gap: 14px;
  padding: 13px 18px 13px 14px;
  border-left: 4px solid #e0a100;
  border-radius: 3px;
  background: rgba(13, 23, 40, 0.95);
  box-shadow: 0 12px 40px rgba(6, 12, 24, 0.35);
  color: #f7fafc;
  pointer-events: none;
  font-family: "Segoe UI", "Microsoft YaHei", sans-serif;
}
.demo-caption-index {
  flex: none;
  width: 46px;
  height: 46px;
  display: grid;
  place-items: center;
  background: #e0a100;
  color: #152238;
  font: 700 16px/1 "Cascadia Mono", Consolas, monospace;
}
.demo-caption-copy strong {
  display: block;
  font-family: Bahnschrift, "Segoe UI", "Microsoft YaHei", sans-serif;
  font-size: 19px;
  line-height: 1.3;
  letter-spacing: 0.01em;
}
.demo-caption-copy p {
  margin: 3px 0 0;
  color: #c9d6e4;
  font-size: 13px;
  line-height: 1.45;
}
.demo-highlight {
  outline: 3px solid #ffb000 !important;
  outline-offset: 4px !important;
  box-shadow: 0 0 0 8px rgba(255, 176, 0, 0.18) !important;
}
#demo-title, #demo-end {
  position: fixed;
  inset: 0;
  z-index: 2147483002;
  display: grid;
  place-items: center;
  overflow: hidden;
  background: #0d1728;
  color: #f7fafc;
  pointer-events: none;
  font-family: "Segoe UI", "Microsoft YaHei", sans-serif;
  transition: opacity 0.7s ease;
}
#demo-title::before, #demo-end::before {
  content: "";
  position: absolute;
  inset: 0;
  background-image:
    linear-gradient(rgba(255, 255, 255, 0.045) 1px, transparent 1px),
    linear-gradient(90deg, rgba(255, 255, 255, 0.045) 1px, transparent 1px);
  background-size: 32px 32px;
}
.demo-title-inner, .demo-end-inner {
  position: relative;
  z-index: 1;
  width: min(1080px, calc(100vw - 96px));
}
.demo-kicker {
  color: #e0a100;
  font: 600 12px/1 "Cascadia Mono", Consolas, monospace;
  letter-spacing: 0.16em;
}
#demo-title h1 {
  margin: 20px 0 0;
  font-family: Bahnschrift, "Arial Narrow", "Microsoft YaHei", sans-serif;
  font-size: 74px;
  line-height: 1.04;
  font-weight: 700;
  letter-spacing: 0.01em;
}
.demo-lede {
  margin: 22px 0 0;
  color: #d9e2ec;
  font-size: 22px;
  line-height: 1.5;
}
.demo-flow {
  display: flex;
  align-items: center;
  gap: 14px;
  margin-top: 32px;
  color: #9fb4cd;
  font: 600 15px/1 "Cascadia Mono", Consolas, monospace;
}
.demo-flow .demo-flow-arrow { color: #e0a100; }
.demo-points {
  display: flex;
  flex-wrap: wrap;
  gap: 12px 28px;
  margin: 34px 0 0;
  padding: 0;
  list-style: none;
  color: #c9d6e4;
  font-size: 14px;
}
.demo-points li::before {
  content: "—";
  margin-right: 8px;
  color: #e0a100;
}
#demo-title.demo-title-hide { opacity: 0; }
.demo-end-inner h1 {
  margin: 18px 0 0;
  font-family: Bahnschrift, "Arial Narrow", "Microsoft YaHei", sans-serif;
  font-size: 56px;
  line-height: 1.08;
}
.demo-end-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 13px 42px;
  margin-top: 30px;
  color: #d9e2ec;
  font-size: 15px;
}
.demo-end-grid span::before {
  content: "+";
  margin-right: 10px;
  color: #e0a100;
  font-family: "Cascadia Mono", Consolas, monospace;
}
.demo-end-meta {
  margin-top: 36px;
  color: #8da2ba;
  font: 12px/1.6 "Cascadia Mono", Consolas, monospace;
  letter-spacing: 0.03em;
}
"""

TITLE_HTML = """
<div class="demo-title-inner">
  <p class="demo-kicker">FLOWPILOT / 功能演示</p>
  <h1>多工具业务流程<br>自动化 Agent</h1>
  <p class="demo-lede">从业务目标，到可签核、可容错、可审计的执行。</p>
  <div class="demo-flow">
    <span>Planner</span><span class="demo-flow-arrow">→</span>
    <span>Executor</span><span class="demo-flow-arrow">→</span>
    <span>Reviewer</span>
  </div>
  <ul class="demo-points">
    <li>跨系统查询与编排</li>
    <li>高风险人工审批</li>
    <li>重试与故障降级</li>
    <li>哈希链审计</li>
  </ul>
</div>
"""

END_HTML = """
<div class="demo-end-inner">
  <p class="demo-kicker">DEMO COMPLETE</p>
  <h1>从目标到可审计执行</h1>
  <div class="demo-end-grid">
    <span>工具注册与风险分级</span>
    <span>角色权限与 scopes</span>
    <span>计划审批 + 工具审批</span>
    <span>驳回与越权拦截</span>
    <span>超时重试与只读副本降级</span>
    <span>幂等执行与断点恢复</span>
    <span>模型路由与故障回退</span>
    <span>SHA-256 前序哈希审计链</span>
  </div>
  <p class="demo-end-meta">
    FastAPI · LangGraph · SQLite / PostgreSQL · Redis · 19 automated tests
  </p>
</div>
"""


def clock(seconds: float) -> str:
    minutes = int(seconds // 60)
    return f"{minutes:02d}:{int(seconds % 60):02d}"


class Recorder:
    def __init__(self, page: Page) -> None:
        self.page = page
        self.started = time.monotonic()
        self.chapters: list[dict] = []
        self.current_chapter: str | None = None

    def elapsed(self) -> float:
        return time.monotonic() - self.started

    async def install_overlay(self) -> None:
        await self.page.add_style_tag(content=OVERLAY_CSS)

    async def show_title(self) -> None:
        await self.page.evaluate(
            """(html) => {
                const el = document.createElement('div');
                el.id = 'demo-title';
                el.innerHTML = html;
                document.body.appendChild(el);
            }""",
            TITLE_HTML,
        )
        await self.page.wait_for_timeout(3800)
        await self.page.evaluate(
            "document.getElementById('demo-title')?.classList.add('demo-title-hide')"
        )
        await self.page.wait_for_timeout(800)
        await self.page.evaluate("document.getElementById('demo-title')?.remove()")

    async def show_end(self) -> None:
        await self.page.evaluate(
            """(html) => {
                const el = document.createElement('div');
                el.id = 'demo-end';
                el.innerHTML = html;
                document.body.appendChild(el);
            }""",
            END_HTML,
        )
        await self.page.wait_for_timeout(5200)

    async def caption(self, number: str, title: str, detail: str = "") -> None:
        if self.current_chapter != number:
            self.current_chapter = number
            elapsed = self.elapsed()
            self.chapters.append(
                {"number": number, "title": title, "elapsed": round(elapsed, 1)}
            )
            print(f"[{clock(elapsed)}] {number} {title}", flush=True)
        await self.page.evaluate(
            """([number, title, detail]) => {
                let el = document.getElementById('demo-caption');
                if (!el) {
                    el = document.createElement('div');
                    el.id = 'demo-caption';
                    document.body.appendChild(el);
                }
                el.innerHTML = `
                  <span class="demo-caption-index">${number}</span>
                  <div class="demo-caption-copy">
                    <strong>${title}</strong>
                    <p>${detail}</p>
                  </div>`;
            }""",
            [number, title, detail],
        )

    async def highlight(self, target: str | Locator, wait_ms: int = 800) -> Locator:
        locator = (
            target if isinstance(target, Locator) else self.page.locator(target).first
        )
        await locator.wait_for(state="visible", timeout=10000)
        await locator.scroll_into_view_if_needed()
        await locator.evaluate(
            """(el) => {
                document.querySelectorAll('.demo-highlight')
                    .forEach((item) => item.classList.remove('demo-highlight'));
                el.classList.add('demo-highlight');
            }"""
        )
        await self.page.wait_for_timeout(wait_ms)
        return locator

    async def click(self, target: str | Locator, wait_ms: int = 700) -> None:
        locator = await self.highlight(target, 250)
        await locator.click(timeout=15000)
        await self.page.wait_for_timeout(wait_ms)

    async def current_run(self) -> str:
        return (await self.page.locator("#detailId").inner_text()).strip()

    async def wait_new_run(self, previous: str, timeout: int = 25000) -> None:
        await self.page.wait_for_function(
            """(previous) => {
                const el = document.querySelector('#detailId');
                if (!el) return false;
                const current = el.textContent.trim();
                return current.length > 0 && current !== previous;
            }""",
            arg=previous,
            timeout=timeout,
        )
        await self.page.wait_for_timeout(300)

    async def wait_status(self, text: str, timeout: int = 30000) -> None:
        await self.page.wait_for_function(
            """(text) => {
                const el = document.querySelector('#detailStatus');
                return el && el.innerText.includes(text);
            }""",
            arg=text,
            timeout=timeout,
        )
        await self.page.wait_for_timeout(300)

    async def wait_gate(self, kicker: str, timeout: int = 30000) -> None:
        await self.page.wait_for_function(
            """(text) => {
                const gate = document.querySelector('#approvalGate');
                const label = document.querySelector('#gateKicker');
                return gate && !gate.hidden && label && label.innerText.includes(text);
            }""",
            arg=kicker,
            timeout=timeout,
        )
        await self.page.wait_for_timeout(300)

    async def set_role(self, role: str) -> None:
        current = await self.page.locator("#role").input_value()
        if current == role:
            return
        await self.highlight("#role", 300)
        await self.page.select_option("#role", role)
        await self.page.wait_for_timeout(700)

    async def go_audit(self) -> None:
        await self.page.locator("#tabAudit").click()
        await self.page.wait_for_function(
            """() => {
                const banner = document.querySelector('#chainBanner');
                return banner && (
                    banner.innerText.includes('哈希链完整') ||
                    banner.innerText.includes('审计链不一致')
                );
            }""",
            timeout=20000,
        )
        await self.page.wait_for_timeout(700)

    async def back_to_plan(self) -> None:
        await self.page.locator("#tabPlan").click()
        await self.page.wait_for_timeout(400)

    async def open_audit_row(self, target: str | Locator, wait_ms: int = 1000) -> None:
        row = target if isinstance(target, Locator) else self.page.locator(target).first
        row = row.first
        await row.wait_for(state="visible", timeout=10000)
        await row.scroll_into_view_if_needed()
        await row.evaluate(
            """(el) => {
                document.querySelectorAll('.demo-highlight')
                    .forEach((item) => item.classList.remove('demo-highlight'));
                el.classList.add('demo-highlight');
            }"""
        )
        await self.page.wait_for_timeout(350)
        summary = row.locator("summary")
        if await summary.count():
            await summary.first.click()
        await self.page.wait_for_timeout(wait_ms)

    async def open_step_result(self, step_text: str, wait_ms: int = 1000) -> None:
        step = self.page.locator("#stepSpine .step", has_text=step_text).first
        await self.highlight(step, 300)
        summary = step.locator("summary")
        if await summary.count():
            await summary.first.click()
        await self.page.wait_for_timeout(wait_ms)


async def create_run(rec: Recorder, *, plan_approval: bool = False) -> str:
    previous = await rec.current_run()
    if plan_approval:
        await rec.highlight("#requirePlanApproval", 250)
        await rec.page.check("#requirePlanApproval")
        await rec.page.wait_for_timeout(400)
    await rec.click("#createBtn", 400)
    await rec.wait_new_run(previous)
    return previous


async def scene_overview(rec: Recorder) -> None:
    page = rec.page
    await rec.caption(
        "01",
        "控制台与工具注册表",
        "服务健康、运行队列、工具权限与风险集中在一个演示面板。",
    )
    await rec.highlight("#healthDot", 800)
    await rec.highlight("#runRows", 900)
    await rec.highlight("#emptyState", 900)
    await rec.highlight("#toolList", 1100)
    billing = page.locator("#toolList li", has_text="billing.issue_refund")
    await rec.highlight(billing, 1300)
    await rec.caption(
        "01",
        "工具声明权限、风险与降级链",
        "退款工具是高风险管理工具；订单与客户工具带只读副本作为备用通道。",
    )
    order = page.locator("#toolList li", has_text="order.query_order")
    await rec.highlight(order, 1300)
    await page.wait_for_timeout(400)


async def scene_happy_path(rec: Recorder) -> None:
    page = rec.page
    await rec.caption(
        "02",
        "跨系统编排 + 高风险人工审批",
        "目标：查询客户 C001 → 查询订单 O1001 → 退款 → 通知客户。",
    )
    await rec.click('.scenario-list [data-scenario="refund"]', 600)
    await rec.highlight("#goal", 900)
    await rec.caption(
        "02",
        "规划器拆解目标",
        "生成带机器可读断言的步骤；退款属于高风险写操作，执行前必须人工签核。",
    )
    await create_run(rec)
    await rec.wait_status("待人工审批")
    await rec.caption(
        "02",
        "流程在退款前暂停",
        "客户与订单查询已经完成；退款工具触发 interrupt()，等待 approver。",
    )
    await rec.highlight("#stepSpine", 1000)
    await rec.highlight(page.locator("#stepSpine .step", has_text="发起退款"), 900)
    await rec.highlight("#approvalGate", 1200)
    await rec.set_role("approver")
    await page.fill("#approvalNote", "金额与订单一致，批准退款")
    await page.wait_for_timeout(400)
    await rec.click('[data-decision="approve"]', 300)
    await rec.wait_status("已完成")
    await rec.caption(
        "02",
        "审批通过，从 checkpoint 恢复",
        "退款与通知完成；写操作与审批决定全部进入审计链。",
    )
    await rec.highlight("#resultBanner", 1000)
    await rec.open_step_result("发起退款", 1400)
    await rec.caption(
        "02",
        "结果可核查",
        "退款单号与通知投递结果保留在步骤结果中，供审核器校验。",
    )
    await page.wait_for_timeout(500)


async def scene_audit(rec: Recorder) -> None:
    page = rec.page
    await rec.caption(
        "03",
        "可校验审计链",
        "每个事件记录前序哈希与 SHA-256；审批、工具调用、模型路由全部入链。",
    )
    await rec.go_audit()
    await rec.highlight("#chainBanner", 1200)
    await rec.open_audit_row(
        page.locator("#auditRows tr", has_text="审批通过").last, 1200
    )
    await rec.caption(
        "03",
        "审批事件与哈希",
        "事件载荷包含审批人、工具与备注；哈希由前序哈希和事件内容共同计算。",
    )
    await rec.open_audit_row(
        page.locator("#auditRows tr", has_text="模型路由").first, 1200
    )
    await rec.caption(
        "03",
        "模型路由也进入审计",
        "规划、审核、摘要按用途选择模型；调用失败会自动降级到备用模型。",
    )
    await rec.highlight(page.locator("#auditRows tr", has_text="运行完成").last, 1200)
    await rec.back_to_plan()


async def scene_plan_approval(rec: Recorder) -> None:
    page = rec.page
    await rec.caption(
        "04",
        "计划审批闸口",
        "勾选“执行计划需要人工确认”，先签核整份计划，再执行工具。",
    )
    await rec.click('.scenario-list [data-scenario="refund"]', 500)
    await create_run(rec, plan_approval=True)
    await rec.wait_gate("计划审批")
    await rec.caption(
        "04",
        "计划等待签核",
        "审批人看到完整步骤与工具，再决定是否放行。",
    )
    await rec.highlight("#approvalGate", 1000)
    await rec.set_role("approver")
    await rec.click('[data-decision="approve"]', 300)
    await rec.wait_gate("高风险工具审批")
    await rec.caption(
        "04",
        "第二阶段：工具审批",
        "计划通过后执行器继续运行；退款作为高风险工具再次暂停。",
    )
    await rec.highlight("#approvalGate", 900)
    await rec.click('[data-decision="approve"]', 300)
    await rec.wait_status("已完成")
    await rec.caption(
        "04",
        "两阶段审批完成",
        "两个闸口的决策分别写入审计链，流程从 checkpoint 逐步恢复。",
    )
    await rec.highlight("#resultBanner", 900)
    await page.wait_for_timeout(500)


async def scene_rejection(rec: Recorder) -> None:
    page = rec.page
    await rec.caption(
        "05",
        "驳回路径",
        "审批人驳回高风险退款，流程立即终止，不产生任何写操作。",
    )
    await rec.click('.scenario-list [data-scenario="refund"]', 500)
    await create_run(rec)
    await rec.wait_status("待人工审批")
    await rec.wait_gate("高风险工具审批")
    await rec.set_role("approver")
    await page.fill("#approvalNote", "退款金额超出授权范围，驳回")
    await page.wait_for_timeout(400)
    await rec.click('[data-decision="reject"]', 300)
    await rec.wait_status("已驳回")
    await rec.caption(
        "05",
        "高风险写操作被拦截",
        "退款步骤标记为已驳回，后续通知步骤不会执行；状态与原因写入审计。",
    )
    await rec.highlight("#resultBanner", 900)
    await rec.highlight(page.locator("#stepSpine .step", has_text="发起退款"), 900)
    await rec.go_audit()
    await rec.open_audit_row(
        page.locator("#auditRows tr", has_text="审批驳回").last, 1200
    )
    await rec.highlight(page.locator("#auditRows tr", has_text="运行驳回").last, 1000)
    await rec.back_to_plan()


async def scene_resilience(rec: Recorder) -> None:
    page = rec.page
    await rec.caption(
        "06",
        "容错执行：超时重试与只读副本降级",
        "故障注入模拟外部系统不稳定；重试后成功，持续失败则切换备用通道。",
    )
    await rec.click('.scenario-list [data-scenario="retry"]', 500)
    await create_run(rec)
    await rec.wait_status("已完成")
    await rec.caption(
        "06",
        "超时一次：自动重试后成功",
        "订单主接口首次超时，第二次尝试成功；步骤记录尝试次数。",
    )
    await rec.highlight(page.locator("#stepSpine .step", has_text="查询订单"), 800)
    await rec.open_step_result("查询订单", 1000)
    await rec.go_audit()
    await rec.open_audit_row(
        page.locator("#auditRows tr", has_text="工具超时").last, 1000
    )
    await rec.highlight(page.locator("#auditRows tr", has_text="工具重试").last, 1200)

    await rec.caption(
        "06",
        "持续失败：切换只读副本",
        "主接口连续失败 3 次后，调度器调用订单只读副本；降级事件写入审计。",
    )
    await rec.click('.scenario-list [data-scenario="fallback"]', 500)
    await create_run(rec)
    await rec.wait_status("已完成")
    await rec.highlight(page.locator("#stepSpine .step", has_text="查询订单"), 800)
    await rec.open_step_result("查询订单", 1200)
    await rec.caption(
        "06",
        "降级结果可追溯",
        "最终结果来自 order-replica；步骤仍通过审核，数据来源在结果中可见。",
    )
    await rec.go_audit()
    await rec.open_audit_row(
        page.locator("#auditRows tr", has_text="切换备用工具").last, 1300
    )
    await rec.back_to_plan()


async def scene_permission(rec: Recorder) -> None:
    page = rec.page
    await rec.caption(
        "07",
        "权限控制：审批之前就拒绝",
        "viewer 只有读取权限；退款调用在创建审批请求之前被拦截。",
    )
    await rec.click('.scenario-list [data-scenario="denied"]', 500)
    await rec.caption(
        "07",
        "角色：viewer",
        "只读角色尝试发起退款流程；客户与订单读取仍然允许。",
    )
    await create_run(rec)
    await rec.wait_status("失败")
    await rec.caption(
        "07",
        "权限拒绝已记录",
        "错误信息与 permission.denied 事件保留审计；没有生成审批请求。",
    )
    await rec.highlight("#resultBanner", 1000)
    await rec.highlight(page.locator("#stepSpine .step", has_text="发起退款"), 900)
    await rec.go_audit()
    await rec.open_audit_row(
        page.locator("#auditRows tr", has_text="权限拒绝").last, 1300
    )
    await rec.back_to_plan()


async def scene_tool_coverage(rec: Recorder) -> None:
    page = rec.page
    await rec.caption(
        "08",
        "工具覆盖：库存、工单与通知",
        "一条流程连续调用库存、工单与邮件工具。",
    )
    await rec.set_role("operator")
    await page.fill(
        "#goal",
        "查询 SKU-1001 的库存，并为客户 C002 创建工单并发送通知",
    )
    await rec.highlight("#goal", 800)
    await create_run(rec)
    await rec.wait_status("已完成")
    await rec.caption(
        "08",
        "四个步骤全部通过审核",
        "客户读取 → 库存查询 → 工单创建 → 邮件通知；每一步都有断言校验。",
    )
    await rec.highlight("#resultBanner", 900)
    await rec.highlight("#stepSpine", 900)
    await rec.open_step_result("查询库存", 1300)
    await rec.caption(
        "08",
        "业务结果可读",
        "SKU-1001 可用库存 42；工单与邮件分别返回业务编号。",
    )
    await rec.open_step_result("创建客服工单", 1000)
    await rec.page.wait_for_timeout(600)


async def run_demo() -> tuple[Path, list[dict], list[str]]:
    DOCS.mkdir(parents=True, exist_ok=True)
    video_dir = WORK / "video"
    if video_dir.exists():
        shutil.rmtree(video_dir)
    video_dir.mkdir(parents=True)

    page_errors: list[str] = []
    chapters: list[dict] = []
    webm_path = DOCS / "flowpilot-demo.webm"
    success = False

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(
            channel="msedge",
            headless=True,
            args=["--hide-scrollbars"],
        )
        context = await browser.new_context(
            viewport=VIEWPORT,
            record_video_dir=str(video_dir),
            record_video_size=VIEWPORT,
            locale="zh-CN",
            color_scheme="light",
        )
        page = await context.new_page()
        page.on("pageerror", lambda error: page_errors.append(str(error)))
        page.on(
            "console",
            lambda message: (
                page_errors.append(message.text) if message.type == "error" else None
            ),
        )
        video = page.video
        rec = Recorder(page)

        try:
            await page.goto(BASE_URL, wait_until="domcontentloaded")
            await rec.install_overlay()
            await rec.show_title()
            await page.wait_for_function(
                "document.querySelectorAll('#toolList li').length >= 6",
                timeout=20000,
            )
            await page.wait_for_function(
                "document.querySelector('#healthText')?.innerText.includes('服务正常')",
                timeout=20000,
            )

            await scene_overview(rec)
            await scene_happy_path(rec)
            await scene_audit(rec)
            await scene_plan_approval(rec)
            await scene_rejection(rec)
            await scene_resilience(rec)
            await scene_permission(rec)
            await scene_tool_coverage(rec)
            await rec.caption(
                "09",
                "演示完成",
                "从规则规划、人工审批，到容错执行与哈希链审计。",
            )
            await page.wait_for_timeout(600)
            await rec.show_end()
            success = True
            chapters = rec.chapters
        finally:
            await context.close()
            await browser.close()
            try:
                temp_video = Path(await video.path())
                shutil.copy2(temp_video, webm_path)
                print(f"webm={webm_path} size={webm_path.stat().st_size}", flush=True)
            except Exception as exc:  # noqa: BLE001
                print(f"保存视频失败: {exc}", flush=True)

    if page_errors:
        print("页面错误:")
        for error in page_errors:
            print(f"  {error}")

    chapters_path = DOCS / "flowpilot-demo-chapters.txt"
    lines = ["00:00 片头"]
    lines.extend(
        f"{clock(chapter['elapsed'])} {chapter['number']} {chapter['title']}"
        for chapter in chapters
    )
    chapters_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"chapters={chapters_path}", flush=True)

    if not success:
        raise RuntimeError("录制流程未完整走完，请查看页面错误与视频文件")
    return webm_path, chapters, page_errors


def main() -> int:
    try:
        webm_path, chapters, page_errors = asyncio.run(run_demo())
    except Exception as exc:  # noqa: BLE001
        print(f"录制失败: {exc}", flush=True)
        traceback.print_exc()
        return 1
    print("录制完成")
    print(f"视频: {webm_path}")
    print(f"章节: {len(chapters)} 个")
    if page_errors:
        print(f"页面错误: {len(page_errors)} 条（见上方输出）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
