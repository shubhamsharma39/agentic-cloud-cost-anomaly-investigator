"""Locks and short-lived cached values, in Redis when configured and in memory otherwise."""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from time import monotonic
from typing import Protocol

from redis.asyncio import Redis


class Busy(Exception):
    """Someone else holds the lock."""


class Coordinator(Protocol):
    name: str

    def lock(self, key: str, *, ttl: int, wait: float = 0) -> AbstractAsyncContextManager[None]: ...
    async def get(self, key: str) -> dict | None: ...
    async def put(self, key: str, value: dict, *, ttl: int) -> None: ...
    async def drop(self, key: str) -> None: ...
    async def ping(self) -> None: ...
    async def close(self) -> None: ...


class MemoryCoordinator:
    """Correct for a single process. Run Redis when there is more than one."""

    name = "memory"

    def __init__(self) -> None:
        self._locks: dict[str, asyncio.Lock] = {}
        self._values: dict[str, tuple[float, str]] = {}

    @asynccontextmanager
    async def lock(self, key: str, *, ttl: int, wait: float = 0) -> AsyncIterator[None]:
        lock = self._locks.setdefault(key, asyncio.Lock())
        if lock.locked() and wait == 0:
            raise Busy(key)
        try:
            async with asyncio.timeout(wait or None):
                await lock.acquire()
        except TimeoutError as error:
            raise Busy(key) from error
        try:
            yield
        finally:
            lock.release()

    async def get(self, key: str) -> dict | None:
        expires, value = self._values.get(key, (0.0, ""))
        return json.loads(value) if expires > monotonic() else None

    async def put(self, key: str, value: dict, *, ttl: int) -> None:
        self._values[key] = (monotonic() + ttl, json.dumps(value))

    async def drop(self, key: str) -> None:
        self._values.pop(key, None)

    async def ping(self) -> None:
        return None

    async def close(self) -> None:
        return None


class RedisCoordinator:
    name = "redis"

    # Delete the lock only if we still own it. It may have expired and been taken by someone else.
    _RELEASE = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) end return 0"

    def __init__(self, url: str) -> None:
        self._redis = Redis.from_url(url, decode_responses=True)

    @asynccontextmanager
    async def lock(self, key: str, *, ttl: int, wait: float = 0) -> AsyncIterator[None]:
        name, token, deadline = f"payment-ops:lock:{key}", uuid.uuid4().hex, monotonic() + wait
        while not await self._redis.set(name, token, nx=True, ex=ttl):
            if monotonic() >= deadline:
                raise Busy(key)
            await asyncio.sleep(0.05)
        try:
            yield
        finally:
            await self._redis.eval(self._RELEASE, 1, name, token)

    async def get(self, key: str) -> dict | None:
        value = await self._redis.get(f"payment-ops:value:{key}")
        return json.loads(value) if value else None

    async def put(self, key: str, value: dict, *, ttl: int) -> None:
        await self._redis.set(f"payment-ops:value:{key}", json.dumps(value), ex=ttl)

    async def drop(self, key: str) -> None:
        await self._redis.delete(f"payment-ops:value:{key}")

    async def ping(self) -> None:
        await self._redis.ping()

    async def close(self) -> None:
        await self._redis.aclose()


def create_coordinator(redis_url: str | None) -> Coordinator:
    return RedisCoordinator(redis_url) if redis_url else MemoryCoordinator()
