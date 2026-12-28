"""Local resource telemetry and opt-in admission; no shell, downloads or process scans."""

from collections import Counter
from collections.abc import Callable, AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, asdict, replace
import asyncio
import ctypes
import json
import math
import re
import shutil
import sys
import time
from types import MappingProxyType
from typing import Any, Mapping

import psutil

from app.knowledge.types import KnowledgeError
from app.security.local_service import local_model_name
from app.models.scheduling import CancellableMutex

MIB = 1024 ** 2
SLOT_A_MODEL = 'qwen3:1.7b'
SLOT_B_MODELS = frozenset({'qwen3.5:9b', 'qwen3-embedding:0.6b',
                           'mosaic-glm-ocr:native-bf16-10-9-3'})
DEFAULT_MODEL_MB = {
    # Retain explicit estimates for custom/legacy models; Settings only enables
    # the four locked MOSAIC v2 models by default.
    'gpt-oss:20b': 16384,
    'qwen3:8b': 7168,
    'nomic-embed-text:latest': 512,
    'glm-ocr:latest': 4096,
    'qwen3:1.7b': 2048,
    'qwen3.5:9b': 9216,
    'qwen3-embedding:0.6b': 1024,
    'mosaic-glm-ocr:native-bf16-10-9-3': 2800,
}


@dataclass(frozen=True)
class ResourceBudgets:
    enabled: bool = False
    exclusive_ollama: bool = False
    reserve_mb: int = 4096
    request_mb: int = 512
    voice_mb: int = 1536
    resident_limit_mb: int = 18432
    min_disk_mb: int = 2048
    background_cpu_percent: float = 80
    idle_seconds: float = 120
    poll_seconds: float = 30
    model_mb: Mapping[str, int] = field(default_factory=lambda: dict(DEFAULT_MODEL_MB))

    def __post_init__(self) -> None:
        for name in ('reserve_mb', 'request_mb', 'voice_mb', 'resident_limit_mb', 'min_disk_mb'):
            value = getattr(self, name)
            if type(value) is not int or not 1 <= value <= 262144:
                raise ValueError('Resource budgets must be positive bounded MiB integers')
        if self.reserve_mb < 1024:
            raise ValueError('Resource reserve cannot weaken the existing 1024 MiB floor')
        for value, lower, upper in ((self.background_cpu_percent, 1, 100),
                                    (self.idle_seconds, 5, 3600), (self.poll_seconds, 5, 300)):
            if type(value) not in (int, float) or not math.isfinite(value) or not lower <= value <= upper:
                raise ValueError('Invalid resource timing or CPU budget')
        if type(self.enabled) is not bool or type(self.exclusive_ollama) is not bool:
            raise ValueError('Resource switches must be booleans')
        if self.exclusive_ollama and not self.enabled:
            raise ValueError('Exclusive resource control requires enabled policy')
        if not isinstance(self.model_mb, Mapping) or len(self.model_mb) > 64:
            raise ValueError('Invalid model memory budget mapping')
        for name, value in self.model_mb.items():
            local_model_name(name)
            if type(value) is not int or not 1 <= value <= 262144:
                raise ValueError('Invalid model memory budget')
        object.__setattr__(self, 'model_mb', MappingProxyType(dict(self.model_mb)))

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> 'ResourceBudgets':
        def flag(key: str) -> bool:
            value = env.get('MOSAIC_RESOURCE_' + key, '0')
            if value not in {'0', '1'}:
                raise ValueError('Resource switches accept only 0 or 1')
            return value == '1'
        options: dict[str, Any] = {'enabled': flag('ENABLED'), 'exclusive_ollama': flag('EXCLUSIVE_OLLAMA')}
        for name in ('reserve_mb', 'request_mb', 'voice_mb', 'resident_limit_mb', 'min_disk_mb'):
            options[name] = int(env.get('MOSAIC_RESOURCE_' + name.upper(), str(getattr(cls, name))))
        for name in ('background_cpu_percent', 'idle_seconds', 'poll_seconds'):
            options[name] = float(env.get('MOSAIC_RESOURCE_' + name.upper(), str(getattr(cls, name))))
        options['model_mb'] = json.loads(env.get('MOSAIC_RESOURCE_MODEL_MB', json.dumps(DEFAULT_MODEL_MB)))
        return cls(**options)


