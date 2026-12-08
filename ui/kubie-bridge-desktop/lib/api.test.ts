import { afterEach, expect, it, vi } from "vitest";
import { uploadFile } from "./api";

afterEach(() => vi.unstubAllGlobals());

it("includes session credentials in the upload PUT", async () => {
  const fetchMock = vi.fn().mockResolvedValue({ ok: true });
  vi.stubGlobal("fetch", fetchMock);
  const file = new File(["data"], "train.py");
  await uploadFile("http://localhost:8000/uploads/project", file);
  expect(fetchMock).toHaveBeenCalledWith("http://localhost:8000/uploads/project", {
    method: "PUT", body: file, credentials: "include",
  });
});

it.each([[false, false], [true, false], [true, true]])("sends preparation flags %s %s with credentials", async (build, upload) => {
  const fetchMock = vi.fn().mockResolvedValue({ok: true, json: async () => ({id: "job"})});
  vi.stubGlobal("fetch", fetchMock);
  const { startRun } = await import("./api");
  await startRun("project", build, upload);
  expect(fetchMock).toHaveBeenCalledWith(expect.stringMatching(/\/runs$/), expect.objectContaining({
    method: "POST", credentials: "include", body: JSON.stringify({project: "project", build_and_push: build, upload_pipeline: upload}),
  }));
});

it("uses the history and status routes and exposes API errors", async () => {
  const fetchMock = vi.fn().mockResolvedValueOnce({ok: true, json: async () => []})
    .mockResolvedValueOnce({ok: false, status: 404, statusText: "Not Found", json: async () => ({detail: "Job not found."})});
  vi.stubGlobal("fetch", fetchMock);
  const { listRuns, getRunStatus } = await import("./api");
  await listRuns();
  await expect(getRunStatus("a/b")).rejects.toThrow("Job not found.");
  expect(fetchMock.mock.calls[0][0]).toMatch(/\/runs$/);
  expect(fetchMock.mock.calls[1][0]).toMatch(/\/runs\/a%2Fb\/status$/);
});
