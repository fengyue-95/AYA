<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from "vue";

const taskInput = ref("");
const currentSessionId = ref<string | null>(null);
const currentUserId = ref<number | null>(null);
const creatingSession = ref(false);
const sending = ref(false);

type ChatMessage = {
  role: "system" | "user" | "assistant";
  content: string;
};

type BrowserStepRecord = {
  step: number;
  action: string;
  url: string;
};

type AgentWsStatusEvent = {
  type: "status";
  status: string;
  message?: string;
};

type AgentWsStepEvent = {
  type: "step";
  step: number;
  command?: string;
  action?: string;
  success?: boolean;
  message?: string;
  before_url?: string;
  after_url?: string;
  page_changed?: boolean;
  reflection_hint_used?: boolean;
  url?: string;
  title?: string;
  thinking?: string;
  next_goal?: string;
  actions?: Array<Record<string, unknown>>;
};

type AgentWsFrameEvent = {
  type: "frame";
  step: number;
  image_base64: string;
  image_mime?: string;
  url?: string;
};

type AgentWsDoneEvent = {
  type: "done";
  result: Record<string, unknown> | null;
};

type AgentWsEvent = AgentWsStatusEvent | AgentWsStepEvent | AgentWsFrameEvent | AgentWsDoneEvent;

const messages = ref<ChatMessage[]>([]);
const hasMessages = computed(() => messages.value.length > 0);

const browserPanelOpen = ref(false);
const browserAgentGoal = ref("我想知道 playwright 的安装方式");
const browserAgentUseStartUrl = ref(false);
const browserAgentStartUrl = ref("https://playwright.dev");
const browserAgentMaxSteps = ref(15);
const browserAgentHeadless = ref(true);
const browserAgentRunning = ref(false);
const browserAgentStatus = ref("idle");
const browserAgentError = ref("");
const browserAgentFrame = ref<string | null>(null);
const browserAgentLogs = ref<BrowserStepRecord[]>([]);
const browserAgentResult = ref<Record<string, unknown> | null>(null);
const browserAgentSocket = ref<WebSocket | null>(null);
const browserAgentStartedFromChat = ref(false);

const wsEndpoint = computed(() => {
  const protocol = window.location.protocol === "https:" ? "wss" : "ws";
  return `${protocol}://${window.location.host}/ws/playwright-agent`;
});

const currentPreviewUrl = computed(() => {
  const logs = browserAgentLogs.value;
  if (logs.length > 0) {
    return logs[logs.length - 1].url;
  }
  if (browserAgentUseStartUrl.value && browserAgentStartUrl.value.trim()) {
    return browserAgentStartUrl.value.trim();
  }
  return "等待页面加载";
});

const createSession = async () => {
  if (creatingSession.value) {
    return;
  }
  creatingSession.value = true;
  try {
    const resp = await fetch("/api/sessions", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ user_id: 19950617 }),
    });
    if (!resp.ok) {
      throw new Error(`创建会话失败: ${resp.status}`);
    }
    const data = (await resp.json()) as {
      session_id: string;
      user_id: number;
    };
    currentSessionId.value = data.session_id;
    currentUserId.value = data.user_id;
    console.info("新建会话成功", data);
  } catch (err) {
    console.error("新建会话失败", err);
  } finally {
    creatingSession.value = false;
  }
};

const appendAssistantMessage = (content: string) => {
  const text = content.trim();
  if (!text) {
    return;
  }
  messages.value = [...messages.value, { role: "assistant", content: text }];
};

const sendChat = async () => {
  const content = taskInput.value.trim();
  if (!content || sending.value) {
    return;
  }
  sending.value = true;
  try {
    messages.value = [...messages.value, { role: "user", content }];
    // 当前阶段：聊天发送后默认直接触发浏览器 Agent 执行。
    // 后续可在这里加入“是否需要工具调用”的判断分流逻辑。
    startBrowserAgent(content, true);
    taskInput.value = "";
  } catch (err) {
    console.error("发送失败", err);
  } finally {
    sending.value = false;
  }
};

