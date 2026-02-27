<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue";

const taskInput = ref("");
const currentSessionId = ref<string | null>(null);
const currentUserId = ref<number | null>(null);
const creatingSession = ref(false);
const sending = ref(false);
const loadingTasks = ref(false);

const DEFAULT_USER_ID = 19950617;

type ChatMessage = {
  role: "system" | "user" | "assistant";
  content: string;
};

type ManusCall = {
  call_id: string;
  round_index: number;
  method: string;
  tool_name: string;
  request: Record<string, unknown>;
  response: Record<string, unknown>;
};

type ManusPlanStep = {
  step_id: string;
  objective: string;
  completion_criteria: string;
  tool_name: string;
  tool_args: Record<string, unknown>;
  status: string;
  retry_count: number;
  fallback_count: number;
  result_summary: string;
  last_error: string;
  calls: ManusCall[];
};

type ManusReplanItem = {
  round_index: number;
  reason: string;
  replaced_step_id: string;
  new_step_ids: string[];
};

type ManusPlan = {
  goal: string;
  status: string;
  round_index: number;
  completed_steps: number;
  replan_count: number;
  replan_history: ManusReplanItem[];
  failure_reason: string;
  final_answer: string;
  steps: ManusPlanStep[];
};

type ChatResponse = {
  session_id: string;
  user_id: number;
  message_count: number;
  context?: {
    assistant_reply?: string;
    manus_plan?: ManusPlan;
  };
};

type SessionTaskItem = {
  session_id: string;
  title: string;
  last_domain?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
};

type SessionTaskListResponse = {
  user_id: number;
  total: number;
  sessions: SessionTaskItem[];
};

type SessionMessageItem = {
  role: string;
  content: string;
  created_at?: string | null;
};

type SessionMessageListResponse = {
  session_id: string;
  user_id: number;
  total: number;
  messages: SessionMessageItem[];
};

type WsEnvelope = {
  type: string;
  run_id: string;
  session_id: string;
  seq: number;
  ts: string;
  payload: Record<string, unknown>;
};

const messages = ref<ChatMessage[]>([]);
const hasMessages = computed(() => messages.value.length > 0);
const manusPlan = ref<ManusPlan | null>(null);
const expandedSteps = ref<Record<string, boolean>>({});
const planPanelExpanded = ref(true);
const thinkingTick = ref(0);
const requestVersion = ref(0);
const sessionTasks = ref<SessionTaskItem[]>([]);
const taskTotal = ref(0);
const taskListScrolling = ref(false);
let taskListScrollTimer: ReturnType<typeof setTimeout> | null = null;
const wsConnection = ref<WebSocket | null>(null);
const activeRunId = ref<string | null>(null);
const lastReceivedSeq = ref(0);
const cancelRequested = ref(false);

let thinkingTimer: ReturnType<typeof setInterval> | null = null;

const startThinkingAnimation = () => {
  thinkingTick.value = 0;
  if (thinkingTimer) {
    clearInterval(thinkingTimer);
  }
  thinkingTimer = setInterval(() => {
    thinkingTick.value = (thinkingTick.value + 1) % 3;
  }, 500);
};

const stopThinkingAnimation = () => {
  if (thinkingTimer) {
    clearInterval(thinkingTimer);
    thinkingTimer = null;
  }
  thinkingTick.value = 0;
};

const thinkingText = computed(() => `思考中${".".repeat(thinkingTick.value + 1)}`);
const hasPlanPanel = computed(() => sending.value || !!manusPlan.value?.steps?.length);
const progressCurrent = computed(() => manusPlan.value?.completed_steps ?? 0);
const progressTotal = computed(() => manusPlan.value?.steps?.length ?? 0);
const progressHeadline = computed(() => {
  if (sending.value && !manusPlan.value) {
    const latestUser = [...messages.value].reverse().find((item) => item.role === "user");
    return latestUser?.content || "任务进行中";
  }
  if (!manusPlan.value) {
    return "任务进度";
  }
  if (manusPlan.value.status === "completed") {
    return "任务已完成";
  }
  const currentStep = manusPlan.value.steps.find(
    (step) => step.status === "active" || step.status === "pending" || step.status === "failed",
  );
  return currentStep?.objective || manusPlan.value.goal || statusLabel(manusPlan.value.status);
});
const progressIcon = computed(() => {
  if (manusPlan.value?.status === "completed") {
    return "✓";
  }
  return "◷";
});
const latestReplan = computed<ManusReplanItem | null>(() => {
  const rows = manusPlan.value?.replan_history ?? [];
  if (!rows.length) {
    return null;
  }
  return rows[rows.length - 1];
});
const latestReplanText = computed(() => {
  if (!latestReplan.value) {
    return "";
  }
  const replaced = latestReplan.value.replaced_step_id || "-";
  const next = latestReplan.value.new_step_ids?.join(", ") || "-";
  const reason = (latestReplan.value.reason || "").trim();
  return reason
    ? `重规划映射：${replaced} -> ${next}（原因：${reason}）`
    : `重规划映射：${replaced} -> ${next}`;
});

const statusLabel = (status: string) => {
  const mapping: Record<string, string> = {
    pending: "待执行",
    active: "执行中",
    done: "已完成",
    failed: "失败",
    skipped: "跳过",
    completed: "已完成",
    running: "执行中",
    aborted: "已终止",
    needs_user_input: "需用户确认",
  };
  return mapping[status] || status;
};

