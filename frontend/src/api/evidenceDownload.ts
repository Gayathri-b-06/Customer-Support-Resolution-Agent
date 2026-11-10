/**
 * Returns a temporary browser URL for an approved image. The caller owns cleanup:
 * const url = createEvidenceObjectUrl(blob); try { show(url); } finally { URL.revokeObjectURL(url); }
 */
export function createEvidenceObjectUrl(blob: Blob): string {
  if (blob.type !== "image/jpeg" && blob.type !== "image/png") {
    throw new TypeError("Evidence downloads must be JPEG or PNG images.");
  }
  return URL.createObjectURL(blob);
}
