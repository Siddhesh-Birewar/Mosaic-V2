"""Authenticated owner lifecycle controls for model boot, sleep, and quit."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from app.api.tools import require_local_token
from app.knowledge.types import KnowledgeError
from app.resources import SLOT_A_MODEL, SLOT_B_MODELS
from app.tools.base import ToolContext
from app.tools.executor import ToolExecutionError

router = APIRouter(prefix='/power', dependencies=[Depends(require_local_token)])
desktop_power_router = APIRouter(prefix='/desktop/power', dependencies=[Depends(require_local_token)])


class BootRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    warm_heavy: bool = False


class SleepRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    include_pinned: bool = False


class SlotReceipt(BaseModel):
    model: str | None
    state: str


class BootReceipt(BaseModel):
    status: Literal['ready', 'failed']
    slot_a: SlotReceipt
    slot_b: SlotReceipt
    memory_pressure: str
    deferred_reason: str | None


class SleepReceipt(BaseModel):
    status: Literal['sleeping']
    include_pinned: bool
    evicted_models: list[str]
    warnings: list[str]


class ShutdownReceipt(BaseModel):
    status: Literal['shutdown_requested']
    evicted_models: list[str]
    sqlite_checkpointed: bool
    workers_reaped: bool
    warnings: list[str]


class PowerLifecycle:
    """One bounded implementation shared by the API and deterministic router."""

    def __init__(self, state: Any) -> None:
        self.state = state
        self.lock = asyncio.Lock()
        self.pre_shutdown_hooks: list[Callable[[], Awaitable[None]]] = []

    async def _prewarm(self, model: str, keep_alive: str | int) -> None:
        resources = self.state.resources
        if not resources.budgets.enabled or not resources.budgets.exclusive_ollama:
            raise KnowledgeError('resource_admission_disabled', 503)
        async with resources.model(model, keep_alive, allow_warning=model == SLOT_A_MODEL,
                                   allow_resident_pressure=model == SLOT_A_MODEL) as lease:
            await self.state.ollama.prewarm_model(model, lease.keep_alive)
            lease.loaded()
        resources.mark_owned(model)

    async def boot(self, warm_heavy: bool = False) -> dict[str, Any]:
        async with self.lock:
            sample = self.state.resources.monitor.read()
            try:
                await self._prewarm(SLOT_A_MODEL, -1)
            except KnowledgeError as exc:
                return {'status': 'failed', 'slot_a': {'model': SLOT_A_MODEL, 'state': 'unavailable'},
                        'slot_b': {'model': None, 'state': 'not_requested'},
                        'memory_pressure': sample.memory_pressure, 'deferred_reason': exc.code}
            except Exception:
                return {'status': 'failed', 'slot_a': {'model': SLOT_A_MODEL, 'state': 'unavailable'},
                        'slot_b': {'model': None, 'state': 'not_requested'},
                        'memory_pressure': sample.memory_pressure, 'deferred_reason': 'model_service_unavailable'}
            slot_b: dict[str, Any] = {'model': None, 'state': 'not_requested'}
            deferred = None
            if warm_heavy:
                if sample.memory_pressure != 'normal':
                    slot_b = {'model': 'qwen3.5:9b', 'state': 'deferred'}
                    deferred = 'resource_memory_pressure'
                else:
                    try:
                        await self._prewarm('qwen3.5:9b', '240s')
                        slot_b = {'model': 'qwen3.5:9b', 'state': 'ready'}
                    except KnowledgeError as exc:
                        slot_b = {'model': 'qwen3.5:9b', 'state': 'deferred'}
                        deferred = exc.code
                    except Exception:
                        slot_b = {'model': 'qwen3.5:9b', 'state': 'unavailable'}
                        deferred = 'model_service_unavailable'
            return {'status': 'ready', 'slot_a': {'model': SLOT_A_MODEL, 'state': 'pinned'},
                    'slot_b': slot_b, 'memory_pressure': sample.memory_pressure,
                    'deferred_reason': deferred}

    async def sleep(self, include_pinned: bool = False) -> dict[str, Any]:
        resources = self.state.resources
        models = set(SLOT_B_MODELS)
        if include_pinned:
            models.add(SLOT_A_MODEL)
        try:
            evicted = await resources.evict_models(models, require_idle=True)
        except Exception:
            raise KnowledgeError('power_cleanup_unverified', 503) from None
        return {'status': 'sleeping', 'include_pinned': include_pinned,
                'evicted_models': evicted, 'warnings': []}

    async def shutdown(self) -> dict[str, Any]:
        async with self.lock:
            warnings: list[str] = []
            current = asyncio.current_task()
            registry = getattr(self.state, 'request_tasks', None)
            if registry is not None:
                try:
                    await registry.cancel_others(current)
                except Exception:
                    warnings.append('request_cancellation_unverified')
            else:
                for tasks in getattr(self.state, 'voice_requests', {}).values():
                    for task in tuple(tasks):
                        task.cancel()
                voice_tasks = [task for tasks in getattr(self.state, 'voice_requests', {}).values() for task in tasks]
                if voice_tasks:
                    await asyncio.gather(*voice_tasks, return_exceptions=True)
            automation = getattr(self.state, 'automation', None)
            if automation is not None:
                try:
                    await automation.close()
                except Exception:
                    warnings.append('automation_cancellation_unverified')

            try:
                checkpointed = bool(self.state.database.checkpoint())
            except Exception:
                checkpointed = False
            if not checkpointed:
                warnings.append('sqlite_checkpoint_incomplete')

            for hook in tuple(self.pre_shutdown_hooks):
                try:
                    async with asyncio.timeout(2.5):
                        await hook()
                except Exception:
                    warnings.append('pre_shutdown_hook_failed_or_timed_out')

            configured = (set(self.state.settings.allowed_models)
                          | {self.state.settings.embedding_model, self.state.settings.ocr_model})
            try:
                evicted = await self.state.resources.evict_models(configured, persist_block=True)
            except Exception:
                evicted = []
                warnings.append('model_eviction_unverified')

            workers_reaped = True
            operations = [
                ('capture_cleanup_unverified', lambda: self.state.live_capture.close()),
                ('wake_cleanup_unverified', lambda: self.state.native_wake.close())
                if getattr(self.state, 'native_wake', None) is not None else None,
                ('neural_worker_cleanup_unverified', lambda: self.state.neural.close()),
                ('display_awake_cleanup_unverified', lambda: self.state.display_awake.stop()),
            ]
            for operation in operations:
                if operation is None:
                    continue
                category, close = operation
                try:
                    await close()
                except Exception:
                    workers_reaped = False
                    warnings.append(category)
            lease_checks = [
                (getattr(getattr(self.state, 'live_capture', None), 'owner', None), {'capture'}),
                (getattr(getattr(self.state, 'native_wake', None), 'owner', None), {'native_wake'}),
            ]
            for owner, app_owned_owners in lease_checks:
                if owner is None:
                    continue
                try:
                    lease = owner.status()
                    if lease.get('blocked') and lease.get('owner') in app_owned_owners:
                        workers_reaped = False
                        warnings.append('microphone_lease_cleanup_unverified')
                except Exception:
                    workers_reaped = False
                    warnings.append('microphone_lease_cleanup_unverified')
            return {'status': 'shutdown_requested', 'evicted_models': evicted,
                    'sqlite_checkpointed': checkpointed, 'workers_reaped': workers_reaped,
                    'warnings': warnings}


def lifecycle(request: Request) -> PowerLifecycle:
    return request.app.state.power_lifecycle


async def invoke_desktop_power(request: Request, tool: str) -> dict[str, Any]:
    state = request.app.state
    try:
        value = await state.tool_executor.invoke(
            tool, {}, ToolContext('desktop-power-controls', state.tool_services))
    except ToolExecutionError:
        raise KnowledgeError('power_cleanup_unverified' if tool.endswith('stop')
                             else 'power_status_unavailable', 503) from None
    return value.result['result']


@desktop_power_router.get('')
async def desktop_power_status(request: Request) -> dict[str, Any]:
    return await invoke_desktop_power(request, 'display_awake_status')


@desktop_power_router.post('/stop')
async def desktop_power_stop(request: Request) -> dict[str, Any]:
    return await invoke_desktop_power(request, 'display_awake_stop')


@router.post('/boot', response_model=BootReceipt)
async def boot(body: BootRequest, request: Request) -> BootReceipt:
    return await lifecycle(request).boot(body.warm_heavy)


@router.post('/sleep', response_model=SleepReceipt)
async def sleep(body: SleepRequest, request: Request) -> SleepReceipt:
    try:
        return await lifecycle(request).sleep(body.include_pinned)
    except KnowledgeError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.code) from exc


@router.post('/shutdown', response_model=ShutdownReceipt)
async def shutdown(request: Request) -> ShutdownReceipt:
    return await lifecycle(request).shutdown()
