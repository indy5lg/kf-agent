import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import ChatPage from "./page";
import * as api from "@/lib/api";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/lib/api", () => ({
  ApiError: class ApiError extends Error { constructor(public status: number, message: string) { super(message); } },
  getCurrentUser: vi.fn(), logout: vi.fn(), requestUploadUrl: vi.fn(), uploadFile: vi.fn(), startRun: vi.fn(),
}));

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.getCurrentUser).mockResolvedValue({ id: "1", email: "alice@example.com" });
  vi.mocked(api.requestUploadUrl).mockResolvedValue({ upload_url: "http://localhost:8000/uploads/proj1" });
  vi.mocked(api.uploadFile).mockResolvedValue(undefined);
});

async function prepare() {
  const user = userEvent.setup();
  render(<ChatPage />);
  await user.type(await screen.findByLabelText("Project"), "proj1");
  await user.upload(screen.getByLabelText("Attach file"), new File(["print(1)"], "train.py"));
  return user;
}

describe("script upload", () => {
  it("uploads without starting a run", async () => {
    const user = await prepare();
    expect(screen.getByText("Pipeline preparation is not yet available.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Upload script" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Script uploaded successfully");
    expect(api.requestUploadUrl).toHaveBeenCalledWith("proj1");
    expect(api.uploadFile).toHaveBeenCalledOnce();
    expect(api.startRun).not.toHaveBeenCalled();
  });
  it("reports upload errors without success", async () => {
    vi.mocked(api.uploadFile).mockRejectedValue(new api.ApiError(500, "Storage unavailable"));
    const user = await prepare();
    await user.click(screen.getByRole("button", { name: "Upload script" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Storage unavailable");
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });
});
