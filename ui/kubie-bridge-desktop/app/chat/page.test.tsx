import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import ChatPage from "./page";
import * as api from "@/lib/api";
import type { RunStatus } from "@/lib/api";

vi.mock("next/navigation", () => { const router = { push: vi.fn() }; return { useRouter: () => router }; });
vi.mock("@/lib/api", () => ({
  ApiError: class ApiError extends Error { constructor(public status: number, message: string) { super(message); } },
  getCurrentUser: vi.fn(), logout: vi.fn(), requestUploadUrl: vi.fn(), uploadFile: vi.fn(), startRun: vi.fn(), listRuns: vi.fn(), getRunStatus: vi.fn(),
}));
const job: RunStatus = {id: "12345678", project: "proj1", status: "running", current_node: "repair_proposal", build_and_push: false, upload_pipeline: false, result: null, error: null};
beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.getCurrentUser).mockResolvedValue({id: "1", email: "alice@example.com"});
  vi.mocked(api.requestUploadUrl).mockResolvedValue({upload_url: "http://localhost:8000/uploads/proj1"});
  vi.mocked(api.uploadFile).mockResolvedValue(undefined);
  vi.mocked(api.listRuns).mockResolvedValue([]);
  vi.mocked(api.startRun).mockResolvedValue(job);
  vi.mocked(api.getRunStatus).mockResolvedValue(job);
});
async function prepare() {
  const user = userEvent.setup(); render(<ChatPage />);
  await user.type(await screen.findByLabelText("Project"), "proj1");
  await user.upload(screen.getByLabelText("Attach file"), new File(["print(1)"], "train.py"));
  return user;
}
describe("script preparation", () => {
  it("requires upload and sends the selected options", async () => {
    const user = await prepare();
    expect(screen.getByRole("button", {name: "Prepare pipeline"})).toBeDisabled();
    expect(screen.getByLabelText("Upload pipeline definition")).toBeDisabled();
    await user.click(screen.getByRole("button", {name: "Upload script"}));
    await screen.findByText("Script uploaded successfully.");
    await user.click(screen.getByLabelText("Build and push image"));
    await user.click(screen.getByLabelText("Upload pipeline definition"));
    await user.click(screen.getByRole("button", {name: "Prepare pipeline"}));
    await waitFor(() => expect(api.startRun).toHaveBeenCalledWith("proj1", true, true));
    expect(await screen.findByText("Refining changes")).toBeInTheDocument();
    await user.click(screen.getByLabelText("Build and push image"));
    expect(screen.getByLabelText("Upload pipeline definition")).not.toBeChecked();
    await user.type(screen.getByLabelText("Project"), "x");
    expect(screen.getByRole("button", {name: "Prepare pipeline"})).toBeDisabled();
  });
  it("reports upload errors without success", async () => {
    vi.mocked(api.uploadFile).mockRejectedValue(new api.ApiError(500, "Storage unavailable"));
    const user = await prepare(); await user.click(screen.getByRole("button", {name: "Upload script"}));
    expect(await screen.findByRole("alert")).toHaveTextContent("Storage unavailable");
  });
  it("reopens history and shows the selected job", async () => {
    vi.mocked(api.listRuns).mockResolvedValue([job]);
    const user = await prepare();
    await user.click(await screen.findByRole("button", {name: /proj1 — running/}));
    expect(await screen.findByText("Refining changes")).toBeInTheDocument();
  });
});

it("shows an error when job creation fails", async () => {
  vi.mocked(api.startRun).mockRejectedValue(new api.ApiError(503, "Storage offline"));
  const user = await prepare();
  await user.click(screen.getByRole("button", {name: "Upload script"}));
  await screen.findByText("Script uploaded successfully.");
  await user.click(screen.getByRole("button", {name: "Prepare pipeline"}));
  expect(await screen.findByRole("alert")).toHaveTextContent("Storage offline");
});

it("reports unavailable history and offers retry", async () => {
  vi.mocked(api.listRuns).mockRejectedValue(new Error("offline"));
  await prepare();
  expect(await screen.findByText(/Could not load job history/)).toBeInTheDocument();
  expect(screen.getByRole("button", {name: "Retry history"})).toBeInTheDocument();
});

it("invalidates the upload when a different file is selected", async () => {
  const user = await prepare();
  await user.click(screen.getByRole("button", {name: "Upload script"}));
  await screen.findByText("Script uploaded successfully.");
  await user.upload(screen.getByLabelText("Attach file"), new File(["other"], "other.py"));
  expect(screen.getByRole("button", {name: "Prepare pipeline"})).toBeDisabled();
});

it("disables repeated preparation requests while one is pending", async () => {
  let finish!: (value: RunStatus) => void;
  vi.mocked(api.startRun).mockImplementation(() => new Promise(resolve => {finish = resolve;}));
  const user = await prepare();
  await user.click(screen.getByRole("button", {name: "Upload script"}));
  await screen.findByText("Script uploaded successfully.");
  await user.click(screen.getByRole("button", {name: "Prepare pipeline"}));
  expect(screen.getByRole("button", {name: "Starting..."})).toBeDisabled();
  finish(job);
  await waitFor(() => expect(api.startRun).toHaveBeenCalledTimes(1));
});

it.each([[false, false], [true, false], [true, true]])("starts a job with build=%s upload=%s", async (build, upload) => {
  const user = await prepare();
  await user.click(screen.getByRole("button", {name: "Upload script"}));
  await screen.findByText("Script uploaded successfully.");
  if (build) await user.click(screen.getByLabelText("Build and push image"));
  if (upload) await user.click(screen.getByLabelText("Upload pipeline definition"));
  await user.click(screen.getByRole("button", {name: "Prepare pipeline"}));
  expect(api.startRun).toHaveBeenCalledWith("proj1", build, upload);
});

it("shows a safe fallback for an unfamiliar current node", async () => {
  vi.mocked(api.listRuns).mockResolvedValue([job]);
  vi.mocked(api.getRunStatus).mockResolvedValue({...job, current_node: "new_node"});
  const user = await prepare();
  await user.click(await screen.findByRole("button", {name: /proj1 — running/}));
  expect(await screen.findByText("Working: new_node")).toBeInTheDocument();
});

it("reopens a completed job from history", async () => {
  const complete: RunStatus = {...job, id: "completed", project: "previous", status: "succeeded", current_node: null, result: {manifest: {status: "ready"}}};
  vi.mocked(api.listRuns).mockResolvedValue([job, complete]);
  vi.mocked(api.getRunStatus).mockResolvedValue(complete);
  const user = await prepare();
  await user.click(await screen.findByRole("button", {name: /previous — succeeded/}));
  expect(await screen.findByText("Preparation succeeded")).toBeInTheDocument();
});

it("refreshes history with the latest job status", async () => {
  vi.mocked(api.listRuns).mockResolvedValueOnce([job]).mockResolvedValue([{...job, status: "succeeded"}]);
  await prepare();
  expect(await screen.findByRole("button", {name: /proj1 — running/})).toBeInTheDocument();
  expect(await screen.findByRole("button", {name: /proj1 — succeeded/}, {timeout: 7000})).toBeInTheDocument();
}, 10000);
