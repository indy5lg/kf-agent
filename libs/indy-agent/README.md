# indy-agent

Standalone LangGraph workflow for converting hardcoded ML-script artifact paths into
an inspectable argparse contract for later Kubeflow Pipelines work.

## Setup

From the repository root, install the uv-managed workspace environment:

```bash
uv sync
```

Copy `.env.example` to `.env` inside this directory and configure an Ollama endpoint
when it is not available at `http://localhost:11434`:

```dotenv
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=gemma4:e4b
```

LangSmith is optional. The graph runs without LangSmith credentials; add the normal
LangSmith environment variables only when tracing is desired.

## Run tests

```bash
uv run --project libs/indy-agent pytest libs/indy-agent/tests
```

The quick baseline Ollama smoke test is skipped unless explicitly requested. It
also skips if the configured endpoint or model is unavailable:

```bash
RUN_OLLAMA_INTEGRATION=1 uv run --project libs/indy-agent pytest libs/indy-agent/tests -m integration -s
```

To test the baseline script plus both whitespace-only spacing variants, run the
separate comprehensive check:

```bash
RUN_OLLAMA_INTEGRATION=1 uv run --project libs/indy-agent pytest libs/indy-agent/tests -m comprehensive_integration -s
```

The `-s` option displays the fixture name and each completed graph node as the
test runs, including repeated repair nodes. Progress is reported when a node
finishes, so long model calls or Docker operations have no intermediate output.

Both Ollama tests default to a dry run through manifest generation. To also build
and push an image for each tested script, set `BUILD_AND_PUSH=True`, configure
`IMAGE_REPOSITORY` and Docker credentials, and load the agent's `.env` file:

```bash
RUN_OLLAMA_INTEGRATION=1 BUILD_AND_PUSH=True \
  uv run --project libs/indy-agent --env-file libs/indy-agent/.env \
  pytest libs/indy-agent/tests/test_ollama_integration.py -m integration -v -s
```

For all three variants, replace `integration` with `comprehensive_integration`.
This creates one new Docker Hub tag per successful run (up to three for the
comprehensive test); tags and local images are not deleted. Set
`BUILD_AND_PUSH=False` or omit it to stop after manifest generation. Only `True`
and `False` are accepted, case-insensitively. These tests verify publication,
and KFP pipeline compilation, not model training or a KFP pipeline run.

### Upload a compiled pipeline

Pipeline upload is optional. Set `KFP_HOST`, `KFP_NAMESPACE`, and `KFP_TOKEN` in
`libs/indy-agent/.env`, and start the server with the environment explicitly loaded:

```bash
uv run --project libs/indy-agent --env-file libs/indy-agent/.env \
  langgraph dev --config libs/indy-agent/langgraph.json
```

Include `"build_and_push": true` and `"upload_pipeline": true` in the graph
input. After successful compilation the graph creates a newly named pipeline in
the configured namespace. The `upload` outcome reports its name and ID, or a
concise failure reason. Inspect the pipeline in Kubeflow and start a run there
when ready; this workflow does not create runs or select experiments. If creation
is unconfirmed, check for the returned pipeline name before trying again. There
are no automatic retries. Keep the token private; use HTTPS outside a trusted
test network.

An opt-in live upload test compiles and uploads a small pipeline without running
it. It creates a persistent pipeline in Kubeflow and does not delete it:

```bash
RUN_KFP_UPLOAD_INTEGRATION=1 uv run --project libs/indy-agent \
  --env-file libs/indy-agent/.env pytest -q libs/indy-agent/tests/test_kfp_upload_integration.py
```

After a successful image push, the graph compiles a KFP pipeline and returns a
separate `compilation` outcome containing YAML when ready, or an error when
compilation fails. Dry runs and failed publication leave this outcome empty.
The fixed MNIST prototype connects its one dataset output to every dataset input
in the script's artifact contract. This is a prototype assumption, not general
dataset matching; the supported contract is one or more dataset inputs and
exactly one model output. Other kinds and counts fail clearly. General artifact
wiring and metrics are deferred. Compilation does not submit a pipeline or prove
that its image, dataset transfer, or training works on the cluster.

The project pins `kfp==2.17.3`; the current lockfile resolves
`kfp-pipeline-spec` and `kfp-server-api` to 2.18.3. Compatibility with the
2.17.1 backend and execution on the cluster have not yet been verified.

## Run the local agent server

```bash
uv run --project libs/indy-agent langgraph dev --config libs/indy-agent/langgraph.json
```

### Compare Ollama requests from Studio and pytest

