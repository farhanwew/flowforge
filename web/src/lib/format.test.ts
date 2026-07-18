import { describe, expect, it } from "vitest";

import { formatCountdown, formatElapsed, formatTimeAgo } from "./format";

describe("formatCountdown", () => {
  it("returns '--' for zero or negative", () => {
    expect(formatCountdown(0)).toBe("--");
    expect(formatCountdown(-5)).toBe("--");
  });

  it("formats seconds under a minute", () => {
    expect(formatCountdown(45)).toBe("in 45s");
  });

  it("formats minutes and hours and days", () => {
    expect(formatCountdown(120)).toBe("in 2 min");
    expect(formatCountdown(7200)).toBe("in 2h");
    expect(formatCountdown(172800)).toBe("in 2d");
  });
});

describe("formatElapsed", () => {
  it("returns 'never' for null", () => {
    expect(formatElapsed(null)).toBe("never");
  });

  it("formats seconds/minutes/hours/days", () => {
    expect(formatElapsed(5)).toBe("5s ago");
    expect(formatElapsed(120)).toBe("2 min ago");
    expect(formatElapsed(7200)).toBe("2h ago");
    expect(formatElapsed(172800)).toBe("2d ago");
  });
});

describe("formatTimeAgo", () => {
  it("returns 'never' for null/undefined", () => {
    expect(formatTimeAgo(null)).toBe("never");
    expect(formatTimeAgo(undefined)).toBe("never");
  });

  it("formats a recent timestamp in seconds", () => {
    const iso = new Date(Date.now() - 5000).toISOString();
    expect(formatTimeAgo(iso)).toBe("5s ago");
  });

  it("formats minutes/hours/days ago", () => {
    expect(formatTimeAgo(new Date(Date.now() - 2 * 60_000).toISOString())).toBe("2 min ago");
    expect(formatTimeAgo(new Date(Date.now() - 2 * 3_600_000).toISOString())).toBe("2h ago");
    expect(formatTimeAgo(new Date(Date.now() - 2 * 86_400_000).toISOString())).toBe("2d ago");
  });
});
