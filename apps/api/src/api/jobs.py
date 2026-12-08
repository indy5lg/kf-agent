"""Process-local preparation jobs and graph execution."""

from copy import deepcopy
from threading import Lock
from uuid import uuid4

from fastapi.encoders import jsonable_encoder
from langchain_core.callbacks import BaseCallbackHandler
from indy_agent import refactoring_graph


class JobStore:
    def __init__(self):
        self._lock = Lock()
        self._jobs = {}

    def create(self, user_id, project, build_and_push, upload_pipeline):
        job = {"id": str(uuid4()), "user_id": str(user_id), "project": project,
               "build_and_push": build_and_push, "upload_pipeline": upload_pipeline,
               "status": "queued", "current_node": None, "result": None, "error": None}
        with self._lock:
            self._jobs[job["id"]] = job
        return deepcopy(job)

    def update(self, job_id, **fields):
        with self._lock:
            self._jobs[job_id].update(fields)

    def get(self, user_id, job_id):
        with self._lock:
            job = self._jobs.get(job_id)
            return deepcopy(job) if job and job["user_id"] == str(user_id) else None

    def list(self, user_id):
        with self._lock:
            return deepcopy([j for j in self._jobs.values() if j["user_id"] == str(user_id)])


store = JobStore()


class NodeObserver(BaseCallbackHandler):
    def __init__(self, on_start, on_end, nodes):
        self.on_start = on_start
        self.on_end = on_end
        self.nodes = set(nodes)
        self.active = {}
        self.lock = Lock()

    def on_chain_start(self, serialized, inputs, *, run_id, name=None, metadata=None, **kwargs):
        node = (metadata or {}).get("langgraph_node")
        if node in self.nodes and name == node:
            with self.lock:
                self.active[run_id] = node
            self.on_start(node)

    def on_chain_end(self, outputs, *, run_id, **kwargs):
        with self.lock:
            node = self.active.pop(run_id, None)
        if node:
            self.on_end(node)

    def on_chain_error(self, error, *, run_id, **kwargs):
        self.on_chain_end(None, run_id=run_id)


def classify(state, build_and_push, upload_pipeline):
    status = state.get("status")
    if status != "success":
        return state.get("error") or {"stage": "refactoring", "message": f"Refactoring ended with {status or 'missing status'}.", "details": {}}
    checks = [("manifest", "ready")]
    if build_and_push:
        checks += [("image", "pushed"), ("compilation", "ready")]
    if upload_pipeline:
        checks.append(("upload", "uploaded"))
    for field, expected in checks:
        outcome = state.get(field)
        if not outcome or outcome.get("status") != expected:
            return (outcome or {}).get("error") or {"stage": field, "message": f"{field.capitalize()} did not complete successfully.", "details": {}}
    return None


def run_job(job_id, inputs, job_store=store, graph=None):
    graph = graph or refactoring_graph
    job_store.update(job_id, status="running")
    def start(node):
        job_store.update(job_id, current_node=node)
    def end(node):
        job_store.update(job_id, current_node=None)
    observer = NodeObserver(start, end, graph.nodes)
    try:
        latest = None
        for state in graph.stream(inputs, config={"callbacks": [observer]}, stream_mode="values"):
            latest = state
        result = jsonable_encoder(latest or {})
        error = classify(result, inputs["build_and_push"], inputs["upload_pipeline"])
        job_store.update(job_id, status="failed" if error else "succeeded", current_node=None, result=result, error=error)
    except Exception:
        job_store.update(job_id, status="failed", current_node=None,
                         error={"stage": "worker", "message": "Preparation failed unexpectedly.", "details": {}})
