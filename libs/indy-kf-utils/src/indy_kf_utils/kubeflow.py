import os
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from functools import lru_cache
from typing import Any, Protocol

import httpx
from kfp_server_api.exceptions import ApiException

SESSION_COOKIE_NAME = "oauth2_proxy_kubeflow"
EXPERIMENT_NAME = "kubie-bridge"


class KubeflowError(Exception):
    pass


class KubeflowConfigError(KubeflowError):
    pass


class KubeflowLoginRejected(KubeflowError):
    pass


class KubeflowUnreachable(KubeflowError):
    pass


class KubeflowSubmissionRejected(KubeflowError):
    pass


def login_to_kubeflow(
    host: str, username: str, password: str, http: httpx.Client | None = None
) -> str:
    """Signs in through the gateway's oauth2-proxy -> Dex local login and
    returns the session cookie value that Kubeflow Pipelines requests need."""
    http = http or httpx.Client(timeout=30)
    try:
        form = http.get(f"{host}/oauth2/start", params={"rd": "/"}, follow_redirects=True)
        http.post(
            form.url,
            data={"login": username, "password": password},
            follow_redirects=True,
        )
    except httpx.TransportError as exc:
        raise KubeflowUnreachable(f"Kubeflow gateway at {host} could not be reached: {exc}") from exc

    session = http.cookies.get(SESSION_COOKIE_NAME)
    if session is None:
        raise KubeflowLoginRejected(f"Kubeflow login was rejected for {username} at {host}")
    return session


class Stage(str, Enum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


@dataclass
class StageReport:
    name: Stage
    result: Any | None = None
    error: str | None = None


class KubeflowClient(Protocol):
    poll_interval_seconds: float

    def submit(self, pipeline_inputs: dict) -> uuid.UUID: ...
    def get_stage(self, run_id: uuid.UUID) -> StageReport: ...


@dataclass
class _RunRecord:
    calls: int = 0


class FakeKubeflowClient:
    """In-memory test double. `steps_to_terminal` controls how many
    `get_stage()` calls a run stays at `running` before reporting terminal,
    so tests can exercise both the in-progress and terminal paths."""

    poll_interval_seconds = 0.02

    def __init__(self, steps_to_terminal: int = 2, simulate_failure: bool = False) -> None:
        self._steps_to_terminal = steps_to_terminal
        self._simulate_failure = simulate_failure
        self._runs: dict[uuid.UUID, _RunRecord] = {}

    def submit(self, pipeline_inputs: dict) -> uuid.UUID:
        run_id = uuid.uuid4()
        self._runs[run_id] = _RunRecord()
        return run_id

    def get_stage(self, run_id: uuid.UUID) -> StageReport:
        record = self._runs[run_id]
        record.calls += 1
        if record.calls < self._steps_to_terminal:
            return StageReport(name=Stage.RUNNING)
        if self._simulate_failure:
            return StageReport(name=Stage.FAILED, error="simulated pipeline failure")
        return StageReport(name=Stage.SUCCEEDED, result={"status": "ok"})


class RealKubeflowClient:
    poll_interval_seconds = 5

    def __init__(
        self,
        host: str,
        username: str,
        password: str,
        namespace: str,
        login=login_to_kubeflow,
        kfp_client_factory=None,
    ) -> None:
        self._host = host.rstrip("/")
        self._username = username
        self._password = password
        self._namespace = namespace
        self._login = login
        self._kfp_client_factory = kfp_client_factory
        self._client = None

    def _kfp_client(self):
        if self._client is None:
            factory = self._kfp_client_factory
            if factory is None:
                import kfp

                factory = kfp.Client
            session = self._login(self._host, self._username, self._password)
            self._client = factory(
                host=f"{self._host}/pipeline",
                namespace=self._namespace,
                cookies=f"{SESSION_COOKIE_NAME}={session}",
            )
        return self._client

    def submit(self, pipeline_inputs: dict) -> uuid.UUID:
        run_name = "-".join(
            [
                pipeline_inputs["username"],
                pipeline_inputs["project"],
                datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"),
            ]
        )
        client = self._kfp_client()
        try:
            run = client.create_run_from_pipeline_func(
                pipeline_inputs["pipeline_func"],
                arguments=pipeline_inputs.get("arguments", {}),
                run_name=run_name,
                experiment_name=EXPERIMENT_NAME,
                namespace=self._namespace,
            )
        except ApiException as exc:
            raise KubeflowSubmissionRejected(
                f"Kubeflow rejected the run submission ({exc.status} {exc.reason})"
            ) from exc
        return uuid.UUID(run.run_id)

    def get_stage(self, run_id: uuid.UUID) -> StageReport:
        client = self._kfp_client()
        try:
            run_detail = client.get_run(str(run_id))
        except ApiException as exc:
            raise KubeflowSubmissionRejected(
                f"Kubeflow rejected the status request for run {run_id} ({exc.status} {exc.reason})"
            ) from exc
        state = run_detail.state
        if state == "SUCCEEDED":
            return StageReport(
                name=Stage.SUCCEEDED, result={"kubeflow_run_id": str(run_id), "state": state}
            )
        if state in ("FAILED", "ERROR", "CANCELED"):
            return StageReport(
                name=Stage.FAILED, error=f"Kubeflow run {run_id} ended in state {state}"
            )
        return StageReport(name=Stage.RUNNING)


def _required_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise KubeflowConfigError(f"{name} is not set (required when KUBEFLOW_CLIENT=real)")
    return value


@lru_cache
def get_kubeflow_client() -> KubeflowClient:
    mode = os.environ.get("KUBEFLOW_CLIENT", "fake")
    if mode == "fake":
        return FakeKubeflowClient()
    if mode == "real":
        return RealKubeflowClient(
            _required_env("KUBEFLOW_HOST"),
            _required_env("KUBEFLOW_USERNAME"),
            _required_env("KUBEFLOW_PASSWORD"),
            _required_env("KUBEFLOW_NAMESPACE"),
        )
    raise ValueError(f"Unknown KUBEFLOW_CLIENT: {mode!r}")
