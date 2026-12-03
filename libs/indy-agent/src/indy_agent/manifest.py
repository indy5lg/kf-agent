"""Create a build context without invoking Docker or writing files."""

from indy_agent.models import BuildContext, DependencyAnalysis, ManifestOutcome, RefactorError

PYTHON_IMAGE = "python:3.12.12-slim-bookworm"
UV_IMAGE = "ghcr.io/astral-sh/uv:0.13.9"

DOCKERFILE = f'''FROM {PYTHON_IMAGE} AS builder
COPY --from={UV_IMAGE} /uv /uvx /bin/
WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN uv venv /opt/venv && uv pip install --python /opt/venv/bin/python -r /app/requirements.txt

FROM {PYTHON_IMAGE} AS runtime
WORKDIR /app
ENV VIRTUAL_ENV=/opt/venv
ENV PATH="/opt/venv/bin:$PATH"
COPY --from=builder /opt/venv /opt/venv
COPY main.py /app/main.py
ENTRYPOINT ["python", "/app/main.py"]
'''

DOCKERIGNORE = ".venv\n__pycache__\n.git\n.env\n"


def generate_manifest(script: str, analysis: DependencyAnalysis) -> ManifestOutcome:
    if analysis.unresolved_modules:
        return ManifestOutcome(
            status="blocked",
            error=RefactorError(
                stage="create_build_manifest",
                message="Cannot generate a build context with unresolved imports.",
                details={"unresolved_modules": analysis.unresolved_modules},
            ),
        )
    return ManifestOutcome(
        status="ready",
        context=BuildContext(
            dockerfile=DOCKERFILE,
            requirements=analysis.requirements_text,
            script=script,
            dockerignore=DOCKERIGNORE,
        ),
    )