const resetBrowserAgentRuntime = () => {
  browserAgentStatus.value = "idle";
  browserAgentError.value = "";
  browserAgentFrame.value = null;
  browserAgentLogs.value = [];
  browserAgentResult.value = null;
};

const autoCloseBrowserPanelAfterFinish = () => {
  browserPanelOpen.value = false;
  if (browserAgentSocket.value) {
    browserAgentSocket.value.close();
    browserAgentSocket.value = null;
  }
};

const stopBrowserAgent = () => {
  if (browserAgentSocket.value) {
    browserAgentSocket.value.close();
    browserAgentSocket.value = null;
  }
  browserAgentRunning.value = false;
  browserAgentStartedFromChat.value = false;
};

const detectFrameMime = (imageBase64: string, hintedMime?: string) => {
  if (hintedMime && hintedMime.trim()) {
    return hintedMime;
  }
  if (imageBase64.startsWith("iVBOR")) {
    return "image/png";
  }
  if (imageBase64.startsWith("/9j/")) {
    return "image/jpeg";
  }
  if (imageBase64.startsWith("R0lGOD")) {
    return "image/gif";
  }
  return "image/png";
};

const formatStepAction = (action?: string, actions?: Array<Record<string, unknown>>) => {
  if (action && action.trim()) {
    return action.trim();
  }
  if (!actions || actions.length === 0) {
    return "执行动作";
  }
  const lines: string[] = [];
  for (const item of actions) {
    const entries = Object.entries(item || {});
    if (entries.length === 0) {
      continue;
    }
    const [actionName, actionPayload] = entries[0];
    if (actionPayload && typeof actionPayload === "object") {
      const payloadText = JSON.stringify(actionPayload);
      lines.push(
        `${actionName} ${payloadText.length > 72 ? `${payloadText.slice(0, 72)}...` : payloadText}`,
      );
      continue;
    }
    lines.push(actionName);
  }
  if (lines.length === 0) {
    return "执行动作";
  }
  return lines.join(" | ");
};

const extractBrowserResultText = (result: Record<string, unknown> | null) => {
  if (!result) {
    return "浏览器任务已结束。";
  }
  const text = result.text;
  if (typeof text === "string" && text.trim()) {
    return text.trim();
  }
  const answer = result.answer;
  if (typeof answer === "string" && answer.trim()) {
    return answer.trim();
  }
  const compact = JSON.stringify(result);
  return compact && compact !== "{}"
    ? `浏览器任务已完成：${compact.slice(0, 600)}`
    : "浏览器任务已结束。";
};

const handleBrowserAgentEvent = (event: AgentWsEvent) => {
  if (event.type === "status") {
    browserAgentStatus.value = event.status;
    if (event.status === "running") {
      browserAgentRunning.value = true;
    }
    if (event.status === "error") {
      browserAgentRunning.value = false;
      const rawMessage = event.message || "浏览器任务执行失败";
      browserAgentError.value = rawMessage.includes("Target page, context or browser has been closed")
        ? "浏览器页面已关闭，任务已中断。"
        : rawMessage;
      if (browserAgentStartedFromChat.value) {
        appendAssistantMessage(`浏览器任务失败：${browserAgentError.value}`);
        browserAgentStartedFromChat.value = false;
      }
      autoCloseBrowserPanelAfterFinish();
    }
    if (event.status === "done") {
      browserAgentRunning.value = false;
    }
    return;
  }

  if (event.type === "step") {
    browserAgentLogs.value = [
      ...browserAgentLogs.value,
      {
        step: event.step,
        action: formatStepAction(event.action, event.actions),
        url: event.after_url || event.url || currentPreviewUrl.value,
      },
    ];
    return;
  }

  if (event.type === "frame") {
    const mime = detectFrameMime(event.image_base64, event.image_mime);
    browserAgentFrame.value = `data:${mime};base64,${event.image_base64}`;
    return;
  }

  browserAgentResult.value = event.result;
  browserAgentRunning.value = false;
  if (browserAgentStartedFromChat.value) {
    const answer = extractBrowserResultText(event.result);
    appendAssistantMessage(answer);
    browserAgentStartedFromChat.value = false;
  }
  autoCloseBrowserPanelAfterFinish();
};

