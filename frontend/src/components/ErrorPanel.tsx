import { Button } from "./Button";

export function ErrorPanel({ onRetry }: { onRetry: () => void }) {
  return <section className="error-panel" role="alert"><h1>We couldn’t connect</h1><p>Please check your connection and try again.</p><Button onClick={onRetry}>Try again</Button></section>;
}
