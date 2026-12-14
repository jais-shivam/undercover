import { createContext, useContext } from "react";
import type { Session } from "@supabase/supabase-js";
import type { Handler } from "./claims";

export interface AuthState {
  readonly session: Session | null;
  readonly handler: Handler | null;
  readonly loading: boolean;
  readonly configured: boolean;
  readonly signIn: (email: string, password: string) => Promise<void>;
  readonly signOut: () => Promise<void>;
}

export const AuthContext = createContext<AuthState | null>(null);

export function useAuth() {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used inside AuthProvider");
  return value;
}
