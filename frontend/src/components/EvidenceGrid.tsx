import { useEffect, useState } from "react";
import type { EvidenceListItem } from "../api/generated";
import { createEvidenceObjectUrl } from "../api/evidenceDownload";
import { DateText } from "./DateText";
import { Dialog } from "./Dialog";
import { formatEvidenceSize } from "./evidenceFormat";

type Preview = { id: string; name: string; url: string };
export function EvidenceGrid({ items, ticketId, onDownload, newlyUploaded }: {
  items: EvidenceListItem[];
  ticketId: string;
  onDownload: (item: EvidenceListItem) => Promise<Blob>;
  newlyUploaded?: { evidenceId: string; fileName: string; url: string } | null;
}) {
  const [preview, setPreview] = useState<Preview | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview.url); }, [preview]);

  async function openPreview(item: EvidenceListItem) {
    setError(null);
    try {
      const url = createEvidenceObjectUrl(await onDownload(item));
      setPreview((current) => {
        if (current) URL.revokeObjectURL(current.url);
        return { id: item.id, name: item.original_name, url };
      });
    } catch {
      setError("This photo could not be opened.");
    }
  }

  return <section className="evidence-grid" aria-label="Ticket evidence">
    {error && <p role="alert">{error}</p>}
    {items.map((item) => <article className="evidence-item" key={item.id}>
      {newlyUploaded?.evidenceId === item.id && <img data-testid="uploaded-photo-thumbnail" className="evidence-thumbnail evidence-thumbnail--arriving" src={newlyUploaded.url} alt={`${newlyUploaded.fileName} for ticket ${ticketId}`} />}
      <p>{item.original_name}</p>
      <div className="evidence-metadata" aria-label="Photo details">
        <span>{item.content_type}</span><span>{formatEvidenceSize(item.size_bytes)}</span><DateText value={item.created_at} />
      </div>
      <button type="button" onClick={() => void openPreview(item)}>Preview photo</button>
    </article>)}
    <Dialog open={preview !== null} title="Evidence preview" onClose={() => setPreview(null)}>
      {preview && <div className="evidence-preview-content">
        <img src={preview.url} alt={`${preview.name} for ticket ${ticketId}`} />
        <p>{preview.name}</p>
        <a className="button button--secondary" href={preview.url} download="evidence">Download photo</a>
      </div>}
    </Dialog>
  </section>;
}
