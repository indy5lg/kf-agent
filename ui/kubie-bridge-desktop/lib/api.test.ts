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
