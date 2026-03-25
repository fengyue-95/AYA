import { describe, expect, it } from "vitest";

import { bootstrapAuthState } from "./session";

describe("bootstrapAuthState", () => {
  it("returns authenticated when current-user lookup succeeds", async () => {
    const state = await bootstrapAuthState(async () => ({
      id: 7,
      mobile: "13800138000",
      email: "alice@example.com",
      username: "alice",
    }));

    expect(state.status).toBe("authenticated");
    expect(state.user?.id).toBe(7);
  });

  it("returns anonymous when current-user lookup fails", async () => {
    const state = await bootstrapAuthState(async () => {
      throw new Error("401");
    });

    expect(state.status).toBe("anonymous");
    expect(state.user).toBeNull();
  });
});
