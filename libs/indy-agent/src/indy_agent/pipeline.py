"""Compile the fixed MNIST prototype pipeline from an artifact contract."""

import inspect
import keyword
import tempfile
from pathlib import Path

from kfp import compiler, dsl

from indy_agent.models import Artifact, ArtifactDirection, ArtifactKind, CompilationOutcome, RefactorError


@dsl.component(base_image="bitnami/pytorch")
def get_mnist_dataset(dataset: dsl.Output[dsl.Dataset]):
    import ssl
    import torchvision.datasets as datasets

    ssl._create_default_https_context = ssl._create_unverified_context
    datasets.MNIST(root=dataset.path, train=True, download=True)


def validate_contract(image_ref: str, artifacts: list[Artifact]) -> None:
    if not isinstance(image_ref, str) or not image_ref.strip():
        raise ValueError("A published image reference is required.")
    inputs = [a for a in artifacts if a.direction == ArtifactDirection.INPUT and a.kind == ArtifactKind.DATASET]
    outputs = [a for a in artifacts if a.direction == ArtifactDirection.OUTPUT and a.kind == ArtifactKind.MODEL]
    if not inputs or len(outputs) != 1 or len(inputs) + len(outputs) != len(artifacts):
        raise ValueError("Expected one or more dataset inputs and exactly one model output; other artifacts are unsupported.")
    names = [a.name for a in artifacts]
    if any(not n.isidentifier() or keyword.iskeyword(n) for n in names):
        raise ValueError("Artifact names must be valid non-keyword Python identifiers.")
    normalized = [n.lower().replace("_", "-") for n in names]
    if len(set(normalized)) != len(normalized):
        raise ValueError("Artifact names collide after KFP normalization.")
    if len({a.cli_argument for a in artifacts}) != len(artifacts):
        raise ValueError("Artifact CLI flags must be unique.")


def make_training_component(image_ref: str, artifacts: list[Artifact]):
    def train_model(*paths):
        args = []
        for artifact, path in zip(artifacts, paths):
            args.extend([artifact.cli_argument, path.path])
        return dsl.ContainerSpec(image=image_ref, args=args)

    train_model.__signature__ = inspect.Signature([
        inspect.Parameter(
            artifact.name,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            annotation=(dsl.Input[dsl.Dataset] if artifact.direction == ArtifactDirection.INPUT else dsl.Output[dsl.Model]),
        )
        for artifact in artifacts
    ])
    return dsl.container_component(train_model)


def compile_pipeline(image_ref: str, artifacts: list[Artifact]) -> CompilationOutcome:
    try:
        validate_contract(image_ref, artifacts)
        training_component = make_training_component(image_ref, artifacts)
        inputs = [a for a in artifacts if a.direction == ArtifactDirection.INPUT]

        @dsl.pipeline(name="mnist-training-pipeline")
        def pipeline():
            dataset = get_mnist_dataset()
            training_component(**{a.name: dataset.outputs["dataset"] for a in inputs})

        with tempfile.TemporaryDirectory(prefix="indy-kfp-") as directory:
            path = Path(directory) / "pipeline.yaml"
            compiler.Compiler().compile(pipeline, package_path=str(path))
            result = path.read_text(encoding="utf-8")
        return CompilationOutcome(status="ready", yaml=result)
    except Exception as error:
        return CompilationOutcome(
            status="failed",
            error=RefactorError(stage="compile_pipeline", message="Pipeline compilation failed.", details={"reason": str(error)}),
        )
