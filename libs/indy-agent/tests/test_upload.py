import pytest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from kfp_server_api.exceptions import ApiException
from pydantic import ValidationError

from indy_agent.models import RefactorError, UploadOutcome
from indy_agent.graph import initialize_working_script
from indy_agent.upload import upload_compiled_pipeline


@pytest.fixture
def config(monkeypatch):
    for key, value in {"KFP_HOST": "http://host/pipeline", "KFP_NAMESPACE": "user", "KFP_TOKEN": "secret-token"}.items():
        monkeypatch.setenv(key, value)


def fake_client(upload):
    pool = SimpleNamespace(connection_pool_kw={})
    return SimpleNamespace(_upload_api=SimpleNamespace(api_client=SimpleNamespace(rest_client=SimpleNamespace(pool_manager=pool))), upload_pipeline=upload)


@pytest.mark.parametrize("key", ["KFP_HOST", "KFP_NAMESPACE", "KFP_TOKEN"])
@pytest.mark.parametrize("value", [None, "  "])
def test_missing_configuration_never_connects(config, monkeypatch, key, value):
    if value is None:
        monkeypatch.delenv(key)
    else:
        monkeypatch.setenv(key, value)
    monkeypatch.setattr("indy_agent.upload.kfp.Client", lambda **kwargs: pytest.fail("connected"))
    result = upload_compiled_pipeline("yaml")
    assert result.status == "configuration_failed" and result.error.details == {"reason": "missing_configuration"}


def test_upload_client_and_temporary_file(config, monkeypatch):
    observed = []
    def upload(**kwargs):
        path = Path(kwargs["pipeline_package_path"])
        assert path.read_text() == "test yaml"
        observed.append((path, kwargs))
        return SimpleNamespace(pipeline_id="pipeline-id")
    client = fake_client(upload)
    constructor = Mock(return_value=client)
    monkeypatch.setattr("indy_agent.upload.kfp.Client", constructor)
    first = upload_compiled_pipeline("test yaml")
    second = upload_compiled_pipeline("test yaml")
    assert first.status == "uploaded" and first.pipeline_id == "pipeline-id"
    assert first.pipeline_name.startswith("indy-training-") and first.pipeline_name != second.pipeline_name
    constructor.assert_called_with(host="http://host/pipeline", namespace="user", existing_token="secret-token")
    assert observed[0][1]["pipeline_name"] == first.pipeline_name and observed[0][1]["namespace"] == "user"
    assert all(not path.exists() for path, _ in observed)
    assert client._upload_api.api_client.rest_client.pool_manager.connection_pool_kw["retries"] is False


@pytest.mark.parametrize("exception,reason,unconfirmed", [
    (ApiException(status=403, reason="secret-token"), "server_rejected", False),
    (RuntimeError("secret-token raw response"), "upload_error", True),
])
def test_upload_failure_is_concise_and_never_retried(config, monkeypatch, exception, reason, unconfirmed):
    paths = []
    def fail(**kwargs):
        paths.append(Path(kwargs["pipeline_package_path"]))
        raise exception
    upload = Mock(side_effect=fail)
    monkeypatch.setattr("indy_agent.upload.kfp.Client", lambda **kwargs: fake_client(upload))
    result = upload_compiled_pipeline("yaml")
    assert result.status == "upload_failed" and result.pipeline_name
    assert result.error.details["reason"] == reason
    assert result.error.details.get("creation_unconfirmed", False) is unconfirmed
    assert "secret-token" not in result.model_dump_json()
    assert len(paths) == 1 and not paths[0].exists()
    upload.assert_called_once()


def test_missing_pipeline_id_is_unconfirmed(config, monkeypatch):
    monkeypatch.setattr("indy_agent.upload.kfp.Client", lambda **kwargs: fake_client(lambda **kwargs: object()))
    result = upload_compiled_pipeline("yaml")
    assert result.error.details == {"reason": "missing_pipeline_id", "creation_unconfirmed": True}


def test_upload_initialization_defaults_and_resets():
    previous = UploadOutcome(status="uploaded", pipeline_name="name", pipeline_id="id")
    assert initialize_working_script({"source_script": "pass"})["upload_pipeline"] is False
    result = initialize_working_script({"source_script": "pass", "upload_pipeline": True, "upload": previous})
    assert result["upload_pipeline"] is True and result["upload"] is None


def test_upload_outcome_invariants():
    assert UploadOutcome(status="uploaded", pipeline_name="name", pipeline_id="id").pipeline_id == "id"
    error = RefactorError(stage="upload_pipeline", message="failed")
    assert UploadOutcome(status="upload_failed", pipeline_name="name", error=error).error == error
    assert UploadOutcome(status="configuration_failed", error=error).pipeline_id is None
    for values in [
        {"status": "uploaded", "pipeline_name": "name"},
        {"status": "uploaded", "pipeline_name": "name", "pipeline_id": "id", "error": error},
        {"status": "upload_failed", "error": error},
        {"status": "configuration_failed", "pipeline_id": "id", "error": error},
    ]:
        with pytest.raises(ValidationError):
            UploadOutcome(**values)
