import { it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { RunOutcome } from "./RunOutcome";
import type { RunStatus } from "@/lib/api";

const base: RunStatus = {id: "1", project: "p", status: "succeeded", current_node: null, build_and_push: true, upload_pipeline: true, error: null, result: null};
it("shows available pipeline results and expandable script", () => {
  render(<RunOutcome status={{...base, result: {working_script: "print(1)", manifest: {status: "ready"}, image: {image_ref: "repo:tag"}, compilation: {status: "ready"}, upload: {pipeline_name: "mnist", pipeline_id: "123"}}}} />);
  expect(screen.getByText("Pipeline name: mnist")).toBeInTheDocument();
  expect(screen.getByText("Pipeline ID: 123")).toBeInTheDocument();
  expect(screen.getByText("Image: repo:tag")).toBeInTheDocument();
  expect(screen.getByText("print(1)")).toBeInTheDocument();
});
it("shows structured failures even with partial results", () => {
  render(<RunOutcome status={{...base, status: "failed", error: {stage: "upload", message: "Upload failed"}, result: {manifest: {status: "ready"}}}} />);
  expect(screen.getByText("upload: Upload failed")).toBeInTheDocument();
  expect(screen.getByText("Build manifest: ready")).toBeInTheDocument();
});

it.each([
  {manifest: {status: "ready"}},
  {manifest: {status: "ready"}, image: {image_ref: "repo:tag"}, compilation: {status: "ready"}},
  {manifest: {status: "ready"}, image: {image_ref: "repo:tag"}, compilation: {status: "ready"}, upload: {pipeline_name: "test", pipeline_id: "123"}},
])("shows success with the available outcomes", result => {
  render(<RunOutcome status={{...base, result}} />);
  expect(screen.getByText("Preparation succeeded")).toBeInTheDocument();
  expect(screen.getByText("Build manifest: ready")).toBeInTheDocument();
});
