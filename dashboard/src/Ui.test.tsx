import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { claimTone } from "./status";
import {
  Button,
  EmptyState,
  ErrorState,
  InlineNotice,
  LoadingState,
  NumericCell,
  NumericHeader,
  PageHeader,
  StatusLabel,
  TableWrap,
} from "./ui";

afterEach(cleanup);

it("renders shared page-level components and states", () => {
  render(
    <main>
      <PageHeader title="Claims" intro="A shared page header." />
      <Button variant="primary">Run</Button>
      <Button variant="danger">Stop</Button>
      <StatusLabel label="Finished" tone="finished" dot />
      <TableWrap>
        <table>
          <thead>
            <tr>
              <NumericHeader>Cost</NumericHeader>
            </tr>
          </thead>
          <tbody>
            <tr>
              <NumericCell>$1.00</NumericCell>
            </tr>
          </tbody>
        </table>
      </TableWrap>
      <LoadingState label="Loading claims…" inline />
      <EmptyState title="Nothing here">Start one.</EmptyState>
      <ErrorState inline>Broken.</ErrorState>
      <InlineNotice action={<Button>Retry</Button>}>Stale.</InlineNotice>
    </main>,
  );

  expect(screen.getByRole("heading", { name: "Claims" })).toBeDefined();
  expect(screen.getByText("A shared page header.")).toBeDefined();
  expect(screen.getByRole("button", { name: "Run" })).toHaveProperty(
    "type",
    "button",
  );
  expect(screen.getByRole("button", { name: "Stop" }).className).toContain(
    "btn-danger",
  );
  expect(
    document.querySelector(".status-label.tone-finished.with-dot"),
  ).not.toBeNull();
  expect(screen.getByText("Cost").className).toBe("numeric");
  expect(screen.getByText("$1.00").className).toBe("numeric");
  expect(
    screen.getByText("Loading claims…").closest(".state-inline"),
  ).not.toBeNull();
  expect(screen.getByText("Nothing here")).toBeDefined();
  expect(screen.getAllByRole("alert")).toHaveLength(2);
});

it("maps claim statuses to accessible tones", () => {
  expect(claimTone("waiting")).toBe("neutral");
  expect(claimTone("in_progress")).toBe("running");
  expect(claimTone("waiting_for_sign_off")).toBe("waiting");
  expect(claimTone("decided")).toBe("finished");
});
