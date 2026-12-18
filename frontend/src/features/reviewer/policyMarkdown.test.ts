import { describe, expect, it } from "vitest";
import { parsePolicySection } from "./policyMarkdown";

describe("parsePolicySection", () => {
  it("parses a strict pipe table and strips inline backticks", () => {
    expect(parsePolicySection("| `Rule` | Value |\n| --- | --- |\n| `return_window_days` | 7 |\n"))
      .toEqual([{ type: "table", headers: ["Rule", "Value"], rows: [["return_window_days", "7"]] }]);
  });

  it("keeps ragged pipe rows as plain text", () => {
    const malformed = "| Name | Value |\n| --- | --- |\n| return_window_days | 7 | extra |";
    expect(parsePolicySection(malformed)).toEqual([{ type: "text", text: malformed }]);
  });

  it("returns script-looking table cells as text", () => {
    const result = parsePolicySection("| Name | Value |\n| --- | --- |\n| Note | <script>alert(1)</script> |");
    expect(result).toEqual([{ type: "table", headers: ["Name", "Value"], rows: [["Note", "<script>alert(1)</script>"]] }]);
  });
});
