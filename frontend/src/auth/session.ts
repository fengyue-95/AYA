import type { AuthUser } from "./client";

export type AuthStatus = "checking" | "anonymous" | "authenticated";

export type AuthBootstrapState = {
  status: AuthStatus;
  user: AuthUser | null;
};

export async function bootstrapAuthState(
  fetcher: () => Promise<AuthUser>,
): Promise<AuthBootstrapState> {
  try {
    const user = await fetcher();
    return {
      status: "authenticated",
      user,
    };
  } catch {
    return {
      status: "anonymous",
      user: null,
    };
  }
}