const startBrowserAgent = (goalInput?: string, startedFromChat = false) => {
  const goal = (goalInput ?? browserAgentGoal.value).trim();
  if (!goal) {
    return;
  }
  if (browserAgentRunning.value) {
    stopBrowserAgent();
  }
  browserAgentGoal.value = goal;
  browserAgentStartedFromChat.value = startedFromChat;
  resetBrowserAgentRuntime();
  browserPanelOpen.value = true;

  const socket = new WebSocket(wsEndpoint.value);
  browserAgentSocket.value = socket;

  socket.onopen = () => {
    const requestHeadless = startedFromChat ? true : browserAgentHeadless.value;
    const startUrl = browserAgentStartUrl.value.trim();
    const payload: Record<string, unknown> = {
      type: "start",
      goal,
      max_steps: browserAgentMaxSteps.value,
      headless: requestHeadless,
      search_fallback: true,
    };
    if (browserAgentUseStartUrl.value && startUrl) {
      payload.start_url = startUrl;
    }
    socket.send(JSON.stringify(payload));
  };

  socket.onmessage = (messageEvent: MessageEvent<string>) => {
    try {
      const data = JSON.parse(messageEvent.data) as AgentWsEvent;
      handleBrowserAgentEvent(data);
    } catch (error) {
      browserAgentError.value = `WebSocket 消息解析失败: ${String(error)}`;
      browserAgentRunning.value = false;
    }
  };

  socket.onerror = () => {
    browserAgentError.value = "WebSocket 连接异常";
    browserAgentRunning.value = false;
    if (browserAgentStartedFromChat.value) {
      appendAssistantMessage(browserAgentError.value);
      browserAgentStartedFromChat.value = false;
    }
  };

  socket.onclose = () => {
    browserAgentSocket.value = null;
    browserAgentRunning.value = false;
  };
};

const openBrowserPanel = () => {
  browserPanelOpen.value = true;
};

const closeBrowserPanel = () => {
  browserPanelOpen.value = false;
  stopBrowserAgent();
};

onMounted(() => {
  if (!currentSessionId.value) {
    createSession();
  }
});

onBeforeUnmount(() => {
  stopBrowserAgent();
});
</script>

