import { describe, expect, it } from "vitest";

import { parseCurlCommand } from "./curl-parser";

describe("parseCurlCommand", () => {
  it("parses a bare GET", () => {
    expect(parseCurlCommand("curl https://api.example.com/users")).toEqual({
      method: "GET",
      url: "https://api.example.com/users",
      headers: {},
      body: null,
    });
  });

  it("parses -X, -H (repeatable), and JSON -d, inferring POST from -d alone", () => {
    const result = parseCurlCommand(
      `curl -H "Content-Type: application/json" -H "X-Api-Key: abc123" -d '{"name":"x"}' https://api.example.com/users`,
    );
    expect(result.method).toBe("POST");
    expect(result.url).toBe("https://api.example.com/users");
    expect(result.headers).toEqual({ "Content-Type": "application/json", "X-Api-Key": "abc123" });
    expect(result.body).toEqual({ name: "x" });
  });

  it("explicit -X wins over the -d POST inference", () => {
    const result = parseCurlCommand(`curl -X PATCH -d '{"a":1}' https://x.test/y`);
    expect(result.method).toBe("PATCH");
  });

  it("non-JSON body is kept as a raw string, not dropped", () => {
    const result = parseCurlCommand(`curl -d "plain text" https://x.test/y`);
    expect(result.body).toBe("plain text");
  });

  it("-u sets a Basic auth Authorization header", () => {
    const result = parseCurlCommand(`curl -u user:pass https://x.test/y`);
    expect(result.headers.Authorization).toBe(`Basic ${btoa("user:pass")}`);
  });

  it("throws a clear error when no URL is present", () => {
    expect(() => parseCurlCommand("curl -X GET")).toThrow(/no url/i);
  });

  it("unrecognized flags are skipped without corrupting the rest of the parse", () => {
    const result = parseCurlCommand(`curl -s --compressed -X GET https://x.test/y`);
    expect(result.method).toBe("GET");
    expect(result.url).toBe("https://x.test/y");
  });
});
