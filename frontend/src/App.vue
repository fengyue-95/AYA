<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, toRefs } from "vue";

type StepEvent = {
  type: "step";
  step: number;
  url?: string | null;
  title?: string | null;
  thinking?: string | null;
  next_goal?: string | null;
  actions?: Array<Record<string, unknown>> | null;
};

type FrameEvent = {
  type: "frame";
  step: number;
  image_base64: string;
  url?: string | null;
};

type StatusEvent = {
  type: "status";
  status: "ready" | "running" | "done" | "error";
  message?: string | null;
};

type DoneEvent = {
  type: "done";
  result?: Record<string, unknown> | null;
};

type WsEvent = StepEvent | FrameEvent | StatusEvent | DoneEvent;

const wsUrl = import.meta.env.VITE_BROWSER_USE_WS_URL || "ws://localhost:8000/ws/browser-use";

const taskInput = ref(
  "打开 https://cn.vuejs.org/guide/essentials/computed，获取页面里所有的 h2 标签文本及所有的 a 标签文本（以及它的 href）。"
);

const schema = {
  type: "object",
  properties: {
    h2: { type: "array", items: { type: "string" } },
    links: {
      type: "array",
      items: {
        type: "object",
        properties: {
          text: { type: "string" },
          href: { type: "string" }
        },
        required: ["text", "href"],
        additionalProperties: false
      }
    }
  },
  required: ["h2", "links"],
  additionalProperties: false
};

const state = reactive({
  connected: false,
  status: "ready" as StatusEvent["status"],
  statusMessage: "",
  steps: [] as StepEvent[],
  frame: "" as string,
  result: null as DoneEvent["result"]
});

const { result, statusMessage, steps } = toRefs(state);

let ws: WebSocket | null = null;

const frameUrl = computed(() =>
  state.frame ? `data:image/png;base64,${state.frame}` : ""
);

const connectionLabel = computed(() =>
  state.connected ? "已连接" : "未连接"
);

const statusLabel = computed(() => {
  switch (state.status) {
    case "running":
      return "执行中";
    case "done":
      return "完成";
    case "error":
      return "异常";
    default:
      return "就绪";
  }
});

const connect = () => {
  ws = new WebSocket(wsUrl);
  ws.onopen = () => {
    state.connected = true;
    state.statusMessage = "等待任务";
  };
  ws.onclose = () => {
    state.connected = false;
  };
  ws.onerror = () => {
    state.status = "error";
    state.statusMessage = "连接失败";
  };
  ws.onmessage = (event) => {
    const payload = JSON.parse(event.data) as WsEvent;
    if (payload.type === "status") {
      state.status = payload.status;
      state.statusMessage = payload.message || "";
      return;
    }
    if (payload.type === "frame") {
      state.frame = payload.image_base64;
      return;
    }
    if (payload.type === "step") {
      state.steps.unshift(payload);
      return;
    }
    if (payload.type === "done") {
      state.result = payload.result || null;
    }
  };
};

const runTask = () => {
  if (!ws || ws.readyState !== WebSocket.OPEN) return;
  state.steps = [];
  state.frame = "";
  state.result = null;
  const request = {
    type: "start",
    task: taskInput.value,
    schema
  };
  ws.send(JSON.stringify(request));
};

onMounted(connect);
onBeforeUnmount(() => {
  if (ws) ws.close();
});
</script>

<template>
  <div class="shell">
    <aside class="nav">
      <div class="nav-logo">AYA</div>
      <div class="nav-item active">任务</div>
      <div class="nav-item">历史</div>
      <div class="nav-item">设置</div>
    </aside>

    <main class="workspace">
      <header class="header">
        <div>
          <h1>Browser-use 控制台</h1>
          <p>在右侧实时观察自动化过程</p>
        </div>
        <div class="header-actions">
          <div class="badge">{{ connectionLabel }}</div>
          <div class="badge accent">{{ statusLabel }}</div>
        </div>
      </header>

      <section class="chat">
        <div class="chat-card">
          <h2>任务描述</h2>
          <textarea v-model="taskInput" rows="5" />
          <div class="actions">
            <button class="primary" @click="runTask">执行任务</button>
            <span class="hint">{{ statusMessage }}</span>
          </div>
        </div>
        <div class="chat-card muted">
          <h2>结构化结果</h2>
          <pre>{{ result || "暂无结果" }}</pre>
        </div>
      </section>
    </main>

    <section class="panel">
      <div class="panel-header">
        <div>
          <h3>实时浏览器画面</h3>
          <span class="sub">browser-use 画面帧流</span>
        </div>
        <div class="status-dot" :class="statusLabel"></div>
      </div>

      <div class="frame">
        <img v-if="frameUrl" :src="frameUrl" alt="browser frame" />
        <div v-else class="frame-placeholder">
          <span>等待画面...</span>
        </div>
      </div>

      <div class="timeline">
        <div class="timeline-header">
          <h4>步骤轨迹</h4>
          <span>{{ steps.length }} steps</span>
        </div>
        <div class="timeline-list">
          <div v-for="item in steps" :key="item.step" class="timeline-item">
            <div class="step-index">#{{ item.step }}</div>
            <div class="step-content">
              <div class="step-title">{{ item.title || "页面" }}</div>
              <div class="step-url">{{ item.url || "—" }}</div>
              <div class="step-action">
                {{ item.next_goal || item.thinking || "执行动作..." }}
              </div>
            </div>
          </div>
          <div v-if="steps.length === 0" class="timeline-empty">
            尚未开始执行
          </div>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.shell {
  display: grid;
  grid-template-columns: 90px 1fr 420px;
  min-height: 100vh;
}

