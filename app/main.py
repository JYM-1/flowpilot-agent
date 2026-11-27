from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from app.api.routes import router
from app.config import Settings
from app.db.database import Database
from app.db.repositories import (
    ApprovalRepository,
    AuditRepository,
    RunRepository,
    ToolExecutionRepository,
)
from app.infra.locks import RunLockManager
from app.llm.router import ModelRouter
from app.tools.builtin import DemoBackend, build_registry
from app.tools.dispatcher import ToolDispatcher
from app.workflow.graph import build_graph
from app.workflow.manager import RunManager
from app.workflow.nodes import WorkflowDeps

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings: Settings = app.state.settings

    database = Database(settings.database_url)
    await database.create_all()

    runs = RunRepository(database)
    approvals = ApprovalRepository(database)
    executions = ToolExecutionRepository(database)
    audit = AuditRepository(database)

    demo_backend = DemoBackend()
    registry = build_registry(settings, demo_backend)
    dispatcher = ToolDispatcher(registry, executions, settings)
    model_router = ModelRouter(settings)
    deps = WorkflowDeps(
        settings=settings,
        registry=registry,
        dispatcher=dispatcher,
        approvals=approvals,
        audit=audit,
        router=model_router,
    )

    locks = RunLockManager(settings)
    await locks.connect()

    checkpoint_backend = settings.resolved_checkpoint_backend()
    checkpoint_cm = None
    if checkpoint_backend == "memory":
        saver = MemorySaver()
    elif checkpoint_backend == "sqlite":
        Path(settings.checkpoint_sqlite_path).parent.mkdir(parents=True, exist_ok=True)
        checkpoint_cm = AsyncSqliteSaver.from_conn_string(
            settings.checkpoint_sqlite_path
        )
        saver = await checkpoint_cm.__aenter__()
    elif checkpoint_backend == "postgres":
        checkpoint_cm = AsyncPostgresSaver.from_conn_string(
            settings.checkpoint_postgres_dsn()
        )
        saver = await checkpoint_cm.__aenter__()
        await saver.setup()
    else:
        raise RuntimeError(f"未知 checkpoint 后端: {checkpoint_backend}")

    graph = build_graph(deps, saver)
    manager = RunManager(
        graph=graph,
        runs=runs,
        approvals=approvals,
        audit=audit,
        locks=locks,
        settings=settings,
    )

    app.state.db = database
    app.state.runs = runs
    app.state.approvals = approvals
    app.state.executions = executions
    app.state.audit = audit
    app.state.demo_backend = demo_backend
    app.state.registry = registry
    app.state.dispatcher = dispatcher
    app.state.model_router = model_router
    app.state.locks = locks
    app.state.graph = graph
    app.state.manager = manager
    app.state.checkpoint_backend = checkpoint_backend

    await manager.recover_pending_runs()
    logger.info(
        "FlowPilot 启动：checkpoint=%s, redis=%s", checkpoint_backend, locks.status()
    )

    try:
        yield
    finally:
        await manager.shutdown()
        await locks.close()
        if checkpoint_cm is not None:
            await checkpoint_cm.__aexit__(None, None, None)
        await database.dispose()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    app = FastAPI(
        title="FlowPilot 多工具业务流程自动化 Agent",
        description="Planner-Executor-Reviewer 架构的演示原型：工具编排、权限控制、人工审批、幂等执行与审计追踪。",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.settings = settings

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(router)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    return app


app = create_app()
