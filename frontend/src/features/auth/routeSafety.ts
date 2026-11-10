export type UserRole = "customer" | "reviewer";

export function homeForRole(role: UserRole): string {
  return role === "reviewer" ? "/reviewer" : "/";
}

const safeRoutes = [
  /^\/$/, /^\/orders\/?$/, /^\/orders\/[^/]+\/?$/,
  /^\/complaints\/new\/?$/, /^\/complaints\/?$/, /^\/complaints\/[^/]+\/?$/,
  /^\/reviewer\/?$/, /^\/reviewer\/[^/]+\/?$/,
];

export function safeReturnTarget(candidate: unknown): string | undefined {
  if (typeof candidate !== "string" || !candidate.startsWith("/") || candidate.startsWith("//") || candidate.includes("\\")) return undefined;
  try {
    const url = new URL(candidate, window.location.origin);
    if (url.origin !== window.location.origin || url.username !== "" || url.password !== "") return undefined;
    if (decodeURIComponent(url.pathname).includes("\\") || !safeRoutes.some((route) => route.test(url.pathname))) return undefined;
    return `${url.pathname}${url.search}${url.hash}`;
  } catch {
    return undefined;
  }
}

export function targetForRole(target: string, role: UserRole): boolean {
  const reviewerPath = target.startsWith("/reviewer");
  return role === "reviewer" ? reviewerPath : !reviewerPath;
}
