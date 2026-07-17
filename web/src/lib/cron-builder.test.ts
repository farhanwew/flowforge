import { describe, expect, it } from "vitest";

import { cronToPreset, presetToCron, type CronPreset } from "./cron-builder";

describe("presetToCron", () => {
  it("compiles hourly (every N minutes)", () => {
    expect(presetToCron({ kind: "hourly", everyMinutes: 15 })).toBe("*/15 * * * *");
  });

  it("compiles daily", () => {
    expect(presetToCron({ kind: "daily", hour: 9, minute: 30 })).toBe("30 9 * * *");
  });

  it("compiles weekly with sorted days", () => {
    expect(presetToCron({ kind: "weekly", hour: 8, minute: 0, days: [5, 1, 3] })).toBe(
      "0 8 * * 1,3,5",
    );
  });

  it("compiles weekly with no days selected as a no-op wildcard (never fires alone)", () => {
    expect(presetToCron({ kind: "weekly", hour: 8, minute: 0, days: [] })).toBe("0 8 * * *");
  });
});

describe("cronToPreset", () => {
  it("round-trips hourly", () => {
    expect(cronToPreset("*/15 * * * *")).toEqual({ kind: "hourly", everyMinutes: 15 });
  });

  it("round-trips daily", () => {
    expect(cronToPreset("30 9 * * *")).toEqual({ kind: "daily", hour: 9, minute: 30 });
  });

  it("round-trips weekly", () => {
    expect(cronToPreset("0 8 * * 1,3,5")).toEqual({
      kind: "weekly",
      hour: 8,
      minute: 0,
      days: [1, 3, 5],
    });
  });

  it("returns null for a hand-written expression it can't represent", () => {
    expect(cronToPreset("0 0 1 * *")).toBeNull(); // day-of-month, not supported by any preset
    expect(cronToPreset("*/5 9-17 * * *")).toBeNull(); // hour range
    expect(cronToPreset("not a cron")).toBeNull();
  });

  it("round-trips through presetToCron for every preset kind", () => {
    const presets: CronPreset[] = [
      { kind: "hourly", everyMinutes: 5 },
      { kind: "daily", hour: 23, minute: 59 },
      { kind: "weekly", hour: 0, minute: 0, days: [0, 6] },
    ];
    for (const preset of presets) {
      expect(cronToPreset(presetToCron(preset))).toEqual(preset);
    }
  });
});
