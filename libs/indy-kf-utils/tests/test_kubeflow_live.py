"""Runs against the team's real Kubeflow through its gateway login.

Excluded from normal runs. Needs the KSU VPN, the SSH tunnel to the gateway
(ssh -L 8081:localhost:8081 <user>@<host>) and the KUBEFLOW_* vars from .env:

    cd libs/indy-kf-utils && uv run --env-file ../../.env pytest -m live
"""

import os
import time
import uuid

import kfp
import pytest
from kfp import dsl

from indy_kf_utils.kubeflow import (
    EXPERIMENT_NAME,
    SESSION_COOKIE_NAME,
    KubeflowLoginRejected,
    RealKubeflowClient,
    Stage,
    get_kubeflow_client,
    login_to_kubeflow,
)

pytestmark = pytest.mark.live

TIMEOUT_SECONDS = 600


@dsl.component(base_image="python:3.12")
def say_hi() -> str:
    return "hi from kubie-bridge live test"


@dsl.pipeline(name="kubie-bridge-live-test")
def live_test_pipeline():
    say_hi()


@pytest.fixture
def client():
    assert os.environ["KUBEFLOW_CLIENT"] == "real", "live tests need KUBEFLOW_CLIENT=real"
    get_kubeflow_client.cache_clear()
    client = get_kubeflow_client()
    assert isinstance(client, RealKubeflowClient)
    return client


def _verifier() -> kfp.Client:
    host = os.environ["KUBEFLOW_HOST"].rstrip("/")
    session = login_to_kubeflow(
        host, os.environ["KUBEFLOW_USERNAME"], os.environ["KUBEFLOW_PASSWORD"]
    )
    return kfp.Client(
        host=f"{host}/pipeline",
        namespace=os.environ["KUBEFLOW_NAMESPACE"],
        cookies=f"{SESSION_COOKIE_NAME}={session}",
    )


def test_submitted_pipeline_succeeds_in_the_kubie_bridge_experiment(client):
    project = f"live-{uuid.uuid4().hex[:8]}"
    run_id = client.submit(
        {"pipeline_func": live_test_pipeline, "username": "kubie-live-test", "project": project}
    )

    deadline = time.monotonic() + TIMEOUT_SECONDS
    report = client.get_stage(run_id)
    while report.name == Stage.RUNNING and time.monotonic() < deadline:
        time.sleep(client.poll_interval_seconds)
        report = client.get_stage(run_id)

    assert report.name == Stage.SUCCEEDED, report.error
    assert report.result == {"kubeflow_run_id": str(run_id), "state": "SUCCEEDED"}

    verifier = _verifier()
    run = verifier.get_run(str(run_id))
    assert project in run.display_name
    experiment = verifier.get_experiment(experiment_id=run.experiment_id)
    assert experiment.display_name == EXPERIMENT_NAME
    assert experiment.namespace == os.environ["KUBEFLOW_NAMESPACE"]


def test_wrong_password_is_rejected():
    with pytest.raises(KubeflowLoginRejected):
        login_to_kubeflow(
            os.environ["KUBEFLOW_HOST"].rstrip("/"),
            os.environ["KUBEFLOW_USERNAME"],
            f"wrong-{uuid.uuid4().hex}",
        )
