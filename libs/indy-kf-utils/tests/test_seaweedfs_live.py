"""Round trip against the real SeaweedFS S3 gateway.

Excluded from normal runs. Needs the KSU VPN, the SSH tunnel
(ssh -L 8333:localhost:8333 <user>@<host>) and the SEAWEEDFS_* vars from .env:

    cd libs/indy-kf-utils && uv run --env-file ../../.env pytest -m live
"""

import os
import uuid

import boto3
import pytest

from indy_kf_utils.seaweedfs import (
    S3SeaweedfsClient,
    ScriptNotUploaded,
    get_seaweedfs_client,
    object_key,
)

pytestmark = [pytest.mark.live, pytest.mark.skipif(os.getenv("RUN_SEAWEEDFS_LIVE") != "1", reason="live SeaweedFS test is opt-in")]

USERNAME = "kubie-live-test"


@pytest.fixture
def client():
    assert os.environ["SEAWEEDFS_CLIENT"] == "s3", "live tests need SEAWEEDFS_CLIENT=s3"
    get_seaweedfs_client.cache_clear()
    client = get_seaweedfs_client()
    assert isinstance(client, S3SeaweedfsClient)
    return client


@pytest.fixture
def project():
    project = f"live-{uuid.uuid4().hex[:12]}"
    yield project
    s3 = boto3.client(
        "s3",
        endpoint_url=os.environ["SEAWEEDFS_S3_ENDPOINT"],
        aws_access_key_id=os.environ["SEAWEEDFS_ACCESS_KEY"],
        aws_secret_access_key=os.environ["SEAWEEDFS_SECRET_KEY"],
        region_name="us-east-1",
    )
    s3.delete_object(Bucket=os.environ["SEAWEEDFS_BUCKET"], Key=object_key(USERNAME, project))


def test_uploaded_script_can_be_fetched_back(client, project):
    script = f"# live round trip {project}\nprint('hello from kubie-bridge')\n".encode()

    client.upload(USERNAME, project, script)

    assert client.fetch_script(USERNAME, project) == script


def test_fetching_a_script_that_was_never_uploaded_raises(client, project):
    with pytest.raises(ScriptNotUploaded):
        client.fetch_script(USERNAME, project)
