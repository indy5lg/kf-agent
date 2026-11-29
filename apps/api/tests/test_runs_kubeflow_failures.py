import threading
import time
import uuid

import pytest
from indy_kf_utils import (
    KubeflowConfigError,
    KubeflowLoginRejected,
    KubeflowSubmissionRejected,
    Stage,
    StageReport,
    get_seaweedfs_client,
)

import api.runs

VALID_SCRIPT = b"""
from kfp import dsl

@dsl.component
def say_hi() -> str:
    return "hi"

@dsl.pipeline
def my_pipeline():
    say_hi()
"""

PROJECT = "proj1"


class StubKubeflowClient:
    def __init__(self, poll_interval_seconds=0.0, running_checks=0, submit_error=None):
        self.poll_interval_seconds = poll_interval_seconds
        self._running_checks = running_checks
        self._submit_error = submit_error
        self.submitted = None
        self.status_checks = 0

    def submit(self, pipeline_inputs):
        if self._submit_error:
            raise self._submit_error
        self.submitted = pipeline_inputs
        return uuid.uuid4()

    def get_stage(self, run_id):
        self.status_checks += 1
        if self.status_checks <= self._running_checks:
            return StageReport(name=Stage.RUNNING)
        return StageReport(name=Stage.SUCCEEDED, result={"kubeflow_run_id": str(run_id)})


def _use_kubeflow(monkeypatch, make_client):
    monkeypatch.setattr(api.runs, "get_kubeflow_client", make_client)


def _start(client) -> str:
    get_seaweedfs_client().upload("alice", PROJECT, VALID_SCRIPT)
    response = client.post(
        "/runs", json={"project": PROJECT, "preset_prompt": "Explain this pipeline"}
    )
    assert response.status_code == 202
    return response.json()["run_id"]


def _final_status(client, run_id: str, timeout_seconds: float = 5.0) -> dict:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        body = client.get(f"/runs/{run_id}/status").json()
        if body["stage"] in ("succeeded", "failed"):
            return body
        time.sleep(0.01)
    raise AssertionError(f"run never reached a terminal stage, last: {body}")


@pytest.mark.parametrize(
    "error",
    [
        KubeflowLoginRejected("Kubeflow login was rejected for user@example.com"),
        KubeflowSubmissionRejected("Kubeflow rejected the run submission (400 Bad Request)"),
    ],
)
def test_kubeflow_failure_during_submit_ends_the_run_as_failed(
    authenticated_client, monkeypatch, error
):
    stub = StubKubeflowClient(submit_error=error)
    _use_kubeflow(monkeypatch, lambda: stub)

    body = _final_status(authenticated_client, _start(authenticated_client))

    assert body["stage"] == "failed"
    assert body["error"] == str(error)


def test_missing_kubeflow_config_ends_the_run_as_failed_naming_the_setting(
    authenticated_client, monkeypatch
):
    def misconfigured():
        raise KubeflowConfigError("KUBEFLOW_PASSWORD is not set (required when KUBEFLOW_CLIENT=real)")

    _use_kubeflow(monkeypatch, misconfigured)

    body = _final_status(authenticated_client, _start(authenticated_client))

    assert body["stage"] == "failed"
    assert "KUBEFLOW_PASSWORD" in body["error"]


def test_submission_carries_the_derived_username_and_project(authenticated_client, monkeypatch):
    stub = StubKubeflowClient()
    _use_kubeflow(monkeypatch, lambda: stub)

    body = _final_status(authenticated_client, _start(authenticated_client))

    assert body["stage"] == "succeeded"
    assert stub.submitted["username"] == "alice"
    assert stub.submitted["project"] == PROJECT


def test_status_checks_are_spaced_by_the_clients_poll_interval(authenticated_client, monkeypatch):
    stub = StubKubeflowClient(poll_interval_seconds=2, running_checks=3)
    _use_kubeflow(monkeypatch, lambda: stub)

    real_sleep = time.sleep
    run_thread_sleeps: list[float] = []

    def recording_sleep(seconds):
        if threading.current_thread() is threading.main_thread():
            real_sleep(seconds)
        else:
            run_thread_sleeps.append(seconds)

    monkeypatch.setattr(time, "sleep", recording_sleep)

    body = _final_status(authenticated_client, _start(authenticated_client))

    assert body["stage"] == "succeeded"
    assert stub.status_checks == 4
    assert len(run_thread_sleeps) >= 3
    assert all(seconds >= 2 for seconds in run_thread_sleeps)
