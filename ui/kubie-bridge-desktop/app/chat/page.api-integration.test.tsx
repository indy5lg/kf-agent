import { afterAll, beforeAll, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { spawn, type ChildProcess } from "node:child_process";
import { createServer } from "node:net";
import path from "node:path";

vi.mock("next/navigation", () => { const router = { push: vi.fn() }; return { useRouter: () => router }; });
let server: ChildProcess;
let origin: string;
const nativeFetch = globalThis.fetch;

beforeAll(async () => {
  const port = await new Promise<number>((resolve, reject) => {
    const socket = createServer();
    socket.on("error", reject);
    socket.listen(0, "127.0.0.1", () => {
      const address = socket.address();
      if (!address || typeof address === "string") return reject(new Error("No test port"));
      socket.close(() => resolve(address.port));
    });
  });
  origin = `http://127.0.0.1:${port}`;
  process.env.NEXT_PUBLIC_API_BASE_URL = origin;
  const root = path.resolve(process.cwd(), "../..");
  server = spawn("uv", ["run", "--project", "apps/api", "python", "apps/api/tests/ui_test_server.py", String(port)], {cwd: root, env: {...process.env, UV_CACHE_DIR: "/tmp/indy-uv-cache", PYTHONPATH: path.join(root, "apps/api/src")}, stdio: "pipe"});
  let ready = false;
  for (let i = 0; i < 100; i++) {
    try { if ((await nativeFetch(`${origin}/openapi.json`)).ok) { ready = true; break; } } catch { /* wait for startup */ }
    await new Promise(resolve => setTimeout(resolve, 100));
  }
  if (!ready) throw new Error("Test API did not start");
  vi.stubGlobal("fetch", async (url: string, options: RequestInit = {}) => {
    if (options.body instanceof File) {
      const data = await new Promise<ArrayBuffer>((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result as ArrayBuffer);
        reader.onerror = () => reject(reader.error);
        reader.readAsArrayBuffer(options.body as File);
      });
      options = {...options, body: new Uint8Array(data)};
    }
    return nativeFetch(url, options);
  });
}, 20000);

afterAll(() => { vi.unstubAllGlobals(); server?.kill(); });

it("uploads, starts and polls preparation through the actual API routes", async () => {
  const {default: ChatPage} = await import("./page");
  const user = userEvent.setup();
  render(<ChatPage />);
  await user.type(await screen.findByLabelText("Project"), "integration-test");
  await user.upload(screen.getByLabelText("Attach file"), new File(["print('hello')"], "train.py"));
  await user.click(screen.getByRole("button", {name: "Upload script"}));
  await screen.findByText("Script uploaded successfully.");
  await user.click(screen.getByLabelText("Build and push image"));
  await user.click(screen.getByLabelText("Upload pipeline definition"));
  await user.click(screen.getByRole("button", {name: "Prepare pipeline"}));
  expect(await screen.findByText("Analyzing script")).toBeInTheDocument();
  expect(await screen.findByText("Pipeline name: test-pipeline", {}, {timeout: 7000})).toBeInTheDocument();
  expect(screen.getByText("Pipeline ID: test-id")).toBeInTheDocument();
}, 15000);