def macos_pressure() -> str:
    """Read XNU's dispatch pressure value (1/2/4), never a writable pressure test."""
    if sys.platform != 'darwin':
        return 'unknown'
    try:
        native = ctypes.CDLL('/usr/lib/libSystem.B.dylib', use_errno=True).sysctlbyname
        native.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t),
                           ctypes.c_void_p, ctypes.c_size_t]
        native.restype = ctypes.c_int
        value, size = ctypes.c_uint32(), ctypes.c_size_t(ctypes.sizeof(ctypes.c_uint32))
        if native(b'kern.memorystatus_vm_pressure_level', ctypes.byref(value), ctypes.byref(size), None, 0) != 0 or size.value != 4:
            return 'unknown'
        return {1: 'normal', 2: 'warning', 4: 'critical'}.get(value.value, 'unknown')
    except (OSError, AttributeError):
        return 'unknown'


@dataclass(frozen=True)
class HostSample:
    sampled_at: float
    total_bytes: int | None
    available_bytes: int | None
    swap_used_bytes: int | None
    cpu_percent: float | None
    disk_free_bytes: int | None
    memory_pressure: str
    pressure_source: str
    backend_rss_bytes: int | None = None
    cpu_window_seconds: float | None = None


class HostMonitor:
    def __init__(self, storage: str = '.', *, pressure: Callable[[], str] = macos_pressure) -> None:
        self.storage, self.pressure = storage, pressure
        self.cpu_primed = False
        self.cpu_sample_at: float | None = None

    def read(self) -> HostSample:
        total = available = swap = disk = cpu = rss = window = None
        sampled = time.monotonic()
        try:
            memory = psutil.virtual_memory()
            total, available = memory.total, memory.available
            swap = psutil.swap_memory().used
        except (OSError, NotImplementedError, AttributeError, psutil.Error):
            pass
        try:
            value = psutil.cpu_percent(interval=None)  # nonblocking interval since preceding sample
            if self.cpu_primed and math.isfinite(value) and 0 <= value <= 100:
                cpu = value
                window = sampled-self.cpu_sample_at if self.cpu_sample_at is not None else None
            self.cpu_primed = True
            self.cpu_sample_at = sampled
        except (OSError, NotImplementedError, psutil.Error):
            pass
        try:
            disk = shutil.disk_usage(self.storage).free
        except OSError:
            pass
        try:
            rss = psutil.Process().memory_info().rss
        except (OSError, psutil.Error):
            pass
        pressure = self.pressure()
        if pressure not in {'normal', 'warning', 'critical'}:
            pressure = 'unknown'
        return HostSample(time.time(), total, available, swap, cpu, disk, pressure,
                          'macos_sysctl' if sys.platform == 'darwin' and pressure != 'unknown' else 'unavailable', rss, window)


@dataclass
class ModelLease:
    manager: 'ResourceManager'
    identity: int
    model: str
    keep_alive: str | int
    cold: bool = False

    def loaded(self) -> None:
        if self.identity in self.manager.reservations:
            self.manager.reservations[self.identity] = self.manager.budgets.request_mb * MIB
            if (self.manager.budgets.exclusive_ollama
                    and (self.model == SLOT_A_MODEL or self.cold and str(self.keep_alive) not in {'0','0s'})):
                self.manager.owned[self.model] = self.manager.clock()
                if self.model in SLOT_B_MODELS:
                    self.manager.slot_b_model = self.model


