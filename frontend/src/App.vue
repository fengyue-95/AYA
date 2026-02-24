<script setup lang="ts">
import { computed, onMounted, ref } from "vue";

const taskInput = ref("");
const currentSessionId = ref<string | null>(null);
const currentUserId = ref<number | null>(null);
const creatingSession = ref(false);
const sending = ref(false);

type ChatMessage = {
  role: "system" | "user" | "assistant";
  content: string;
};

type ChatResponse = {
  session_id: string;
  user_id: number;
  message_count: number;
  context?: {
    assistant_reply?: string;
  };
};

const messages = ref<ChatMessage[]>([]);
const hasMessages = computed(() => messages.value.length > 0);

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

onMounted(() => {
  if (!currentSessionId.value) {
    createSession();
  }
});

const ensureSession = async () => {
  if (!currentSessionId.value) {
    await createSession();
  }
};

const sendChat = async () => {
  const content = taskInput.value.trim();
  if (!content || sending.value) {
    return;
  }
  sending.value = true;
  try {
    await ensureSession();
    if (!currentSessionId.value) {
      throw new Error("会话未初始化");
    }
    const payload = {
      user_id: currentUserId.value ?? 19950617,
      session_id: currentSessionId.value,
      messages: [...messages.value, { role: "user", content }],
    };
    const resp = await fetch("/api/chat", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify(payload),
    });
    if (!resp.ok) {
      throw new Error(`请求失败: ${resp.status}`);
    }
    const data = (await resp.json()) as ChatResponse;
    const assistantReply = data.context?.assistant_reply?.trim();
    messages.value = payload.messages;
    if (assistantReply) {
      messages.value = [...messages.value, { role: "assistant", content: assistantReply }];
    }
    taskInput.value = "";
  } catch (err) {
    console.error("发送失败", err);
  } finally {
    sending.value = false;
  }
};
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

    <main class="main">
      <header class="topbar">
        <div class="top-left">
          <span class="plan-name">AYA 1.6 Lite</span>
          <span class="chev">▾</span>
        </div>
        <div class="top-actions">
          <button class="icon-btn circle">🔔</button>
          <div class="credit-pill">✦ 1,230</div>
          <div class="avatar">月</div>
        </div>
      </header>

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
  white-space: pre-wrap;
  word-break: break-word;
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

</style>
