import { expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import ChatPage from "./page";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/lib/api", () => ({
  ApiError: class extends Error {},
  getCurrentUser: vi.fn().mockResolvedValue({ id: "1", email: "alice@example.com" }),
  logout: vi.fn(), requestUploadUrl: vi.fn(), uploadFile: vi.fn(),
}));

it("shows the existing header and upload controls", async () => {
  render(<ChatPage />);
  expect(await screen.findByRole("banner")).toHaveTextContent("alice");
  expect(screen.getByRole("button", { name: "Upload script" })).toBeDisabled();
});
