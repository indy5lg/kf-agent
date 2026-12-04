"""Publish a prepared build context using the locally configured Docker CLI."""

from __future__ import annotations

import os
import re
import selectors
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Iterator
from uuid import uuid4

from indy_agent.models import BuildContext, ImageOutcome, RefactorError

COMMAND_TIMEOUT = 1800
MAX_OUTPUT_LINE = 4096
_NAME = r"[a-z0-9]+(?:(?:[._]|__|[-]+)[a-z0-9]+)*"
_REPOSITORY = re.compile(rf"(?:docker\.io/)?{_NAME}/{_NAME}(?:/{_NAME})*\Z")


def image_reference(repository: str | None) -> str | None:
    """Return a unique tagged Docker Hub reference, or None for invalid input."""
    if not repository or not _REPOSITORY.fullmatch(repository):
        return None
    first = repository.split("/", 1)[0]
    if "." in first and first != "docker.io":
        return None
    return f"{repository}:run-{uuid4().hex}"


@contextmanager
def build_directory(context: BuildContext) -> Iterator[Path]:
    with TemporaryDirectory(prefix="indy-build-") as directory:
        path = Path(directory)
        for name, contents in {
            "Dockerfile": context.dockerfile,
            "requirements.txt": context.requirements,
            "main.py": context.script,
            ".dockerignore": context.dockerignore,
        }.items():
            (path / name).write_text(contents, encoding="utf-8")
        yield path


class _DigestReader:
    """Retain only matching digests, discarding oversized lines and other text."""

    def __init__(self, tag: str) -> None:
        self.pattern = re.compile(
            rb"^" + re.escape(tag.encode("ascii")) + rb": digest: (sha256:[0-9a-f]{64}) size: [0-9]+\s*$"
        )
        self.buffer = bytearray()
        self.oversized = False
        self.digest: str | None = None
        self.ambiguous = False

    def _line(self) -> None:
        if not self.oversized:
            match = self.pattern.fullmatch(self.buffer)
            if match:
                value = match.group(1).decode("ascii")
                if self.digest is not None and self.digest != value:
                    self.ambiguous = True
                self.digest = value
        self.buffer.clear()
        self.oversized = False

    def feed(self, data: bytes) -> None:
        for byte in data:
            if byte in (10, 13):
                self._line()
            elif not self.oversized:
                if len(self.buffer) >= MAX_OUTPUT_LINE:
                    self.buffer.clear()
                    self.oversized = True
                else:
                    self.buffer.append(byte)

    def finish(self) -> str | None:
        self._line()
        return None if self.ambiguous else self.digest


def _push(reference: str, timeout: float = COMMAND_TIMEOUT) -> tuple[int, str | None]:
    """Drain push output incrementally while enforcing a monotonic deadline."""
    reader = _DigestReader(reference.rsplit(":", 1)[1])
    process = subprocess.Popen(
        ["docker", "push", reference], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
    )
    assert process.stdout is not None
    deadline = time.monotonic() + timeout
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while selector.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(process.args, timeout)
                for key, _ in selector.select(remaining):
                    chunk = os.read(key.fd, 4096)
                    if chunk:
                        reader.feed(chunk)
                    else:
                        selector.unregister(key.fileobj)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired(process.args, timeout)
            code = process.wait(timeout=remaining)
        return code, reader.finish() if code == 0 else None
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        process.stdout.close()


def _failure(status: str, stage: str, reason: str, reference: str | None = None, exit_code: int | None = None) -> ImageOutcome:
    details: dict[str, object] = {"reason": reason}
    if exit_code is not None:
        details["exit_code"] = exit_code
    if stage == "push" and reason == "timeout":
        details["publication_confirmed"] = False
    return ImageOutcome(
        status=status, image_ref=reference,
        error=RefactorError(stage=stage, message=f"Image {stage} failed.", details=details),
    )


def publish_image(context: BuildContext) -> ImageOutcome:
    reference = image_reference(os.getenv("IMAGE_REPOSITORY"))
    if reference is None:
        return _failure("configuration_failed", "configuration", "invalid_or_missing_repository")
    try:
        with build_directory(context) as directory:
            try:
                build = subprocess.run(
                    ["docker", "build", "-t", reference, str(directory)],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    timeout=COMMAND_TIMEOUT, check=False,
                )
            except FileNotFoundError:
                return _failure("build_failed", "build", "docker_not_found", reference)
            except subprocess.TimeoutExpired:
                return _failure("build_failed", "build", "timeout", reference)
            except OSError:
                return _failure("build_failed", "build", "start_failed", reference)
            if build.returncode:
                return _failure("build_failed", "build", "nonzero_exit", reference, build.returncode)
            try:
                code, digest = _push(reference)
            except FileNotFoundError:
                return _failure("push_failed", "push", "docker_not_found", reference)
            except subprocess.TimeoutExpired:
                return _failure("push_failed", "push", "timeout", reference)
            except OSError:
                return _failure("push_failed", "push", "start_failed", reference)
            if code:
                return _failure("push_failed", "push", "nonzero_exit", reference, code)
            return ImageOutcome(status="pushed", image_ref=reference, digest=digest)
    except OSError:
        return _failure("build_failed", "build", "context_error", reference)
