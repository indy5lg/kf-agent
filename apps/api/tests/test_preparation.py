import threading
import uuid

import pytest
from langgraph.graph import END, START, StateGraph
from typing import TypedDict
from fastapi.encoders import jsonable_encoder
from indy_agent.models import RefactorError, RefactorStatus

from api.jobs import JobStore, NodeObserver, classify, run_job
from api.schemas import StartRunRequest


@pytest.mark.parametrize('build,upload', [(False, False), (True, False), (True, True)])
def test_flags(build, upload):
    request = StartRunRequest(project='p', build_and_push=build, upload_pipeline=upload)
    assert (request.build_and_push, request.upload_pipeline) == (build, upload)


def test_invalid_flags():
    with pytest.raises(ValueError):
        StartRunRequest(project='p', upload_pipeline=True)


def test_json_models():
    assert jsonable_encoder({'status': RefactorStatus.SUCCESS, 'error': RefactorError(stage='x', message='y')}) == {'status': 'success', 'error': {'stage': 'x', 'message': 'y', 'details': {}}}


def test_store():
    store = JobStore()
    first = store.create('alice', 'p', False, False)
    second = store.create('alice', 'p', True, False)
    assert first['id'] != second['id']
    assert len(store.list('alice')) == 2
    assert store.get('bob', first['id']) is None
    assert store.get('alice', 'missing') is None


def test_real_graph_node_start_and_repair():
    class State(TypedDict):
        count: int
    entered, release = threading.Event(), threading.Event()
    starts = []
    def node(state):
        starts.append(state['count'])
        if state['count'] == 1:
            entered.set()
            assert release.wait(5)
        return {'count': state['count'] + 1}
    builder = StateGraph(State)
    builder.add_node('repair_proposal', node)
    builder.add_edge(START, 'repair_proposal')
    builder.add_conditional_edges('repair_proposal', lambda s: 'repair_proposal' if s['count'] < 2 else END)
    graph = builder.compile()
    active = []
    observer = NodeObserver(active.append, lambda n: None, graph.nodes)
    thread = threading.Thread(target=lambda: list(graph.stream({'count': 0}, config={'callbacks': [observer]}, stream_mode='values')))
    thread.start()
    try:
        assert entered.wait(5)
        assert active == ['repair_proposal', 'repair_proposal']
    finally:
        release.set()
        thread.join(5)


@pytest.mark.parametrize('state,build,upload,stage', [
    ({'status': 'no_artifacts_found'}, False, False, 'refactoring'),
    ({'status': 'success'}, False, False, 'manifest'),
    ({'status': 'success', 'manifest': {'status': 'blocked'}}, False, False, 'manifest'),
    ({'status': 'success', 'manifest': {'status': 'ready'}, 'image': {'status': 'build_failed'}}, True, False, 'image'),
    ({'status': 'success', 'manifest': {'status': 'ready'}, 'image': {'status': 'pushed'}, 'compilation': {'status': 'failed'}}, True, False, 'compilation'),
    ({'status': 'success', 'manifest': {'status': 'ready'}, 'image': {'status': 'pushed'}, 'compilation': {'status': 'ready'}, 'upload': {'status': 'upload_failed'}}, True, True, 'upload'),
])
def test_classify_failures(state, build, upload, stage):
    assert classify(state, build, upload)['stage'] == stage


def test_worker_exception():
    class BadGraph:
        nodes = {}
        def stream(self, *args, **kwargs):
            raise RuntimeError('private information')
    store = JobStore()
    job = store.create('a', 'p', False, False)
    run_job(job['id'], {'build_and_push': False, 'upload_pipeline': False}, store, BadGraph())
    result = store.get('a', job['id'])
    assert result['status'] == 'failed'
    assert 'private information' not in str(result)


