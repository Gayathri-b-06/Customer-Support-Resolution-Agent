import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

type ColorTokens = Map<string, string>;

function colorTokens(): ColorTokens {
  const source = readFileSync(resolve(process.cwd(), "src/styles/tokens.css"), "utf8");
  return new Map([...source.matchAll(/(--[\w-]+)\s*:\s*([^;]+);/gu)]
    .flatMap((match) => match[1] && match[2] ? [[match[1], match[2].trim()] as const] : []));
}

function resolveColor(tokens: ColorTokens, token: string): string {
  let color = tokens.get(token);
  while (color?.startsWith("var(")) color = tokens.get(color.slice(4, -1).trim());
  if (!color || !/^#[\da-f]{6}$/iu.test(color)) throw new Error(`Expected a six-digit color token for ${token}`);
  return color;
}

function contrastRatio(tokens: ColorTokens, foreground: string, background: string): number {
  const luminance = (token: string) => {
    const color = resolveColor(tokens, token).slice(1);
    const channels = [0, 2, 4].map((offset) => parseInt(color.slice(offset, offset + 2), 16) / 255);
    const linear = channels.map((channel) =>
      channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4,
    );
    return 0.2126 * (linear[0] ?? 0) + 0.7152 * (linear[1] ?? 0) + 0.0722 * (linear[2] ?? 0);
  };
  const values = [luminance(foreground), luminance(background)].sort((left, right) => right - left);
  return ((values[0] ?? 0) + 0.05) / ((values[1] ?? 0) + 0.05);
}

const bodyPairs = [
  ...["--color-text", "--color-text-secondary", "--color-text-muted"].flatMap((foreground) =>
    ["--color-bg", "--color-surface", "--color-header-bg", "--color-sidebar-bg", "--color-primary-100", "--color-primary-50"]
      .map((background) => [foreground, background] as const)),
  ["--color-text", "--color-nav-active"],
  ["--color-text-secondary", "--color-nav-active"],
  ["--color-text-on-nav-active", "--color-nav-active"],
  ["--color-status-success-text", "--color-status-success-bg"],
  ["--color-status-info-text", "--color-status-info-bg"],
  ["--color-status-warning-text", "--color-status-warning-bg"],
  ["--color-status-danger-text", "--color-status-danger-bg"],
  ["--color-status-neutral-text", "--color-status-neutral-bg"],
  ["--color-status-plum-text", "--color-status-plum-bg"],
  ["--color-on-primary", "--color-primary-600"],
  ["--color-on-primary", "--color-primary-700"],
  ["--color-on-primary", "--color-primary-500"],
] as const;

describe("approved design-token contrast targets", () => {
  const tokens = colorTokens();

  it.each(bodyPairs)("keeps %s on %s at 4.5:1 for body text and chips", (foreground, background) => {
    expect(contrastRatio(tokens, foreground, background)).toBeGreaterThanOrEqual(4.5);
  });

  it.each([
    ["--color-text", "--color-bg"],
    ["--color-text", "--color-surface"],
  ] as const)("keeps large %s on %s above the 3:1 threshold", (foreground, background) => {
    expect(contrastRatio(tokens, foreground, background)).toBeGreaterThanOrEqual(3);
  });

  it("does not use muted text on the active navigation background", () => {
    expect(tokens.get("--color-text-on-nav-active")).toBe("var(--color-text-secondary)");
    expect(contrastRatio(tokens, "--color-text-muted", "--color-nav-active")).toBeLessThan(4.5);
  });

  it("keeps the disabled navigation label readable against the sidebar", () => {
    const styles = readFileSync(resolve(process.cwd(), "src/app/app.css"), "utf8");
    expect(styles).toMatch(/\.side-navigation \.disabled-nav\s*\{[^}]*color:\s*var\(--color-text-muted\)/u);
    expect(contrastRatio(tokens, "--color-text-muted", "--color-sidebar-bg")).toBeGreaterThanOrEqual(4.5);
  });
});
