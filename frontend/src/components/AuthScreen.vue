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

      <div class="auth-stage-characters" :style="stageStyle">
        <div class="auth-figure auth-figure-purple" :style="figureStyles.purple">
          <span class="eye left"></span>
          <span class="eye right"></span>
          <span class="line"></span>
        </div>
        <div class="auth-figure auth-figure-indigo" :style="figureStyles.indigo">
          <span class="eye left"></span>
          <span class="eye right"></span>
        </div>
        <div class="auth-figure auth-figure-orange" :style="figureStyles.orange">
          <span class="eye left"></span>
          <span class="eye right"></span>
          <span class="mouth mouth-o"></span>
        </div>
        <div class="auth-figure auth-figure-yellow" :style="figureStyles.yellow">
          <span class="eye left"></span>
          <span class="eye right"></span>
          <span class="mouth"></span>
        </div>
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
            ref="loginPasswordInputRef"
            v-model="loginForm.password"
            name="login-password"
            type="password"
            autocomplete="current-password"
            placeholder="输入登录密码"
            :disabled="busy"
            @focus="onPasswordFocus"
            @blur="onPasswordBlur"
            @input="syncFocusedPasswordTarget"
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
            ref="registerPasswordInputRef"
            v-model="registerForm.password"
            name="register-password"
            type="password"
            autocomplete="new-password"
            placeholder="至少使用一组安全密码"
            :disabled="busy"
            @focus="onPasswordFocus"
            @blur="onPasswordBlur"
            @input="syncFocusedPasswordTarget"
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
import { computed, onMounted, onUnmounted, reactive, ref, watch } from "vue";

import {
  normalizePointer,
  resolveCharacterMotion,
  resolveStageMotion,
  type CharacterMotion,
  type PointerVector,
} from "./authSceneMotion";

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

const focusedPasswordElement = ref<HTMLInputElement | null>(null);
const pointerTarget = reactive({ x: 0, y: 0 });
const pointerCurrent = reactive({ x: 0, y: 0 });
const lastWindowPointer = reactive({ x: 0, y: 0 });
const reduceMotion = ref(false);
let animationFrameId = 0;
let reduceMotionQuery: MediaQueryList | null = null;

const scheduleMotionFrame = () => {
  if (animationFrameId || reduceMotion.value) {
    return;
  }
  animationFrameId = window.requestAnimationFrame(stepMotionFrame);
};

const updatePointerTarget = (x: number, y: number) => {
  pointerTarget.x = x;
  pointerTarget.y = y;
  scheduleMotionFrame();
};

const clamp = (value: number, min: number, max: number) => {
  if (value < min) {
    return min;
  }
  if (value > max) {
    return max;
  }
  return value;
};

const resolvePasswordPointer = (element: HTMLInputElement) => {
  const rect = element.getBoundingClientRect();
  return normalizePointer(
    rect.left + rect.width * 0.72,
    rect.top + rect.height * 0.48,
    window.innerWidth,
    window.innerHeight,
  );
};

const resolveAvertedPasswordPointer = (element: HTMLInputElement): PointerVector => {
  const fieldPointer = resolvePasswordPointer(element);
  const horizontalEscape = fieldPointer.x >= 0 ? -0.78 : 0.78;
  return {
    x: clamp(horizontalEscape - fieldPointer.x * 0.18, -1, 1),
    y: clamp(fieldPointer.y * 0.18 - 0.08, -0.45, 0.45),
  };
};

const syncFocusedPasswordTarget = () => {
  if (reduceMotion.value || !focusedPasswordElement.value || typeof window === "undefined") {
    return;
  }
  const pointer = resolveAvertedPasswordPointer(focusedPasswordElement.value);
  updatePointerTarget(pointer.x, pointer.y);
};

const resetPointerMotion = () => {
  updatePointerTarget(0, 0);
};

