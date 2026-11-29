export function formatEvidenceSize(sizeBytes: number): string {
  if (!Number.isFinite(sizeBytes) || !Number.isInteger(sizeBytes) || sizeBytes < 0) {
    return "Size unavailable";
  }

  const kilobytes = sizeBytes / 1024;
  if (kilobytes < 1024) {
    const displayed = Number(kilobytes.toFixed(1));
    return displayed === 0 && sizeBytes > 0 ? "<0.1 KB" : `${displayed} KB`;
  }

  return `${Number((kilobytes / 1024).toFixed(1))} MB`;
}
