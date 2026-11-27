#!/usr/bin/env python3
from __future__ import annotations

import asyncio
import os
import shutil
import time
from pathlib import Path

from playwright.async_api import Locator, Page, async_playwright

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
WORK = ROOT / "demo-model-work"
BASE_URL = os.getenv("DEMO_BASE_URL", "http://127.0.0.1:8100")
VIEWPORT = {"width": 1440, "height": 900}

OVERLAY_CSS = """
#demo-caption {
  position: fixed; left: 50%; bottom: 20px; transform: translateX(-50%);
  width: min(1120px, calc(100vw - 48px)); z-index: 2147483000;
  display: flex; align-items: flex-start; gap: 14px;
  padding: 13px 18px 13px 14px; border-left: 4px solid #e0a100;
  border-radius: 3px; background: rgba(13, 23, 40, 0.95);
  box-shadow: 0 12px 40px rgba(6, 12, 24, 0.35); color: #f7fafc;
  pointer-events: none; font-family: "Segoe UI", "Microsoft YaHei", sans-serif;
}
.demo-caption-index {
  flex: none; width: 46px; height: 46px; display: grid; place-items: center;
  background: #e0a100; color: #152238;
  font: 700 16px/1 "Cascadia Mono", Consolas, monospace;
}
.demo-caption-copy strong {
  display: block; font-family: Bahnschrift, "Segoe UI", "Microsoft YaHei", sans-serif;
  font-size: 19px; line-height: 1.3; letter-spacing: 0.01em;
}
.demo-caption-copy p {
  margin: 3px 0 0; color: #c9d6e4; font-size: 13px; line-height: 1.45;
}
.demo-highlight {
  outline: 3px solid #ffb000 !important; outline-offset: 4px !important;
  box-shadow: 0 0 0 8px rgba(255, 176, 0, 0.18) !important;
}
#demo-title, #demo-end {
  position: fixed; inset: 0; z-index: 2147483002; display: grid; place-items: center;
  overflow: hidden; background: #0d1728; color: #f7fafc; pointer-events: none;
  font-family: "Segoe UI", "Microsoft YaHei", sans-serif;
  transition: opacity 0.7s ease;
}
#demo-title::before, #demo-end::before {
  content: ""; position: absolute; inset: 0;
  background-image:
    linear-gradient(rgba(255,255,255,.045) 1px, transparent 1px),
    linear-gradient(90deg, rgba(255,255,255,.045) 1px, transparent 1px);
  background-size: 32px 32px;
}
.demo-title-inner, .demo-end-inner {
  position: relative; z-index: 1; width: min(1080px, calc(100vw - 96px));
}
.demo-kicker {
  color: #e0a100; font: 600 12px/1 "Cascadia Mono", Consolas, monospace;
  letter-spacing: 0.16em;
}
#demo-title h1 {
  margin: 20px 0 0; font-family: Bahnschrift, "Microsoft YaHei", sans-serif;
  font-size: 72px; line-height: 1.04; font-weight: 700;
}
.demo-lede { margin: 22px 0 0; color: #d9e2ec; font-size: 22px; line-height: 1.5; }
.demo-flow {
  display: flex; align-items: center; gap: 14px; margin-top: 30px;
  color: #9fb4cd; font: 600 15px/1 "Cascadia Mono", Consolas, monospace;
}
.demo-flow .arrow { color: #e0a100; }
.demo-points {
  display: flex; flex-wrap: wrap; gap: 12px 28px; margin: 32px 0 0;
  padding: 0; list-style: none; color: #c9d6e4; font-size: 14px;
}
.demo-points li::before { content: "—"; margin-right: 8px; color: #e0a100; }
#demo-title.demo-title-hide { opacity: 0; }
.demo-end-inner h1 {
  margin: 18px 0 0; font-family: Bahnschrift, "Microsoft YaHei", sans-serif;
  font-size: 54px; line-height: 1.1;
}
.demo-end-grid {
  display: grid; grid-template-columns: 1fr 1fr; gap: 13px 42px;
  margin-top: 28px; color: #d9e2ec; font-size: 15px;
}
.demo-end-grid span::before {
  content: "+"; margin-right: 10px; color: #e0a100;
  font-family: "Cascadia Mono", Consolas, monospace;
}
.demo-end-meta {
  margin-top: 34px; color: #8da2ba;
  font: 12px/1.6 "Cascadia Mono", Consolas, monospace;
}
"""

