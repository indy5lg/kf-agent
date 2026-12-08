"""Upload a compiled pipeline definition without creating a run."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import kfp
from kfp_server_api.exceptions import ApiException

from indy_agent.models import RefactorError, UploadOutcome


def _failure(reason: str, name: str | None = None, *, unconfirmed: bool = False, status_code: int | None = None) -> UploadOutcome:
    details: dict[str, object] = {"reason": reason}
    if unconfirmed:
        details["creation_unconfirmed"] = True
    if status_code is not None:
        details["http_status"] = status_code
    return UploadOutcome(
        status="upload_failed" if name else "configuration_failed",
        pipeline_name=name,
        error=RefactorError(stage="upload_pipeline", message="Pipeline upload failed.", details=details),
    )


def upload_compiled_pipeline(yaml: str) -> UploadOutcome:
    host, namespace, token = (os.getenv(key, "").strip() for key in ("KFP_HOST", "KFP_NAMESPACE", "KFP_TOKEN"))
    if not all((host, namespace, token)):
        return _failure("missing_configuration")
    name = f"indy-training-{uuid4().hex}"
    try:
        with TemporaryDirectory(prefix="indy-upload-") as directory:
            path = Path(directory) / "pipeline.yaml"
            path.write_text(yaml, encoding="utf-8")
            client = kfp.Client(host=host, namespace=namespace, existing_token=token)
            # The generated client otherwise inherits urllib3's automatic retries.
            client._upload_api.api_client.rest_client.pool_manager.connection_pool_kw["retries"] = False
            result = client.upload_pipeline(pipeline_package_path=str(path), pipeline_name=name, namespace=namespace)
            pipeline_id = getattr(result, "pipeline_id", None)
            if not isinstance(pipeline_id, str) or not pipeline_id.strip():
                return _failure("missing_pipeline_id", name, unconfirmed=True)
            return UploadOutcome(status="uploaded", pipeline_name=name, pipeline_id=pipeline_id)
    except ApiException as error:
        code = error.status if isinstance(error.status, int) and 100 <= error.status <= 599 else None
        return _failure("server_rejected" if code and 400 <= code < 500 else "client_error", name,
                        unconfirmed=not (code and 400 <= code < 500), status_code=code)
    except Exception:
        return _failure("upload_error", name, unconfirmed=True)
