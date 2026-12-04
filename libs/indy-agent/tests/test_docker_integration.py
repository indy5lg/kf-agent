"""Explicitly opted-in publication test; creates a remote Docker Hub tag."""

import os

import pytest

from indy_agent.dependencies import analyze_dependencies
from indy_agent.manifest import generate_manifest
from indy_agent.publication import publish_image


@pytest.mark.integration
def test_publish_to_configured_test_repository(monkeypatch: pytest.MonkeyPatch) -> None:
    if os.getenv("RUN_DOCKER_INTEGRATION") != "1":
        pytest.skip("set RUN_DOCKER_INTEGRATION=1 to create a Docker Hub test image")
    repository = os.getenv("TEST_IMAGE_REPOSITORY")
    if not repository:
        pytest.skip("set TEST_IMAGE_REPOSITORY to an explicitly chosen test repository")
    monkeypatch.setenv("IMAGE_REPOSITORY", repository)
    source = "print('indy docker integration')\n"
    context = generate_manifest(source, analyze_dependencies(source)).context
    assert context is not None
    result = publish_image(context)
    assert result.status == "pushed", result
    assert result.image_ref.startswith(repository + ":run-")
    print(f"Pushed image: {result.image_ref}")
    print(f"Registry digest: {result.digest or 'unavailable'}")
