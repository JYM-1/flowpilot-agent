# FlowPilot · 多工具业务流程自动化 Agent

> 独立开发的 Agent 工作流演示项目：把业务目标拆成可验证子任务，按角色权限调用多个业务工具；高风险操作自动暂停等待人工签核，执行状态可恢复，全过程写入可校验的 SHA-256 审计链。

[![tests](https://github.com/JYM-1/multi-tool-workflow--agent/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/JYM-1/multi-tool-workflow--agent/actions/workflows/tests.yml)

[![FlowPilot 演示：高风险退款审批](docs/flowpilot-demo-preview.gif)](https://jym-1.github.io/multi-tool-workflow--agent/)

[在线演示](https://jym-1.github.io/multi-tool-workflow--agent/)（1 分 50 秒完整视频，中文字幕） · [真实模型调用录屏](https://jym-1.github.io/multi-tool-workflow--agent/#model-demo) · [下载 MP4](https://raw.githubusercontent.com/JYM-1/multi-tool-workflow--agent/main/docs/flowpilot-demo.mp4) · [章节目录](docs/flowpilot-demo-chapters.txt)

## 项目速览

| 维度 | 内容 |
| --- | --- |
| 项目角色 | 独立开发：架构设计、后端、工作流、演示面板、测试与容器化 |
| 业务场景 | 跨系统查询 → 人工审批 → 退款 / 通知 / 工单 → 审计追溯 |
| 核心架构 | Planner–Executor–Reviewer + LangGraph checkpointer |
| 安全与风险 | 工具 scopes 校验、风险分级、计划/工具双层审批、审计哈希链 |
| 稳定性 | 幂等执行、超时重试、只读副本降级、重启恢复 |
| 技术栈 | Python 3.11+ · FastAPI · LangGraph · SQLAlchemy · SQLite/PostgreSQL · Redis · Docker · Anthropic SDK |
| 交付验证 | 20 项自动化测试 · 9 个演示场景 · GitHub Actions CI |

**项目成果**：完成可运行的多工具协同自动化原型，支持流程编排、权限控制、人工接管、故障恢复与审计追踪，并配有自动化测试、Docker 配置和可复现的演示视频。

项目定位是业务方案验证，不连接真实外部系统：CRM、订单、退款、通知、工单、库存均为内存模拟，身份通过演示请求头传入。

## 核心能力

- **可验证任务编排**：规划器识别客户、订单、SKU 等实体与动作意图，生成带 `verify` 断言的步骤；审核器逐项校验后才进入下一步。
- **人工接管**：计划审批与高风险工具审批两层闸口；LangGraph `interrupt()` 暂停，审批后 `Command(resume=...)` 原地恢复，不丢失状态与上下文。
- **权限与工具治理**：工具注册表统一声明 scopes、风险等级、超时、重试与降级链；只读角色在创建审批请求之前即被拦截。
- **可靠执行**：成功结果按幂等键重放；瞬时错误指数退避重试；主系统持续失败自动切换只读副本；崩溃后从 checkpoint 恢复。
- **审计追踪**：每次运行一条 SHA-256 前序哈希链，覆盖规划、审批、权限、工具、重试、降级、模型路由与恢复。
- **演示与验证**：单页控制台、OpenAPI、CLI 演示、20 项自动化测试与完整演示视频。

**规模数字**：6 个工具 · 4 类角色 · 9 个视频场景 · 20 项测试。

## 演示场景

视频按以下路径走完主要能力；点击上方 GIF 或链接即可观看完整过程。

| 时间 | 场景 | 展示点 |
| --- | --- | --- |
| 00:04 | 控制台与工具注册表 | 服务健康、运行队列、工具风险/权限/超时 |
| 00:11 | 跨系统编排 + 高风险审批 | 4 步计划、`interrupt()` 暂停、approver 签核、checkpoint 恢复 |
| 00:28 | 可校验审计链 | 事件载荷、前序哈希、模型路由记录 |
| 00:35 | 计划审批 + 二次工具审批 | 两层闸口分别签核 |
| 00:49 | 驳回路径 | 高风险写操作被拦截，后续步骤不执行 |
| 01:01 | 重试与降级 | 超时重试、主接口持续失败切换只读副本 |
| 01:20 | 权限拒绝 | viewer 在创建审批前被拒绝 |
| 01:30 | 库存 / 工单 / 通知 | 一条流程覆盖全部六个工具 |

[在线演示页](https://jym-1.github.io/multi-tool-workflow--agent/)支持视频播放与章节跳转；视频为静音中文字幕版，章节目录见 [flowpilot-demo-chapters.txt](docs/flowpilot-demo-chapters.txt)。

## 真实模型调用

应用支持 `mock`、OpenAI 兼容和 Anthropic Messages API 三种模型模式。当前本地演示通过 `LLM_MODE=anthropic` 接入真实模型：Planner 的规划说明、Reviewer 的审核意见和 Finalizer 的执行摘要都会实际调用模型；provider、model、purpose 与失败回退均写入审计链。

模型凭据只保存在本地 `.env`，不进入前端或仓库；配置兼容 `FOUNDRY_LLM_PROVIDER`、`FOUNDRY_ANTHROPIC_*` 和 `FOUNDRY_LLM_TIMEOUT_S` 命名。

[观看真实模型调用录屏](https://jym-1.github.io/multi-tool-workflow--agent/#model-demo)

## 架构

```mermaid
flowchart LR
    U[Demo UI / API] --> M[Run Manager]
    subgraph Workflow[Planner–Executor–Reviewer]
        P[Planner] --> E[Executor]
        E --> R[Reviewer]
        R -->|next step| E
        R -->|all passed| F[Finalizer]
    end
    M --> P
    E <--> H[Human Approval<br/>interrupt / resume]
    E --> D[Tool Dispatcher]
    D --> T[CRM · Order · Refund · Notify · Ticket · Inventory]
    D --> X[(tool_executions)]
    M --> DB[(runs / approvals / audit_events)]
    M <--> C[(LangGraph Checkpoint<br/>SQLite / PostgreSQL)]
    M <--> L[(Redis Run Lock)]
```

执行路径：

1. API 创建运行并写入 `runs` 与审计；`Run Manager` 启动工作流。
2. Planner 拆解目标，生成带机器可读断言的步骤，checkpoint 持久化状态。
3. Executor 逐步执行：权限校验 → 风险判断 →（必要时）人工审批 → 工具调用。
4. Reviewer 按断言校验结果；全部通过后 Finalizer 生成摘要。
5. 每次中断、完成或恢复都同步业务表；进程重启后从 checkpoint 继续。

## 关键技术实现

| 技术难点 | 实现方式 | 关键代码 |
| --- | --- | --- |
| 可恢复的人机审批 | LangGraph `interrupt()` / `Command(resume=...)`，审批表与节点重入幂等 | [nodes.py](app/workflow/nodes.py) |
| 跨重试与重启幂等 | `run_id:step_id:tool` 唯一执行键；成功结果重放并记录审计 | [dispatcher.py](app/tools/dispatcher.py) |
| 崩溃恢复 | SQLite/PostgreSQL checkpointer；启动时恢复待审批、已决策和中断运行 | [manager.py](app/workflow/manager.py) |
| 防篡改审计 | canonical JSON + SHA-256 前序哈希链，接口实时校验 `chain_valid` | [repositories.py](app/db/repositories.py) |
| 权限与风险治理 | `ToolRegistry` + scopes + risk + 双层人工审批 | [base.py](app/tools/base.py) · [permissions.py](app/auth/permissions.py) |
| 模型路由与降级 | 按用途/复杂度选路；provider 失败自动回退到 mock | [router.py](app/llm/router.py) |
| API 与运行管理 | FastAPI、后台运行、审批恢复、审计查询 | [routes.py](app/api/routes.py) |

设计取舍：

- 演示中的执行计划由确定性规则规划器生成，保证可复现与可验证；模型路由层负责规划说明、审核意见与摘要，并支持接入 OpenAI 兼容或 Anthropic 兼容接口。
- 审计链在单进程内串行追加，适合演示和单 worker；多实例生产部署应改用数据库 advisory lock 或独立审计服务。
- 身份通过请求头模拟，仅用于演示；工具权限、风险分级、审批与审计是项目的核心安全实现。

## 工程化与验证

- **测试**：20 项自动化测试，覆盖审批通过/驳回、两阶段审批、角色越权、重试、降级、幂等、审计篡改、模型路由降级与重启恢复。
- **CI**：GitHub Actions 执行 Ruff、格式检查与 Pytest。
- **本地运行**：SQLite 零外部依赖；Docker Compose 提供 PostgreSQL + Redis 部署。
- **演示资产**：1 分 50 秒视频、封面与章节目录随仓库提供。

## 快速开始

### Docker Compose

```bash
docker compose up --build
```

打开 <http://localhost:8000>，接口文档在 <http://localhost:8000/docs>。

### 本地运行

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload
```

运行测试：

```bash
pytest -q
```

命令行演示：

```bash
python scripts/demo.py
```

常用演示场景：

```bash
python scripts/demo.py --goal "查询订单 O1001" --fault order.query_order=error_always
python scripts/demo.py --goal "查询客户 C002" --plan-approval --reject
```

## 项目结构

```
app/
  workflow/   Planner–Executor–Reviewer、断点恢复、运行管理与审计
  tools/      工具注册表、权限/风险、幂等/重试/降级调度
  llm/        模型路由与 provider 降级
  db/         业务表、审批、执行记录与审计哈希链
  api/        FastAPI 路由与请求头身份
  static/     原生 HTML/CSS/JS 演示面板
tests/        20 项 API/工作流/可靠性/审计/恢复测试
scripts/      CLI 演示脚本
.github/      GitHub Actions CI
docs/         GitHub Pages 演示页、视频、封面、章节与截图
```

## 界面

![FlowPilot 控制台](docs/dashboard.png)

## 工具目录

| 工具 | 风险 | 需审批 | 权限 | 降级 |
| --- | --- | --- | --- | --- |
| `crm.lookup_customer` | 低 | 否 | `crm:read` | 客户只读副本 |
| `order.query_order` | 低 | 否 | `order:read` | 订单只读副本 |
| `billing.issue_refund` | 高 | 是 | `billing:refund` | 无 |
| `notification.send_email` | 中 | 否 | `notify:send` | 无 |
| `ticket.create_ticket` | 低 | 否 | `ticket:write` | 无 |
| `inventory.check_stock` | 低 | 否 | `inventory:read` | 无 |

模拟数据：客户 `C001`（张伟）、`C002`（李娜）；订单 `O1001`（1299 元，paid）、`O1002`（88.5 元，shipped）；库存 `SKU-1001`、`SKU-2002`。

## API 与角色

<details>
<summary>展开 API 列表</summary>

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/v1/runs` | 创建并启动运行 |
| GET | `/api/v1/runs?limit=50` | 最近运行 |
| GET | `/api/v1/runs/{run_id}` | 运行详情、计划步骤、待审批 |
| GET | `/api/v1/runs/{run_id}/audit` | 审计事件与 `chain_valid` |
| GET | `/api/v1/approvals?status=pending` | 审批列表 |
| POST | `/api/v1/runs/{run_id}/approvals/{approval_id}/decision` | 批准/驳回并恢复流程 |
| GET | `/api/v1/tools` | 工具目录 |
| GET | `/api/v1/healthz` | 服务、数据库、checkpoint、Redis 状态 |

</details>

| 角色 | 能力 |
| --- | --- |
| `operator` | 发起流程、执行常规工具、发起高风险操作 |
| `approver` | operator 全部能力 + 审批计划与高风险工具 |
| `admin` | 全部权限 |
| `viewer` | 只读客户、订单与库存；退款会被拒绝并写入 `permission.denied` |

完整配置项见 [.env.example](.env.example)，本地默认使用 SQLite；配置 `LLM_MODE=anthropic` 与 `ANTHROPIC_*`（兼容 `FOUNDRY_*` 命名）可调用 Anthropic Messages API，配置 `LLM_MODE=openai` 可使用 OpenAI 兼容接口。

## 已知边界

- 演示级身份与权限：请求头可伪造，任何 approver/admin 可审批；未实现申请人与审批人分离、审批超时升级。
- 外部系统为内存模拟，重启后业务数据重置；运行、审批、审计和 checkpoint 持久化。
- 规划器默认规则实现以保证可复现；真实 LLM 计划解析可从现有 router 扩展。
- 审计链采用单进程锁串行追加；多实例部署需要更强的全局序列与审计存储方案。
- 未提供在线托管实例，克隆仓库后按快速开始本地运行。
