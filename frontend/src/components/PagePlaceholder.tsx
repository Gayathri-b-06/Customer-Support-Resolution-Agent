type PagePlaceholderProps = {
  title: string;
};

export function PagePlaceholder({ title }: PagePlaceholderProps) {
  return (
    <section aria-labelledby="placeholder-title" className="page-placeholder">
      <h1 id="placeholder-title">{title}</h1>
      <p>This page is a placeholder for the next frontend task.</p>
    </section>
  );
}
