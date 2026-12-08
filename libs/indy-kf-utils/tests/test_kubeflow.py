from indy_kf_utils.kubeflow import FakeKubeflowClient, Stage


def test_reports_running_immediately_after_submit():
    client = FakeKubeflowClient()

    run_id = client.submit(pipeline_inputs={"name": "demo"})

    assert client.get_stage(run_id).name == Stage.RUNNING


def test_reports_terminal_succeeded_with_result_after_polling():
    client = FakeKubeflowClient(steps_to_terminal=2)
    run_id = client.submit(pipeline_inputs={"name": "demo"})

    client.get_stage(run_id)
    final = client.get_stage(run_id)

    assert final.name == Stage.SUCCEEDED
    assert final.result is not None


def test_reports_terminal_failed_with_error_when_simulating_failure():
    client = FakeKubeflowClient(steps_to_terminal=1, simulate_failure=True)
    run_id = client.submit(pipeline_inputs={"name": "demo"})

    final = client.get_stage(run_id)

    assert final.name == Stage.FAILED
    assert final.error is not None


# --- RealKubeflowClient (no network: stub login + stub kfp client) ---

import json  # noqa: E402
import uuid  # noqa: E402
from types import SimpleNamespace  # noqa: E402

import pytest  # noqa: E402
from kfp_server_api.exceptions import ApiException  # noqa: E402

from indy_kf_utils.kubeflow import (  # noqa: E402
    KubeflowConfigError,
    KubeflowSubmissionRejected,
    RealKubeflowClient,
    get_kubeflow_client,
)

HOST = "http://gateway.test"
NAMESPACE = "kubeflow-user-example-com"
KF_RUN_ID = "652bff5a-24a2-4d45-af2c-4eca0688447e"


class StubKfpClient:
    def __init__(self, state="SUCCEEDED", submit_error=None, **kwargs):
        self.init_kwargs = kwargs
        self.state = state
        self.submit_error = submit_error
        self.submitted = None

    def create_run_from_pipeline_func(self, pipeline_func, **kwargs):
        if self.submit_error:
            raise self.submit_error
        self.submitted = {"pipeline_func": pipeline_func, **kwargs}
        return SimpleNamespace(run_id=KF_RUN_ID)

    def get_run(self, run_id):
        return SimpleNamespace(run_id=run_id, state=self.state)


def _real_client(events=None, **stub_kwargs):
    events = events if events is not None else []
    made = {}

    def login(host, username, password):
        events.append("login")
        return "session-value"

    def factory(**kwargs):
        events.append("kfp_client")
        made["client"] = StubKfpClient(**stub_kwargs, **kwargs)
        return made["client"]

    client = RealKubeflowClient(
        HOST, "user@example.com", "pw", NAMESPACE, login=login, kfp_client_factory=factory
    )
    return client, made


def _inputs():
    return {
        "pipeline_func": "the-pipeline",
        "preset_prompt": "Explain this pipeline",
        "username": "alice",
        "project": "iris-demo",
    }


REAL_ENV = {
    "KUBEFLOW_CLIENT": "real",
    "KUBEFLOW_HOST": HOST,
    "KUBEFLOW_USERNAME": "user@example.com",
    "KUBEFLOW_PASSWORD": "pw",
    "KUBEFLOW_NAMESPACE": NAMESPACE,
}


@pytest.mark.parametrize(
    "missing", ["KUBEFLOW_HOST", "KUBEFLOW_USERNAME", "KUBEFLOW_PASSWORD", "KUBEFLOW_NAMESPACE"]
)
def test_real_client_config_missing_a_setting_raises_naming_it(monkeypatch, missing):
    for name, value in REAL_ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv(missing)
    get_kubeflow_client.cache_clear()

    with pytest.raises(KubeflowConfigError, match=missing):
        get_kubeflow_client()
    get_kubeflow_client.cache_clear()


def test_real_client_signs_in_before_its_first_request_and_sends_the_session():
    events = []
    client, made = _real_client(events)

    client.submit(_inputs())

    assert events == ["login", "kfp_client"]
    kwargs = made["client"].init_kwargs
    assert kwargs["host"] == f"{HOST}/pipeline"
    assert kwargs["namespace"] == NAMESPACE
    assert kwargs["cookies"] == "oauth2_proxy_kubeflow=session-value"


def test_real_client_signs_in_only_once_across_calls():
    events = []
    client, _ = _real_client(events)

    run_id = client.submit(_inputs())
    client.get_stage(run_id)

    assert events.count("login") == 1


def test_submit_places_the_run_in_the_namespace_and_kubie_bridge_experiment():
    client, made = _real_client()

    run_id = client.submit(_inputs())

    submitted = made["client"].submitted
    assert run_id == uuid.UUID(KF_RUN_ID)
    assert submitted["pipeline_func"] == "the-pipeline"
    assert submitted["namespace"] == NAMESPACE
    assert submitted["experiment_name"] == "kubie-bridge"
    assert "alice" in submitted["run_name"]
    assert "iris-demo" in submitted["run_name"]


def test_submit_rejected_by_kubeflow_raises_submission_rejected():
    client, _ = _real_client(submit_error=ApiException(status=400, reason="Bad Request"))

    with pytest.raises(KubeflowSubmissionRejected):
        client.submit(_inputs())


def test_succeeded_run_reports_a_json_result_with_run_id_and_state():
    client, _ = _real_client(state="SUCCEEDED")
    run_id = client.submit(_inputs())

    report = client.get_stage(run_id)

    assert report.name == Stage.SUCCEEDED
    assert report.result == {"kubeflow_run_id": KF_RUN_ID, "state": "SUCCEEDED"}
    json.dumps(report.result)


@pytest.mark.parametrize("state", ["FAILED", "ERROR"])
def test_failed_run_reports_an_error_naming_run_id_and_state(state):
    client, _ = _real_client(state=state)
    run_id = client.submit(_inputs())

    report = client.get_stage(run_id)

    assert report.name == Stage.FAILED
    assert KF_RUN_ID in report.error
    assert state in report.error


@pytest.mark.parametrize("state", ["PENDING", "RUNNING"])
def test_in_progress_run_reports_running(state):
    client, _ = _real_client(state=state)
    run_id = client.submit(_inputs())

    assert client.get_stage(run_id).name == Stage.RUNNING


def test_real_client_polls_no_more_often_than_every_two_seconds():
    client, _ = _real_client()

    assert client.poll_interval_seconds >= 2
    assert FakeKubeflowClient().poll_interval_seconds < 1
