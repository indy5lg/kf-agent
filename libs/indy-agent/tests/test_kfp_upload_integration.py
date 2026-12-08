"""Optional live test: creates a persistent pipeline but does not start a run."""

import os

import pytest

from indy_agent.models import Artifact
from indy_agent.pipeline import compile_pipeline
from indy_agent.upload import upload_compiled_pipeline


@pytest.mark.integration
@pytest.mark.skipif(os.getenv("RUN_KFP_UPLOAD_INTEGRATION") != "1", reason="live KFP upload is opt-in")
def test_live_pipeline_upload():
    artifacts = [
        Artifact(name="dataset", direction="input", kind="dataset", cli_argument="--dataset"),
        Artifact(name="model", direction="output", kind="model", cli_argument="--model"),
    ]
    compilation = compile_pipeline("example/training:latest", artifacts)
    assert compilation.status == "ready", compilation.error
    result = upload_compiled_pipeline(compilation.yaml)
    assert result.status == "uploaded", result
    assert result.pipeline_id and result.pipeline_name
