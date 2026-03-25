<template>
  <div class="auth-shell">
    <section class="auth-stage">
      <div class="auth-stage-glow auth-stage-glow-one"></div>
      <div class="auth-stage-glow auth-stage-glow-two"></div>
      <div class="auth-brand">
        <span class="auth-brand-mark">CT</span>
        <div class="auth-brand-copy">
          <strong>Control Tower</strong>
          <span>AGENT WORKSPACE</span>
        </div>
      </div>

      <div class="auth-figure auth-figure-purple">
        <span class="eye left"></span>
        <span class="eye right"></span>
        <span class="line"></span>
      </div>
      <div class="auth-figure auth-figure-indigo">
        <span class="eye left"></span>
        <span class="eye right"></span>
      </div>
      <div class="auth-figure auth-figure-orange">
        <span class="eye left"></span>
        <span class="eye right"></span>
        <span class="mouth mouth-o"></span>
      </div>
      <div class="auth-figure auth-figure-yellow">
        <span class="eye left"></span>
        <span class="eye right"></span>
        <span class="mouth"></span>
      </div>
    </section>

    <section class="auth-panel">
      <div class="auth-panel-head">
        <div class="auth-logo">
          <span class="auth-logo-mark">CT</span>
          <div class="auth-logo-copy">
            <strong>Control Tower</strong>
            <span>AGENT WORKSPACE</span>
          </div>
        </div>

        <div class="auth-tabs" role="tablist" aria-label="登录和注册">
          <button
            type="button"
            class="auth-tab"
            :class="{ active: activeTab === 'login' }"
            @click="switchTab('login')"
          >
            登录
          </button>
          <button
            type="button"
            class="auth-tab"
            :class="{ active: activeTab === 'register' }"
            @click="switchTab('register')"
          >
            注册
          </button>
        </div>
      </div>

      <form
        v-if="activeTab === 'login'"
        data-mode="login"
        class="auth-form"
        @submit.prevent="submitLogin"
      >
        <label class="auth-field">
          <span>手机号</span>
          <input
            v-model.trim="loginForm.mobile"
            name="login-mobile"
            type="tel"
            autocomplete="tel"
            inputmode="numeric"
            placeholder="输入你的手机号"
            :disabled="busy"
          />
        </label>

        <label class="auth-field">
          <span>密码</span>
          <input
            v-model="loginForm.password"
            name="login-password"
            type="password"
            autocomplete="current-password"
            placeholder="输入登录密码"
            :disabled="busy"
          />
        </label>

        <p class="auth-hint">登录后自动读取你的任务列表和历史记录。</p>
        <p v-if="errorMessage" class="auth-feedback error">{{ errorMessage }}</p>
        <p v-if="successMessage" class="auth-feedback success">{{ successMessage }}</p>

        <button type="submit" class="auth-submit auth-submit-dark" :disabled="busy">
          {{ busy ? "登录中..." : "登录并进入工作区" }}
        </button>
      </form>

      <form
        v-else
        data-mode="register"
        class="auth-form"
        @submit.prevent="submitRegister"
      >
        <label class="auth-field">
          <span>用户名</span>
          <input
            v-model.trim="registerForm.username"
            name="register-username"
            type="text"
            autocomplete="nickname"
            placeholder="给自己起一个名字"
            :disabled="busy"
          />
        </label>

        <label class="auth-field">
          <span>邮箱</span>
          <input
            v-model.trim="registerForm.email"
            name="register-email"
            type="email"
            autocomplete="email"
            placeholder="name@workspace.dev"
            :disabled="busy"
          />
        </label>

        <label class="auth-field">
          <span>手机号</span>
          <input
            v-model.trim="registerForm.mobile"
            name="register-mobile"
            type="tel"
            autocomplete="tel"
            inputmode="numeric"
            placeholder="输入你的手机号"
            :disabled="busy"
          />
        </label>

        <label class="auth-field">
          <span>密码</span>
          <input
            v-model="registerForm.password"
            name="register-password"
            type="password"
            autocomplete="new-password"
            placeholder="至少使用一组安全密码"
            :disabled="busy"
          />
        </label>

        <label class="auth-field">
          <span>邀请码</span>
          <input
            v-model.trim="registerForm.inviteCode"
            name="register-invite-code"
            type="text"
            autocomplete="one-time-code"
            placeholder="输入你的开通邀请码"
            :disabled="busy"
          />
        </label>

        <p class="auth-hint">请输入邀请码后提交注册。注册成功后会回到登录页。</p>
        <p v-if="errorMessage" class="auth-feedback error">{{ errorMessage }}</p>
        <p v-if="successMessage" class="auth-feedback success">{{ successMessage }}</p>

        <button type="submit" class="auth-submit auth-submit-green" :disabled="busy">
          {{ busy ? "提交中..." : "注册并创建账号" }}
        </button>
      </form>
    </section>
  </div>
