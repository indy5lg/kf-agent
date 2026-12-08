"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { ApiError, getCurrentUser, listRuns, logout, requestUploadUrl, startRun, uploadFile, type RunStatus, type User } from "@/lib/api";
import { useRunPolling } from "@/lib/useRunPolling";
import { RunOutcome, isTerminalStatus } from "@/components/RunOutcome";
import { FileDropZone } from "@/components/FileDropZone";
import { UploadHeader } from "@/components/UploadHeader";

const nodeLabels: Record<string, string> = {
  initialize_working_script: "Initializing script", propose_edits: "Analyzing script",
  repair_proposal: "Refining changes", apply_edits: "Applying changes", validate_result: "Validating changes",
  extract_dependencies: "Extracting dependencies", create_build_manifest: "Creating build manifest",
  publish_build_manifest: "Building and pushing image", compile_kfp_pipeline: "Compiling pipeline",
  upload_kfp_pipeline: "Uploading pipeline",
};

export default function ChatPage() {
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);
  const [project, setProject] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [uploaded, setUploaded] = useState(false);
  const [starting, setStarting] = useState(false);
  const [build, setBuild] = useState(false);
  const [uploadPipeline, setUploadPipeline] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [history, setHistory] = useState<RunStatus[]>([]);
  const [historyError, setHistoryError] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const { status, pollingFailed, retry } = useRunPolling(selectedId);

  const refreshHistory = useCallback(async () => {
    try { setHistory(await listRuns()); setHistoryError(false); }
    catch { setHistoryError(true); }
  }, []);
  useEffect(() => {
    getCurrentUser().then(current => { setUser(current); void refreshHistory(); }).catch((err) => {
      if (err instanceof ApiError && err.status === 401) router.push("/login");
    });
  }, [router, refreshHistory]);
  useEffect(() => {
    if (!user) return;
    const timer = setInterval(() => { void refreshHistory(); }, 5000);
    return () => clearInterval(timer);
  }, [user, refreshHistory]);

  async function handleUpload() {
    if (!file || !project || uploading) return;
    setError(null); setUploaded(false); setUploading(true);
    try {
      const { upload_url } = await requestUploadUrl(project);
      await uploadFile(upload_url, file);
      setUploaded(true);
    } catch (err) { setError(err instanceof Error ? err.message : "Upload failed. Please try again."); }
    finally { setUploading(false); }
  }
  async function handlePrepare() {
    if (!uploaded || starting) return;
    setStarting(true); setError(null);
    try {
      const job = await startRun(project, build, uploadPipeline);
      setSelectedId(job.id);
      await refreshHistory();
    } catch (err) { setError(err instanceof Error ? err.message : "Could not start preparation."); }
    finally { setStarting(false); }
  }
  async function handleLogout() {
    try { await logout(); router.push("/login"); }
    catch { setError("Could not log out. Please try again."); }
  }
  if (!user) return null;
  return <div className="flex flex-1 flex-col bg-zinc-50 dark:bg-black">
    <UploadHeader username={user.email.split("@")[0]} onLogout={handleLogout} />
    <main className="flex flex-1 items-start justify-center px-4 py-10">
      <div className="flex w-full max-w-2xl flex-col gap-6 rounded-2xl border border-black/[.08] bg-white p-6 sm:p-8 dark:bg-zinc-950">
        <div><h1 className="text-2xl font-semibold">Prepare a training pipeline</h1>
          <p className="mt-1 text-sm text-zinc-600">Upload a Python script for your project. Reusing a project name replaces its script.</p></div>
        <label className="flex flex-col gap-1 text-sm font-medium">Project
          <input className="rounded-xl border p-3" value={project} disabled={uploading} onChange={e => { setProject(e.target.value); setUploaded(false); }} placeholder="e.g. mnist-classifier" />
        </label>
        <FileDropZone file={file} onFileChange={next => { setFile(next); setUploaded(false); }} disabled={uploading} />
        <button type="button" className="rounded-xl border px-4 py-3 disabled:opacity-40" disabled={!project || !file || uploading} onClick={handleUpload}>{uploading ? "Uploading..." : "Upload script"}</button>
        {uploaded && <p role="status">Script uploaded successfully.</p>}
        <fieldset className="space-y-2 rounded-xl border p-4"><legend className="px-1 font-medium">Preparation options</legend>
          <label className="flex items-center gap-2"><input type="checkbox" checked={build} onChange={e => { setBuild(e.target.checked); if (!e.target.checked) setUploadPipeline(false); }} />Build and push image</label>
          <label className="flex items-center gap-2"><input type="checkbox" checked={uploadPipeline} disabled={!build} onChange={e => setUploadPipeline(e.target.checked)} />Upload pipeline definition</label>
          <p className="text-sm text-zinc-600">Uploading a definition does not start a pipeline run.</p>
        </fieldset>
        <button type="button" className="rounded-xl bg-blue-700 px-4 py-3 text-white disabled:opacity-40" disabled={!uploaded || starting} onClick={handlePrepare}>{starting ? "Starting..." : "Prepare pipeline"}</button>
        {error && <p role="alert">{error}</p>}
        <section aria-label="Preparation history" className="space-y-2"><h2 className="font-semibold">Preparation history</h2>
          {historyError ? <p role="alert">Could not load job history. <button onClick={() => void refreshHistory()} className="underline">Retry history</button></p> : history.length === 0 ? <p>No preparation jobs yet.</p> :
            <ul className="space-y-1">{history.map(job => <li key={job.id}><button type="button" onClick={() => setSelectedId(job.id)} className="text-left underline">{job.project} — {job.status} ({job.id.slice(0, 8)})</button></li>)}</ul>}
        </section>
        {selectedId && <section aria-label="Preparation progress" className="space-y-2"><h2 className="font-semibold">Preparation progress</h2>
          {pollingFailed && <p role="alert">Could not retrieve progress. <button className="underline" onClick={retry}>Retry progress</button></p>}
          {status ? <><p>Job status: {status.status}</p>{status.current_node && !isTerminalStatus(status) && <p>{nodeLabels[status.current_node] ?? `Working: ${status.current_node}`}</p>}{isTerminalStatus(status) && <RunOutcome status={status} />}</> : !pollingFailed && <p>Loading job...</p>}
        </section>}
      </div>
    </main>
  </div>;
}
