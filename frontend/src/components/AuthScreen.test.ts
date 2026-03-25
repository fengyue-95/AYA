import { mount } from "@vue/test-utils";
import { describe, expect, it } from "vitest";

import AuthScreen from "./AuthScreen.vue";

describe("AuthScreen", () => {
  it("emits register payload with invite code", async () => {
    const wrapper = mount(AuthScreen, {
      props: {
        activeTab: "register",
        busy: false,
        errorMessage: "",
        successMessage: "",
        prefilledMobile: "",
      },
    });

    await wrapper.get('input[name="register-mobile"]').setValue("13800138000");
    await wrapper.get('input[name="register-email"]').setValue("alice@example.com");
    await wrapper.get('input[name="register-username"]').setValue("alice");
    await wrapper.get('input[name="register-password"]').setValue("Secret123!");
    await wrapper.get('input[name="register-invite-code"]').setValue("AYA-001");
    await wrapper.get('form[data-mode="register"]').trigger("submit.prevent");

    expect(wrapper.emitted("submit-register")?.[0]?.[0]).toEqual({
      mobile: "13800138000",
      email: "alice@example.com",
      username: "alice",
      password: "Secret123!",
      invite_code: "AYA-001",
    });
  });
});