For local debugging, set `OLLAMA_DEBUG_CAPTURE_DIR` before starting the server
or running pytest. Each model call writes a JSON file containing the complete
prompt, structured-output schema, Ollama request options, and parsed proposal.
The captured script may contain sensitive code, so use a local directory that
is not committed to Git.

```bash
OLLAMA_DEBUG_CAPTURE_DIR=/tmp/indy-agent-ollama-captures \
OLLAMA_DEBUG_CAPTURE_LABEL=studio \
uv run --project libs/indy-agent langgraph dev --config libs/indy-agent/langgraph.json
```

In another terminal, run the integration test with a different label:

```bash
RUN_OLLAMA_INTEGRATION=1 \
OLLAMA_DEBUG_CAPTURE_DIR=/tmp/indy-agent-ollama-captures \
OLLAMA_DEBUG_CAPTURE_LABEL=pytest \
uv run --project libs/indy-agent pytest libs/indy-agent/tests -m integration -v
```

Compare the resulting `ollama-request-*.json` files. The `ollama_request`
object is the complete request assembled by LangChain immediately before the
Ollama client sends it.

The published graph is `script_refactoring`. Invoke it with raw Python source:

```json
{
  "source_script": "import torch\\n..."
}
```

The result includes a terminal `status`, structured errors when applicable, and
the latest in-memory `working_script`. Only `status: success` marks that script
as usable. `diff` always compares the immutable source with the latest working
script; `diff_trace` records the bounded initial proposal and optional repair
patch outcomes. Its `proposal` contains the complete artifact contract at
`proposal.artifacts`, using `dataset`, `model`, `metrics`, or `artifact`; there
are no top-level `artifacts` or `changes` result fields.

Successful results also include `dependency_analysis`, generated
deterministically from the final `working_script`. Its `requirements` list and
`requirements_text` provide sorted, unpinned requirements content for a later
container build; `unresolved_modules` identifies non-standard imports that are
not in the agent's explicit import-to-PyPI mapping. The first version does not
infer dynamic imports, versions, extras, package indexes, CUDA variants, or
local project packages.

After dependency analysis, `manifest` reports `ready` with a `context` containing
`dockerfile`, `requirements`, `script`, and `dockerignore` strings for the files
`Dockerfile`, `requirements.txt`, `main.py`, and `.dockerignore`, respectively.
The Dockerfile uses Python 3.12 slim and uv in a builder stage; the final image
runs the script directly. The context is in memory: the agent does not write it,
build an image, or push to a registry. If imports are unresolved, `manifest` is
`blocked`, its context is null, and its error lists the unresolved modules; the
refactoring status and dependency analysis remain available. A ready manifest
does not guarantee a successful build or execution: packages are unpinned and
GPU, system dependencies, local modules, and private indexes are not inferred.

Image publication is opt-in: include `"build_and_push": true` in the graph input
to build and push a ready manifest. An omitted or false flag leaves the workflow
in dry-run mode with no Docker calls or temporary build directory. Set
`IMAGE_REPOSITORY=your-dockerhub-username/indy-training` in `libs/indy-agent/.env`
for the server; specify a namespace/repository without a tag or digest. The agent
generates a unique tag and returns an `image` outcome separately from `status` and
`manifest`. A successful outcome contains the tagged reference and, when available,
the registry digest. Failures identify the stage and reason without raw Docker logs.

The agent server must have access to the Docker CLI, its daemon, and Docker's
existing login credentials. A push creates a remote image tag and may leave a
local image; temporary build files are removed. A push timeout does not confirm
whether the remote image exists. Kubernetes needs separate pull access, especially
for private repositories. Image publication runs the generated Dockerfile with
daemon privileges and is intended for trusted deployments.

For pytest, explicitly load the environment if needed:

```bash
uv run --project libs/indy-agent --env-file libs/indy-agent/.env pytest libs/indy-agent/tests
```

The Docker Hub integration test runs separately from Ollama and creates a new
remote image tag (it does not delete it). Explicitly choose a test repository:

```bash
RUN_DOCKER_INTEGRATION=1 TEST_IMAGE_REPOSITORY=your-dockerhub-username/indy-test \
  uv run --project libs/indy-agent pytest libs/indy-agent/tests/test_docker_integration.py -v
```

When deterministic proposal, edit, syntax, or artifact-contract validation
fails, the graph may request up to three repair proposals. The repair receives the
original source as reference, the current working script as its only edit
target, the current artifact contract, and the structured failure. Ollama
service failures and `no_artifacts_found` are terminal and are not retried.
