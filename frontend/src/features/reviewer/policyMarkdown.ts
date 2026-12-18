export type PolicySectionBlock =
  | { type: "text"; text: string }
  | { type: "table"; headers: string[]; rows: string[][] };

function cellsFromRow(line: string): string[] | null {
  const trimmed = line.trim();
  if (!trimmed.startsWith("|") || !trimmed.endsWith("|")) return null;
  return trimmed.slice(1, -1).split("|").map((cell) => cell.trim().replaceAll("`", ""));
}

function isSeparatorRow(cells: string[]): boolean {
  return cells.every((cell) => /^:?-{3,}:?$/u.test(cell));
}

export function parsePolicySection(content: string): PolicySectionBlock[] {
  const lines = content.split(/\r?\n/u);
  const blocks: PolicySectionBlock[] = [];
  let textLines: string[] = [];
  let index = 0;

  const flushText = () => {
    if (textLines.some((line) => line.length > 0)) {
      blocks.push({ type: "text", text: textLines.join("\n") });
    }
    textLines = [];
  };

  while (index < lines.length) {
    const currentLine = lines[index];
    if (currentLine === undefined) break;
    const header = cellsFromRow(currentLine);
    const separatorLine = lines[index + 1];
    const separator = separatorLine === undefined ? null : cellsFromRow(separatorLine);
    if (header && separator && header.length > 0 && header.length === separator.length && isSeparatorRow(separator)) {
      const rows: string[][] = [];
      let end = index + 2;
      let malformed = false;
      while (end < lines.length) {
        const rowLine = lines[end];
        if (rowLine === undefined) break;
        const row = cellsFromRow(rowLine);
        if (!row) break;
        if (row.length !== header.length) malformed = true;
        else rows.push(row);
        end += 1;
      }
      if (rows.length > 0 && !malformed) {
        flushText();
        blocks.push({ type: "table", headers: header, rows });
        index = end;
        continue;
      }
      if (malformed) {
        textLines.push(...lines.slice(index, end));
        index = end;
        continue;
      }
    }
    textLines.push(currentLine);
    index += 1;
  }
  flushText();
  return blocks;
}
