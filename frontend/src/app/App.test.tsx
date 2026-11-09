import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { AppRoutes } from "./router";
import { PLACEHOLDER_ROUTES } from "./routes";

describe("app shell", () => {
  it("provides a skip link and header, navigation, and main regions", () => {
    render(
      <MemoryRouter initialEntries={["/"]}>
        <AppRoutes />
      </MemoryRouter>,
    );

    expect(
      screen.getByRole("link", { name: "Skip to main content" }),
    ).toHaveAttribute("href", "#main-content");
    expect(screen.getByRole("banner")).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Customer navigation" })).toBeInTheDocument();
    expect(screen.getByRole("main")).toHaveAttribute("id", "main-content");
  });

  it.each(PLACEHOLDER_ROUTES)("renders the placeholder for $path", (route) => {
    render(
      <MemoryRouter initialEntries={[route.testPath]}>
        <AppRoutes />
      </MemoryRouter>,
    );

    expect(
      screen.getByRole("heading", { level: 1, name: route.label }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("This page is a placeholder for the next frontend task."),
    ).toBeInTheDocument();
  });

  it("renders the not-found placeholder for an unknown route", () => {
    render(
      <MemoryRouter initialEntries={["/unknown-route"]}>
        <AppRoutes />
      </MemoryRouter>,
    );

    expect(screen.getByRole("heading", { name: "Page not found" })).toBeInTheDocument();
  });
});