</template>

<script setup lang="ts">
import { reactive, watch } from "vue";

type AuthTab = "login" | "register";

const props = defineProps<{
  activeTab: AuthTab;
  busy: boolean;
  errorMessage: string;
  successMessage: string;
  prefilledMobile: string;
}>();

const emit = defineEmits<{
  "update:active-tab": [value: AuthTab];
  "submit-login": [payload: { mobile: string; password: string }];
  "submit-register": [payload: {
    mobile: string;
    email: string;
    username: string;
    password: string;
    invite_code: string;
  }];
}>();

const loginForm = reactive({
  mobile: props.prefilledMobile || "",
  password: "",
});

const registerForm = reactive({
  mobile: props.prefilledMobile || "",
  email: "",
  username: "",
  password: "",
  inviteCode: "",
});

const switchTab = (tab: AuthTab) => {
  emit("update:active-tab", tab);
};

const submitLogin = () => {
  emit("submit-login", {
    mobile: loginForm.mobile.trim(),
    password: loginForm.password,
  });
};

const submitRegister = () => {
  emit("submit-register", {
    mobile: registerForm.mobile.trim(),
    email: registerForm.email.trim(),
    username: registerForm.username.trim(),
    password: registerForm.password,
    invite_code: registerForm.inviteCode.trim(),
  });
};

watch(
  () => props.prefilledMobile,
  (value) => {
    const mobile = String(value || "").trim();
    if (!mobile) {
      return;
    }
    loginForm.mobile = mobile;
    if (!registerForm.mobile) {
      registerForm.mobile = mobile;
    }
  },
);
</script>

