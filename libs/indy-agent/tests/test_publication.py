import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from indy_agent.manifest import generate_manifest
from indy_agent.dependencies import analyze_dependencies
from indy_agent.models import ImageOutcome, RefactorError
from indy_agent.publication import MAX_OUTPUT_LINE, _DigestReader, _push, build_directory, image_reference, publish_image


@pytest.fixture
def context():
    return generate_manifest("print('hello')\n", analyze_dependencies("print('hello')\n")).context


def test_image_outcome_contract() -> None:
    assert ImageOutcome(status="pushed", image_ref="a/b:tag").model_dump()["digest"] is None
    with pytest.raises(ValidationError):
        ImageOutcome(status="pushed")
    for status in ("configuration_failed", "build_failed", "push_failed"):
        with pytest.raises(ValidationError):
            ImageOutcome(status=status)
        assert ImageOutcome(status=status, image_ref=None if status == "configuration_failed" else "a/b:tag", error=RefactorError(stage="test", message="failed")).error


@pytest.mark.parametrize("value", [None, "", "name", "UPPER/repo", "org/repo:tag", "org/repo@sha256:123", "other.io/org/repo", "org/repo;evil", " org/repo"])
def test_invalid_repository(value) -> None:
    assert image_reference(value) is None


def test_unique_references() -> None:
    first = image_reference("docker.io/org/repo")
    assert first.startswith("docker.io/org/repo:run-")
    assert first != image_reference("docker.io/org/repo")


def test_context_materialization_and_cleanup(context) -> None:
    with build_directory(context) as path:
        assert {entry.name for entry in path.iterdir()} == {"Dockerfile", "requirements.txt", "main.py", ".dockerignore"}
        assert (path / "main.py").read_text() == context.script
        assert (path / "Dockerfile").read_text() == context.dockerfile
        assert (path / "requirements.txt").read_text() == context.requirements
        assert (path / ".dockerignore").read_text() == context.dockerignore
    assert not path.exists()
    with pytest.raises(RuntimeError):
        with build_directory(context) as path:
            raise RuntimeError("failure")
    assert not path.exists()


def test_digest_reader_bounds_and_ambiguity() -> None:
    digest = "sha256:" + "a" * 64
    reader = _DigestReader("run-one")
    reader.feed(b"x" * (MAX_OUTPUT_LINE * 2))
    assert len(reader.buffer) <= MAX_OUTPUT_LINE
    reader.feed(f"\nrun-one: digest: {digest} size: 17\n".encode())
    assert reader.finish() == digest
    reader = _DigestReader("run-one")
    reader.feed(f"run-one: digest: {digest} size: 17\nrun-one: digest: sha256:{'b' * 64} size: 17\n".encode())
    assert reader.finish() is None
    reader = _DigestReader("run-one")
    reader.feed(b"other: digest: sha256:bad size: 17\n")
    assert reader.finish() is None


def test_push_stream_success_and_failure(monkeypatch) -> None:
    real_popen = subprocess.Popen
    digest = "sha256:" + "a" * 64
    def launch(command, **kwargs):
        return real_popen([sys.executable, "-c", f"print('run-test: digest: {digest} size: 12')"], **kwargs)
    monkeypatch.setattr("indy_agent.publication.subprocess.Popen", launch)
    assert _push("org/repo:run-test", timeout=5) == (0, digest)

    def fail(command, **kwargs):
        return real_popen([sys.executable, "-c", f"print('run-test: digest: {digest} size: 12'); raise SystemExit(2)"], **kwargs)
    monkeypatch.setattr("indy_agent.publication.subprocess.Popen", fail)
    assert _push("org/repo:run-test", timeout=5) == (2, None)


def test_push_silent_process_times_out(monkeypatch) -> None:
    real_popen = subprocess.Popen
    monkeypatch.setattr("indy_agent.publication.subprocess.Popen", lambda command, **kwargs: real_popen([sys.executable, "-c", "import time; time.sleep(5)"], **kwargs))
    with pytest.raises(subprocess.TimeoutExpired):
        _push("org/repo:run-test", timeout=0.1)


def test_publish_order_and_safe_failure_details(context, monkeypatch) -> None:
    monkeypatch.setenv("IMAGE_REPOSITORY", "org/repo")
    calls = []
    def build(command, **kwargs):
        calls.append(command)
        assert kwargs["stdout"] == subprocess.DEVNULL
        assert Path(command[-1], "main.py").read_text() == context.script
        return subprocess.CompletedProcess(command, 0)
    def push(reference):
        calls.append(["docker", "push", reference])
        return 0, "sha256:" + "a" * 64
    monkeypatch.setattr("indy_agent.publication.subprocess.run", build)
    monkeypatch.setattr("indy_agent.publication._push", push)
    result = publish_image(context)
    assert result.status == "pushed"
    assert calls[0][:3] == ["docker", "build", "-t"]
    assert calls[1] == ["docker", "push", result.image_ref]
    assert not Path(calls[0][-1]).exists()
    monkeypatch.setattr("indy_agent.publication._push", lambda _: (1, "SECRET"))
    result = publish_image(context)
    assert result.status == "push_failed" and result.digest is None
    assert "SECRET" not in str(result)


def test_missing_config_and_build_failure_never_push(context, monkeypatch) -> None:
    monkeypatch.delenv("IMAGE_REPOSITORY", raising=False)
    monkeypatch.setattr("indy_agent.publication.subprocess.run", lambda *a, **k: pytest.fail("unexpected Docker call"))
    assert publish_image(context).status == "configuration_failed"
    monkeypatch.setenv("IMAGE_REPOSITORY", "org/repo")
    monkeypatch.setattr("indy_agent.publication.subprocess.run", lambda *a, **k: subprocess.CompletedProcess(a[0], 1))
    monkeypatch.setattr("indy_agent.publication._push", lambda *a: pytest.fail("unexpected push"))
    result = publish_image(context)
    assert result.status == "build_failed" and result.error.details["exit_code"] == 1


@pytest.mark.parametrize("stage,exception,expected", [("build", FileNotFoundError(), "docker_not_found"), ("build", subprocess.TimeoutExpired("docker", 1), "timeout"), ("push", subprocess.TimeoutExpired("docker", 1), "timeout"), ("push", OSError(), "start_failed")])
def test_command_failures(context, monkeypatch, stage, exception, expected) -> None:
    monkeypatch.setenv("IMAGE_REPOSITORY", "org/repo")
    def fail(*args, **kwargs):
        raise exception
    monkeypatch.setattr("indy_agent.publication.subprocess.run", fail if stage == "build" else lambda *a, **k: subprocess.CompletedProcess(a[0], 0))
    monkeypatch.setattr("indy_agent.publication._push", fail)
    result = publish_image(context)
    assert result.status == f"{stage}_failed"
    assert result.error.details["reason"] == expected
    if stage == "push" and expected == "timeout":
        assert result.error.details["publication_confirmed"] is False
