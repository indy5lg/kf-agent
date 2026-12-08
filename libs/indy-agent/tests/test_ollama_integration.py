import hashlib
import json
import os
import operator
from pathlib import Path
from types import SimpleNamespace
from typing import Annotated, TypedDict
from urllib.error import URLError
from urllib.request import urlopen

import pytest
from langgraph.graph import END, START, StateGraph

from indy_agent.graph import graph
from indy_agent.models import Artifact, ArtifactDirection, ArtifactKind, CompilationOutcome, ImageOutcome, Proposal, RefactorError, RefactorStatus
from indy_agent.proposer import DEFAULT_OLLAMA_BASE_URL, DEFAULT_OLLAMA_MODEL


SAMPLE_DIRECTORY = Path(__file__).resolve().parents[3] / "sample"
BASELINE_FIXTURE = "sample_script.py"
SPACING_VARIANT_FIXTURES = (
    "sample_script_compact_spacing.py",
    "sample_script_irregular_spacing.py",
)
ALL_SAMPLE_FIXTURES = (BASELINE_FIXTURE, *SPACING_VARIANT_FIXTURES)


def _stream_with_progress(compiled_graph, inputs: dict, fixture_name: str) -> dict:
    print(f"[{fixture_name}] Starting graph", flush=True)
    final_state = None
    for mode, event in compiled_graph.stream(inputs, stream_mode=["updates", "values"]):
        if mode == "updates":
            for node_name in event:
                print(f"[{fixture_name}] Completed: {node_name}", flush=True)
        elif mode == "values":
            final_state = event
    if final_state is None:
        raise RuntimeError("Graph stream produced no state snapshot")
    return final_state


def test_stream_progress_returns_final_state_and_reports_repeated_nodes(capsys: pytest.CaptureFixture) -> None:
    class State(TypedDict):
        history: Annotated[list[str], operator.add]

    builder = StateGraph(State)
    builder.add_node("step", lambda state: {"history": ["step"]})
    builder.add_edge(START, "step")
    builder.add_conditional_edges("step", lambda state: "step" if len(state["history"]) < 2 else END)
    compiled = builder.compile()
    inputs = {"history": []}

    result = _stream_with_progress(compiled, inputs, "sample.py")

    assert result == compiled.invoke(inputs) == {"history": ["step", "step"]}
    assert capsys.readouterr().out.splitlines() == [
        "[sample.py] Starting graph",
        "[sample.py] Completed: step",
        "[sample.py] Completed: step",
    ]


def test_stream_progress_rejects_missing_state() -> None:
    compiled = SimpleNamespace(stream=lambda *args, **kwargs: iter([("updates", {"step": {}})]))
    with pytest.raises(RuntimeError, match="no state snapshot"):
        _stream_with_progress(compiled, {}, "sample.py")


def test_stream_progress_propagates_exceptions() -> None:
    def broken_stream(*args, **kwargs):
        yield "values", {}
        raise ValueError("stream failed")

    with pytest.raises(ValueError, match="stream failed"):
        _stream_with_progress(SimpleNamespace(stream=broken_stream), {}, "sample.py")


def _read_sample_fixture(name: str) -> str:
    return (SAMPLE_DIRECTORY / name).read_text()


def _nonblank_lines(source: str) -> list[str]:
    return [line for line in source.splitlines() if line.strip()]


def _build_and_push_enabled() -> bool:
    value = os.getenv("BUILD_AND_PUSH", "false").strip().lower()
    if value not in {"true", "false"}:
        raise ValueError("BUILD_AND_PUSH must be True or False")
    return value == "true"


@pytest.mark.parametrize("value,expected", [(None, False), ("False", False), ("true", True), ("TRUE", True)])
def test_build_and_push_setting(monkeypatch: pytest.MonkeyPatch, value: str | None, expected: bool) -> None:
    if value is None:
        monkeypatch.delenv("BUILD_AND_PUSH", raising=False)
    else:
        monkeypatch.setenv("BUILD_AND_PUSH", value)
    assert _build_and_push_enabled() is expected