<template>
  <div class="manus-shell">
    <aside class="sidebar">
      <div class="brand">
        <span class="brand-icon">✽</span>
        <span>AYA</span>
      </div>
      <div class="nav-group">
        <button class="nav-item active" @click="createSession" :disabled="creatingSession">
          <span class="nav-dot" />
          新建任务
        </button>
        <button class="nav-item">
          <span class="nav-dot" />
          Agents
        </button>
        <button class="nav-item">
          <span class="nav-dot" />
          搜索
        </button>
        <button class="nav-item">
          <span class="nav-dot" />
          库
        </button>
      </div>

      <div class="section">
        <div class="section-header">
          <span>所有任务</span>
          <button class="icon-btn">≡</button>
        </div>
        <div class="task-list">
          <div class="task-item active">
            <span class="task-dot active" />
            5天新疆旅行计划
          </div>
          <div class="task-item">
            <span class="task-dot" />
            我想买一台笔记本电脑
          </div>
          <div class="task-item">
            <span class="task-dot" />
            南京到杭州自驾或高铁4-5日游计划
          </div>
        </div>
      </div>

    </aside>

    <main class="main" :class="{ 'with-agent': browserPanelOpen }">
      <header class="topbar">
        <div class="top-left">
          <span class="plan-name">AYA 1.6 Lite</span>
          <span class="chev">▾</span>
        </div>
        <div class="top-actions">
          <button class="agent-launch-btn" @click="openBrowserPanel">
            浏览器预览
          </button>
          <button class="icon-btn circle">🔔</button>
          <div class="credit-pill">✦ 1,230</div>
          <div class="avatar">月</div>
        </div>
      </header>

      <div class="workspace" :class="{ 'with-agent': browserPanelOpen }">
      <div class="workspace-main">
      <div class="main-center" :class="{ active: hasMessages }">
        <section v-if="!hasMessages" class="hero">
          <div class="hero-badge">
            <span>免费计划</span>
            <span class="divider" />
            <button>开始免费试用</button>
          </div>

          <h1>我能为你做什么？</h1>

          <div class="hero-input">
            <textarea
              v-model="taskInput"
              rows="2"
              placeholder="分配一个任务或提出任何问题"
            />
            <div class="input-actions">
              <div class="input-icons">
                <button class="circle-btn">+</button>
                <button class="circle-btn">🔌</button>
                <button class="circle-btn">🧩</button>
              </div>
              <div class="input-right">
                <div class="input-voice">
                  <button class="icon-btn ghost">💬</button>
                  <button class="icon-btn ghost">🎤</button>
                  <button
                    class="send-btn"
                    :class="{ muted: !taskInput.trim() || sending }"
                    :disabled="!taskInput.trim() || sending"
                    @click="sendChat"
                  >
                    ↑
                  </button>
                </div>
              </div>
            </div>
          </div>

          <div class="chip-row">
            <button class="chip">
              <span>🧳</span>
              制作幻灯片
            </button>
            <button class="chip">
              <span>🧩</span>
              创建网站
            </button>
            <button class="chip">
              <span>📱</span>
              开发应用
            </button>
            <button class="chip">
              <span>✏️</span>
              设计
            </button>
            <button class="chip">更多</button>
          </div>
        </section>
        <section v-else class="chat-view">
          <div class="chat-scroll">
            <div
              v-for="(msg, index) in messages"
              :key="`${msg.role}-${index}`"
              class="chat-bubble"
              :class="msg.role"
            >
              {{ msg.content }}
            </div>
          </div>

          <div class="composer">
            <div class="hero-input compact">
              <textarea
                v-model="taskInput"
                rows="2"
                placeholder="发送消息给 Manus"
              />
              <div class="input-actions">
                <div class="input-icons">
                  <button class="circle-btn">+</button>
                  <button class="circle-btn">🔌</button>
                  <button class="circle-btn">🧩</button>
                </div>
                <div class="input-right">
                  <div class="input-voice">
                    <button class="icon-btn ghost">💬</button>
                    <button class="icon-btn ghost">🎤</button>
                    <button
                      class="send-btn"
                      :class="{ muted: !taskInput.trim() || sending }"
                      :disabled="!taskInput.trim() || sending"
                      @click="sendChat"
                    >
                      ↑
                    </button>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </section>
      </div>
      </div>

      <aside v-if="browserPanelOpen" class="agent-drawer">
        <div class="agent-panel">
          <div class="agent-panel-head">
            <div>
              <div class="agent-panel-title">Playwright 实时操作面板</div>
              <div class="agent-panel-subtitle">
                状态：{{ browserAgentStatus }}
              </div>
            </div>
            <button class="icon-btn" @click="closeBrowserPanel">
              关闭
            </button>
          </div>

          <div class="agent-form">
            <label class="agent-field">
              <span>任务目标</span>
              <textarea v-model="browserAgentGoal" rows="2" />
            </label>

            <div class="agent-form-row">
              <label class="agent-check">
                <input v-model="browserAgentUseStartUrl" type="checkbox" />
                <span>指定 start_url</span>
              </label>
              <label class="agent-check">
                <input v-model="browserAgentHeadless" type="checkbox" />
                <span>无头模式</span>
              </label>
            </div>

            <label v-if="browserAgentUseStartUrl" class="agent-field">
              <span>起始页面</span>
              <input
                v-model="browserAgentStartUrl"
                type="text"
                placeholder="https://playwright.dev"
              />
            </label>

            <div class="agent-form-row">
              <label class="agent-field slim">
                <span>最大步数</span>
                <input v-model.number="browserAgentMaxSteps" type="number" min="1" max="100" />
              </label>
              <div class="agent-actions">
                <button
                  class="agent-run-btn"
                  :disabled="browserAgentRunning || !browserAgentGoal.trim()"
                  @click="startBrowserAgent"
                >
                  {{ browserAgentRunning ? "执行中..." : "开始执行" }}
                </button>
                <button
                  class="agent-stop-btn"
                  :disabled="!browserAgentRunning"
                  @click="stopBrowserAgent"
                >
                  停止
                </button>
              </div>
            </div>
          </div>

          <div class="agent-content">
            <div class="agent-view">
              <div class="agent-view-url">{{ currentPreviewUrl }}</div>
              <div class="agent-view-body">
                <img
                  v-if="browserAgentFrame"
                  :src="browserAgentFrame"
                  alt="browser-use preview"
                />
                <div v-else class="agent-view-placeholder">
                  等待浏览器画面...
                </div>
              </div>
            </div>

            <div class="agent-log">
              <div class="agent-log-title">步骤轨迹</div>
              <div class="agent-log-list">
                <div
                  v-for="item in browserAgentLogs"
                  :key="`agent-step-${item.step}`"
                  class="agent-log-item"
                >
                  <div class="agent-log-line">
                    <strong>#{{ item.step }}</strong>
                    <span>{{ item.action }}</span>
                  </div>
                  <div class="agent-log-meta">
                    {{ item.url }}
                  </div>
                </div>
              </div>
              <div v-if="browserAgentError" class="agent-error">
                {{ browserAgentError }}
              </div>
            </div>
          </div>
        </div>
      </aside>
      </div>
    </main>
  </div>
