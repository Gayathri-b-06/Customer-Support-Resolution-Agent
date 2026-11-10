import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const outputDirectory = fileURLToPath(new URL("./dist/", import.meta.url));
const forbiddenFragments = ["P1F4_COMPONENT_GALLERY_MARKER", "/dev/components"];

function outputFiles(directory) {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const path = join(directory, entry.name);
    return entry.isDirectory() ? outputFiles(path) : [path];
  });
}

const files = outputFiles(outputDirectory);
const leaks = files.flatMap((path) => {
  const content = readFileSync(path, "utf8");
  return forbiddenFragments.filter((fragment) => content.includes(fragment)).map((fragment) => `${path}: ${fragment}`);
});

if (leaks.length > 0) {
  throw new Error(`Development gallery leaked into the production output:\n${leaks.join("\n")}`);
}

process.stdout.write("Production bundle check passed: no development gallery code or route found.\n");