const onWindowMouseMove = (event: MouseEvent) => {
  if (reduceMotion.value) {
    return;
  }
  const pointer = normalizePointer(
    event.clientX,
    event.clientY,
    window.innerWidth,
    window.innerHeight,
  );
  lastWindowPointer.x = pointer.x;
  lastWindowPointer.y = pointer.y;
  if (focusedPasswordElement.value) {
    syncFocusedPasswordTarget();
    return;
  }
  updatePointerTarget(pointer.x, pointer.y);
};

const onPasswordFocus = (event: FocusEvent) => {
  focusedPasswordElement.value = event.target as HTMLInputElement;
  syncFocusedPasswordTarget();
};

const onPasswordBlur = (event: FocusEvent) => {
  if (focusedPasswordElement.value !== event.target) {
    return;
  }
  focusedPasswordElement.value = null;
  updatePointerTarget(lastWindowPointer.x, lastWindowPointer.y);
};

const onReduceMotionChange = (event: MediaQueryListEvent) => {
  reduceMotion.value = event.matches;
  if (reduceMotion.value) {
    pointerTarget.x = 0;
    pointerTarget.y = 0;
    pointerCurrent.x = 0;
    pointerCurrent.y = 0;
    if (animationFrameId) {
      window.cancelAnimationFrame(animationFrameId);
      animationFrameId = 0;
    }
    return;
  }
  scheduleMotionFrame();
};

function stepMotionFrame() {
  animationFrameId = 0;
  const deltaX = pointerTarget.x - pointerCurrent.x;
  const deltaY = pointerTarget.y - pointerCurrent.y;
  pointerCurrent.x += deltaX * 0.14;
  pointerCurrent.y += deltaY * 0.14;
  if (Math.abs(deltaX) < 0.0015 && Math.abs(deltaY) < 0.0015) {
    pointerCurrent.x = pointerTarget.x;
    pointerCurrent.y = pointerTarget.y;
    return;
  }
  scheduleMotionFrame();
}

const stageMotion = computed(() => resolveStageMotion(pointerCurrent));

const toFigureStyle = (motion: CharacterMotion) => ({
  "--figure-shift-x": `${motion.shiftX}px`,
  "--figure-shift-y": `${motion.shiftY}px`,
  "--figure-scale-x": String(motion.scaleX),
  "--figure-scale-y": String(motion.scaleY),
  "--figure-tilt": `${motion.rotateDeg}deg`,
  "--pupil-x": `${motion.pupilX}px`,
  "--pupil-y": `${motion.pupilY}px`,
});

const figureStyles = computed(() => ({
  purple: toFigureStyle(
    resolveCharacterMotion(pointerCurrent, {
      bodyShiftX: 32,
      bodyShiftY: 10,
      pupilTravelX: 12,
      pupilTravelY: 10,
      stretchY: 0.08,
      squashX: 0.045,
      rotateDeg: 3.2,
    }),
  ),
  indigo: toFigureStyle(
    resolveCharacterMotion(pointerCurrent, {
      bodyShiftX: 38,
      bodyShiftY: 12,
      pupilTravelX: 14,
      pupilTravelY: 11,
      stretchY: 0.095,
      squashX: 0.055,
      rotateDeg: 4.2,
    }),
  ),
  orange: toFigureStyle(
    resolveCharacterMotion(pointerCurrent, {
      bodyShiftX: 28,
      bodyShiftY: 10,
      pupilTravelX: 12,
      pupilTravelY: 9,
      stretchY: 0.075,
      squashX: 0.05,
      rotateDeg: 3,
    }),
  ),
  yellow: toFigureStyle(
    resolveCharacterMotion(pointerCurrent, {
      bodyShiftX: 30,
      bodyShiftY: 11,
      pupilTravelX: 13,
      pupilTravelY: 10,
      stretchY: 0.082,
      squashX: 0.05,
      rotateDeg: 3.3,
    }),
  ),
}));

const stageStyle = computed(() => ({
  "--stage-shift-x": `${stageMotion.value.shiftX}px`,
  "--stage-shift-y": `${stageMotion.value.shiftY + stageMotion.value.offsetY}px`,
}));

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

