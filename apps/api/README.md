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