</template>

<style scoped>
.manus-shell {
  display: grid;
  grid-template-columns: 260px minmax(0, 1fr);
  min-height: 100vh;
}

.sidebar {
  background: #f3f2ef;
  border-right: 1px solid rgba(22, 22, 22, 0.08);
  padding: 24px 18px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.brand {
  font-weight: 700;
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 18px;
}

.brand-icon {
  display: inline-flex;
  width: 24px;
  height: 24px;
  align-items: center;
  justify-content: center;
  border-radius: var(--radius-sm);
  background: #fff;
  border: 1px solid rgba(22, 22, 22, 0.12);
  box-shadow: var(--shadow-mini);
}

.nav-group {
  display: grid;
  gap: 6px;
  margin-top: 4px;
}

.nav-item {
  background: transparent;
  border: none;
  text-align: left;
  padding: 10px 14px;
  border-radius: var(--radius-md);
  display: flex;
  align-items: center;
  gap: 10px;
  color: #2a2a2a;
  cursor: pointer;
  font-size: 14px;
}

.nav-item.active {
  background: #ffffff;
  box-shadow: var(--shadow-mini);
  font-weight: 600;
}

.nav-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #a0a0a0;
}

.section {
  display: grid;
  gap: 8px;
  color: #6a6a6a;
  margin-top: 8px;
}

.section-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 11px;
  text-transform: uppercase;
  letter-spacing: 0.08em;
  color: #909090;
}

.task-list {
  display: grid;
  gap: 8px;
}

.task-item {
  padding: 10px 12px;
  border-radius: var(--radius-md);
  background: transparent;
  display: flex;
  align-items: center;
  gap: 8px;
  color: #333;
  font-size: 13px;
}

