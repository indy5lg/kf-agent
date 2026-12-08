import type { RunStatus } from "@/lib/api";

function object(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : {};
}

export function RunOutcome({ status }: { status: RunStatus }) {
  const result = object(status.result);
  const manifest = object(result.manifest);
  const image = object(result.image);
  const compilation = object(result.compilation);
  const upload = object(result.upload);
  return <section aria-label="Preparation outcome" className="rounded-xl border p-4 space-y-2">
    <h3 className="font-semibold">{status.status === "succeeded" ? "Preparation succeeded" : "Preparation failed"}</h3>
    {status.error && <p role="alert">{status.error.stage}: {status.error.message}</p>}
    {typeof manifest.status === "string" && <p>Build manifest: {manifest.status}</p>}
    {typeof image.image_ref === "string" && <p>Image: {image.image_ref}</p>}
    {typeof compilation.status === "string" && <p>Pipeline compilation: {compilation.status}</p>}
    {typeof upload.pipeline_name === "string" && <p>Pipeline name: {upload.pipeline_name}</p>}
    {typeof upload.pipeline_id === "string" && <p>Pipeline ID: {upload.pipeline_id}</p>}
    {typeof result.working_script === "string" && <details><summary>Refactored script</summary><pre className="overflow-auto whitespace-pre-wrap text-xs">{result.working_script}</pre></details>}
    {status.result && <details><summary>Full preparation details</summary><pre className="overflow-auto whitespace-pre-wrap text-xs">{JSON.stringify(status.result, null, 2)}</pre></details>}
  </section>;
}

export function isTerminalStatus(status: RunStatus): boolean {
  return status.status === "succeeded" || status.status === "failed";
}
