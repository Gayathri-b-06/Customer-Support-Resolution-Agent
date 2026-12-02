import { fireEvent, render, screen } from "@testing-library/react";
import { Link, MemoryRouter, useLocation } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { RouteContent } from "./RouteContent";

function RouteContentHarness() {
  const location = useLocation();
  return <>
    <nav aria-label="Test navigation">
      <Link to="/complaints/TKT-102?view=chat">Switch tab</Link>
      <Link to="/orders">Open orders</Link>
    </nav>
    <RouteContent><h1>{location.pathname}</h1></RouteContent>
  </>;
}

describe("route content motion", () => {
  it("preserves the content node on an in-page query tab change and renders route content immediately", () => {
    const view = render(<MemoryRouter initialEntries={["/complaints/TKT-102?view=overview"]}><RouteContentHarness /></MemoryRouter>);
    const initialContent = view.container.querySelector(".route-content");
    expect(screen.getByRole("heading", { name: "/complaints/TKT-102" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("link", { name: "Switch tab" }));
    expect(view.container.querySelector(".route-content")).toBe(initialContent);

    fireEvent.click(screen.getByRole("link", { name: "Open orders" }));
    expect(view.container.querySelector(".route-content")).not.toBe(initialContent);
    expect(screen.getByRole("heading", { name: "/orders" })).toBeInTheDocument();
  });
});
