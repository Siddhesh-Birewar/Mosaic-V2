"""Deterministic lifecycle tests; all model HTTP behavior is fixture-backed."""

import asyncio
from types import SimpleNamespace

import pytest

from app.api.power import PowerLifecycle
from app.database import Database
from app.desktop_actions import route_intent
from app.resources import HostSample, MIB, ResourceBudgets, ResourceManager


class Monitor:
    def __init__(self, pressure='normal'):
        self.sample = HostSample(1, 24 * 1024 * MIB, 22 * 1024 * MIB, 0, 10,
                                 100 * 1024 * MIB, pressure, 'synthetic')

    def read(self):
        return self.sample


class Ollama:
    sizes = {'qwen3:1.7b': 2048 * MIB, 'qwen3.5:9b': 9216 * MIB,
             'qwen3-embedding:0.6b': 1024 * MIB,
             'mosaic-glm-ocr:native-bf16-10-9-3': 2800 * MIB}

    def __init__(self, rows=()):
        self.rows = list(rows)
        self.prewarmed = []
        self.unloaded = []
        self.ps_reads = 0

    async def running_models(self):
        self.ps_reads += 1
        return list(self.rows)

    async def prewarm_model(self, model, keep_alive):
        self.prewarmed.append((model, keep_alive))
        if not any(row['name'] == model for row in self.rows):
            self.rows.append({'name': model, 'size': self.sizes[model]})
        return {'done': True}

    async def unload_model(self, model):
        self.unloaded.append(model)
        self.rows = [row for row in self.rows if row['name'] != model]


def make_state(tmp_path, pressure='normal', rows=()):
    ollama = Ollama(rows)
    configured = {'qwen3:1.7b', 'qwen3.5:9b', 'qwen3-embedding:0.6b',
                  'mosaic-glm-ocr:native-bf16-10-9-3'}
    resources = ResourceManager(ResourceBudgets(enabled=True, exclusive_ollama=True),
                                ollama, asyncio.Lock(), configured, Monitor(pressure))
    database = Database(tmp_path / 'lifecycle.sqlite3')
    workers = [SimpleNamespace(closed=0)]
    leases = {'capture': True, 'native_wake': True}

    async def close_worker():
        workers[0].closed += 1

    async def close_capture():
        leases['capture'] = False

    async def close_wake():
        leases['native_wake'] = False

    state = SimpleNamespace(
        resources=resources, ollama=ollama, database=database,
        settings=SimpleNamespace(allowed_models=('qwen3:1.7b', 'qwen3.5:9b'),
                                 embedding_model='qwen3-embedding:0.6b',
                                 ocr_model='mosaic-glm-ocr:native-bf16-10-9-3'),
        live_capture=SimpleNamespace(close=close_capture),
        neural=SimpleNamespace(close=close_worker),
        display_awake=SimpleNamespace(stop=close_worker),
        request_tasks=None, voice_requests={},
    )
    wake = SimpleNamespace(close=close_wake)
    state.power_lifecycle = PowerLifecycle(state)
    return state, workers, leases, wake


@pytest.mark.parametrize('phrase,tool,args', [
    ('boot yourself', 'power_boot', {}),
    ('hey mosaic boot yourself', 'power_boot', {}),
    ('mosaic boot yourself', 'power_boot', {}),
    ('wake up brain', 'power_boot', {}),
    ('warm up brain', 'power_boot', {}),
    ('sleep brain', 'power_sleep', {'include_pinned': False}),
    ('unload models', 'power_sleep', {'include_pinned': True}),
    ('free memory', 'power_sleep', {'include_pinned': False}),
    ('free ram', 'power_sleep', {'include_pinned': True}),
    ('quit yourself', 'power_shutdown', {}),
    ('mosaic quit yourself', 'power_shutdown', {}),
    ('shut down yourself', 'power_shutdown', {}),
    ('mosaic shut down', 'power_shutdown', {}),
])
def test_lifecycle_phrases_are_exact_deterministic_intents(phrase, tool, args):
    intent = route_intent(phrase)
    assert intent is not None and intent.tool_id == tool and intent.arguments == args


@pytest.mark.parametrize('pressure', ['warning', 'critical'])
def test_boot_pins_slot_a_and_defers_requested_slot_b_under_pressure(tmp_path, pressure):
    async def check():
        state, _, _, _ = make_state(tmp_path, pressure)
        # Critical pressure blocks a cold Slot A load; already resident Slot A can
        # be retained while the optional heavy tier is deferred.
        if pressure == 'critical':
            state.ollama.rows.append({'name': 'qwen3:1.7b', 'size': Ollama.sizes['qwen3:1.7b']})
        receipt = await state.power_lifecycle.boot(warm_heavy=True)
        assert receipt['status'] == 'ready'
        assert receipt['slot_a'] == {'model': 'qwen3:1.7b', 'state': 'pinned'}
        assert receipt['slot_b']['state'] == 'deferred'
        assert receipt['deferred_reason'] == 'resource_memory_pressure'
        assert not any(name == 'qwen3.5:9b' for name, _ in state.ollama.prewarmed)
        assert state.resources.owned['qwen3:1.7b']
        state.database.close()
    asyncio.run(check())


