import { mount } from "@vue/test-utils";
import { describe, expect, it, vi } from "vitest";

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

  it("looks away while the password field is focused", async () => {
    const requestAnimationFrameSpy = vi
      .spyOn(window, "requestAnimationFrame")
      .mockImplementation((callback: FrameRequestCallback) => {
        callback(16);
        return 1;
      });

    const wrapper = mount(AuthScreen, {
      attachTo: document.body,
      props: {
        activeTab: "login",
        busy: false,
        errorMessage: "",
        successMessage: "",
        prefilledMobile: "",
      },
    });

    const passwordInput = wrapper.get('input[name="login-password"]');
    Object.defineProperty(passwordInput.element, "getBoundingClientRect", {
      configurable: true,
      value: () => ({
        x: 980,
        y: 420,
        width: 360,
        height: 56,
        top: 420,
        left: 980,
        right: 1340,
        bottom: 476,
      }),
    });

    await passwordInput.trigger("focus");

    const style = wrapper.get(".auth-figure-indigo").attributes("style");
    expect(style).toContain("--pupil-x:");
    expect(style).toContain("--pupil-x: -");

    wrapper.unmount();
    requestAnimationFrameSpy.mockRestore();
  });
});
