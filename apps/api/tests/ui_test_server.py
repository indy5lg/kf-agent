"""Local-only API fixture for the UI-to-API integration test."""
import os
import sys
import time
import uuid
from contextlib import asynccontextmanager

os.environ["SEAWEEDFS_CLIENT"] = "fake"
os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://unused:unused@localhost/unused")
os.environ["API_PUBLIC_BASE_URL"] = f"http://127.0.0.1:{sys.argv[1]}"

from indy_db import User
from api.dependencies import get_current_user
from api.main import app
import api.jobs as jobs
import uvicorn

@asynccontextmanager
async def no_database(_app):
    yield

class FakeGraph:
    nodes = {"propose_edits": object()}
    def stream(self, inputs, config, stream_mode):
        assert stream_mode == "values"
        assert inputs == {"source_script": "print('hello')", "build_and_push": True, "upload_pipeline": True}
        config["callbacks"][0].on_chain_start({}, {}, run_id=uuid.uuid4(), name="propose_edits", metadata={"langgraph_node": "propose_edits"})
        time.sleep(0.5)
        yield {"status": "success", "working_script": inputs["source_script"], "manifest": {"status": "ready"}, "image": {"status": "pushed", "image_ref": "example/model:test"}, "compilation": {"status": "ready"}, "upload": {"status": "uploaded", "pipeline_name": "test-pipeline", "pipeline_id": "test-id"}}

app.router.lifespan_context = no_database
app.dependency_overrides[get_current_user] = lambda: User(id=uuid.UUID(int=1), email="alice@example.com", password="unused")
jobs.refactoring_graph = FakeGraph()
uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]), log_level="warning")
