import { ESLint } from "eslint";
import react from "eslint-plugin-react";
import { readdirSync, readFileSync } from "node:fs";
import { relative, resolve } from "node:path";
import { describe, expect, it } from "vitest";

const sourceRoot = resolve(process.cwd(), "src");
const hexColorPattern = /#(?:[\da-fA-F]{3}|[\da-fA-F]{4}|[\da-fA-F]{6}|[\da-fA-F]{8})\b/g;

function rawHexMatches(source: string): string[] {
  return source.match(hexColorPattern) ?? [];
}

function sourceFiles(directory: string): string[] {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const entryPath = resolve(directory, entry.name);
    if (entry.isDirectory()) {
      return sourceFiles(entryPath);
    }
    return [entryPath];
  });
}

describe("source style guardrails", () => {
  it("keeps raw hex colors in styles/tokens.css only", () => {
    const violations = sourceFiles(sourceRoot)
      .filter((filePath) => relative(sourceRoot, filePath).replaceAll("\\", "/") !== "styles/tokens.css")
      .flatMap((filePath) => {
        const matches = rawHexMatches(readFileSync(filePath, "utf8"));
        return matches.map((match) => `${relative(sourceRoot, filePath)}: ${match}`);
      });

    expect(violations).toEqual([]);
  });

  it("detects a raw hex color in a non-token source sample", () => {
    const fakeColor = ["#", "a1", "b2", "c3"].join("");

    expect(rawHexMatches(`.sample { color: ${fakeColor}; }`)).toEqual([fakeColor]);
  });

  it("react/no-danger reports unsafe HTML insertion", async () => {
    const eslint = new ESLint({
      overrideConfigFile: true,
      overrideConfig: [{
        files: ["**/*.tsx"],
        languageOptions: { parserOptions: { ecmaFeatures: { jsx: true } } },
        plugins: { react },
        rules: { "react/no-danger": "error" },
      }],
    });
    const results = await eslint.lintText(
      'export const Unsafe = () => <div dangerouslySetInnerHTML={{ __html: "untrusted" }} />;',
      { filePath: "src/app/NoDangerProbe.tsx" },
    );
    const ruleIds = results.flatMap((result) =>
      result.messages.map((message) => message.ruleId),
    );

    expect(ruleIds).toContain("react/no-danger");
  }, 30000);

  it("project ESLint config enables react/no-danger as an error", async () => {
    const eslint = new ESLint();
    const config = await eslint.calculateConfigForFile("src/app/probe.tsx");

    expect([2, "error"]).toContain(config?.rules["react/no-danger"]?.[0]);
  });
});