watch(
  () => props.activeTab,
  () => {
    focusedPasswordElement.value = null;
  },
);

onMounted(() => {
  if (typeof window === "undefined") {
    return;
  }
  if (typeof window.matchMedia === "function") {
    reduceMotionQuery = window.matchMedia("(prefers-reduced-motion: reduce)");
    reduceMotion.value = reduceMotionQuery.matches;
    if (reduceMotionQuery.addEventListener) {
      reduceMotionQuery.addEventListener("change", onReduceMotionChange);
    } else {
      reduceMotionQuery.addListener(onReduceMotionChange);
    }
  } else {
    reduceMotion.value = false;
  }
  window.addEventListener("mousemove", onWindowMouseMove);
  window.addEventListener("mouseleave", resetPointerMotion);
  window.addEventListener("blur", resetPointerMotion);
});

onUnmounted(() => {
  if (typeof window === "undefined") {
    return;
  }
  window.removeEventListener("mousemove", onWindowMouseMove);
  window.removeEventListener("mouseleave", resetPointerMotion);
  window.removeEventListener("blur", resetPointerMotion);
  if (reduceMotionQuery) {
    if (reduceMotionQuery.removeEventListener) {
      reduceMotionQuery.removeEventListener("change", onReduceMotionChange);
    } else {
      reduceMotionQuery.removeListener(onReduceMotionChange);
    }
  }
  if (animationFrameId) {
    window.cancelAnimationFrame(animationFrameId);
    animationFrameId = 0;
  }
});
</script>

<style scoped>
.auth-shell {
  --auth-panel-padding-y: clamp(18px, 2.8vh, 34px);
  --auth-panel-padding-x: clamp(20px, 2.2vw, 36px);
  --auth-logo-size: clamp(44px, 5vh, 56px);
  --auth-logo-radius: clamp(14px, 1.8vh, 18px);
  --auth-logo-font-size: clamp(18px, 2.2vh, 24px);
  --auth-panel-head-gap: clamp(14px, 2vh, 28px);
  --auth-panel-head-margin: clamp(14px, 1.8vh, 24px);
  --auth-tab-height: clamp(36px, 4.4vh, 42px);
  --auth-form-gap: clamp(10px, 1.6vh, 18px);
  --auth-field-gap: clamp(6px, 0.9vh, 10px);
  --auth-label-size: clamp(13px, 1.55vh, 15px);
  --auth-input-height: clamp(44px, 5.5vh, 58px);
  --auth-input-radius: clamp(16px, 2vh, 22px);
  --auth-input-font-size: clamp(13px, 1.65vh, 15px);
  --auth-help-size: clamp(12px, 1.5vh, 14px);
  --auth-feedback-padding-y: clamp(10px, 1.2vh, 12px);
  --auth-feedback-padding-x: clamp(12px, 1.2vw, 14px);
  --auth-submit-height: clamp(46px, 5.8vh, 60px);
  --auth-submit-font-size: clamp(15px, 2vh, 18px);
  min-height: 100vh;
  height: 100vh;
  display: grid;
  grid-template-columns: minmax(0, 1.15fr) minmax(420px, 0.85fr);
  gap: 26px;
  padding: 24px;
  box-sizing: border-box;
  overflow: hidden;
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
  height: calc(100vh - 48px);
}

.auth-stage {
  background:
    radial-gradient(circle at top center, rgba(124, 153, 255, 0.18), transparent 36%),
    linear-gradient(180deg, rgba(248, 249, 252, 0.95), rgba(221, 230, 248, 0.92));
  border: 1px solid rgba(185, 199, 235, 0.72);
  box-shadow: inset 0 0 120px rgba(255, 255, 255, 0.86), 0 28px 80px rgba(57, 77, 123, 0.14);
}

