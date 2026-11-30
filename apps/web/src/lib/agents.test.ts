import { describe, expect, it } from "vitest";
import { confidenceTone, corrColor, daysLeft, directionMeta, pipeline, statusMeta, stanceTone } from "./agents";

describe("agent helpers", () => {
  it("maps statuses, directions and stances", () => {
    expect(statusMeta("running").tone).toBe("profit");
    expect(statusMeta("invalidated").tone).toBe("loss");
    expect(statusMeta("mystery").label).toBe("mystery");
    expect(directionMeta("range").label).toBe("Range-bound");
    expect(directionMeta(undefined).label).toBe("—");
    expect(stanceTone("supports")).toBe("profit");
    expect(stanceTone("contradicts")).toBe("loss");
    expect(stanceTone("neutral")).toBe("secondary");
  });

  it("grades confidence", () => {
    expect(confidenceTone(72)).toBe("profit");
    expect(confidenceTone(45)).toBe("warning");
    expect(confidenceTone(10)).toBe("loss");
    expect(confidenceTone(null)).toBe("default");
  });

  it("derives the pipeline state", () => {
    const validating = pipeline({ status: "validating", research: { a: 1 }, dsl: { kind: "equity" }, validation: {} });
    expect(validating.map((s) => s.state)).toEqual(["done", "done", "done", "active", "todo"]);
    const ready = pipeline({ status: "ready", research: { a: 1 }, dsl: { k: 1 }, validation: { c: 1 } });
    expect(ready[4]?.state).toBe("active");
    const running = pipeline({ status: "running", research: { a: 1 }, dsl: { k: 1 }, validation: { c: 1 }, deployment_id: 7 });
    expect(running.every((s) => s.state === "done")).toBe(true);
    const failed = pipeline({ status: "failed", research: { a: 1 }, dsl: {}, validation: {} });
    expect(failed[2]?.state).toBe("error");
    expect(pipeline({ status: "expired", research: { a: 1 }, dsl: { k: 1 }, validation: { c: 1 }, deployment_id: 3 })[4]?.label).toBe("Term ended");
  });

  it("colours correlations and counts days left", () => {
    expect(corrColor(1)).toContain("--loss");
    expect(corrColor(-0.5)).toContain("--info");
    const now = new Date("2026-11-30T10:00:00Z");
    expect(daysLeft("2026-12-02T09:00:00Z", now)).toBe(2);
    expect(daysLeft("2026-11-01T00:00:00Z", now)).toBe(0);
    expect(daysLeft(null, now)).toBeNull();
  });
});