const formatJson = (value: unknown) => {
  if (value === null || value === undefined) {
    return "{}";
  }
  if (typeof value === "string") {
    return value;
  }
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
};

const isEmptyObject = (value: unknown) =>
  !!value && typeof value === "object" && !Array.isArray(value) && Object.keys(value as Record<string, unknown>).length === 0;

const buildPlanFinalAnswer = (plan: ManusPlan | null): string => {
  if (!plan) {
    return "";
  }
  const direct = (plan.final_answer ?? "").trim();
  if (direct) {
    return direct;
  }
  const summaries = plan.steps
    .map((step) => (step.result_summary ?? "").trim())
    .filter(Boolean);
  if (!summaries.length) {
    return "";
  }
  return summaries.join("\n\n");
};

const hasAssistantReplyAfterLastUser = (): boolean => {
  const latestUserIndex = [...messages.value]
    .map((msg, idx) => ({ msg, idx }))
    .reverse()
    .find((item) => item.msg.role === "user")?.idx;
  if (latestUserIndex === undefined) {
    return messages.value.some((msg) => msg.role === "assistant");
  }
  return messages.value.slice(latestUserIndex + 1).some((msg) => msg.role === "assistant");
};

const isStepExpanded = (stepId: string, index: number) =>
  expandedSteps.value[stepId] ?? index === 0;

const toggleStep = (stepId: string, index: number) => {
  expandedSteps.value[stepId] = !isStepExpanded(stepId, index);
};

const onTaskListScroll = () => {
  taskListScrolling.value = true;
  if (taskListScrollTimer) {
    clearTimeout(taskListScrollTimer);
  }
  taskListScrollTimer = setTimeout(() => {
    taskListScrolling.value = false;
    taskListScrollTimer = null;
  }, 700);
};

const resetChatView = () => {
  messages.value = [];
  manusPlan.value = null;
  expandedSteps.value = {};
  planPanelExpanded.value = true;
  taskInput.value = "";
};

const loadSessionTasks = async () => {
  const userId = currentUserId.value ?? DEFAULT_USER_ID;
  loadingTasks.value = true;
  try {
    const resp = await fetch(`/api/messages/sessions?user_id=${userId}&limit=100`);
    if (!resp.ok) {
      throw new Error(`加载任务失败: ${resp.status}`);
    }
    const data = (await resp.json()) as SessionTaskListResponse;
    sessionTasks.value = data.sessions ?? [];
    taskTotal.value = data.total ?? sessionTasks.value.length;
  } catch (err) {
    console.error("加载任务失败", err);
    sessionTasks.value = [];
    taskTotal.value = 0;
  } finally {
    loadingTasks.value = false;
  }
};

const loadSessionMessages = async (sessionId: string) => {
  if (!sessionId) {
    messages.value = [];
    return;
  }
  const userId = currentUserId.value ?? DEFAULT_USER_ID;
  try {
    const resp = await fetch(
      `/api/messages/sessions/${sessionId}/messages?user_id=${userId}&limit=500`,
    );
    if (!resp.ok) {
      throw new Error(`加载会话历史失败: ${resp.status}`);
    }
    const data = (await resp.json()) as SessionMessageListResponse;
    const history = Array.isArray(data.messages) ? data.messages : [];
    if (currentSessionId.value !== sessionId) {
      return;
    }
    messages.value = history
      .filter((item) => String(item.content ?? "").trim())
      .map((item) => {
        const role = String(item.role ?? "").toLowerCase();
        const normalizedRole: ChatMessage["role"] =
          role === "user" || role === "assistant" || role === "system" ? role : "assistant";
        return {
          role: normalizedRole,
          content: String(item.content ?? ""),
        };
      });
  } catch (err) {
    console.error("加载会话历史失败", err);
    messages.value = [];
  }
};

const openTaskSession = async (sessionId: string) => {
  if (!sessionId || sessionId === currentSessionId.value) {
    return;
  }
  requestVersion.value += 1;
  clearWsRuntime();
  sending.value = false;
  stopThinkingAnimation();
  currentSessionId.value = sessionId;
  resetChatView();
  await loadSessionMessages(sessionId);
};

const deleteTaskSession = async (sessionId: string) => {
  const userId = currentUserId.value ?? DEFAULT_USER_ID;
  try {
    const resp = await fetch(
      `/api/messages/sessions/${sessionId}?user_id=${userId}`,
      { method: "DELETE" },
    );
    if (!resp.ok) {
      throw new Error(`删除任务失败: ${resp.status}`);
    }
    await loadSessionTasks();
    if (currentSessionId.value === sessionId) {
      await createSession();
    }
  } catch (err) {
    console.error("删除任务失败", err);
  }
};

const createSession = async (
  options: { preserveComposerState?: boolean; bumpRequestVersion?: boolean } = {},
) => {
  const preserveComposerState = Boolean(options.preserveComposerState);
  const bumpRequestVersion = options.bumpRequestVersion ?? true;
  if (creatingSession.value) {
    return;
  }
  creatingSession.value = true;
  if (bumpRequestVersion) {
    requestVersion.value += 1;
  }
  if (!preserveComposerState) {
    clearWsRuntime();
    sending.value = false;
    stopThinkingAnimation();
    resetChatView();
    currentSessionId.value = null;
  }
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
    await loadSessionTasks();
  } catch (err) {
    console.error("新建会话失败", err);
  } finally {
    creatingSession.value = false;
  }
};

