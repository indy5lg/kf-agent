import pytest
import yaml
from pydantic import ValidationError

from indy_agent.models import Artifact, CompilationOutcome, RefactorError
from indy_agent.pipeline import compile_pipeline


def artifact(name, direction, kind, flag):
    return Artifact(name=name, direction=direction, kind=kind, cli_argument=flag)


@pytest.mark.parametrize("count", [1, 2, 3])
def test_compiled_component_contract_and_wiring(count):
    inputs = [artifact(f"data_{i}", "input", "dataset", f"--data-{i}") for i in range(count)]
    model = artifact("weights", "output", "model", "--model-output")
    artifacts = [model, *reversed(inputs)]
    outcome = compile_pipeline("org/repo:run-1", artifacts)
    assert outcome.status == "ready", outcome.error
    spec = yaml.safe_load(outcome.yaml)
    task = spec["root"]["dag"]["tasks"]["train-model"]
    assert "get-mnist-dataset" in spec["root"]["dag"]["tasks"]
    for a in inputs:
        assert task["inputs"]["artifacts"][a.name]["taskOutputArtifact"] == {
            "outputArtifactKey": "dataset", "producerTask": "get-mnist-dataset"
        }
    component = spec["components"]["comp-train-model"]
    assert set(component["inputDefinitions"]["artifacts"]) == {a.name for a in inputs}
    assert component["outputDefinitions"]["artifacts"]["weights"]["artifactType"]["schemaTitle"] == "system.Model"
    container = spec["deploymentSpec"]["executors"]["exec-train-model"]["container"]
    assert container["image"] == "org/repo:run-1" and not container.get("command")
    for a in artifacts:
        index = container["args"].index(a.cli_argument)
        direction = "inputs" if a.direction == "input" else "outputs"
        assert container["args"][index + 1] == "{{$.%s.artifacts['%s'].path}}" % (direction, a.name)


@pytest.mark.parametrize("artifacts", [
    [],
    [artifact("dataset", "input", "dataset", "--dataset")],
    [artifact("model", "output", "model", "--model")],
    [artifact("data", "input", "dataset", "--data"), artifact("m1", "output", "model", "--m1"), artifact("m2", "output", "model", "--m2")],
    [artifact("data", "input", "artifact", "--data"), artifact("model", "output", "model", "--model")],
    [artifact("data", "input", "dataset", "--data"), artifact("metrics", "output", "metrics", "--metrics")],
    [artifact("class", "input", "dataset", "--data"), artifact("model", "output", "model", "--model")],
    [artifact("data", "input", "dataset", "--data"), artifact("data", "output", "model", "--model")],
])
def test_unsupported_contract_returns_failure(artifacts):
    result = compile_pipeline("org/repo:tag", artifacts)
    assert result.status == "failed" and result.yaml is None
    assert result.error.stage == "compile_pipeline" and result.error.details["reason"]


def test_compiler_error_is_reported(monkeypatch):
    monkeypatch.setattr("indy_agent.pipeline.compiler.Compiler.compile", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("compiler failed")))
    result = compile_pipeline("org/repo:tag", [artifact("data", "input", "dataset", "--data"), artifact("model", "output", "model", "--model")])
    assert result.status == "failed" and "compiler failed" in result.error.details["reason"]


def test_compilation_cleans_temporary_directory(monkeypatch, tmp_path):
    import tempfile

    original = tempfile.TemporaryDirectory
    monkeypatch.setattr("indy_agent.pipeline.tempfile.TemporaryDirectory", lambda **kwargs: original(dir=tmp_path, **kwargs))
    result = compile_pipeline("org/repo:tag", [artifact("data", "input", "dataset", "--data"), artifact("model", "output", "model", "--model")])
    assert result.status == "ready"
    assert list(tmp_path.iterdir()) == []


def test_compilation_outcome_invariants():
    assert CompilationOutcome(status="ready", yaml="yaml").status == "ready"
    assert CompilationOutcome(status="failed", error=RefactorError(stage="test", message="failed")).status == "failed"
    with pytest.raises(ValidationError):
        CompilationOutcome(status="ready")
    with pytest.raises(ValidationError):
        CompilationOutcome(status="failed", yaml="yaml")
