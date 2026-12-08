import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { act, renderHook } from "@testing-library/react";
import { useRunPolling } from "./useRunPolling";
import * as api from "./api";
import type { RunStatus } from "./api";
vi.mock("./api", () => ({getRunStatus: vi.fn()}));
const job = (id: string, status: RunStatus["status"]): RunStatus => ({id, project: "p", status, current_node: "repair_proposal", build_and_push: false, upload_pipeline: false, result: null, error: null});
beforeEach(() => { vi.useFakeTimers(); vi.clearAllMocks(); });
afterEach(() => { vi.useRealTimers(); });
describe("useRunPolling", () => {
  it("polls immediately and stops at terminal status", async () => {
    vi.mocked(api.getRunStatus).mockResolvedValueOnce(job("1", "running")).mockResolvedValueOnce(job("1", "succeeded"));
    const {result} = renderHook(() => useRunPolling("1"));
    await act(async () => {});
    expect(result.current.status?.current_node).toBe("repair_proposal");
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(result.current.status?.status).toBe("succeeded");
    await act(async () => { await vi.advanceTimersByTimeAsync(4000); });
    expect(api.getRunStatus).toHaveBeenCalledTimes(2);
  });
  it("reports network failure and retries", async () => {
    vi.mocked(api.getRunStatus).mockRejectedValueOnce(Error("offline")).mockResolvedValueOnce(job("1", "running"));
    const {result} = renderHook(() => useRunPolling("1"));
    await act(async () => {});
    expect(result.current.pollingFailed).toBe(true);
    await act(async () => { result.current.retry(); });
    expect(result.current.status?.status).toBe("running");
    expect(result.current.pollingFailed).toBe(false);
  });
  it("ignores late responses from a previously selected job", async () => {
    let resolveOld!: (value: RunStatus) => void;
    vi.mocked(api.getRunStatus).mockImplementation(id => id === "old" ? new Promise(resolve => {resolveOld = resolve;}) : Promise.resolve(job("new", "running")));
    const {result, rerender} = renderHook(({id}) => useRunPolling(id), {initialProps: {id: "old"}});
    rerender({id: "new"});
    await act(async () => {});
    await act(async () => {resolveOld(job("old", "succeeded"));});
    expect(result.current.status?.id).toBe("new");
  });
});