def test_build_and_push_setting_rejects_invalid_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BUILD_AND_PUSH", "yes")
    with pytest.raises(ValueError, match="BUILD_AND_PUSH"):
        _build_and_push_enabled()


@pytest.mark.parametrize("fixture_name", SPACING_VARIANT_FIXTURES)
def test_spacing_variants_preserve_all_nonblank_source_lines(fixture_name: str) -> None:
    assert _nonblank_lines(_read_sample_fixture(fixture_name)) == _nonblank_lines(
        _read_sample_fixture(BASELINE_FIXTURE)
    )


def _configured_ollama() -> tuple[str, str]:
    if os.getenv("RUN_OLLAMA_INTEGRATION") != "1":
        pytest.skip("set RUN_OLLAMA_INTEGRATION=1 to run against Ollama")

    base_url = os.getenv("OLLAMA_BASE_URL", DEFAULT_OLLAMA_BASE_URL)
    model = os.getenv("OLLAMA_MODEL", DEFAULT_OLLAMA_MODEL)
    try:
        with urlopen(f"{base_url}/api/tags", timeout=2) as response:
            available_models = response.read().decode()
    except (OSError, URLError):
        pytest.skip("configured Ollama endpoint is unavailable")
    if model not in available_models:
        pytest.skip(f"configured model {model!r} is unavailable")
    return base_url, model


def _diagnostic_report(
    *,
    base_url: str,
    model: str,
    source: str,
    result: dict,
) -> str:
    """Make a failed live-model run inspectable from pytest's assertion output."""
    proposal = result.get("proposal")
    error = result.get("error")
    proposal_data = proposal.model_dump(mode="json") if proposal is not None else None
    error_data = error.model_dump(mode="json") if error is not None else None

    return "\n".join(
        (
            "Ollama integration diagnostic:",
            f"  endpoint: {base_url}",
            f"  model: {model}",
            f"  source_sha256: {hashlib.sha256(source.encode('utf-8')).hexdigest()}",
            f"  source_characters: {len(source)}",
            f"  terminal_status: {result.get('status')}",
            "  error:\n" + json.dumps(error_data, indent=2, sort_keys=True),
            "  proposal:\n" + json.dumps(proposal_data, indent=2, sort_keys=True),
            "  working_script:\n" + repr(result.get("working_script")),
            "  diff:\n" + repr(result.get("diff")),
            "  diff_trace:\n" + repr([entry.model_dump(mode="json") for entry in result.get("diff_trace", [])]),
            "  manifest:\n" + repr(result.get("manifest")),
            "  image:\n" + repr(result.get("image")),
            "  compilation:\n" + repr(result.get("compilation")),
        )
    )


def _refactor_failure(
    *,
    base_url: str,
    model: str,
    source: str,
    result: dict,
    build_and_push: bool,
) -> str | None:
    diagnostic = _diagnostic_report(
        base_url=base_url,
        model=model,
        source=source,
        result=result,
    )
    if result["status"] != RefactorStatus.SUCCESS:
        return diagnostic

    proposal = result["proposal"]
    if proposal is None:
        return diagnostic
    if not any(
        artifact.direction == ArtifactDirection.INPUT and artifact.kind == ArtifactKind.DATASET
        for artifact in proposal.artifacts
    ):
        return diagnostic
    if not any(
        artifact.direction == ArtifactDirection.OUTPUT and artifact.kind == ArtifactKind.MODEL
        for artifact in proposal.artifacts
    ):
        return diagnostic
    if any(
        f"args.{artifact.cli_argument.removeprefix('--').replace('-', '_')}"
        not in result["working_script"]
        for artifact in proposal.artifacts
    ):
        return diagnostic
    if "artifacts" in result or "changes" in result or "refactored_script" in result:
        return diagnostic
    if not result["diff"] or not result["diff_trace"]:
        return diagnostic
    analysis = result.get("dependency_analysis")
    if analysis is None:
        return diagnostic
    if analysis.requirements != ["torch", "torchvision"]:
        return diagnostic
    if analysis.unresolved_modules:
        return diagnostic
    manifest = result.get("manifest")
    if manifest is None or manifest.status != "ready" or manifest.context.script != result["working_script"]:
        return diagnostic
    if manifest.context.requirements != analysis.requirements_text:
        return diagnostic
    image = result.get("image")
    compilation = result.get("compilation")
    if build_and_push:
        if image is None or image.status != "pushed" or not image.image_ref:
            return diagnostic
        if compilation is None or compilation.status != "ready" or not compilation.yaml:
            return diagnostic
    elif image is not None or compilation is not None:
        return diagnostic
    return None


