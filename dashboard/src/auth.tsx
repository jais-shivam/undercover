import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { createClient } from "@supabase/supabase-js";
import type { Session } from "@supabase/supabase-js";
import { readApi } from "./claims";
import type { Handler } from "./claims";
import { AuthContext, useAuth } from "./authContext";
import { setAccessToken } from "./session";
import { Button, InlineNotice } from "./ui";

const url = import.meta.env.VITE_SUPABASE_URL;
const publishableKey = import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY;
const supabase =
  url && publishableKey ? createClient(url, publishableKey) : null;

export function AuthProvider({ children }: { readonly children: ReactNode }) {
  const [session, setSession] = useState<Session | null>(null);
  const [handler, setHandler] = useState<Handler | null>(null);
  const [loading, setLoading] = useState(Boolean(supabase));

  useEffect(() => {
    if (!supabase) return;
    void supabase.auth.getSession().then(({ data }) => {
      setSession(data.session);
      setAccessToken(data.session?.access_token);
      setLoading(Boolean(data.session));
    });
    const { data } = supabase.auth.onAuthStateChange((_event, next) => {
      setSession(next);
      setAccessToken(next?.access_token);
      if (next) {
        setLoading(true);
      } else {
        setHandler(null);
        setLoading(false);
      }
    });
    return () => {
      data.subscription.unsubscribe();
    };
  }, []);

  useEffect(() => {
    if (!session) return;
    void readApi<Handler>("me")
      .then(setHandler)
      .finally(() => {
        setLoading(false);
      });
  }, [session]);

  const signIn = async (email: string, password: string) => {
    if (!supabase) throw new Error("Supabase sign-in is not configured.");
    const { error } = await supabase.auth.signInWithPassword({
      email,
      password,
    });
    if (error) throw new Error(error.message);
  };

  const signOut = async () => {
    if (supabase) await supabase.auth.signOut();
    setAccessToken(undefined);
    setSession(null);
    setHandler(null);
  };

  return (
    <AuthContext.Provider
      value={{
        session,
        handler,
        loading,
        configured: Boolean(supabase),
        signIn,
        signOut,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function LoginScreen() {
  const { configured, signIn } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit() {
    setBusy(true);
    setError("");
    try {
      await signIn(email, password);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Sign-in failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="login-page">
      <section className="login-card panel">
        <div className="brand login-brand">
          <span aria-hidden="true" className="brand-mark">
            U
          </span>
          UnderCover
        </div>
        <p className="eyebrow">Claims workspace</p>
        <h1>Sign in</h1>
        <p className="muted">Use your UnderCover handler account.</p>
        {!configured && (
          <InlineNotice>
            Supabase sign-in is not configured. Add the two VITE_SUPABASE
            variables to the root .env file.
          </InlineNotice>
        )}
        <form
          className="login-form"
          onSubmit={(event) => {
            event.preventDefault();
            void submit();
          }}
        >
          <label>
            Email address
            <input
              type="email"
              autoComplete="username"
              value={email}
              onChange={(event) => {
                setEmail(event.target.value);
              }}
              required
            />
          </label>
          <label>
            Password
            <input
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(event) => {
                setPassword(event.target.value);
              }}
              required
            />
          </label>
          {error && <InlineNotice>{error}</InlineNotice>}
          <Button
            variant="primary"
            type="submit"
            disabled={busy || !configured}
          >
            {busy ? "Signing in..." : "Sign in"}
          </Button>
        </form>
      </section>
    </main>
  );
}