.task-item.active {
  background: #ffffff;
  border: 1px solid rgba(22, 22, 22, 0.08);
  box-shadow: var(--shadow-mini);
}

.task-dot {
  width: 10px;
  height: 10px;
  border-radius: 50%;
  border: 2px solid #c8c8c8;
}

.task-dot.active {
  border-color: var(--accent);
}

.main {
  --agent-drawer-width: min(980px, 54vw);
  padding: 22px 42px 36px;
  display: flex;
  flex-direction: column;
  gap: 24px;
  min-height: 100vh;
  position: relative;
}

.topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  position: absolute;
  top: 22px;
  left: 42px;
  right: 42px;
}

.main.with-agent .topbar {
  right: calc(42px + var(--agent-drawer-width));
}

.workspace {
  display: flex;
  flex: 1;
  min-height: 0;
  width: 100%;
}

.workspace-main {
  flex: 1;
  min-width: 0;
}

.top-left {
  display: flex;
  align-items: center;
  gap: 6px;
  font-weight: 600;
  font-size: 18px;
}

.chev {
  font-size: 14px;
  color: var(--muted);
}

.icon-btn {
  border: 1px solid rgba(22, 22, 22, 0.12);
  background: #fff;
  border-radius: var(--radius-sm);
  padding: 6px 10px;
  cursor: pointer;
  box-shadow: var(--shadow-mini);
}

.main-center {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
}

.main-center.active {
  align-items: stretch;
}

.hero {
  display: grid;
  justify-items: center;
  text-align: center;
  gap: 18px;
  width: min(720px, 92%);
}

.hero h1 {
  font-size: 36px;
  margin: 0;
  letter-spacing: 0.02em;
}

.hero-input {
  width: min(620px, 92%);
  background: #fff;
  border: 1px solid rgba(22, 22, 22, 0.08);
  border-radius: var(--radius-lg);
  padding: 18px 18px 14px;
  box-shadow: var(--shadow-card);
}

.hero-input textarea {
  width: 100%;
  border: none;
  resize: none;
  font-family: inherit;
  font-size: 15px;
  outline: none;
  min-height: 64px;
}

.hero-input.compact {
  width: min(760px, 96%);
}

.hero-input.compact textarea {
  min-height: 56px;
}

.input-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 10px;
}

.input-icons {
  display: flex;
  gap: 8px;
}

.circle-btn {
  width: 30px;
  height: 30px;
  border-radius: 50%;
  border: 1px solid rgba(22, 22, 22, 0.12);
  background: #fff;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  box-shadow: var(--shadow-mini);
}

.input-right {
  display: flex;
  align-items: center;
  gap: 12px;
  font-size: 12px;
  color: var(--muted);
}

.input-voice {
  display: flex;
  align-items: center;
  gap: 6px;
}

.send-btn {
  width: 34px;
  height: 34px;
  border-radius: 50%;
  border: none;
  background: var(--accent);
  color: #fff;
  cursor: pointer;
  font-weight: 700;
  box-shadow: var(--shadow-mini);
}

.send-btn.muted {
  background: #e6e6e6;
  color: #9c9c9c;
}

.chat-view {
  display: flex;
  flex-direction: column;
  gap: 16px;
  width: min(900px, 92%);
  margin: 80px auto 0;
  height: calc(100vh - 140px);
}

.chat-scroll {
  flex: 1;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 4px 8px 12px;
}

.chat-bubble {
  max-width: min(72ch, 82%);
  padding: 12px 16px;
  border-radius: 18px;
  background: #fff;
  border: 1px solid rgba(22, 22, 22, 0.08);
  box-shadow: var(--shadow-mini);
  font-size: 15px;
  line-height: 1.5;
}

.chat-bubble.user {
  align-self: flex-end;
}

.chat-bubble.assistant {
  align-self: flex-start;
  background: #f7f6f4;
}

.composer {
  display: flex;
  justify-content: center;
  padding-bottom: 10px;
}