onMounted(async () => {
  currentUserId.value = DEFAULT_USER_ID;
  await createSession();
});

onUnmounted(() => {
  clearWsRuntime();
  stopThinkingAnimation();
  if (taskListScrollTimer) {
    clearTimeout(taskListScrollTimer);
    taskListScrollTimer = null;
  }
});

const ensureSession = async () => {
  if (!currentSessionId.value) {
    if (sessionTasks.value.length > 0) {
      currentSessionId.value = sessionTasks.value[0].session_id;
      return;
    }
    await createSession({ preserveComposerState: true, bumpRequestVersion: false });
  }
};

const clearWsRuntime = () => {
  if (wsConnection.value) {
    try {
      wsConnection.value.close();
    } catch (err) {
      console.warn("关闭 WS 连接失败", err);
    }
  }
  wsConnection.value = null;
  activeRunId.value = null;
  lastReceivedSeq.value = 0;
  cancelRequested.value = false;
};

const ensureManusPlan = (goal = "") => {
  if (!manusPlan.value) {
    manusPlan.value = {
      goal,
      status: "running",
      round_index: 0,
      completed_steps: 0,
      replan_count: 0,
      replan_history: [],
      failure_reason: "",
      final_answer: "",
      steps: [],
    };
  }
  return manusPlan.value;
};

const upsertStep = (stepId: string): ManusPlanStep => {
  const plan = ensureManusPlan();
  let step = plan.steps.find((item) => item.step_id === stepId);
  if (!step) {
    step = {
      step_id: stepId,
      objective: stepId,
      completion_criteria: "",
      tool_name: "llm",
      tool_args: {},
      status: "pending",
      retry_count: 0,
      fallback_count: 0,
      result_summary: "",
      last_error: "",
      calls: [],
    };
    plan.steps = [...plan.steps, step];
  }
  return step;
};

const recomputePlanCounters = () => {
  if (!manusPlan.value) {
    return;
  }
  manusPlan.value.completed_steps = manusPlan.value.steps.filter(
    (step) => step.status === "done" || step.status === "completed",
  ).length;
};

const normalizePlanFromPayload = (payload: Record<string, unknown>): ManusPlan => {
  const rawSteps = Array.isArray(payload.steps) ? payload.steps : [];
  return {
    goal: String(payload.goal ?? ""),
    status: String(payload.status ?? "running"),
    round_index: Number(payload.round_index ?? 0),
    completed_steps: Number(payload.completed_steps ?? 0),
    replan_count: Number(payload.replan_count ?? 0),
    replan_history: (Array.isArray(payload.replan_history) ? payload.replan_history : []).map(
      (raw) => {
        const row = (raw ?? {}) as Record<string, unknown>;
        return {
          round_index: Number(row.round_index ?? 0),
          reason: String(row.reason ?? ""),
          replaced_step_id: String(row.replaced_step_id ?? ""),
          new_step_ids: Array.isArray(row.new_step_ids)
            ? row.new_step_ids.map((item) => String(item ?? "")).filter(Boolean)
            : [],
        };
      },
    ),
    failure_reason: String(payload.failure_reason ?? ""),
    final_answer: String(payload.final_answer ?? ""),
    steps: rawSteps.map((raw, idx) => {
      const row = (raw ?? {}) as Record<string, unknown>;
      const rawCalls = Array.isArray(row.calls) ? row.calls : [];
      return {
        step_id: String(row.step_id ?? `s${idx + 1}`),
        objective: String(row.objective ?? ""),
        completion_criteria: String(row.completion_criteria ?? ""),
        tool_name: String(row.tool_name ?? "llm"),
        tool_args: (row.tool_args ?? {}) as Record<string, unknown>,
        status: String(row.status ?? "pending"),
        retry_count: Number(row.retry_count ?? 0),
        fallback_count: Number(row.fallback_count ?? 0),
        result_summary: String(row.result_summary ?? ""),
        last_error: String(row.last_error ?? ""),
        calls: rawCalls.map((rawCall, callIndex) => {
          const call = (rawCall ?? {}) as Record<string, unknown>;
          return {
            call_id: String(
              call.call_id ??
                `${String(row.step_id ?? `s${idx + 1}`)}-${callIndex}-${Math.random().toString(36).slice(2, 8)}`,
            ),
            round_index: Number(call.round_index ?? 0),
            method: String(call.method ?? "tool.call"),
            tool_name: String(call.tool_name ?? ""),
            request: (call.request ?? {}) as Record<string, unknown>,
            response: (call.response ?? {}) as Record<string, unknown>,
          };
        }),
      };
    }),
  };
};