@pytest.mark.parametrize('build,upload', [(False, False), (True, False), (True, True)])
def test_worker_streams_inputs_and_results(build, upload):
    received = []
    class FakeGraph:
        nodes = {'propose_edits': object()}
        def stream(self, inputs, config, stream_mode):
            received.append((inputs, stream_mode))
            observer = config['callbacks'][0]
            observer.on_chain_start({}, {}, run_id=uuid.uuid4(), name='propose_edits', metadata={'langgraph_node': 'propose_edits'})
            result = {'status': 'success', 'manifest': {'status': 'ready'}}
            if build:
                result.update(image={'status': 'pushed'}, compilation={'status': 'ready'})
            if upload:
                result['upload'] = {'status': 'uploaded', 'pipeline_id': 'p'}
            yield result
    store = JobStore()
    job = store.create('a', 'p', build, upload)
    inputs = {'source_script': 'print(1)', 'build_and_push': build, 'upload_pipeline': upload}
    run_job(job['id'], inputs, store, FakeGraph())
    assert received == [(inputs, 'values')]
    assert store.get('a', job['id'])['status'] == 'succeeded'


def test_api_job_lifecycle(authenticated_client, monkeypatch):
    from api.routers import runs
    from indy_kf_utils import get_seaweedfs_client
    entered, release = threading.Event(), threading.Event()
    inputs_seen = []
    def fake_worker(job_id, inputs):
        inputs_seen.append(inputs)
        runs.store.update(job_id, status='running', current_node='propose_edits')
        entered.set()
        release.wait(5)
        runs.store.update(job_id, status='succeeded', current_node=None, result={'status': 'success'})
    monkeypatch.setattr(runs, 'run_job', fake_worker)
    storage = get_seaweedfs_client()
    storage.upload('alice', 'proj', b'original')
    try:
        response = authenticated_client.post('/runs', json={'project': 'proj'})
        assert response.status_code == 202
        job_id = response.json()['id']
        assert entered.wait(5)
        storage.upload('alice', 'proj', b'replaced')
        assert inputs_seen[0]['source_script'] == 'original'
        assert authenticated_client.get(f'/runs/{job_id}/status').json()['current_node'] == 'propose_edits'
        assert any(j['id'] == job_id for j in authenticated_client.get('/runs').json())
        assert authenticated_client.get('/runs/unknown/status').status_code == 404
    finally:
        release.set()


def test_api_rejects_invalid_script_and_flags(authenticated_client, monkeypatch):
    from indy_kf_utils import get_seaweedfs_client
    storage = get_seaweedfs_client()
    storage.upload('alice', 'proj', b'\xff')
    assert authenticated_client.post('/runs', json={'project': 'proj'}).status_code == 422
    assert authenticated_client.post('/runs', json={'project': 'proj', 'upload_pipeline': True}).status_code == 422
    def fail(*args):
        raise RuntimeError('storage failed')
    monkeypatch.setattr(storage, 'fetch_script', fail)
    assert authenticated_client.post('/runs', json={'project': 'proj'}).status_code == 503


@pytest.mark.parametrize('build,upload', [(False, False), (True, False), (True, True)])
def test_api_passes_each_flag_combination(authenticated_client, monkeypatch, build, upload):
    from api.routers import runs
    from indy_kf_utils import get_seaweedfs_client
    received = []
    ready = threading.Event()
    def worker(job_id, inputs):
        received.append(inputs)
        ready.set()
    monkeypatch.setattr(runs, 'run_job', worker)
    get_seaweedfs_client().upload('alice', 'proj', b'print(1)')
    response = authenticated_client.post('/runs', json={'project': 'proj', 'build_and_push': build, 'upload_pipeline': upload})
    assert response.status_code == 202
    assert ready.wait(5)
    assert received == [{'source_script': 'print(1)', 'build_and_push': build, 'upload_pipeline': upload}]


def test_api_does_not_expose_other_users_jobs(authenticated_client):
    from api.routers.runs import store
    other = store.create('another-user', 'private', False, False)
    assert authenticated_client.get(f"/runs/{other['id']}/status").status_code == 404
    assert all(item['id'] != other['id'] for item in authenticated_client.get('/runs').json())
