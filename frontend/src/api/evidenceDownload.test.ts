import { afterEach, describe, expect, it, vi } from "vitest";
import { createEvidenceObjectUrl } from "./evidenceDownload";

describe("evidence object URLs", () => {
  afterEach(() => vi.restoreAllMocks());

  it.each(["image/jpeg", "image/png"])("accepts %s and returns a revocable URL", (type) => {
    const blob = new Blob(["synthetic image"], { type });
    const create = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:temporary-evidence");
    const revoke = vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);

    const objectUrl = createEvidenceObjectUrl(blob);
    URL.revokeObjectURL(objectUrl);

    expect(create).toHaveBeenCalledWith(blob);
    expect(objectUrl).toBe("blob:temporary-evidence");
    expect(revoke).toHaveBeenCalledWith(objectUrl);
  });

  it("rejects a blob with a different content type before creating an URL", () => {
    const create = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:unused");

    expect(() => createEvidenceObjectUrl(new Blob(["not an image"], { type: "text/html" }))).toThrow(TypeError);
    expect(create).not.toHaveBeenCalled();
  });

  it("does not accept or use the customer's filename", () => {
    const file = new File(["synthetic image"], "private-name.png", { type: "image/png" });
    vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:temporary-evidence");

    expect(createEvidenceObjectUrl(file)).toBe("blob:temporary-evidence");
  });
});
