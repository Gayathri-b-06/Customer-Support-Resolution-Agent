import { readFileSync, readdirSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

type Stylesheet = { path: string; source: string };

const REDUCED_MOTION_EXCEPTIONS: readonly string[] = [];
const MOTION_SELECTORS = [
  ".route-content",
  ".timeline-dot--active::after",
  ".evidence-thumbnail--arriving",
  ".reviewer-decision-banner",
  ".refund-resolution-check--draw path",
];

function closingBrace(source: string, openIndex: number): number {
  let depth = 0;
  for (let index = openIndex; index < source.length; index += 1) {
    if (source[index] === "{") depth += 1;
    if (source[index] === "}") {
      depth -= 1;
      if (depth === 0) return index;
    }
  }
  return -1;
}

function mediaBlocks(source: string, query: string): string[] {
  const blocks: string[] = [];
  const matcher = new RegExp(`@media\\s*\\(${query}\\)\\s*\\{`, "gu");
  for (const match of source.matchAll(matcher)) {
    const openIndex = (match.index ?? 0) + match[0].length - 1;
    const closeIndex = closingBrace(source, openIndex);
    if (closeIndex >= 0) blocks.push(source.slice(openIndex + 1, closeIndex));
  }
  return blocks;
}

function declarations(source: string): Map<string, string> {
  const entries = [...source.matchAll(/([\w-]+)\s*:\s*([^;]+);/gu)].flatMap((match) => {
    const property = match[1];
    const value = match[2];
    return property && value ? [[property, value.trim()] as const] : [];
  });
  return new Map(entries);
}

function hasReducedAnimationNone(block: string, selector: string): boolean {
  return [...block.matchAll(/([^{}]+)\{([^{}]*)\}/gu)].some((rule) =>
    (rule[1] ?? "").includes(selector) && declarations(rule[2] ?? "").get("animation") === "none",
  );
}

function reducedMotionIssues(stylesheets: Stylesheet[]): string[] {
  const allSource = stylesheets.map(({ source }) => source).join("\n");
  const reducedBlocks = stylesheets.flatMap(({ source }) => mediaBlocks(source, "prefers-reduced-motion\\s*:\\s*reduce"));
  const hasGlobalCoverage = reducedBlocks.some((block) => {
    const rules = [...block.matchAll(/([^{}]+)\{([^{}]*)\}/gu)];
    return rules.some((rule) => {
      const selector = (rule[1] ?? "").replace(/\s+/gu, "");
      const values = declarations(rule[2] ?? "");
      const universal = selector.includes("*") && selector.includes("*::before") && selector.includes("*::after");
      return universal
        && /!important/iu.test(values.get("animation-duration") ?? "")
        && /!important/iu.test(values.get("animation-iteration-count") ?? "")
        && /!important/iu.test(values.get("transition-duration") ?? "");
    });
  });
  const issues = hasGlobalCoverage ? [] : ["missing global reduced-motion coverage for animations and transitions"];

  const keyframes = [...allSource.matchAll(/@keyframes\s+([\w-]+)/gu)].flatMap((match) => match[1] ? [match[1]] : []);
  for (const name of keyframes) {
    const referenced = [...allSource.matchAll(/animation(?:-name)?\s*:\s*([^;}]+)/gu)]
      .some((match) => new RegExp(`(?:^|\\s|,)${name}(?:$|\\s|,)`, "u").test(match[1] ?? ""));
    if (!referenced) issues.push(`unreferenced keyframes: ${name}`);
  }

  for (const selector of MOTION_SELECTORS) {
    const hasMotionRule = stylesheets.some(({ source }) =>
      [...source.matchAll(/([^{}]+)\{([^{}]*)\}/gu)].some((rule) =>
        (rule[1] ?? "").includes(selector) && /(?:^|;)\s*(?:animation|transition)(?:-[\w-]+)?\s*:/u.test(rule[2] ?? ""),
      ),
    );
    if (!hasMotionRule) issues.push(`missing motion declaration for ${selector}`);
    const hasReducedOverride = reducedBlocks.some((block) => block.includes(selector) && /animation\s*:\s*none/u.test(block));
    if (!hasReducedOverride) issues.push(`missing explicit reduced-motion override for ${selector}`);
  }

  return issues;
}

function frontendStylesheets(directory: string): Stylesheet[] {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const path = resolve(directory, entry.name);
    if (entry.isDirectory()) return frontendStylesheets(path);
    return entry.isFile() && entry.name.endsWith(".css")
      ? [{ path, source: readFileSync(path, "utf8") }]
      : [];
  });
}

describe("application motion stylesheet coverage", () => {
  it("detects a deliberate animation fixture with no reduced-motion override", () => {
    const fixture = [{ path: "fixture.css", source: ".fixture { animation: fixture-loop 1s infinite; } @keyframes fixture-loop { to { opacity: 0; } }" }];
    expect(reducedMotionIssues(fixture)).toContain("missing global reduced-motion coverage for animations and transitions");
  });

  it("covers every stylesheet motion declaration and keyframes use", () => {
    const stylesheets = frontendStylesheets(resolve(process.cwd(), "src"));
    expect(REDUCED_MOTION_EXCEPTIONS).toEqual([]);
    expect(reducedMotionIssues(stylesheets)).toEqual([]);
  });

  it("keeps dialogs, money, errors, and checklist rows out of the new motion selectors", () => {
    const forbidden = /dialog|money|error|checklist/iu;
    expect(MOTION_SELECTORS.filter((selector) => forbidden.test(selector))).toEqual([]);
    const stylesheets = frontendStylesheets(resolve(process.cwd(), "src"));
    const activeMotionSelectors = stylesheets.flatMap(({ source }) =>
      [...source.matchAll(/([^{}]+)\{([^{}]*)\}/gu)].flatMap((rule) => {
        const values = declarations(rule[2] ?? "");
        const active = ["animation", "transition"].some((property) => {
          const value = values.get(property);
          return value !== undefined && value !== "none";
        });
        return active && rule[1] ? [rule[1]] : [];
      }),
    );
    expect(activeMotionSelectors.filter((selector) => forbidden.test(selector))).toEqual([]);
  });

  it("disables each new effect under reduced motion and removes the sidebar cross-fade", () => {
    const stylesheets = frontendStylesheets(resolve(process.cwd(), "src"));
    const reduced = stylesheets.flatMap(({ source }) => mediaBlocks(source, "prefers-reduced-motion\\s*:\\s*reduce")).join("\n");
    for (const selector of MOTION_SELECTORS) {
      expect(hasReducedAnimationNone(reduced, selector)).toBe(true);
    }
    expect(reduced).toContain(".side-navigation a");
    const appCss = readFileSync(resolve(process.cwd(), "src/app/app.css"), "utf8");
    expect(appCss).toContain(".confirm-dialog *, .confirm-dialog *::before, .confirm-dialog *::after { animation: none; transition: none; }");
  });

  it("shows the success check fully drawn immediately under reduced motion", () => {
    const stylesheets = frontendStylesheets(resolve(process.cwd(), "src"));
    const reduced = stylesheets.flatMap(({ source }) => mediaBlocks(source, "prefers-reduced-motion\\s*:\\s*reduce")).join("\n");
    expect(hasReducedAnimationNone(reduced, ".refund-resolution-check--draw path")).toBe(true);
    expect(reduced).toMatch(/\.refund-resolution-check--draw path\s*\{[^}]*stroke-dashoffset:\s*0/);
  });
});
