import { AlertCircle, LoaderCircle } from 'lucide-react';

export function PageHeading({ eyebrow, title, description, actions }) {
  return <div className="page-heading"><div>{eyebrow && <p className="eyebrow">{eyebrow}</p>}<h1>{title}</h1>{description && <p className="muted">{description}</p>}</div>{actions && <div className="heading-actions">{actions}</div>}</div>;
}

export function Button({ children, variant = 'primary', className = '', ...props }) {
  return <button className={`button button-${variant} ${className}`} {...props}>{children}</button>;
}

export function Loading({ label = 'Loading workspace' }) {
  return <div className="loading-state"><LoaderCircle className="spin" size={22} /><span>{label}</span></div>;
}

export function ErrorState({ error, retry }) {
  return <div className="error-state"><AlertCircle size={20} /><div><strong>Could not load this view</strong><p>{error}</p>{retry && <button className="text-button" onClick={retry}>Try again</button>}</div></div>;
}

export function EmptyState({ title, detail, action }) {
  return <div className="empty-state"><span className="empty-mark">◎</span><h2>{title}</h2><p>{detail}</p>{action}</div>;
}

export function Field({ label, children, hint }) {
  return <label className="field"><span className="field-label">{label}</span>{children}{hint && <small className="field-hint">{hint}</small>}</label>;
}

export function Metric({ label, value, note, tone }) {
  return <div className="metric"><span className="metric-label">{label}</span><strong className={tone ? `tone-${tone}` : ''}>{value ?? '—'}</strong>{note && <small>{note}</small>}</div>;
}

export function DataTable({ columns, rows, empty = 'No records found.' }) {
  if (!rows?.length) return <EmptyState title="Nothing here yet" detail={empty} />;
  return <div className="table-scroll"><table className="data-table"><thead><tr>{columns.map((column) => <th key={column.key}>{column.label}</th>)}</tr></thead><tbody>{rows.map((row, index) => <tr key={row.id ?? row.lead_id ?? row.name ?? index}>{columns.map((column) => <td key={column.key}>{column.render ? column.render(row) : (row[column.key] ?? '—')}</td>)}</tr>)}</tbody></table></div>;
}

export function StatusPill({ children, tone = 'neutral' }) {
  return <span className={`status-pill status-${tone}`}>{children || 'Unknown'}</span>;
}