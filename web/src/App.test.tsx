import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { expect, test } from "vitest";
import { App } from "./App.tsx";

test("home links to the candidate chat and recruiter dashboard", () => {
  render(
    <MemoryRouter>
      <App />
    </MemoryRouter>,
  );
  expect(screen.getByRole("link", { name: "Candidate chat" })).toHaveAttribute(
    "href",
    "/apply/demo",
  );
  expect(screen.getByRole("link", { name: "Recruiter dashboard" })).toHaveAttribute(
    "href",
    "/recruiter",
  );
});