TITLE_HTML = """
<div class="demo-title-inner">
  <p class="demo-kicker">REAL MODEL CALL / 真实模型调用</p>
  <h1>从模型返回，<br>到审计可查</h1>
  <p class="demo-lede">Anthropic Messages API · claude-sonnet-5</p>
  <div class="demo-flow">
    <span>Planner</span><span class="arrow">→</span>
    <span>Reviewer</span><span class="arrow">→</span>
    <span>Finalizer</span>
  </div>
  <ul class="demo-points">
    <li>真实模型请求</li>
    <li>model.routed 审计</li>
    <li>失败自动回退</li>
    <li>密钥不进前端</li>
  </ul>
</div>
"""

END_HTML = """
<div class="demo-end-inner">
  <p class="demo-kicker">REAL MODEL / TRACEABLE</p>
  <h1>真实模型调用完成</h1>
  <div class="demo-end-grid">
    <span>Provider · anthropic</span>
    <span>Model · claude-sonnet-5</span>
    <span>Planner · Reviewer · Finalizer</span>
    <span>model.routed 审计事件</span>
    <span>失败回退 mock-cheap</span>
    <span>凭据只在本机 .env</span>
  </div>
  <p class="demo-end-meta">FastAPI · LangGraph · Anthropic Messages API · 20 automated tests</p>
</div>
"""


class Recorder:
    def __init__(self, page: Page) -> None:
        self.page = page
        self.started = time.monotonic()

    async def install(self) -> None:
        await self.page.add_style_tag(content=OVERLAY_CSS)

    async def title(self) -> None:
        await self.page.evaluate(
            """(html) => {
                const el = document.createElement('div');
                el.id = 'demo-title';
                el.innerHTML = html;
                document.body.appendChild(el);
            }""",
            TITLE_HTML,
        )
        await self.page.wait_for_timeout(3600)
        await self.page.evaluate(
            "document.getElementById('demo-title')?.classList.add('demo-title-hide')"
        )
        await self.page.wait_for_timeout(800)
        await self.page.evaluate("document.getElementById('demo-title')?.remove()")

    async def end(self) -> None:
        await self.page.evaluate(
            """(html) => {
                const el = document.createElement('div');
                el.id = 'demo-end';
                el.innerHTML = html;
                document.body.appendChild(el);
            }""",
            END_HTML,
        )
        await self.page.wait_for_timeout(5000)

    async def caption(self, number: str, title: str, detail: str = "") -> None:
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
        print(
            f"[{time.monotonic() - self.started:05.1f}s] {number} {title}", flush=True
        )

    async def highlight(self, target: str | Locator, wait_ms: int = 800) -> Locator:
        locator = (
            target if isinstance(target, Locator) else self.page.locator(target).first
        )
        await locator.wait_for(state="visible", timeout=15000)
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

    async def click(self, target: str | Locator, wait_ms: int = 500) -> None:
        locator = await self.highlight(target, 250)
        await locator.click(timeout=15000)
        await self.page.wait_for_timeout(wait_ms)

    async def current_run(self) -> str:
        return (await self.page.locator("#detailId").inner_text()).strip()

    async def wait_new_run(self, previous: str, timeout: int = 30000) -> None:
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

    async def wait_terminal(self, timeout: int = 120000) -> str:
        await self.page.wait_for_function(
            """() => {
                const el = document.querySelector('#detailStatus');
                if (!el) return false;
                return ['已完成', '失败', '已驳回'].some((text) =>
                    el.innerText.includes(text));
            }""",
            timeout=timeout,
        )
        return (await self.page.locator("#detailStatus").inner_text()).strip()

    async def open_audit_row(self, row: Locator, wait_ms: int = 1200) -> None:
        await self.highlight(row, 300)
        summary = row.locator("summary")
        if await summary.count():
            await summary.first.click()
        await self.page.wait_for_timeout(wait_ms)