@media (max-width: 1200px) {
  .manus-shell {
    grid-template-columns: 220px 1fr;
  }
}

@media (max-width: 900px) {
  .manus-shell {
    grid-template-columns: 1fr;
  }

  .sidebar {
    display: none;
  }
}

.hero-badge {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  background: #fff;
  border: 1px solid rgba(22, 22, 22, 0.08);
  border-radius: 999px;
  padding: 6px 12px;
  font-size: 12px;
  color: #5a5a5a;
  box-shadow: var(--shadow-mini);
}

.hero-badge .divider {
  width: 1px;
  height: 16px;
  background: rgba(22, 22, 22, 0.12);
}

.hero-badge button {
  border: none;
  background: transparent;
  color: var(--accent);
  font-weight: 600;
  cursor: pointer;
}
.icon-btn.circle {
  border-radius: 50%;
  width: 34px;
  height: 34px;
  padding: 0;
}

.icon-btn.ghost {
  background: #fff;
  border-color: rgba(22, 22, 22, 0.1);
  box-shadow: none;
}

.top-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}

.credit-pill {
  background: #fff;
  border: 1px solid rgba(22, 22, 22, 0.12);
  padding: 6px 12px;
  border-radius: 999px;
  font-weight: 600;
  font-size: 13px;
}

.avatar {
  width: 32px;
  height: 32px;
  border-radius: 50%;
  background: #2f7dff;
  color: #fff;
  display: flex;
  align-items: center;
  justify-content: center;
  font-weight: 600;
}

.chip-row {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
  justify-content: center;
}

.chip {
  border: 1px solid rgba(22, 22, 22, 0.12);
  background: #fff;
  padding: 6px 14px;
  border-radius: 999px;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  box-shadow: var(--shadow-mini);
}

