"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { ApiError, getCurrentUser, logout, requestUploadUrl, uploadFile, type User } from "@/lib/api";
import { FileDropZone } from "@/components/FileDropZone";
import { UploadHeader } from "@/components/UploadHeader";

export default function ChatPage() {
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);
  const [project, setProject] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [uploaded, setUploaded] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getCurrentUser().then(setUser).catch((err) => {
      if (err instanceof ApiError && err.status === 401) router.push("/login");
    });
  }, [router]);

  async function handleUpload() {
    if (!file || !project || uploading) return;
    setError(null);
    setUploaded(false);
    setUploading(true);
    try {
      const { upload_url } = await requestUploadUrl(project);
      await uploadFile(upload_url, file);
      setUploaded(true);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Upload failed. Please try again.");
    } finally {
      setUploading(false);
    }
  }

  async function handleLogout() {
    try {
      await logout();
      router.push("/login");
    } catch {
      setError("Could not log out. Please try again.");
    }
  }

  if (!user) return null;
  return (
    <div className="flex flex-1 flex-col bg-zinc-50 dark:bg-black">
      <UploadHeader username={user.email.split("@")[0]} onLogout={handleLogout} />
      <main className="flex flex-1 items-start justify-center px-4 py-10">
        <div className="flex w-full max-w-2xl flex-col gap-6 rounded-2xl border border-black/[.08] bg-white p-6 sm:p-8 dark:bg-zinc-950">
          <div>
            <h1 className="text-2xl font-semibold">Upload a training script</h1>
            <p className="mt-1 text-sm text-zinc-600">Upload a Python script for your project. Reusing a project name replaces its script.</p>
            <p className="mt-1 text-sm text-zinc-600">Pipeline preparation is not yet available.</p>
          </div>
          <label className="flex flex-col gap-1 text-sm font-medium">
            Project
            <input className="rounded-xl border p-3" value={project} onChange={(e) => { setProject(e.target.value); setUploaded(false); }} placeholder="e.g. mnist-classifier" />
          </label>
          <FileDropZone file={file} onFileChange={(next) => { setFile(next); setUploaded(false); }} disabled={uploading} />
          <button type="button" className="rounded-xl border px-4 py-3 disabled:opacity-40" disabled={!project || !file || uploading} onClick={handleUpload}>
            {uploading ? "Uploading..." : "Upload script"}
          </button>
          {uploaded && <p role="status">Script uploaded successfully.</p>}
          {error && <p role="alert">{error}</p>}
        </div>
      </main>
    </div>
  );
}