.auth-stage-characters {
  position: absolute;
  inset: 0;
  pointer-events: none;
  transform: translate3d(var(--stage-shift-x, 0px), var(--stage-shift-y, 58px), 0);
  will-change: transform;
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
  width: var(--auth-logo-size);
  height: var(--auth-logo-size);
  border-radius: var(--auth-logo-radius);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  background: #141d33;
  color: #f4f7ff;
  font-size: var(--auth-logo-font-size);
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
  font-size: clamp(16px, 2vh, 18px);
  color: #1e2638;
}

.auth-brand-copy span,
.auth-logo-copy span {
  color: #5b667d;
  letter-spacing: 0.16em;
  font-size: clamp(10px, 1.3vh, 12px);
}

.auth-figure {
  position: absolute;
  bottom: 120px;
  border-radius: 32px;
  box-shadow: 0 28px 46px rgba(35, 43, 78, 0.18);
  transform:
    translate3d(var(--figure-shift-x, 0px), var(--figure-shift-y, 0px), 0)
    rotate(var(--figure-tilt, 0deg))
    scaleX(var(--figure-scale-x, 1))
    scaleY(var(--figure-scale-y, 1));
  transform-origin: center bottom;
  will-change: transform;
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
  transform: translate(var(--pupil-x, 0px), var(--pupil-y, 0px));
  will-change: transform;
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
  display: flex;
  flex-direction: column;
  padding: var(--auth-panel-padding-y) var(--auth-panel-padding-x);
  background: rgba(255, 255, 255, 0.88);
  border: 1px solid rgba(211, 221, 239, 0.88);
  box-shadow: 0 18px 60px rgba(40, 52, 88, 0.12);
  backdrop-filter: blur(12px);
}

.auth-panel-head {
  display: grid;
  gap: var(--auth-panel-head-gap);
  margin-bottom: var(--auth-panel-head-margin);
  flex: 0 0 auto;
}

.auth-logo {
  display: inline-flex;
  align-items: center;
  gap: 14px;
}

.auth-tabs {
  display: inline-grid;
  grid-template-columns: repeat(2, minmax(96px, 120px));
  gap: 6px;
  padding: 6px;
  margin: 0 auto;
  border-radius: 18px;
  background: #f3f4f7;
}

.auth-tab {
  min-height: var(--auth-tab-height);
  border: none;
  border-radius: 14px;
  background: transparent;
  color: #516076;
  font-size: clamp(13px, 1.7vh, 15px);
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
  gap: var(--auth-form-gap);
  flex: 1 1 auto;
  min-height: 0;
  overflow: hidden;
  padding-bottom: 4px;
  align-content: start;
}

.auth-field {
  display: grid;
  gap: var(--auth-field-gap);
}

.auth-field span {
  color: #46536b;
  font-size: var(--auth-label-size);
  font-weight: 700;
}

.auth-field input {
  min-height: var(--auth-input-height);
  border-radius: var(--auth-input-radius);
  border: 1px solid #d4dcec;
  background: rgba(255, 255, 255, 0.9);
  padding: 0 clamp(16px, 1.6vw, 22px);
  font-size: var(--auth-input-font-size);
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
  font-size: var(--auth-help-size);
  line-height: 1.42;
}

.auth-feedback {
  margin: -4px 0 0;
  padding: var(--auth-feedback-padding-y) var(--auth-feedback-padding-x);
  border-radius: 16px;
  font-size: var(--auth-help-size);
  line-height: 1.42;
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
  min-height: var(--auth-submit-height);
  border: none;
  border-radius: clamp(16px, 2vh, 22px);
  color: #ffffff;
  font-size: var(--auth-submit-font-size);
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
    height: auto;
    grid-template-columns: 1fr;
    overflow: visible;
  }

  .auth-stage {
    height: 420px;
  }

  .auth-panel {
    height: auto;
    min-height: auto;
    overflow: visible;
  }

  .auth-form {
    overflow: visible;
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
    height: auto;
  }

  .auth-stage {
    height: 320px;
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

  .auth-stage-characters {
    transform:
      translate3d(var(--stage-shift-x, 0px), var(--stage-shift-y, 58px), 0)
      scale(0.74);
    transform-origin: center bottom;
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
