type PaginationProps = { page: number; totalPages: number; onPageChange: (page: number) => void };

export function Pagination({ page, totalPages, onPageChange }: PaginationProps) {
  const safeTotal = Math.max(1, totalPages);
  return <nav className="pagination" aria-label="Pagination">
    <button type="button" onClick={() => onPageChange(Math.max(1, page - 1))} disabled={page <= 1}>Previous</button>
    <span aria-live="polite">Page {page} of {safeTotal}</span>
    <button type="button" onClick={() => onPageChange(Math.min(safeTotal, page + 1))} disabled={page >= safeTotal}>Next</button>
  </nav>;
}