<style scoped>
.auth-shell {
  min-height: 100vh;
  display: grid;
  grid-template-columns: minmax(0, 1.15fr) minmax(420px, 0.85fr);
  gap: 26px;
  padding: 24px;
  background:
    radial-gradient(circle at top left, rgba(255, 210, 166, 0.68), transparent 28%),
    linear-gradient(135deg, #eff3fb 8%, #f9faf7 44%, #eef4fb 100%);
  font-family: "SF Pro Display", "PingFang SC", "Segoe UI", sans-serif;
}

.auth-stage,
.auth-panel {
  position: relative;
  overflow: hidden;
  border-radius: 34px;
  min-height: calc(100vh - 48px);
}

.auth-stage {
  background:
    radial-gradient(circle at top center, rgba(124, 153, 255, 0.18), transparent 36%),
    linear-gradient(180deg, rgba(248, 249, 252, 0.95), rgba(221, 230, 248, 0.92));
  border: 1px solid rgba(185, 199, 235, 0.72);
  box-shadow: inset 0 0 120px rgba(255, 255, 255, 0.86), 0 28px 80px rgba(57, 77, 123, 0.14);
}

.auth-stage-glow {
  position: absolute;
  border-radius: 999px;
  filter: blur(12px);
  opacity: 0.85;
}

.auth-stage-glow-one {
  width: 280px;
  height: 280px;
  top: -40px;
  left: -60px;
  background: rgba(255, 235, 200, 0.8);
}

.auth-stage-glow-two {
  width: 320px;
  height: 320px;
  top: 20px;
  right: 80px;
  background: rgba(191, 206, 255, 0.62);
}

.auth-brand {
  position: absolute;
  top: 28px;
  left: 32px;
  display: inline-flex;
  align-items: center;
  gap: 14px;
  z-index: 2;
}

.auth-brand-mark,
.auth-logo-mark {
  width: 56px;
  height: 56px;
  border-radius: 18px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  background: #141d33;
  color: #f4f7ff;
  font-size: 24px;
  font-weight: 800;
  letter-spacing: 0.08em;
}

.auth-brand-copy,
.auth-logo-copy {
  display: inline-flex;
  flex-direction: column;
  gap: 4px;
}

.auth-brand-copy strong,
.auth-logo-copy strong {
  font-size: 18px;
  color: #1e2638;
}

.auth-brand-copy span,
.auth-logo-copy span {
  color: #5b667d;
  letter-spacing: 0.16em;
  font-size: 12px;
}

.auth-figure {
  position: absolute;
  bottom: 120px;
  border-radius: 32px;
  box-shadow: 0 28px 46px rgba(35, 43, 78, 0.18);
}

.auth-figure .eye {
  position: absolute;
  top: 64px;
  width: 34px;
  height: 34px;
  border-radius: 999px;
  background: #ffffff;
  box-shadow: 0 3px 6px rgba(58, 58, 58, 0.12);
}

.auth-figure .eye::after {
  content: "";
  position: absolute;
  width: 12px;
  height: 12px;
  right: 5px;
  top: 9px;
  border-radius: 999px;
  background: #101322;
}

.auth-figure .eye.left {
  left: 56px;
}

.auth-figure .eye.right {
  left: 100px;
}

.auth-figure .mouth {
  position: absolute;
  width: 66px;
  height: 12px;
  left: calc(50% - 33px);
  bottom: 48px;
  border-bottom: 4px solid rgba(98, 89, 42, 0.55);
  border-radius: 0 0 999px 999px;
}

.auth-figure .mouth-o {
  width: 48px;
  height: 48px;
  left: calc(50% - 24px);
  border: 4px solid rgba(146, 85, 44, 0.58);
  border-radius: 999px;
  background: transparent;
}

.auth-figure-purple {
  width: 230px;
  height: 520px;
  left: 38%;
  background: linear-gradient(180deg, #8866ff, #5a42e4);
}

.auth-figure-purple .line {
  position: absolute;
  width: 6px;
  height: 132px;
  left: 84px;
  bottom: 92px;
  border-radius: 999px;
  background: rgba(30, 34, 59, 0.6);
}

.auth-figure-indigo {
  width: 200px;
  height: 454px;
  left: calc(38% + 136px);
  bottom: 108px;
  background: linear-gradient(180deg, #2d334d, #161d33);
}

.auth-figure-orange {
  width: 180px;
  height: 224px;
  left: 21%;
  border-radius: 180px 180px 12px 12px;
  background: linear-gradient(180deg, #ffb35f, #ff7c2d);
}

.auth-figure-orange .eye {
  top: 74px;
}

.auth-figure-orange .eye.left,
.auth-figure-orange .eye.right {
  left: auto;
}

.auth-figure-orange .eye.left {
  right: 112px;
}

.auth-figure-orange .eye.right {
  right: 70px;
}

.auth-figure-yellow {
  width: 230px;
  height: 330px;
  left: calc(38% + 210px);
  bottom: 112px;
  background: linear-gradient(180deg, #ffe36e, #ffd542);
}

.auth-figure-yellow .eye {
  top: 56px;
}

.auth-panel {
  padding: 34px 36px;
  background: rgba(255, 255, 255, 0.88);
  border: 1px solid rgba(211, 221, 239, 0.88);
  box-shadow: 0 18px 60px rgba(40, 52, 88, 0.12);
  backdrop-filter: blur(12px);
}

.auth-panel-head {
  display: grid;
  gap: 28px;
  margin-bottom: 24px;
}

.auth-logo {
  display: inline-flex;
  align-items: center;
  gap: 14px;
}

.auth-tabs {
  display: inline-grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  padding: 8px;
  border-radius: 20px;
  background: #f3f4f7;
}

.auth-tab {
  min-height: 50px;
  border: none;
  border-radius: 16px;
  background: transparent;
  color: #516076;
  font-size: 16px;
  font-weight: 700;
  cursor: pointer;
}

.auth-tab.active {
  background: #141d33;
  color: #ffffff;
  box-shadow: 0 12px 22px rgba(20, 29, 51, 0.2);
}

.auth-form {
  display: grid;
  gap: 18px;
}

.auth-field {
  display: grid;
  gap: 10px;
}

.auth-field span {
  color: #46536b;
  font-size: 15px;
  font-weight: 700;
}

.auth-field input {
  min-height: 58px;
  border-radius: 22px;
  border: 1px solid #d4dcec;
  background: rgba(255, 255, 255, 0.9);
  padding: 0 22px;
  font-size: 15px;
  color: #1d2536;
  outline: none;
  transition: border-color 0.18s ease, box-shadow 0.18s ease, transform 0.18s ease;
}

.auth-field input:focus {
  border-color: #7c91ff;
  box-shadow: 0 0 0 4px rgba(124, 145, 255, 0.14);
  transform: translateY(-1px);
}

.auth-hint {
  margin: 0;
  color: #52617b;
  font-size: 14px;
  line-height: 1.5;
}

.auth-feedback {
  margin: -4px 0 0;
  padding: 12px 14px;
  border-radius: 16px;
  font-size: 14px;
  line-height: 1.5;
}

.auth-feedback.error {
  background: rgba(255, 109, 74, 0.1);
  color: #a3452e;
}

.auth-feedback.success {
  background: rgba(32, 180, 90, 0.11);
  color: #147543;
}

.auth-submit {
  min-height: 60px;
  border: none;
  border-radius: 22px;
  color: #ffffff;
  font-size: 18px;
  font-weight: 800;
  cursor: pointer;
  box-shadow: 0 20px 28px rgba(22, 34, 61, 0.12);
}

.auth-submit:disabled {
  opacity: 0.65;
  cursor: wait;
}

.auth-submit-dark {
  background: linear-gradient(135deg, #1b2238, #2f3c61);
}

.auth-submit-green {
  background: linear-gradient(135deg, #1fb34e, #159d3b);
}

@media (max-width: 1180px) {
  .auth-shell {
    grid-template-columns: 1fr;
  }

  .auth-stage {
    min-height: 420px;
  }

  .auth-panel {
    min-height: auto;
  }
}

@media (max-width: 720px) {
  .auth-shell {
    padding: 12px;
    gap: 14px;
  }

  .auth-stage,
  .auth-panel {
    border-radius: 26px;
    min-height: auto;
  }

  .auth-stage {
    min-height: 320px;
  }

  .auth-brand {
    top: 20px;
    left: 22px;
  }

  .auth-brand-copy span,
  .auth-logo-copy span {
    letter-spacing: 0.12em;
  }

  .auth-panel {
    padding: 24px 18px;
  }

  .auth-figure {
    transform: scale(0.74);
    transform-origin: bottom left;
  }

  .auth-figure-purple {
    left: 22%;
    bottom: 20px;
  }

  .auth-figure-indigo {
    left: calc(22% + 118px);
    bottom: 12px;
  }

  .auth-figure-orange {
    left: 2%;
    bottom: 22px;
  }

  .auth-figure-yellow {
    left: calc(22% + 188px);
    bottom: 18px;
  }
}
</style>