const handleWsEnvelope = (envelope: WsEnvelope) => {
  const payload = envelope.payload ?? {};
  if (envelope.run_id) {
    activeRunId.value = envelope.run_id;
  }
  if (Number.isFinite(envelope.seq)) {
    lastReceivedSeq.value = Math.max(lastReceivedSeq.value, Number(envelope.seq));
  }

  if (envelope.type === "plan.created") {
    const plan = normalizePlanFromPayload(payload);
    manusPlan.value = plan;
    const nextExpanded: Record<string, boolean> = {};
    plan.steps.forEach((step) => {
      nextExpanded[step.step_id] = false;
    });
    expandedSteps.value = nextExpanded;
    return;
  }

  if (envelope.type === "step.started") {
    const stepId = String(payload.step_id ?? "");
    if (!stepId) {
      return;
    }
    const step = upsertStep(stepId);
    step.status = String(payload.status ?? "active");
    const plan = ensureManusPlan();
    plan.status = "running";
    return;
  }

  if (envelope.type === "tool.request") {
    const stepId = String(payload.step_id ?? "");
    if (!stepId) {
      return;
    }
    const step = upsertStep(stepId);
    const callId = String(payload.call_id ?? `${stepId}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`);
    const existing = step.calls.find((item) => item.call_id === callId);
    if (existing) {
      existing.method = "tool.call";
      existing.tool_name = String(payload.tool_name ?? existing.tool_name ?? "");
      existing.round_index = Number(payload.round_index ?? existing.round_index ?? 0);
      existing.request = (payload.request ?? existing.request ?? {}) as Record<string, unknown>;
      return;
    }
    step.calls = [
      ...step.calls,
      {
        call_id: callId,
        round_index: Number(payload.round_index ?? 0),
        method: "tool.call",
        tool_name: String(payload.tool_name ?? ""),
        request: (payload.request ?? {}) as Record<string, unknown>,
        response: {},
      },
    ];
    return;
  }

  if (envelope.type === "tool.response") {
    const stepId = String(payload.step_id ?? "");
    if (!stepId) {
      return;
    }
    const step = upsertStep(stepId);
    const callId = String(payload.call_id ?? "");
    const matchedById = callId ? step.calls.find((item) => item.call_id === callId) : undefined;
    const matchedByFallback = [...step.calls].reverse().find(
      (item) =>
        item.tool_name === String(payload.tool_name ?? "") &&
        Number(item.round_index ?? 0) === Number(payload.round_index ?? 0) &&
        isEmptyObject(item.response),
    );
    const target = matchedById ?? matchedByFallback;
    const responsePayload = {
      success: payload.success ?? false,
      duration_ms: payload.duration_ms ?? 0,
      response: payload.response ?? {},
    } as Record<string, unknown>;
    if (target) {
      target.method = "tool.call";
      target.response = responsePayload;
      return;
    }
    step.calls = [
      ...step.calls,
      {
        call_id: callId || `${stepId}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
        round_index: Number(payload.round_index ?? 0),
        method: "tool.call",
        tool_name: String(payload.tool_name ?? ""),
        request: {},
        response: responsePayload,
      },
    ];
    return;
  }

  if (envelope.type === "step.updated") {
    const stepId = String(payload.step_id ?? "");
    if (!stepId) {
      return;
    }
    const step = upsertStep(stepId);
    if (payload.status !== undefined) {
      step.status = String(payload.status);
    }
    if (payload.result_summary !== undefined) {
      step.result_summary = String(payload.result_summary ?? "");
    }
    if (payload.error !== undefined) {
      step.last_error = String(payload.error ?? "");
    }
    recomputePlanCounters();
    return;
  }

  if (envelope.type === "replan.applied") {
    const plan = ensureManusPlan();
    const replacedStepId = String(payload.replaced_step_id ?? "");
    const reason = String(payload.reason ?? "");
    const roundIndex = Number(payload.round_index ?? plan.round_index ?? 0);
    const newStepIds = Array.isArray(payload.new_step_ids)
      ? payload.new_step_ids.map((item) => String(item ?? "")).filter(Boolean)
      : [];
    const history = Array.isArray(plan.replan_history) ? plan.replan_history : [];
    plan.replan_history = [
      ...history,
      {
        round_index: roundIndex,
        reason,
        replaced_step_id: replacedStepId,
        new_step_ids: newStepIds,
      },
    ];
    return;
  }

  if (envelope.type === "assistant.final") {
    const text = String(payload.text ?? "").trim();
    if (text) {
      messages.value = [...messages.value, { role: "assistant", content: text }];
      const plan = ensureManusPlan();
      plan.final_answer = text;
    }
    stopThinkingAnimation();
    return;
  }

  if (envelope.type === "run.completed") {
    const plan = ensureManusPlan();
    plan.status = String(payload.status ?? "completed");
    plan.completed_steps = Number(payload.completed_steps ?? plan.completed_steps ?? 0);
    if (!hasAssistantReplyAfterLastUser()) {
      const fallbackAnswer = buildPlanFinalAnswer(plan).trim();
      if (fallbackAnswer) {
        messages.value = [...messages.value, { role: "assistant", content: fallbackAnswer }];
      }
    }
    return;
  }

  if (envelope.type === "run.error") {
    const plan = ensureManusPlan();
    plan.status = String(payload.code ?? "").toUpperCase() === "CANCELLED" ? "aborted" : "failed";
    plan.failure_reason = String(payload.message ?? "执行失败");
    stopThinkingAnimation();
    return;
  }
};

const stopCurrentRun = () => {
  if (!sending.value || !activeRunId.value) {
    return;
  }
  cancelRequested.value = true;
  const ws = wsConnection.value;
  if (!ws || ws.readyState !== WebSocket.OPEN) {
    return;
  }
  ws.send(
    JSON.stringify({
      type: "run.cancel",
      run_id: activeRunId.value,
    }),
  );
};

const onSendButtonClick = () => {
  if (sending.value) {
    stopCurrentRun();
    return;
  }
  sendChat();
};

const sendChatByHttp = async (
  optimisticMessages: ChatMessage[],
  currentVersion: number,
  requestSessionId: string,
  forceNewIntent: boolean,
) => {
  const payload = {
    user_id: currentUserId.value ?? 19950617,
    session_id: requestSessionId,
    force_new_intent: forceNewIntent,
    messages: optimisticMessages,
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
  if (currentVersion !== requestVersion.value || requestSessionId !== currentSessionId.value) {
    return;
  }
  const data = (await resp.json()) as ChatResponse;
  const assistantReply = data.context?.assistant_reply?.trim();
  const plan = data.context?.manus_plan ?? null;
  manusPlan.value = plan;
  if (plan?.steps?.length) {
    const nextExpanded: Record<string, boolean> = {};
    plan.steps.forEach((step) => {
      nextExpanded[step.step_id] = false;
    });
    expandedSteps.value = nextExpanded;
  } else {
    expandedSteps.value = {};
  }
  messages.value = optimisticMessages;
  if (assistantReply) {
    messages.value = [...messages.value, { role: "assistant", content: assistantReply }];
  }
};

const sendChatByWs = async (
  optimisticMessages: ChatMessage[],
  currentVersion: number,
  requestSessionId: string,
  forceNewIntent: boolean,
) => new Promise<void>((resolve, reject) => {
  type WsRunError = Error & { fallbackSafe?: boolean };

  const configuredBackend = (import.meta.env.VITE_BACKEND_BASE_URL as string | undefined)?.trim();
  const endpoint = (() => {
    if (configuredBackend) {
      const base = new URL(configuredBackend, window.location.origin);
      base.protocol = base.protocol === "https:" ? "wss:" : "ws:";
      base.pathname = "/api/ws/manus-run";
      base.search = "";
      base.hash = "";
      return base.toString();
    }
    const protocol = window.location.protocol === "https:" ? "wss" : "ws";
    return `${protocol}://${window.location.host}/api/ws/manus-run`;
  })();
  const maxReconnect = 4;
  const firstEventTimeoutMs = 5000;
  let reconnectTimes = 0;
  let finished = false;
  let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  let firstEventTimer: ReturnType<typeof setTimeout> | null = null;
  let receivedAnyEvent = false;

  const fail = (message: string, fallbackSafe = false) => {
    if (finished) {
      return;
    }
    finished = true;
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    if (firstEventTimer) {
      clearTimeout(firstEventTimer);
      firstEventTimer = null;
    }
    const err = new Error(message) as WsRunError;
    err.fallbackSafe = fallbackSafe;
    clearWsRuntime();
    reject(err);
  };

  const succeed = () => {
    if (finished) {
      return;
    }
    finished = true;
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    if (firstEventTimer) {
      clearTimeout(firstEventTimer);
      firstEventTimer = null;
    }
    clearWsRuntime();
    resolve();
  };

  const connect = (resume: boolean) => {
    if (finished) {
      return;
    }
    const ws = new WebSocket(endpoint);
    wsConnection.value = ws;

    ws.onopen = () => {
      if (finished) {
        return;
      }
      if (!receivedAnyEvent) {
        firstEventTimer = setTimeout(() => {
          // 首包迟迟不到时回退 HTTP，避免界面一直无反应
          fail("WebSocket 首包超时", true);
        }, firstEventTimeoutMs);
      }
      if (resume && activeRunId.value) {
        ws.send(
          JSON.stringify({
            type: "run.resume",
            run_id: activeRunId.value,
            last_seq: lastReceivedSeq.value,
          }),
        );
        return;
      }
      ws.send(
        JSON.stringify({
          type: "run.start",
          user_id: currentUserId.value ?? 19950617,
          session_id: requestSessionId,
          force_new_intent: forceNewIntent,
          messages: optimisticMessages,
        }),
      );
    };

    ws.onmessage = (evt) => {
      if (currentVersion !== requestVersion.value || requestSessionId !== currentSessionId.value) {
        succeed();
        return;
      }
      let envelope: WsEnvelope;
      try {
        envelope = JSON.parse(evt.data) as WsEnvelope;
      } catch (err) {
        console.error("WS 消息解析失败", err);
        return;
      }
      reconnectTimes = 0;
      if (!receivedAnyEvent) {
        receivedAnyEvent = true;
        if (firstEventTimer) {
          clearTimeout(firstEventTimer);
          firstEventTimer = null;
        }
      }
      handleWsEnvelope(envelope);
      if (envelope.type === "run.completed") {
        succeed();
        return;
      }
      if (envelope.type === "run.error") {
        const code = String(envelope.payload?.code ?? "").toUpperCase();
        if (code === "CANCELLED") {
          succeed();
          return;
        }
        fail(String(envelope.payload?.message ?? "执行失败"), false);
      }
    };

    ws.onerror = () => {
      try {
        ws.close();
      } catch {
        // noop
      }
    };

    ws.onclose = () => {
      if (finished) {
        return;
      }
      wsConnection.value = null;
      if (cancelRequested.value) {
        succeed();
        return;
      }
      if (!activeRunId.value) {
        // 尚未拿到 run_id，说明 run 很可能未被服务端接收，此时允许回退 HTTP。
        fail("WebSocket 连接失败", true);
        return;
      }
      if (reconnectTimes >= maxReconnect) {
        fail("WebSocket 重连失败，请重试", false);
        return;
      }
      reconnectTimes += 1;
      const delay = Math.min(1500, 400 * reconnectTimes);
      reconnectTimer = setTimeout(() => connect(true), delay);
    };
  };

  connect(false);
});

