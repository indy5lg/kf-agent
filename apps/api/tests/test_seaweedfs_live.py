"""Upload endpoints against the real SeaweedFS S3 gateway.

Excluded from normal runs. Needs the KSU VPN, the SSH tunnel
(ssh -L 8333:localhost:8333 <user>@<host>) and the SEAWEEDFS_* vars from .env:

    cd apps/api && uv run --env-file ../../.env pytest -m live
"""

import os
import uuid
from urllib.parse import urlparse

import boto3
import pytest
from indy_kf_utils import S3SeaweedfsClient, get_seaweedfs_client
from indy_kf_utils.seaweedfs import object_key

pytestmark = pytest.mark.live

SCRIPT = b"""
from kfp import dsl

@dsl.component
def say_hi() -> str:
    return "hi"

@dsl.pipeline
def my_pipeline():
    say_hi()
"""


@pytest.fixture
def project():
    assert os.environ["SEAWEEDFS_CLIENT"] == "s3", "live tests need SEAWEEDFS_CLIENT=s3"
    project = f"live-{uuid.uuid4().hex[:12]}"
    yield project
    s3 = boto3.client(
        "s3",
        endpoint_url=os.environ["SEAWEEDFS_S3_ENDPOINT"],
        aws_access_key_id=os.environ["SEAWEEDFS_ACCESS_KEY"],
        aws_secret_access_key=os.environ["SEAWEEDFS_SECRET_KEY"],
        region_name="us-east-1",
    )
    s3.delete_object(Bucket=os.environ["SEAWEEDFS_BUCKET"], Key=object_key("alice", project))


def test_upload_flow_stores_the_script_in_seaweedfs_and_starts_a_run(
    authenticated_client, project
):
    assert isinstance(get_seaweedfs_client(), S3SeaweedfsClient)

    upload_url = authenticated_client.post("/uploads", json={"project": project}).json()[
        "upload_url"
    ]
    put = authenticated_client.put(urlparse(upload_url).path, content=SCRIPT)
    assert put.status_code == 200

    assert get_seaweedfs_client().fetch_script("alice", project) == SCRIPT

    run = authenticated_client.post(
        "/runs", json={"project": project, "preset_prompt": "Explain this pipeline"}
    )
    assert run.status_code == 202
    assert "run_id" in run.json()


def test_run_start_without_an_upload_is_rejected(authenticated_client, project):
    response = authenticated_client.post(
        "/runs", json={"project": project, "preset_prompt": "Explain this pipeline"}
    )

    assert response.status_code >= 400
    assert "run_id" not in response.json()