.nav {
  background: #111;
  color: #fff;
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 24px 12px;
  gap: 16px;
}

.nav-logo {
  font-weight: 700;
  letter-spacing: 2px;
  font-size: 18px;
}

.nav-item {
  width: 100%;
  text-align: center;
  padding: 10px 0;
  border-radius: 18px;
  font-size: 12px;
  color: rgba(255, 255, 255, 0.7);
}

.nav-item.active {
  background: #fff;
  color: #111;
  font-weight: 600;
}

.workspace {
  padding: 32px 40px;
}

.header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  margin-bottom: 24px;
}

.header h1 {
  margin: 0 0 6px;
  font-size: 28px;
}

.header p {
  margin: 0;
  color: var(--muted);
}

.header-actions {
  display: flex;
  gap: 12px;
}

.badge {
  padding: 8px 14px;
  border-radius: 999px;
  background: #fff;
  box-shadow: var(--shadow);
  font-size: 12px;
}

.badge.accent {
  background: #111;
  color: #fff;
}

.chat {
  display: grid;
  gap: 20px;
}

.chat-card {
  background: var(--panel);
  border-radius: 18px;
  padding: 20px;
  box-shadow: var(--shadow);
}

.chat-card.muted {
  background: rgba(255, 255, 255, 0.7);
}

.chat-card h2 {
  margin: 0 0 12px;
  font-size: 18px;
}

textarea {
  width: 100%;
  border-radius: 14px;
  border: 1px solid var(--line);
  padding: 12px;
  font-family: inherit;
  font-size: 14px;
  resize: vertical;
}

.actions {
  margin-top: 12px;
  display: flex;
  align-items: center;
  gap: 16px;
}

.primary {
  border: none;
  background: linear-gradient(120deg, var(--accent), var(--accent-2));
  color: #fff;
  padding: 10px 18px;
  border-radius: 12px;
  font-weight: 600;
  cursor: pointer;
}

.hint {
  font-size: 12px;
  color: var(--muted);
}

.panel {
  background: #fff;
  border-left: 1px solid var(--line);
  padding: 24px;
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.panel-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.panel-header h3 {
  margin: 0 0 4px;
}

.sub {
  color: var(--muted);
  font-size: 12px;
}

.status-dot {
  width: 12px;
  height: 12px;
  border-radius: 50%;
  background: var(--accent);
  box-shadow: 0 0 0 6px rgba(47, 125, 255, 0.2);
}

.frame {
  background: #0d0d0f;
  border-radius: 18px;
  overflow: hidden;
  min-height: 240px;
  display: flex;
  align-items: center;
  justify-content: center;
}

.frame img {
  width: 100%;
  display: block;
  object-fit: cover;
}

.frame-placeholder {
  color: rgba(255, 255, 255, 0.6);
  font-size: 14px;
}

.timeline {
  background: #f7f7f8;
  border-radius: 18px;
  padding: 16px;
  flex: 1;
  display: flex;
  flex-direction: column;
}

.timeline-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 12px;
}

.timeline-list {
  overflow-y: auto;
  padding-right: 4px;
  flex: 1;
}

.timeline-item {
  display: grid;
  grid-template-columns: 40px 1fr;
  gap: 10px;
  padding: 10px;
  border-radius: 12px;
  background: #fff;
  margin-bottom: 10px;
  border: 1px solid var(--line);
}

.step-index {
  font-weight: 700;
  font-size: 12px;
  color: var(--accent);
}

.step-title {
  font-weight: 600;
  margin-bottom: 4px;
}

.step-url {
  font-size: 12px;
  color: var(--muted);
  margin-bottom: 6px;
}

.step-action {
  font-size: 13px;
}

.timeline-empty {
  text-align: center;
  color: var(--muted);
  font-size: 13px;
  padding: 20px 0;
}

@media (max-width: 1200px) {
  .shell {
    grid-template-columns: 70px 1fr;
  }

  .panel {
    display: none;
  }
}
</style>
