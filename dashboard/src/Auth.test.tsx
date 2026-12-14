import {
  cleanup,
  fireEvent,
  render,
  renderHook,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { Session } from "@supabase/supabase-js";
import { App } from "./App";
import { AuthContext, useAuth } from "./authContext";
import type { AuthState } from "./authContext";
import { accessToken, setAccessToken } from "./session";

const dana = {
  handler_id: "HND-01",
  name: "Dana Whitfield",
  role: "Senior Claims Handler",
  email: "dana.whitfield@undercover.example",
  can_approve_over_limit: true,
};

function renderApp(overrides: Partial<AuthState> = {}) {
  const state: AuthState = {
    session: { access_token: "token" } as unknown as Session,
    handler: dana,
    loading: false,
    configured: true,
    signIn: vi.fn().mockResolvedValue(undefined),
    signOut: vi.fn().mockResolvedValue(undefined),
    ...overrides,
  };
  render(
    <AuthContext.Provider value={state}>
      <App />
    </AuthContext.Provider>,
  );
  return state;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("keeps the access token and requires an auth provider", () => {
  setAccessToken("signed-in-token");
  expect(accessToken()).toBe("signed-in-token");
  expect(() => renderHook(() => useAuth())).toThrow(
    "useAuth must be used inside AuthProvider",
  );
});

it("submits a successful sign-in", async () => {
  const signIn = vi.fn().mockResolvedValue(undefined);
  renderApp({ session: null, handler: null, signIn });
  fireEvent.change(screen.getByLabelText("Email address"), {
    target: { value: "dana.whitfield@undercover.example" },
  });
  fireEvent.change(screen.getByLabelText("Password"), {
    target: { value: "correct" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
  await waitFor(() => {
    expect(signIn).toHaveBeenCalledWith(
      "dana.whitfield@undercover.example",
      "correct",
    );
  });
  expect(screen.queryByRole("alert")).toBeNull();
});

it("reports a failed sign-in", async () => {
  const signIn = vi.fn().mockRejectedValue(new Error("Invalid credentials"));
  const state = renderApp({ session: null, handler: null, signIn });
  fireEvent.change(screen.getByLabelText("Email address"), {
    target: { value: "dana.whitfield@undercover.example" },
  });
  fireEvent.change(screen.getByLabelText("Password"), {
    target: { value: "wrong" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
  expect(await screen.findByText("Invalid credentials")).toBeDefined();
  expect(state.signOut).not.toHaveBeenCalled();
});

it("shows the signed-in handler and signs out", async () => {
  const state = renderApp();
  expect(await screen.findByText("Dana Whitfield")).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
  await waitFor(() => {
    expect(state.signOut).toHaveBeenCalled();
  });
});