.agent-launch-btn {
  border: 1px solid rgba(22, 22, 22, 0.12);
  background: linear-gradient(135deg, #0e2d5c, #2268cc);
  color: #fff;
  padding: 8px 14px;
  border-radius: 999px;
  cursor: pointer;
  font-weight: 600;
}

.agent-drawer {
  flex: 0 0 var(--agent-drawer-width);
  width: var(--agent-drawer-width);
  min-width: 360px;
  max-width: 980px;
  border-left: 1px solid rgba(33, 82, 150, 0.24);
  box-shadow: -18px 0 40px rgba(12, 24, 46, 0.2);
  animation: agentDrawerIn 0.22s ease-out;
}

.agent-panel {
  width: 100%;
  height: calc(100vh - 22px - 36px);
  max-height: none;
  background: linear-gradient(165deg, #f9fbff 0%, #f2f6ff 48%, #f7f7fa 100%);
  border-radius: 0;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}

@keyframes agentDrawerIn {
  from {
    transform: translateX(100%);
    opacity: 0.7;
  }
  to {
    transform: translateX(0);
    opacity: 1;
  }
}

.agent-panel-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 16px 20px;
  background: rgba(255, 255, 255, 0.8);
  border-bottom: 1px solid rgba(22, 22, 22, 0.1);
}

.agent-panel-title {
  font-size: 18px;
  font-weight: 700;
}

.agent-panel-subtitle {
  margin-top: 4px;
  color: #556;
  font-size: 13px;
}

.agent-form {
  padding: 14px 20px 12px;
  border-bottom: 1px solid rgba(22, 22, 22, 0.08);
  background: rgba(255, 255, 255, 0.65);
  display: grid;
  gap: 10px;
}

.agent-form-row {
  display: flex;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
}

.agent-field {
  display: grid;
  gap: 6px;
  font-size: 13px;
  color: #445;
  width: 100%;
}

.agent-field textarea,
.agent-field input {
  width: 100%;
  border: 1px solid rgba(22, 22, 22, 0.16);
  border-radius: 10px;
  padding: 10px 12px;
  background: rgba(255, 255, 255, 0.88);
  font-family: inherit;
  font-size: 14px;
}

.agent-field.slim {
  width: 150px;
}

.agent-check {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: #334;
}

.agent-actions {
  margin-left: auto;
  display: inline-flex;
  gap: 10px;
}

.agent-run-btn,
.agent-stop-btn {
  border: 1px solid rgba(22, 22, 22, 0.15);
  border-radius: 10px;
  padding: 9px 14px;
  font-weight: 600;
  cursor: pointer;
}

.agent-run-btn {
  background: #1f66d2;
  color: #fff;
}

.agent-stop-btn {
  background: #fff;
  color: #2c2c2c;
}

.agent-run-btn:disabled,
.agent-stop-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.agent-content {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: minmax(0, 1fr) 340px;
}

.agent-view {
  padding: 16px;
  display: grid;
  grid-template-rows: auto 1fr;
  gap: 10px;
}

.agent-view-url {
  background: #fff;
  border: 1px solid rgba(22, 22, 22, 0.14);
  border-radius: 10px;
  padding: 8px 10px;
  font-size: 12px;
  color: #445;
  word-break: break-all;
}

.agent-view-body {
  border-radius: 12px;
  border: 1px solid rgba(22, 22, 22, 0.14);
  background: radial-gradient(circle at 20% 0%, #2d3950 0%, #161b2a 64%);
  overflow: hidden;
  min-height: 320px;
  display: flex;
  align-items: center;
  justify-content: center;
}

.agent-view-body img {
  width: 100%;
  height: 100%;
  object-fit: contain;
  display: block;
}

.agent-view-placeholder {
  color: rgba(245, 248, 255, 0.88);
  font-size: 14px;
}

.agent-log {
  border-left: 1px solid rgba(22, 22, 22, 0.08);
  background: rgba(255, 255, 255, 0.74);
  display: grid;
  grid-template-rows: auto 1fr auto auto;
  min-height: 0;
}

.agent-log-title {
  padding: 14px 14px 10px;
  font-size: 14px;
  font-weight: 700;
  border-bottom: 1px solid rgba(22, 22, 22, 0.08);
}

.agent-log-list {
  min-height: 0;
  overflow-y: auto;
  padding: 10px;
  display: grid;
  gap: 8px;
}

.agent-log-item {
  background: #fff;
  border: 1px solid rgba(22, 22, 22, 0.11);
  border-radius: 10px;
  padding: 8px 10px;
  display: grid;
  gap: 4px;
}

.agent-log-item.fail {
  border-color: rgba(185, 72, 72, 0.48);
  background: rgba(255, 241, 241, 0.88);
}

.agent-log-line {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
}

.agent-log-meta {
  font-size: 12px;
  color: #576173;
  word-break: break-all;
}

.agent-answer {
  margin: 0 10px 10px;
  padding: 10px;
  border-radius: 10px;
  background: #e9f7ea;
  border: 1px solid #9dd5a1;
  font-size: 13px;
  line-height: 1.5;
}

.agent-error {
  margin: 0 10px 10px;
  padding: 10px;
  border-radius: 10px;
  background: #ffecef;
  border: 1px solid #e9a3ab;
  color: #8a2e37;
  font-size: 13px;
}

@media (max-width: 980px) {
  .main.with-agent .topbar {
    right: 42px;
  }

  .workspace {
    flex-direction: column;
  }

  .agent-drawer {
    flex: 0 0 auto;
    width: 100%;
    min-width: 0;
    max-width: none;
    border-left: none;
    border-top: 1px solid rgba(33, 82, 150, 0.24);
    box-shadow: 0 -12px 28px rgba(12, 24, 46, 0.14);
  }

  .agent-panel {
    height: auto;
    min-height: 62vh;
  }

  .agent-content {
    grid-template-columns: 1fr;
  }

  .agent-log {
    border-left: none;
    border-top: 1px solid rgba(22, 22, 22, 0.08);
  }
}

</style>
