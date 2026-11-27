from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import redis.asyncio as redis
from redis.exceptions import RedisError

from app.config import Settings

logger = logging.getLogger(__name__)

RELEASE_SCRIPT = """
if redis.call('get', KEYS[1]) == ARGV[1] then
    return redis.call('del', KEYS[1])
else
    return 0
end
"""


class LockUnavailable(RuntimeError):
    pass


class RunLockManager:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._local: dict[str, asyncio.Lock] = {}
        self._redis: redis.Redis | None = None
        self._redis_error: str | None = None

    async def connect(self) -> None:
        if not self.settings.redis_url or not self.settings.redis_url.strip():
            return
        try:
            client = redis.from_url(
                self.settings.redis_url,
                encoding="utf-8",
                decode_responses=True,
            )
            await client.ping()
            self._redis = client
        except (RedisError, OSError) as exc:
            self._redis_error = str(exc)
            logger.warning("Redis 不可用，回退到进程内锁: %s", exc)

    async def close(self) -> None:
        if self._redis is not None:
            await self._redis.aclose()

    def status(self) -> str:
        if not self.settings.redis_url or not self.settings.redis_url.strip():
            return "disabled"
        if self._redis is not None:
            return "connected"
        return f"unavailable: {self._redis_error or 'unknown'}"

    @asynccontextmanager
    async def acquire(self, run_id: str) -> AsyncIterator[None]:
        local = self._local.setdefault(run_id, asyncio.Lock())
        if local.locked():
            raise LockUnavailable(f"运行 {run_id} 正在被另一个任务处理")
        await local.acquire()

        redis_key = f"flowpilot:run-lock:{run_id}"
        token: str | None = None
        try:
            if self._redis is not None:
                token = uuid.uuid4().hex
                acquired = await self._redis.set(
                    redis_key,
                    token,
                    nx=True,
                    ex=self.settings.redis_lock_ttl_seconds,
                )
                if not acquired:
                    raise LockUnavailable(f"运行 {run_id} 已被其他节点锁定")
            yield
        finally:
            if self._redis is not None and token is not None:
                try:
                    await self._redis.eval(RELEASE_SCRIPT, 1, redis_key, token)
                except RedisError as exc:
                    logger.warning("释放 Redis 锁失败: %s", exc)
            local.release()