@pytest.mark.parametrize("enabled,image,compilation,expected_failure", [
    (False, None, None, False),
    (True, ImageOutcome(status="pushed", image_ref="org/repo:run-test"), CompilationOutcome(status="ready", yaml="pipeline"), False),
    (True, ImageOutcome(status="pushed", image_ref="org/repo:run-test"), None, True),
    (True, None, None, True),
    (True, ImageOutcome(status="push_failed", image_ref="org/repo:run-test", error=RefactorError(stage="push", message="failed")), None, True),
    (False, ImageOutcome(status="pushed", image_ref="org/repo:run-test"), None, True),
    (False, None, CompilationOutcome(status="ready", yaml="pipeline"), True),
])
def test_integration_checks_publication_outcome(enabled, image, compilation, expected_failure) -> None:
    script = "args.dataset_path\nargs.model_path\n"
    artifacts = [
        Artifact(name="dataset", direction="input", kind="dataset", cli_argument="--dataset-path"),
        Artifact(name="model", direction="output", kind="model", cli_argument="--model-path"),
    ]
    result = {
        "status": RefactorStatus.SUCCESS,
        "proposal": Proposal(edits=[], artifacts=artifacts),
        "working_script": script,
        "diff": "diff",
        "diff_trace": [],
        "dependency_analysis": SimpleNamespace(requirements=["torch", "torchvision"], requirements_text="torch\ntorchvision\n", unresolved_modules=[]),
        "manifest": SimpleNamespace(status="ready", context=SimpleNamespace(script=script, requirements="torch\ntorchvision\n")),
        "image": image,
        "compilation": compilation,
    }
    # A trace entry must also support diagnostic rendering on failure.
    result["diff_trace"] = [SimpleNamespace(model_dump=lambda **_: {})]
    failure = _refactor_failure(base_url="test", model="test", source="source", result=result, build_and_push=enabled)
    assert (failure is not None) is expected_failure


@pytest.mark.integration
def test_sample_script_refactors_with_configured_ollama() -> None:
    base_url, model = _configured_ollama()
    build_and_push = _build_and_push_enabled()
    source = _read_sample_fixture(BASELINE_FIXTURE)
    result = _stream_with_progress(graph, {"source_script": source, "build_and_push": build_and_push}, BASELINE_FIXTURE)
    failure = _refactor_failure(
        base_url=base_url,
        model=model,
        source=source,
        result=result,
        build_and_push=build_and_push,
    )
    assert failure is None, failure


@pytest.mark.comprehensive_integration
def test_spacing_variants_refactor_with_configured_ollama() -> None:
    base_url, model = _configured_ollama()
    build_and_push = _build_and_push_enabled()
    failures: list[str] = []

    for fixture_name in ALL_SAMPLE_FIXTURES:
        source = _read_sample_fixture(fixture_name)
        try:
            result = _stream_with_progress(graph, {"source_script": source, "build_and_push": build_and_push}, fixture_name)
        except Exception as error:
            failures.append(f"{fixture_name}: graph invocation raised {error!r}")
            continue
        failure = _refactor_failure(
            base_url=base_url,
            model=model,
            source=source,
            result=result,
            build_and_push=build_and_push,
        )
        if failure is not None:
            failures.append(f"{fixture_name}:\n{failure}")

    assert not failures, "\n\n".join(failures)