class ResourceManager:
    def __init__(self, budgets: ResourceBudgets, ollama: Any, inference_lock: asyncio.Lock,
                 managed_models: set[str], monitor: HostMonitor | None = None,
                 *, clock: Callable[[], float] = time.monotonic,
                 profile_contexts: Mapping[str, int] | None = None) -> None:
        self.budgets, self.ollama, self.inference_lock = budgets, ollama, inference_lock
        self.managed_models = frozenset(managed_models)
        self.monitor, self.clock = monitor or HostMonitor(), clock
        self.guard = asyncio.Lock()
        self.slot_b_lock = CancellableMutex()
        self.reservations: dict[int, int] = {}
        self.active: Counter[str] = Counter()
        self.owned: dict[str, float] = {}
        self.slot_b_model: str | None = None
        self.lifecycle_blocked = False
        self.counts: Counter[str] = Counter()
        self.last_reason: str | None = None
        self.models: list[dict] = []
        self.residency_at: float | None = None
        self.residency_available = False
        self.voice_identity: int | None = None
        self.sequence = 0
        self.profile_contexts = dict(profile_contexts or {})
        self.last_model_admission: dict[str, Any] | None = None
        self.last_voice_admission: dict[str, Any] | None = None
        self.task: asyncio.Task | None = None

    def mark_owned(self, model: str) -> None:
        """Record a model loaded by an explicit MOSAIC lifecycle operation."""
        if model not in self.managed_models:
            self.deny('resource_model_unmanaged')
        self.owned[model] = self.clock()
        if model in SLOT_B_MODELS:
            self.slot_b_model = model

    def forget_model(self, model: str) -> None:
        self.owned.pop(model, None)
        if model == self.slot_b_model:
            self.slot_b_model = None

    async def evict_models(self, models: set[str], *, require_idle: bool = False,
                           persist_block: bool = False) -> list[str]:
        """Evict only exact configured model names and clear their ownership."""
        evicted: list[str] = []
        async with self.guard:
            if require_idle and self.active:
                self.deny('resource_model_busy')
            self.lifecycle_blocked = True
        acquired = False
        try:
            await self.slot_b_lock.acquire()
            acquired = True
            residents = await self.ollama.running_models()
            resident_names = {(row.get('name') or row.get('model')) for row in residents
                              if isinstance(row, dict)}
            for model in sorted(models & resident_names):
                if model not in self.managed_models:
                    continue
                await self.ollama.unload_model(model)
                self.forget_model(model)
                evicted.append(model)
            for model in models - resident_names:
                self.forget_model(model)
        finally:
            if acquired:
                self.slot_b_lock.release()
            if not persist_block:
                async with self.guard:
                    self.lifecycle_blocked = False
        return evicted

    def deny(self, code: str) -> None:
        self.counts[code] += 1
        self.last_reason = code
        raise KnowledgeError(code, 503)

    def memory_reason(self, sample: HostSample, needed: int = 0, *, exclude: int | None = None) -> str | None:
        if sample.memory_pressure == 'unknown':
            return 'resource_telemetry_unavailable'
        if sample.memory_pressure == 'critical':
            return 'resource_memory_pressure'
        if sample.available_bytes is None:
            return 'resource_telemetry_unavailable'
        if sample.available_bytes < self.budgets.reserve_mb*MIB + sum(value for identity, value in self.reservations.items() if identity != exclude) + needed:
            return 'resource_memory_budget'
        return None

    def background_allowed(self) -> bool:
        if getattr(self.inference_lock,'interactive_waiting',False):
            return False
        if not self.budgets.enabled:
            return True
        sample = self.monitor.read()
        reason = self.memory_reason(sample)
        if not reason and sample.memory_pressure != 'normal':
            reason = 'resource_background_pressure'
        if not reason and (sample.cpu_percent is None or sample.cpu_percent >= self.budgets.background_cpu_percent):
            reason = 'resource_background_cpu'
        if not reason and (sample.disk_free_bytes is None or sample.disk_free_bytes < self.budgets.min_disk_mb*MIB):
            reason = 'resource_storage_budget'
        if reason:
            self.counts['background_deferred'] += 1
            self.last_reason = reason
            return False
        return True

    def require_background(self) -> None:
        if not self.background_allowed():
            raise KnowledgeError('resource_background_deferred', 503)

    def voice_check(self, stage: str, *, ready: bool) -> None:
        if not self.budgets.enabled:
            return
        sample = self.monitor.read()
        needed = self.budgets.request_mb if ready else self.budgets.voice_mb
        reason = self.memory_reason(sample, needed*MIB, exclude=self.voice_identity)
        if not reason and not ready and sample.memory_pressure != 'normal':
            reason = 'resource_memory_pressure'
        self.record_voice_decision('kokoro', stage, sample, needed*MIB, reason, ready=ready,
                                   exclude=self.voice_identity)
        if reason:
            self.deny(reason)

    def record_voice_decision(self, component: str, stage: str, sample: HostSample,
                              needed_bytes: int, reason: str | None, *, ready: bool = False,
                              exclude: int | None = None, minimum_floor_bytes: int = 0,
                              observed_available_bytes: int | None = None) -> None:
        """Record admission arithmetic only; never store audio, transcripts or prompts."""
        other = sum(value for identity, value in self.reservations.items() if identity != exclude)
        required = max(self.budgets.reserve_mb*MIB + other + needed_bytes, minimum_floor_bytes)
        available = observed_available_bytes if observed_available_bytes is not None else sample.available_bytes
        self.last_voice_admission = {
            'component':component, 'stage':stage, 'sampled_at':sample.sampled_at,
            'available_bytes':available, 'incremental_worker_bytes':needed_bytes,
            'protected_reserve_bytes':self.budgets.reserve_mb*MIB,
            'independent_worker_floor_bytes':minimum_floor_bytes,
            'other_reservations_bytes':other, 'total_required_bytes':required,
            'shortfall_bytes':max(0,required-available) if available is not None else None,
            'memory_pressure':sample.memory_pressure, 'cpu_percent':sample.cpu_percent,
            'worker_ready':ready, 'ollama_residency_sampled_at':self.residency_at,
            'ollama_resident_models':[row['name'] for row in self.models] if self.residency_available else None,
            'reason':reason, 'admitted':reason is None,
        }

    async def begin_voice(self, *, ready: bool) -> int | None:
        if not self.budgets.enabled:
            return None
        async with self.guard:
            self.voice_check('admission', ready=ready)
            self.sequence += 1
            identity = self.sequence
            self.reservations[identity] = (self.budgets.request_mb if ready else self.budgets.voice_mb)*MIB
            self.voice_identity = identity
            return identity

    def voice_loaded(self, identity: int | None) -> None:
        if identity is not None and identity in self.reservations:
            self.reservations[identity] = self.budgets.request_mb*MIB

    def end_voice(self, identity: int | None) -> None:
        if identity is not None:
            self.reservations.pop(identity, None)
            if self.voice_identity == identity:
                self.voice_identity = None

    def voice_admitted(self, *, ready: bool) -> bool:
        if not self.budgets.enabled:
            return True
        sample = self.monitor.read()
        needed = (self.budgets.request_mb if ready else self.budgets.voice_mb)*MIB
        return self.memory_reason(sample, needed, exclude=self.voice_identity) is None and (ready or sample.memory_pressure == 'normal')

    def release_voice(self) -> bool:
        if not self.budgets.enabled:
            return False
        sample = self.monitor.read()
        return sample.memory_pressure in {'warning', 'critical'} or self.memory_reason(sample) is not None

    @asynccontextmanager
    async def transcription(self) -> AsyncIterator[None]:
        """Reserve a local cold voice-worker budget; never share Kokoro's identity."""
        if not self.budgets.enabled:
            yield
            return
        async with self.guard:
            needed = self.budgets.voice_mb*MIB
            sample = self.monitor.read()
            reason = self.memory_reason(sample, needed)
            if not reason and sample.memory_pressure != 'normal':
                reason = 'resource_memory_pressure'
            self.record_voice_decision('whisper', 'transcription', sample, needed, reason)
            if reason:
                self.deny(reason)
            self.sequence += 1
            identity = self.sequence
            self.reservations[identity] = needed
            self.counts['transcription_admitted'] += 1
        try:
            yield
        finally:
            self.reservations.pop(identity, None)

    async def refresh_models(self) -> list[dict]:
        try:
            async with asyncio.timeout(2):
                rows = await self.ollama.running_models()
            safe = []
            if not isinstance(rows, list) or len(rows) > 128:
                raise ValueError
            for row in rows:
                name = local_model_name(row.get('name') or row.get('model'))
                size = row.get('size')
                if type(size) is not int or size < 0:
                    raise ValueError
                vram = row.get('size_vram')
                reported_context = row.get('context_length')
                safe.append({'name':name, 'size_bytes':size,
                             'context_window_tokens':reported_context if type(reported_context) is int and reported_context > 0 else None,
                             'size_vram_bytes':vram if type(vram) is int and vram >= 0 else None})
            resident_slot_b = [row['name'] for row in safe if row['name'] in SLOT_B_MODELS]
            active_slot_b = [name for name in self.active if name in SLOT_B_MODELS]
            self.slot_b_model = (resident_slot_b[0] if len(resident_slot_b) == 1 else
                                 active_slot_b[0] if not resident_slot_b and len(active_slot_b) == 1 else None)
            self.models, self.residency_at, self.residency_available = safe, self.clock(), True
            return safe
        except Exception:
            # Preserve no raw upstream errors, model paths, prompts or credentials.
            self.residency_available = False
            raise KnowledgeError('resource_residency_unavailable', 503) from None

    def retention(self, requested: str | int, sample: HostSample, model: str | None = None) -> str | int:
        if not self.budgets.enabled or not self.budgets.exclusive_ollama:
            return requested  # Never change shared-daemon retention implicitly.
        if model == SLOT_A_MODEL:
            return -1
        seconds = 240 if model == 'qwen3.5:9b' else 60 if model in SLOT_B_MODELS else self.budgets.idle_seconds
        if sample.memory_pressure != 'normal' or self.memory_reason(sample):
            seconds = min(seconds, 10)
        match = re.fullmatch(r'(\d+)(ms|s|m|h)?', str(requested))
        if match:
            original = int(match[1])*{None:1,'ms':0.001,'s':1,'m':60,'h':3600}[match[2]]
            if original == 0:
                return requested  # OCR's explicit unload-on-completion must remain intact.
            seconds = min(seconds, original)
        return f'{seconds:g}s'

    def model_decision(self, name: str, sample: HostSample, rows: list[dict],
                       *, context_window: int | None = None, require_resident: bool = False,
                       allow_warning: bool = False, allow_resident_pressure: bool = False) -> dict[str, Any]:
        resident_row = next((row for row in rows if row['name'] == name), None)
        resident = resident_row is not None
        reported_context = resident_row.get('context_window_tokens') if resident_row else None
        requested_context = context_window if context_window is not None else self.profile_contexts.get(name)
        context_change = reported_context is not None and requested_context is not None and reported_context != requested_context
        estimate = self.budgets.model_mb.get(name)
        other = sum(self.reservations.values())
        model_bytes = estimate*MIB if estimate is not None else None
        additional = 0 if resident else model_bytes
        required = (self.budgets.reserve_mb+self.budgets.request_mb)*MIB + other + additional if additional is not None else None
        available = sample.available_bytes
        reason = ('resource_model_not_resident' if require_resident and not resident else
                  'resource_model_unmanaged' if name not in self.managed_models else
                  'resource_shared_context_mismatch' if context_change and not self.budgets.exclusive_ollama else
                  'resource_model_budget_unknown' if additional is None else
                  self.memory_reason(replace(sample, memory_pressure='normal')
                                     if allow_resident_pressure and resident else sample,
                                     self.budgets.request_mb*MIB+additional))
        if not reason and not resident and sample.memory_pressure != 'normal' and not (
                allow_warning and sample.memory_pressure == 'warning'):
            reason = 'resource_memory_pressure'
        if not reason and not resident and sample.cpu_percent is None:
            reason = 'resource_telemetry_unavailable'
        if not reason and not resident and sample.cpu_percent >= self.budgets.background_cpu_percent:
            reason = 'resource_cpu_busy'
        total_residency = sum(row['size_bytes'] for row in rows) + (0 if resident else model_bytes or 0)
        if not reason and total_residency > self.budgets.resident_limit_mb*MIB:
            reason = 'resource_residency_budget'
        return {'model':name,'sampled_at':sample.sampled_at,'available_bytes':available,
                'model_estimate_bytes':model_bytes,'additional_model_bytes':additional,
                'request_allowance_bytes':self.budgets.request_mb*MIB,
                'protected_reserve_bytes':self.budgets.reserve_mb*MIB,'other_reservations_bytes':other,
                'resident':resident,'context_window_tokens':context_window if context_window is not None else self.profile_contexts.get(name),
                'total_required_bytes':required,
                'shortfall_bytes':max(0,required-available) if required is not None and available is not None else None,
                'memory_pressure':sample.memory_pressure,'cpu_percent':sample.cpu_percent,
                'reason':reason,'admitted':reason is None}

    @asynccontextmanager
    async def model(self, name: str, keep_alive: str | int, *, context_window: int | None = None,
                    require_resident: bool = False, allow_warning: bool = False,
                    allow_resident_pressure: bool = False) -> AsyncIterator[ModelLease]:
        if not self.budgets.enabled:
            yield ModelLease(self, 0, name, keep_alive)
            return
        local_model_name(name)
        slot_b = self.budgets.exclusive_ollama and name in SLOT_B_MODELS
        if slot_b:
            await self.slot_b_lock.acquire()
        identity: int | None = None
        try:
            async with self.guard:
                if self.lifecycle_blocked:
                    self.deny('resource_lifecycle_shutdown')
                if name not in self.managed_models:
                    self.deny('resource_model_unmanaged')
                rows = await self.refresh_models()
                sample = self.monitor.read()
                resident = any(row['name'] == name for row in rows)
                if slot_b and sample.memory_pressure in {'warning', 'critical'} and not resident:
                    self.deny('resource_deferred')
                rows_for_admission = ([row for row in rows
                                       if row['name'] == name or row['name'] not in SLOT_B_MODELS]
                                      if slot_b else rows)
                decision = self.model_decision(name, sample, rows_for_admission,
                                               context_window=context_window,
                                               require_resident=require_resident,
                                               allow_warning=allow_warning and name == SLOT_A_MODEL,
                                               allow_resident_pressure=allow_resident_pressure and name == SLOT_A_MODEL)
                self.last_model_admission = decision
                if decision['reason']:
                    self.deny('resource_deferred' if slot_b and sample.memory_pressure in {'warning', 'critical'}
                              else decision['reason'])
                if slot_b:
                    for row in rows:
                        previous = row['name']
                        if previous not in SLOT_B_MODELS or previous == name:
                            continue
                        try:
                            async with asyncio.timeout(2):
                                await self.ollama.unload_model(previous)
                        except Exception:
                            self.deny('resource_slot_b_unload_failed')
                        self.owned.pop(previous, None)
                        self.counts['slot_b_evicted'] += 1
                    self.slot_b_model = name
                needed = self.budgets.request_mb*MIB + decision['additional_model_bytes']
                self.sequence += 1
                identity = self.sequence
                self.reservations[identity] = needed
                self.active[name] += 1
                requested_retention = -1 if name == SLOT_A_MODEL else keep_alive
                lease = ModelLease(self, identity, name,
                    self.retention(requested_retention, sample, name)
                    if not resident or name in self.owned else requested_retention,
                    cold=not resident)
                self.counts['admitted'] += 1
            try:
                yield lease
            finally:
                self.reservations.pop(identity, None)
                self.active[name] -= 1
                if not self.active[name]:
                    del self.active[name]
                if name in self.owned:
                    self.owned[name] = self.clock()
                sample = self.monitor.read()
                if name in SLOT_B_MODELS and str(lease.keep_alive) in {'0', '0s'}:
                    self.slot_b_model = None
                elif name in SLOT_B_MODELS and sample.memory_pressure in {'warning', 'critical'}:
                    try:
                        async with asyncio.timeout(2):
                            await self.ollama.unload_model(name)
                    except Exception:
                        self.counts['unload_failed'] += 1
                    else:
                        self.owned.pop(name, None)
                        self.slot_b_model = None
                        self.counts['slot_b_evicted'] += 1
        finally:
            if slot_b and self.slot_b_lock.locked():
                self.slot_b_lock.release()

    async def maintain(self) -> None:
        # Same lock order as inference: inference lock, then admission guard.
        # No polling, prewarming or unloading a model at all on an empty idle backend.
        if not self.budgets.enabled or not self.budgets.exclusive_ollama or self.inference_lock.locked():
            return
        async with self.inference_lock, self.guard:
            if self.active:
                return
            sample = self.monitor.read()
            pressure = sample.memory_pressure in {'warning', 'critical'} or self.memory_reason(sample) is not None
            if pressure:
                try:
                    await self.refresh_models()
                except KnowledgeError:
                    self.counts['residency_unavailable'] += 1
                    return
            candidates = dict(self.owned)
            if pressure:
                candidates.update({row['name']:self.clock() for row in self.models
                                   if row['name'] in SLOT_B_MODELS})
            for name, used in list(candidates.items()):
                if name == SLOT_A_MODEL:
                    continue
                if pressure or self.clock()-used >= self.budgets.idle_seconds:
                    try:
                        async with asyncio.timeout(2):
                            await self.ollama.unload_model(name)
                    except Exception:
                        self.counts['unload_failed'] += 1
                        continue
                    del self.owned[name]
                    self.counts['unload_requested'] += 1

    def start(self) -> None:
        if self.budgets.enabled and self.budgets.exclusive_ollama and self.task is None:
            self.task = asyncio.create_task(self._loop())

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(self.budgets.poll_seconds)
            await self.maintain()

    async def close(self) -> None:
        if self.task is not None:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
            self.task = None
        # Shutdown never unloads a possibly shared model or interrupts active work.

    async def status(self) -> dict:
        try:
            rows = await self.refresh_models()
        except KnowledgeError:
            rows = None
        sample = self.monitor.read()
        slot_a_resident = any(r['name'] == SLOT_A_MODEL for r in self.models)
        slot_b_resident = self.slot_b_model is not None and any(
            r['name'] == self.slot_b_model for r in self.models)
        return {'host':asdict(sample),
                'policy':{'enabled':self.budgets.enabled,'exclusive_ollama':self.budgets.exclusive_ollama,
                          'reserve_bytes':self.budgets.reserve_mb*MIB,
                          'local_voice_budget_bytes':self.budgets.voice_mb*MIB,
                          'minimum_storage_bytes':self.budgets.min_disk_mb*MIB,'resident_limit_bytes':self.budgets.resident_limit_mb*MIB,
                          'background_cpu_percent':self.budgets.background_cpu_percent,
                          'idle_seconds':self.budgets.idle_seconds,'poll_seconds':self.budgets.poll_seconds},
                'residency':{'available':self.residency_available,
                             'sample_age_seconds':None if self.residency_at is None else self.clock()-self.residency_at,
                             'models':[r for r in self.models if r['name'] in self.managed_models],
                             'unmanaged_count':sum(r['name'] not in self.managed_models for r in self.models)},
                'active_model_requests':sum(self.active.values()),'reserved_bytes':sum(self.reservations.values()),
                'slots':{'slot_a':{'model':SLOT_A_MODEL,
                                   'state':'pinned' if slot_a_resident and SLOT_A_MODEL in self.owned else 'resident' if slot_a_resident else 'unloaded' if self.residency_available else 'unknown',
                                   'resident':slot_a_resident,'pinned':SLOT_A_MODEL in self.owned},
                         'slot_b':{'model':self.slot_b_model,
                                   'state':'active' if self.slot_b_model in self.active else 'resident' if slot_b_resident else 'unloaded' if self.residency_available else 'unknown',
                                   'resident':slot_b_resident,'models':sorted(SLOT_B_MODELS)},
                         'memory_pressure':sample.memory_pressure,
                         'estimated_mosaic_ram_bytes':sum(r['size_bytes'] for r in self.models if r['name'] in self.managed_models)},
                'counters':dict(self.counts),'last_reason':self.last_reason,
                'admission_diagnostics':{'version':1,'last_decision':self.last_model_admission,
                    'last_voice_decision':self.last_voice_admission,
                    'assessments':[self.model_decision(name,sample,rows) for name in sorted(self.managed_models)[:64]] if self.budgets.enabled and rows is not None else []}}