const sendChat = async () => {
  const content = taskInput.value.trim();
  if (!content || sending.value) {
    return;
  }
  const forceNewIntent = ["failed", "aborted"].includes(String(manusPlan.value?.status ?? ""));
  const currentVersion = ++requestVersion.value;
  sending.value = true;
  cancelRequested.value = false;
  activeRunId.value = null;
  lastReceivedSeq.value = 0;
  const optimisticMessages = [...messages.value, { role: "user" as const, content }];
  messages.value = optimisticMessages;
  taskInput.value = "";
  manusPlan.value = null;
  expandedSteps.value = {};
  planPanelExpanded.value = true;
  startThinkingAnimation();

  try {
    await ensureSession();
    if (!currentSessionId.value) {
      throw new Error("会话未初始化");
    }
    const requestSessionId = currentSessionId.value;
    try {
      await sendChatByWs(optimisticMessages, currentVersion, requestSessionId, forceNewIntent);
    } catch (wsErr) {
      const fallbackSafe = Boolean((wsErr as { fallbackSafe?: boolean })?.fallbackSafe);
      if (fallbackSafe) {
        console.warn("WS 链路失败，回退 /api/chat", wsErr);
        await sendChatByHttp(optimisticMessages, currentVersion, requestSessionId, forceNewIntent);
      } else {
        throw wsErr;
      }
    }
    await loadSessionTasks();
  } catch (err) {
    if (currentVersion !== requestVersion.value) {
      return;
    }
    if (!cancelRequested.value) {
      messages.value = [
        ...optimisticMessages,
        { role: "assistant", content: "请求失败，请稍后重试。" },
      ];
    }
    console.error("发送失败", err);
  } finally {
    if (currentVersion === requestVersion.value) {
      sending.value = false;
      stopThinkingAnimation();
    }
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
        <button class="nav-item" @click="createSession" :disabled="creatingSession">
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
          <span>所有任务 {{ taskTotal }}</span>
          <button class="icon-btn">≡</button>
        </div>
        <div
          class="task-list"
          :class="{ scrolling: taskListScrolling }"
          @scroll.passive="onTaskListScroll"
        >
          <div v-if="loadingTasks" class="task-empty">加载中...</div>
          <template v-else-if="sessionTasks.length > 0">
            <button
              v-for="task in sessionTasks"
              :key="task.session_id"
              class="task-item"
              :class="{ active: task.session_id === currentSessionId }"
              :title="task.title"
              @click="openTaskSession(task.session_id)"
            >
              <span class="task-dot" :class="{ active: task.session_id === currentSessionId }" />
              <span class="task-title">{{ task.title }}</span>
              <span class="task-actions">
                <span
                  class="task-delete"
                  title="删除任务"
                  @click.stop="deleteTaskSession(task.session_id)"
                >
                  ×
                </span>
              </span>
            </button>
          </template>
          <div v-else class="task-empty">暂无任务</div>
        </div>
      </div>

    </aside>

    <main class="main">
      <header class="topbar">
        <div class="top-left">
          <span class="plan-name">AYA 1.6 Lite</span>
          <span class="chev">▾</span>
        </div>
      </header>

      <div class="main-center" :class="{ active: hasMessages }">
        <section v-if="!hasMessages" class="hero">
<!--          <div class="hero-badge">-->
<!--            <span>免费计划</span>-->
<!--            <span class="divider" />-->
<!--            <button>开始免费试用</button>-->
<!--          </div>-->

          <h1 class="hero-title">我能为你做什么？</h1>

          <div class="hero-input">
            <textarea
              v-model="taskInput"
              rows="2"
              placeholder="分配一个任务或提出任何问题"
            />
            <div class="input-actions">
              <div class="input-icons">
<!--                <button class="circle-btn">+</button>-->
<!--                <button class="circle-btn">🔌</button>-->
<!--                <button class="circle-btn">🧩</button>-->
              </div>
              <div class="input-right">
                <div class="input-voice">
<!--                  <button class="icon-btn ghost">💬</button>-->
<!--                  <button class="icon-btn ghost">🎤</button>-->
                  <button
                    class="send-btn"
                    :class="{ muted: !sending && !taskInput.trim() }"
                    :disabled="!sending && !taskInput.trim()"
                    @click="onSendButtonClick"
                  >
                    {{ sending ? "■" : "↑" }}
                  </button>
                </div>
              </div>
            </div>
          </div>

          <div class="chip-row">
            <button class="chip">
              <span>🧳</span>
              规划出行
            </button>
            <button class="chip">
              <span>🧩</span>
              查天气
            </button>
            <button class="chip">
              <span>📱</span>
              12306
            </button>
            <button class="chip">
              <span>✏️</span>
              旅游推荐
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
            <div v-if="sending" class="thinking-line">{{ thinkingText }}</div>
          </div>

          <div v-if="hasPlanPanel" class="task-progress-wrap">
            <button class="task-progress-summary" @click="planPanelExpanded = !planPanelExpanded">
              <div class="progress-left">
                <span class="progress-icon" :class="{ done: manusPlan?.status === 'completed' }">
                  {{ progressIcon }}
                </span>
                <span class="progress-title">{{ progressHeadline }}</span>
              </div>
              <div class="progress-right">
                <span>{{ progressCurrent }}/{{ progressTotal || 1 }}</span>
                <span class="chev">{{ planPanelExpanded ? "▴" : "▾" }}</span>
              </div>
            </button>

            <div v-if="planPanelExpanded && manusPlan?.steps?.length" class="task-progress-body">
              <div class="plan-panel-header">
                <div class="plan-title-wrap">
                  <div class="plan-title">任务进度</div>
                  <div class="plan-goal">{{ manusPlan.goal }}</div>
                  <div v-if="latestReplanText" class="plan-replan-hint">{{ latestReplanText }}</div>
                </div>
                <div class="plan-progress-total">{{ progressCurrent }}/{{ progressTotal }}</div>
              </div>

              <div class="plan-step-list">
                <div v-for="(step, index) in manusPlan.steps" :key="step.step_id" class="plan-step-item">
                  <button class="plan-step-head" @click="toggleStep(step.step_id, index)">
                    <div class="step-head-main">
                      <span class="step-index">{{ step.step_id }}</span>
                      <span class="step-objective">{{ step.objective }}</span>
                    </div>
                    <div class="step-head-right">
                      <span class="status-pill" :class="`status-${step.status}`">
                        {{ statusLabel(step.status) }}
                      </span>
                      <span class="chev">{{ isStepExpanded(step.step_id, index) ? "▴" : "▾" }}</span>
                    </div>
                  </button>

                  <div v-if="isStepExpanded(step.step_id, index)" class="plan-step-body">
                    <div class="plan-metadata">
                      <div><strong>完成判据：</strong>{{ step.completion_criteria }}</div>
                      <div><strong>建议工具：</strong>{{ step.tool_name || "llm" }}</div>
                      <div><strong>建议入参：</strong></div>
                      <pre class="json-block">{{ formatJson(step.tool_args) }}</pre>
                      <div v-if="step.result_summary"><strong>结果摘要：</strong>{{ step.result_summary }}</div>
                      <div v-if="step.last_error" class="error-text">
                        <strong>错误信息：</strong>{{ step.last_error }}
                      </div>
                    </div>

                    <div class="call-list">
                      <div class="call-title">方法调用 / 工具请求响应</div>
                      <div v-for="(call, callIndex) in step.calls" :key="`${step.step_id}-call-${callIndex}`" class="call-card">
                        <div class="call-card-head">
                          <span>{{ call.method }}</span>
                          <span v-if="call.tool_name">工具: {{ call.tool_name }}</span>
                          <span>轮次: {{ call.round_index }}</span>
                        </div>
                        <div class="call-grid">
                          <div>
                            <div class="call-block-title">请求</div>
                            <pre class="json-block">{{ formatJson(call.request) }}</pre>
                          </div>
                          <div>
                            <div class="call-block-title">响应</div>
                            <pre class="json-block">{{ formatJson(call.response) }}</pre>
                          </div>
                        </div>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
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
                      :class="{ muted: !sending && !taskInput.trim() }"
                      :disabled="!sending && !taskInput.trim()"
                      @click="onSendButtonClick"
                    >
                      {{ sending ? "■" : "↑" }}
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
  gap: 12px;
  max-height: min(62vh, calc(100vh - 240px));
  overflow-y: auto;
  padding: 4px 0 6px 2px;
  scrollbar-width: thin;
  scrollbar-color: transparent transparent;
}

.task-list::-webkit-scrollbar {
  width: 8px;
}

.task-list::-webkit-scrollbar-track {
  background: transparent;
}

.task-list::-webkit-scrollbar-thumb {
  background: transparent;
  border-radius: 999px;
}

.task-list.scrolling {
  scrollbar-color: rgba(22, 22, 22, 0.22) transparent;
}

.task-list.scrolling::-webkit-scrollbar-thumb {
  background: rgba(22, 22, 22, 0.22);
}

.task-item {
  width: 100%;
  border: none;
  padding: 14px 14px;
  border-radius: var(--radius-md);
  background: transparent;
  display: flex;
  align-items: center;
  gap: 12px;
  color: #333;
  font-size: 15px;
  line-height: 1.3;
  cursor: pointer;
  text-align: left;
  overflow: hidden;
}

.task-item.active {
  background: #ffffff;
  border: 1px solid rgba(22, 22, 22, 0.08);
  box-shadow: var(--shadow-mini);
}

.task-dot {
  width: 12px;
  height: 12px;
  border-radius: 50%;
  border: 2px solid #c8c8c8;
  flex: 0 0 auto;
}

.task-dot.active {
  border-color: var(--accent);
}

.task-title {
  flex: 1;
  min-width: 0;
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.task-actions {
  display: inline-flex;
  align-items: center;
  margin-left: 6px;
  flex: 0 0 auto;
}

.task-delete {
  width: 20px;
  height: 20px;
  border-radius: 50%;
  border: 1px solid rgba(22, 22, 22, 0.18);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 13px;
  color: #777;
  background: #fff;
}

.task-delete:hover {
  color: #c62828;
  border-color: #ef9a9a;
}

.task-empty {
  font-size: 12px;
  color: #8b8b8b;
  padding: 6px 2px;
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
  width: 100%;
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
  gap: 12px;
  width: min(900px, 92%);
  margin: 80px auto 0;
  height: calc(100vh - 140px);
}

.task-progress-wrap {
  border: 1px solid rgba(22, 22, 22, 0.08);
  background: #f4f4f4;
  border-radius: 22px;
  box-shadow: var(--shadow-mini);
  overflow: hidden;
}

.task-progress-summary {
  width: 100%;
  border: none;
  background: transparent;
  padding: 14px 20px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  cursor: pointer;
}

.progress-left {
  display: flex;
  align-items: center;
  gap: 10px;
  color: #5f5f5f;
  font-size: 16px;
}

.progress-icon {
  color: #5e5e5e;
  font-weight: 600;
}

.progress-icon.done {
  color: #1fb04f;
}

.progress-title {
  font-weight: 600;
  color: #535353;
  max-width: 72ch;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.progress-right {
  display: flex;
  align-items: center;
  gap: 10px;
  color: #757575;
  font-size: 14px;
}

.task-progress-body {
  background: #efefef;
  border-top: 1px solid rgba(22, 22, 22, 0.08);
  padding: 16px;
  overflow: auto;
  max-height: 34vh;
}

.plan-panel-header {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 12px;
}

.plan-title-wrap {
  display: grid;
  gap: 4px;
}

.plan-title {
  font-size: 18px;
  font-weight: 700;
}

.plan-goal {
  font-size: 14px;
  color: #555;
}

.plan-replan-hint {
  font-size: 12px;
  color: #6a6a6a;
  padding: 4px 8px;
  border-radius: 8px;
  background: rgba(22, 22, 22, 0.04);
  max-width: 96ch;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.plan-progress-total {
  font-size: 14px;
  color: #777;
  font-weight: 600;
}

.plan-step-list {
  display: grid;
  gap: 8px;
}

.plan-step-item {
  border: 1px solid rgba(22, 22, 22, 0.08);
  border-radius: 14px;
  background: #f8f8f8;
}

.plan-step-head {
  width: 100%;
  border: none;
  background: transparent;
  padding: 10px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  cursor: pointer;
}

.step-head-main {
  display: flex;
  align-items: center;
  gap: 8px;
  text-align: left;
}

.step-index {
  font-size: 12px;
  color: #666;
  min-width: 24px;
}

.step-objective {
  font-size: 13px;
  font-weight: 600;
}

.step-head-right {
  display: flex;
  align-items: center;
  gap: 8px;
}

.status-pill {
  font-size: 11px;
  border-radius: 999px;
  padding: 2px 8px;
  border: 1px solid transparent;
  white-space: nowrap;
}

.status-pending {
  background: #fff7e6;
  border-color: #ffd591;
  color: #ad6800;
}

.status-active,
.status-running {
  background: #e6f7ff;
  border-color: #91d5ff;
  color: #0958d9;
}

.status-done,
.status-completed {
  background: #f6ffed;
  border-color: #b7eb8f;
  color: #389e0d;
}

.status-failed,
.status-aborted {
  background: #fff1f0;
  border-color: #ffa39e;
  color: #cf1322;
}

.status-needs_user_input {
  background: #fff7e6;
  border-color: #ffd591;
  color: #d46b08;
}

.plan-step-body {
  border-top: 1px dashed rgba(22, 22, 22, 0.12);
  padding: 10px;
  display: grid;
  gap: 10px;
}

.plan-metadata {
  display: grid;
  gap: 6px;
  font-size: 12px;
}

.error-text {
  color: #cf1322;
}

.call-list {
  display: grid;
  gap: 8px;
}

.call-title {
  font-size: 12px;
  font-weight: 600;
}

.call-card {
  border: 1px solid rgba(22, 22, 22, 0.1);
  border-radius: 8px;
  background: #fff;
  padding: 8px;
  display: grid;
  gap: 6px;
}

.call-card-head {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  font-size: 12px;
  color: #555;
}

.call-grid {
  display: grid;
  gap: 8px;
  grid-template-columns: 1fr 1fr;
}

.call-block-title {
  font-size: 12px;
  margin-bottom: 4px;
  color: #666;
}

.json-block {
  margin: 0;
  padding: 8px;
  border-radius: 6px;
  background: #f5f5f5;
  border: 1px solid rgba(22, 22, 22, 0.08);
  font-size: 12px;
  line-height: 1.4;
  white-space: pre-wrap;
  word-break: break-word;
}

.chat-scroll {
  flex: 1;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 4px 8px 12px;
}

.thinking-line {
  color: #7f7f7f;
  font-size: 15px;
  padding: 4px 6px;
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

  .call-grid {
    grid-template-columns: 1fr;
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
