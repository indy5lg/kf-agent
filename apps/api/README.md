# Script storage

The API defaults to `SEAWEEDFS_CLIENT=fake` for local tests. For the real
SeaweedFS S3 gateway configure the API environment (for example in the root
`.env`) with `SEAWEEDFS_CLIENT=s3`, `SEAWEEDFS_S3_ENDPOINT`,
`SEAWEEDFS_ACCESS_KEY`, `SEAWEEDFS_SECRET_KEY`, and `SEAWEEDFS_BUCKET`.
Set `API_PUBLIC_BASE_URL` to the API URL accessible by the browser. Uploading
another script to the same project replaces the stored script.

From the repository root, run the API with:

```bash
uv run --project apps/api --env-file .env uvicorn api.main:app --app-dir apps/api/src
```

The opt-in live test writes an object with a unique test project name and then
deletes that object. It does not start the agent or Kubeflow:

```bash
RUN_SEAWEEDFS_LIVE=1 uv run --project apps/api --env-file .env pytest apps/api/tests/test_seaweedfs_live.py
```

## Pipeline preparation API

With a signed-in session and a previously uploaded project script, start a job:

```http
POST /runs
Content-Type: application/json

{"project":"my-project","build_and_push":false,"upload_pipeline":false}
```

Both flags default to false. Set `build_and_push` to true to publish the image and compile the pipeline. Set both flags to true to also upload the pipeline definition to Kubeflow; this does not start a pipeline run. Upload without build and push is rejected.

The response includes a job `id`. Poll `GET /runs/{id}/status` for `status`, `current_node`, `result`, and `error`; `GET /runs` lists the signed-in user's jobs. The active node is reported when known, and result contains the final graph state. Jobs and their history are held in memory: run one API process, and expect jobs to disappear on restart. The existing web interface only supports upload until the next UI integration.