async def main() -> int:
    DOCS.mkdir(exist_ok=True)
    video_dir = WORK / "video"
    if video_dir.exists():
        shutil.rmtree(video_dir)
    video_dir.mkdir(parents=True)
    output = DOCS / "flowpilot-model-demo.webm"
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
        video = page.video
        rec = Recorder(page)
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on(
            "console",
            lambda message: (
                errors.append(message.text) if message.type == "error" else None
            ),
        )

        try:
            await page.goto(BASE_URL, wait_until="domcontentloaded")
            await rec.install()
            await rec.title()
            await page.wait_for_function(
                "document.querySelector('#modelText')?.innerText.includes('anthropic')",
                timeout=20000,
            )
            await page.wait_for_function(
                "document.querySelector('#healthText')?.innerText.includes('服务正常')",
                timeout=20000,
            )
            await rec.caption(
                "01",
                "真实模型已配置",
                "健康状态返回 provider=anthropic、model=claude-sonnet-5；密钥不会出现在页面。",
            )
            await rec.highlight("#modelText", 1300)
            await rec.caption(
                "02",
                "发起一次真实模型调用",
                "创建一个客户查询；Planner、Reviewer、Finalizer 的文本生成都会请求真实模型。",
            )
            await page.fill("#goal", "查询客户 C001")
            await rec.highlight("#goal", 700)
            previous = await rec.current_run()
            await rec.click("#createBtn", 300)
            await rec.wait_new_run(previous)
            status = await rec.wait_terminal()
            print("run_status=", status, flush=True)
            if "已完成" not in status:
                raise RuntimeError(f"运行未成功: {status}")
            run_id = await rec.current_run()
            audit = await page.evaluate(
                """async (runId) => {
                    const response = await fetch(`/api/v1/runs/${runId}/audit`);
                    return response.json();
                }""",
                run_id,
            )
            routed = [
                event
                for event in audit["events"]
                if event["event_type"] == "model.routed"
            ]
            fallback = [
                event
                for event in audit["events"]
                if event["event_type"] == "model.fallback"
            ]
            print(
                "model_routed=",
                [
                    (
                        event["payload"].get("purpose"),
                        event["payload"].get("provider"),
                        event["payload"].get("model"),
                    )
                    for event in routed
                ],
                "fallbacks=",
                len(fallback),
                flush=True,
            )
            if (
                fallback
                or not routed
                or any(
                    event["payload"].get("provider") != "anthropic" for event in routed
                )
            ):
                raise RuntimeError("模型路由审计未显示真实 Anthropic 调用")
            await rec.caption(
                "03",
                "模型生成规划说明",
                "页面中的规划说明来自真实模型返回，而不是本地 mock；计划仍由规则生成并逐步校验。",
            )
            await rec.highlight("#planRationale", 1800)
            await rec.caption(
                "04",
                "审计链记录每次模型路由",
                "打开 model.routed：包含 provider、model、purpose 和复杂度。",
            )
            await page.locator("#tabAudit").click()
            await page.wait_for_function(
                """() => {
                    const chain = document.querySelector('#chainBanner');
                    return chain && chain.innerText.includes('哈希链完整');
                }""",
                timeout=20000,
            )
            await page.wait_for_timeout(500)
            rows = page.locator("#auditRows tr", has_text="模型路由")
            count = await rows.count()
            print("model_routed_rows=", count, flush=True)
            if count < 2:
                raise RuntimeError("审计表中缺少模型路由事件")
            await rec.open_audit_row(rows.first, 1400)
            await rec.highlight(rows.nth(1), 900)
            await rec.highlight(rows.last, 1000)
            await rec.caption(
                "05",
                "执行摘要也来自模型",
                "Finalizer 使用真实模型生成执行摘要；provider/model/purpose 全部留在审计链。",
            )
            await page.locator("#tabPlan").click()
            await page.wait_for_timeout(500)
            if await page.locator("#resultNote").is_visible():
                await rec.highlight("#resultNote", 1600)
            else:
                await rec.highlight("#resultBanner", 1200)
            await rec.caption(
                "06",
                "真实调用完成",
                "失败时路由层自动回退到 mock-cheap，不阻断业务流程。",
            )
            await page.wait_for_timeout(700)
            await rec.end()
            success = True
        finally:
            await context.close()
            await browser.close()
            try:
                temp_video = Path(await video.path())
                shutil.copy2(temp_video, output)
                print(f"webm={output} size={output.stat().st_size}", flush=True)
            except Exception as exc:  # noqa: BLE001
                print(f"保存视频失败: {exc}", flush=True)
        if errors:
            print("页面错误:", errors, flush=True)

    if not success:
        raise RuntimeError("录制未完整完成")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