def test_boot_prewarm_slots_uses_pinned_and_bounded_keep_alive(tmp_path):
    async def check():
        state, _, _, _ = make_state(tmp_path)
        receipt = await state.power_lifecycle.boot(warm_heavy=True)
        assert receipt['status'] == 'ready'
        assert state.ollama.prewarmed == [('qwen3:1.7b', -1), ('qwen3.5:9b', '240s')]
        assert state.resources.owned.keys() >= {'qwen3:1.7b', 'qwen3.5:9b'}
        state.database.close()
    asyncio.run(check())


@pytest.mark.parametrize('include_pinned,expected', [
    (False, {'qwen3.5:9b', 'qwen3-embedding:0.6b', 'mosaic-glm-ocr:native-bf16-10-9-3'}),
    (True, {'qwen3:1.7b', 'qwen3.5:9b', 'qwen3-embedding:0.6b', 'mosaic-glm-ocr:native-bf16-10-9-3'}),
])
def test_sleep_evicts_only_configured_models_and_clears_ownership(tmp_path, include_pinned, expected):
    async def check():
        rows = [{'name': name, 'size': Ollama.sizes.get(name, 0)}
                for name in {'qwen3:1.7b', 'qwen3.5:9b', 'qwen3-embedding:0.6b',
                             'mosaic-glm-ocr:native-bf16-10-9-3', 'unmanaged-local:latest'}]
        state, _, _, _ = make_state(tmp_path, rows=rows)
        state.resources.owned.update({name: 1 for name in expected})
        receipt = await state.power_lifecycle.sleep(include_pinned)
        assert set(receipt['evicted_models']) == expected
        assert set(state.ollama.unloaded) == expected
        assert state.resources.owned == {}
        assert any(row['name'] == 'unmanaged-local:latest' for row in state.ollama.rows)
        state.database.close()
    asyncio.run(check())


def test_shutdown_cancels_requests_checkpoints_database_and_reaps_workers(tmp_path):
    async def check():
        rows = [{'name': name, 'size': Ollama.sizes[name]}
                for name in ('qwen3:1.7b', 'qwen3.5:9b')]
        rows.append({'name': 'unmanaged-local:latest', 'size': 0})
        state, workers, leases, wake = make_state(tmp_path, rows=rows)
        state.database.connection.execute('CREATE TABLE durable_fixture (value TEXT)')
        state.database.connection.execute("INSERT INTO durable_fixture VALUES ('committed')")
        state.database.connection.commit()
        from app.main import RequestTaskRegistry
        registry = RequestTaskRegistry()
        cancellation = asyncio.Event()

        async def active_request():
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                cancellation.set()
                raise

        active = asyncio.create_task(active_request())
        registry.tasks.add(active)
        await asyncio.sleep(0)
        state.request_tasks = registry
        state.native_wake = wake
        receipt = await state.power_lifecycle.shutdown()
        assert receipt['status'] == 'shutdown_requested'
        assert set(receipt['evicted_models']) == {'qwen3:1.7b', 'qwen3.5:9b'}
        assert receipt['sqlite_checkpointed'] and receipt['workers_reaped']
        assert active.cancelled() and cancellation.is_set()
        assert [worker.closed for worker in workers] == [2]
        assert leases == {'capture': False, 'native_wake': False}
        assert state.database.connection.execute('SELECT value FROM durable_fixture').fetchone()[0] == 'committed'
        assert 'unmanaged-local:latest' not in state.ollama.unloaded
        state.database.close()
    asyncio.run(check())


def test_shutdown_preflush_timeout_is_bounded_and_reported(tmp_path):
    async def check():
        state, _, _, _ = make_state(tmp_path)

        async def stalled():
            await asyncio.Event().wait()

        state.power_lifecycle.pre_shutdown_hooks.append(stalled)
        receipt = await state.power_lifecycle.shutdown()
        assert 'pre_shutdown_hook_failed_or_timed_out' in receipt['warnings']
        assert receipt['sqlite_checkpointed'] and receipt['workers_reaped']
        state.database.close()
    asyncio.run(check())


def test_authenticated_power_routes_have_explicit_receipts():
    from backend.tests.client import TestClient
    from app.core.config import Settings
    from app.main import create_app

    token = 'p' * 40
    ollama = Ollama()
    settings = Settings(api_token=token, database_path=':memory:', automation_enabled=False,
                        resources=ResourceBudgets(enabled=True, exclusive_ollama=True),
                        neural_warmup=False)
    with TestClient(create_app(settings, ollama)) as client:
        denied = client.post('/power/sleep', json={'include_pinned': False})
        assert denied.status_code == 401
        auth = {'Authorization': f'Bearer {token}'}
        response = client.post('/power/sleep', json={'include_pinned': False}, headers=auth)
        assert response.status_code == 200
        assert response.json() == {'status': 'sleeping', 'include_pinned': False,
                                   'evicted_models': [], 'warnings': []}
        routes = set(client.get('/openapi.json').json()['paths'])
        assert {'/power/boot', '/power/sleep', '/power/shutdown'} <= routes
