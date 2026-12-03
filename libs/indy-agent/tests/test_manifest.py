import pytest
from pydantic import ValidationError

from indy_agent.dependencies import analyze_dependencies
from indy_agent.manifest import PYTHON_IMAGE, UV_IMAGE, generate_manifest
from indy_agent.models import ManifestOutcome


def test_ready_manifest_contains_exact_build_inputs_and_runtime_command() -> None:
    source = "import torch\nprint('hello')\n"
    result = generate_manifest(source, analyze_dependencies(source))
    assert result == generate_manifest(source, analyze_dependencies(source))
    assert result.status == "ready"
    assert result.model_dump(mode="json")["context"]["script"] == source
    assert result.context.requirements == "torch\n"
    dockerfile = result.context.dockerfile
    assert dockerfile.count(f"FROM {PYTHON_IMAGE} AS ") == 2
    assert f"COPY --from={UV_IMAGE} /uv /uvx /bin/" in dockerfile
    assert "uv pip install --python /opt/venv/bin/python -r /app/requirements.txt" in dockerfile
    assert "COPY --from=builder /opt/venv /opt/venv" in dockerfile
    assert 'ENTRYPOINT ["python", "/app/main.py"]' in dockerfile
    assert ".env\n" in result.context.dockerignore


def test_empty_requirements_produce_ready_context() -> None:
    result = generate_manifest("import os\n", analyze_dependencies("import os\n"))
    assert result.status == "ready"
    assert result.context.requirements == ""


def test_unresolved_imports_block_manifest() -> None:
    source = "import missing_one\nimport missing_two\n"
    result = generate_manifest(source, analyze_dependencies(source))
    assert result.status == "blocked"
    assert result.context is None
    assert result.error.details == {"unresolved_modules": ["missing_one", "missing_two"]}
    with pytest.raises(ValidationError):
        ManifestOutcome(status="blocked", context={"dockerfile": "", "requirements": "", "script": "", "dockerignore": ""}, error=result.error)
