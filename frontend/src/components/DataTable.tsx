import type { ReactNode } from "react";

export type DataColumn<Row> = { key: string; header: string; render: (row: Row) => ReactNode };
type DataTableProps<Row> = { columns: readonly DataColumn<Row>[]; rows: readonly Row[]; rowKey: (row: Row) => string };

export function DataTable<Row>({ columns, rows, rowKey }: DataTableProps<Row>) {
  return <table className="data-table" role="table">
    <thead role="rowgroup"><tr role="row">{columns.map((column) => <th id={column.key} key={column.key} role="columnheader" scope="col">{column.header}</th>)}</tr></thead>
    <tbody role="rowgroup">{rows.map((row) => <tr key={rowKey(row)} role="row">{columns.map((column) => <td key={column.key} headers={column.key} role="cell" data-label={column.header}>{column.render(row)}</td>)}</tr>)}</tbody>
  </table>;
}
