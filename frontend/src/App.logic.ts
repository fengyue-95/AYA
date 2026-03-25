import { computed, defineComponent, onMounted, onUnmounted, ref } from "vue";

import type { AuthStatus } from "./auth/session";
import type { AuthUser, LoginPayload, RegisterPayload } from "./auth/client";
import {
  fetchCurrentUser,
  loginWithPassword,
  logoutCurrentUser,
  registerWithInvite,
} from "./auth/client";
import { bootstrapAuthState } from "./auth/session";
import AuthScreen from "./components/AuthScreen.vue";

export default defineComponent({
  name: "App",
  components: {
    AuthScreen,
  },
  setup() {

const taskInput = ref("");
const attachmentInputRef = ref<HTMLInputElement | null>(null);
const pendingAttachments = ref<PendingAttachmentItem[]>([]);
const composerAttachmentError = ref("");
const currentSessionId = ref<string | null>(null);
const currentUserId = ref<number | null>(null);
const currentUser = ref<AuthUser | null>(null);
const authStatus = ref<AuthStatus>("checking");
const authActiveTab = ref<"login" | "register">("login");
const authBusy = ref(false);
const authError = ref("");
const authMessage = ref("");
const authPrefilledMobile = ref("");
const creatingSession = ref(false);
const sending = ref(false);
const loadingTasks = ref(false);
const sidebarCollapsed = ref(false);

type ChatMessage = {
  role: "system" | "user" | "assistant";
  content: string;
  parts?: ChatMessagePart[];
  attachments?: ChatAttachmentItem[];
  generated_files?: GeneratedFileItem[];
  elapsed_seconds?: number;
  message_kind?: "greeting" | "final_streaming";
  run_id?: string;
  stream_completed?: boolean;
};

type ChatMessagePart = {
  type: "text" | "image_attachment" | "document_attachment";
  text?: string;
  attachment_id?: string;
  name?: string;
  mime_type?: string;
  kind?: "image" | "document";
};

type ChatAttachmentItem = {
  attachment_id: string;
  session_id: string;
  name: string;
  mime_type: string;
  size: number;
  kind: "image" | "document";
  relative_path: string;
  download_url: string;
  extraction_status?: "supported" | "unsupported";
  source?: string | null;
};

type PendingAttachmentItem = {
  client_id: string;
  name: string;
  source: "picker" | "paste";
  file?: File;
  attachment?: ChatAttachmentItem;
  status: "pending" | "uploading" | "uploaded" | "failed";
  error?: string;
};

type GeneratedFileItem = {
  session_id: string;
  run_id: string;
  path: string;
  relative_path: string;
  name: string;
  size: number;
  download_url: string;
  updated_at?: string;
};

type ManusCall = {
  call_id: string;
  round_index: number;
  method: string;
  tool_name: string;
  request: Record<string, unknown>;
  response: Record<string, unknown>;
  tool_source: string;
  tool_server_id: string;
  risk_level: string;
  hitl_required: boolean;
};

type ManusPlanStep = {
  step_id: string;
  objective: string;
  completion_criteria: string;
  status: string;
  result_summary: string;
  last_error: string;
  calls: ManusCall[];
};

type ManusPlan = {
  task_id?: string;
  base_goal?: string;
  goal: string;
  status: string;
  can_continue?: boolean;
  resume_from_task_id?: string;
  root_task_id?: string;
  attempt_no?: number;
  round_index: number;
  completed_steps: number;
  failure_reason: string;
  final_answer: string;
  steps: ManusPlanStep[];
};

type PlanOperationItem = {
  key: string;
  status: string;
  action: string;
  detail: string;
  tool_name: string;
};

type ChatResponse = {
  session_id: string;
  user_id: number;
  message_count: number;
  context?: {
    assistant_reply?: string;
    manus_plan?: ManusPlan;
    generated_files?: GeneratedFileItem[];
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

type SessionCreateResponse = {
  session_id: string;
  user_id: number;
};

type MCPServerItem = {
  server_id: string;
  name: string;
  description: string;
  transport: string;
  enabled: boolean;
  risk_level: string;
  hitl_required: boolean;
  tools_declared_count: number;
  tool_names: string[];
};

type MCPServerListResponse = {
  total: number;
  servers: MCPServerItem[];
};

type SessionMessageItem = {
  role: string;
  content: string;
  run_id?: string | null;
  attachments?: ChatAttachmentItem[];
  generated_files?: GeneratedFileItem[];
  created_at?: string | null;
};

type SessionMessageListResponse = {
  session_id: string;
  user_id: number;
  total: number;
  messages: SessionMessageItem[];
  latest_plan?: Record<string, unknown> | null;
  task_plans?: Record<string, Record<string, unknown>> | null;
};

type WsEnvelope = {
  type: string;
  run_id: string;
  session_id: string;
  seq: number;
  ts: string;
  payload: Record<string, unknown>;
};

type BrowserHitlAction = "pause_for_human" | "resume" | "stop";
type FilePreviewTab = "preview" | "source";
type RightPanelMode = "none" | "browser" | "file" | "search";
type SettingsTab = "account" | "settings" | "mcp" | "skills";

type TavilySearchResultItem = {
  title: string;
  url: string;
  content: string;
  score: number | null;
  published_date: string;
  host: string;
};

const BROWSER_HITL_TOOLS = new Set([
  "browser_session_start",
  "browser_session_status",
  "browser_session_control",
  "browser_session_result",
]);
const BROWSER_HITL_TERMINAL_STATUSES = new Set(["done", "failed", "stopped"]);
const BROWSER_HITL_AUTO_CLOSE_DELAY_MS = 600;
const FILE_PANEL_TOOLS = new Set(["file_write", "file_read"]);
const TAVILY_SEARCH_TOOL_NAME = "tavily_search";
const FILE_PREVIEW_UNSUPPORTED_MESSAGE = "暂不支持该格式预览/查看，请下载查看";
const MAX_CHAT_ATTACHMENTS = 6;
const CHAT_ATTACHMENT_ACCEPT = [
  "image/*",
  ".pdf",
  ".doc",
  ".docx",
  ".xls",
  ".xlsx",
  ".ppt",
  ".pptx",
  ".txt",
  ".md",
  ".markdown",
  ".json",
  ".yaml",
  ".yml",
  ".csv",
].join(",");

// 右侧文本编辑器只对白名单文本格式开放，其他格式统一走下载查看。
const TEXT_PREVIEW_EXTENSIONS = new Set([
  ".txt",
  ".md",
  ".markdown",
  ".html",
  ".htm",
  ".css",
  ".js",
  ".jsx",
  ".ts",
  ".tsx",
  ".json",
  ".xml",
  ".yaml",
  ".yml",
  ".toml",
  ".ini",
  ".cfg",
  ".conf",
  ".csv",
  ".tsv",
  ".sql",
  ".py",
  ".java",
  ".go",
  ".rs",
  ".c",
  ".h",
  ".cpp",
  ".hpp",
  ".cc",
  ".cs",
  ".php",
  ".rb",
  ".sh",
  ".bash",
  ".zsh",
  ".vue",
  ".scss",
  ".sass",
  ".less",
  ".env",
  ".log",
]);

const TEXT_PREVIEW_BASENAMES = new Set([
  "dockerfile",
  "makefile",
  "readme",
  "readme.md",
  "readme.txt",
  "license",
  "license.txt",
  ".gitignore",
  ".dockerignore",
  ".editorconfig",
  ".env",
  ".env.example",
  "requirements.txt",
  "package.json",
  "tsconfig.json",
]);

const normalizeToolName = (name: unknown): string => {
  const raw = String(name ?? "").trim().toLowerCase();
  if (!raw) {
    return "";
  }
  return raw.replace(/-/g, "_");
};

const isBrowserHitlTool = (name: unknown): boolean => {
  const normalized = normalizeToolName(name);
  return normalized ? BROWSER_HITL_TOOLS.has(normalized) : false;
};

type MCPCallMeta = {
  tool_source: string;
  tool_server_id: string;
  risk_level: string;
  hitl_required: boolean;
};

const toObjectRecord = (value: unknown): Record<string, unknown> => {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    return {};
  }
  return value as Record<string, unknown>;
};

const toBool = (value: unknown, defaultValue = false): boolean => {
  if (typeof value === "boolean") {
    return value;
  }
  const raw = String(value ?? "").trim().toLowerCase();
  if (!raw) {
    return defaultValue;
  }
  if (["1", "true", "yes", "on"].includes(raw)) {
    return true;
  }
  if (["0", "false", "no", "off"].includes(raw)) {
    return false;
  }
  return defaultValue;
};

const normalizeRiskLevel = (value: unknown): string => {
  const raw = String(value ?? "").trim().toLowerCase();
  if (raw === "high" || raw === "medium" || raw === "low") {
    return raw;
  }
  return "";
};

const extractMcpMetaFromRecord = (row: Record<string, unknown>): Partial<MCPCallMeta> => {
  const topSource = String(row.tool_source ?? row.source ?? "").trim().toLowerCase();
  const topServerId = String(row.tool_server_id ?? row.server_id ?? "").trim();
  const topRisk = normalizeRiskLevel(row.risk_level);
  const topHitl = toBool(row.hitl_required, false);

  const nested = toObjectRecord(row._tool_meta);
  const nestedSource = String(nested.tool_source ?? nested.source ?? "").trim().toLowerCase();
  const nestedServerId = String(nested.tool_server_id ?? nested.server_id ?? "").trim();
  const nestedRisk = normalizeRiskLevel(nested.risk_level);
  const nestedHitl = toBool(nested.hitl_required, false);

  return {
    tool_source: topSource || nestedSource || "",
    tool_server_id: topServerId || nestedServerId || "",
    risk_level: topRisk || nestedRisk || "",
    hitl_required: topHitl || nestedHitl,
  };
};

const resolveMcpCallMeta = (
  payload: Record<string, unknown>,
  request: Record<string, unknown> | null,
  response: Record<string, unknown> | null,
  current?: ManusCall | null,
): MCPCallMeta => {
  const payloadMeta = extractMcpMetaFromRecord(payload);
  const requestMeta = extractMcpMetaFromRecord(request ?? {});
  const responseMeta = extractMcpMetaFromRecord(response ?? {});
  return {
    tool_source: payloadMeta.tool_source
      || requestMeta.tool_source
      || responseMeta.tool_source
      || String(current?.tool_source ?? "").trim().toLowerCase(),
    tool_server_id: payloadMeta.tool_server_id
      || requestMeta.tool_server_id
      || responseMeta.tool_server_id
      || String(current?.tool_server_id ?? "").trim(),
    risk_level: payloadMeta.risk_level
      || requestMeta.risk_level
      || responseMeta.risk_level
      || normalizeRiskLevel(current?.risk_level),
    hitl_required: Boolean(
      payloadMeta.hitl_required
      || requestMeta.hitl_required
      || responseMeta.hitl_required
      || current?.hitl_required,
    ),
  };
};

const toMcpCallMetaFromRow = (row: Record<string, unknown>): MCPCallMeta => {
  const request = toObjectRecord(row.request);
  const response = toObjectRecord(row.response);
  return resolveMcpCallMeta(row, request, response, null);
};

const isMcpCall = (call: ManusCall): boolean => {
  const source = String(call.tool_source ?? "").trim().toLowerCase();
  if (source === "mcp") {
    return true;
  }
  return Boolean(String(call.tool_server_id ?? "").trim());
};

const formatRiskLabel = (riskLevel: string): string => {
  const value = normalizeRiskLevel(riskLevel);
  if (value === "high") {
    return "高风险";
  }
  if (value === "medium") {
    return "中风险";
  }
  if (value === "low") {
    return "低风险";
  }
  return "";
};

const messages = ref<ChatMessage[]>([]);
const manusPlan = ref<ManusPlan | null>(null);
// 按 run_id 缓存每次执行的计划快照，避免新问题到来时覆盖旧消息下方的任务记录。
const manusPlansByRunId = ref<Record<string, ManusPlan>>({});
const hasMessages = computed(() => messages.value.length > 0 || !!manusPlan.value);
const expandedSteps = ref<Record<string, boolean>>({});
const planPanelExpanded = ref(true);
const thinkingTick = ref(0);
const requestVersion = ref(0);
const sessionTasks = ref<SessionTaskItem[]>([]);
const taskTotal = ref(0);
const taskListScrolling = ref(false);
const taskSectionCollapsed = ref(false);
let taskListScrollTimer: ReturnType<typeof setTimeout> | null = null;
const wsConnection = ref<WebSocket | null>(null);
const activeRunId = ref<string | null>(null);
const lastReceivedSeq = ref(0);
const cancelRequested = ref(false);
const pauseRequested = ref(false);
const continueRequested = ref(false);
const browserHitlVisible = ref(false);
const browserHitlSessionId = ref("");
const browserHitlStatus = ref("idle");
const browserHitlNovncUrl = ref("");
const browserHitlError = ref("");
const browserHitlBusy = ref(false);
const browserHitlRaw = ref<Record<string, unknown> | null>(null);
let browserHitlAutoCloseTimer: ReturnType<typeof setTimeout> | null = null;
const rightPanelMode = ref<RightPanelMode>("none");
const filePreviewVisible = ref(false);
const filePreviewPath = ref("");
const filePreviewStatus = ref("idle");
const filePreviewError = ref("");
const filePreviewTab = ref<FilePreviewTab>("preview");
const filePreviewContent = ref("");
const filePreviewRawRequest = ref<Record<string, unknown> | null>(null);
const filePreviewRawResponse = ref<Record<string, unknown> | null>(null);
let filePreviewStreamTimer: ReturnType<typeof setInterval> | null = null;
const tavilySearchVisible = ref(false);
const tavilySearchStatus = ref("idle");
const tavilySearchQuery = ref("");
const tavilySearchAnswer = ref("");
const tavilySearchError = ref("");
const tavilySearchResults = ref<TavilySearchResultItem[]>([]);
const greetingStepOpsExpanded = ref<Record<string, boolean>>({});
const mcpServers = ref<MCPServerItem[]>([]);
const mcpServersLoading = ref(false);
const mcpServersError = ref("");
const settingsModalVisible = ref(false);
const settingsActiveTab = ref<SettingsTab>("mcp");
const runGeneratedFiles = ref<GeneratedFileItem[]>([]);
const taskFilesModalVisible = ref(false);
const taskFilesModalLoading = ref(false);
const taskFilesModalError = ref("");
const taskFilesModalSessionId = ref("");
const taskFilesModalFiles = ref<GeneratedFileItem[]>([]);
const imagePreviewVisible = ref(false);
const imagePreviewUrl = ref("");
const imagePreviewTitle = ref("");
const planBackfilledFromHistory = ref(false);

let thinkingTimer: ReturnType<typeof setInterval> | null = null;
const currentRunStartedAtMs = ref<number | null>(null);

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
const thinkingElapsedSeconds = computed(() => {
  if (!sending.value || !currentRunStartedAtMs.value) {
    return 0;
  }
  // bind computed to animation tick, so seconds refresh in realtime while running
  const _tick = thinkingTick.value;
  void _tick;
  return Math.max(0, Math.floor((Date.now() - currentRunStartedAtMs.value) / 1000));
});
const rightPanelVisible = computed(
  () => browserHitlVisible.value || filePreviewVisible.value || tavilySearchVisible.value,
);
const mcpServerCount = computed(() => mcpServers.value.length);
const settingsTabTitle = computed(() => {
  const mapping: Record<SettingsTab, string> = {
    account: "账户",
    settings: "设置",
    mcp: "MCP",
    skills: "技能",
  };
  return mapping[settingsActiveTab.value] || "设置";
});
const currentUserInitial = computed(() => {
  const username = String(currentUser.value?.username || "").trim();
  return username ? username.slice(0, 1).toUpperCase() : "A";
});
const authLoadingTitle = computed(() =>
  currentUser.value ? "正在进入工作区" : "正在校验登录状态",
);
const authLoadingSubtitle = computed(() =>
  currentUser.value
    ? `欢迎回来，${currentUser.value.username}`
    : "稍等片刻，正在确认当前浏览器会话",
);
const hasPlanPanel = computed(() => sending.value || !!manusPlan.value?.steps?.length);
const progressCurrent = computed(() => manusPlan.value?.completed_steps ?? 0);
const progressTotal = computed(() => manusPlan.value?.steps?.length ?? 0);
const planHasUnfinishedSteps = computed(() =>
  (manusPlan.value?.steps ?? []).some((step) => {
    const status = String(step.status ?? "").trim().toLowerCase();
    return status !== "done" && status !== "completed" && status !== "aborted" && status !== "failed";
  }),
);
const canContinueTask = computed(() => {
  if (sending.value || continueRequested.value) {
    return false;
  }
  const plan = manusPlan.value;
  if (!plan) {
    return false;
  }
  const taskId = String(plan.task_id ?? "").trim();
  if (!taskId) {
    return false;
  }
  if (Boolean(plan.can_continue)) {
    return true;
  }
  const status = String(plan.status ?? "").trim().toLowerCase();
  if (status === "paused") {
    return true;
  }
  // 刷新后可能短暂停留在 running（暂停尚未落库），允许点击“继续”触发自动轮询。
  return status === "running" && planHasUnfinishedSteps.value;
});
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
const getPlanRunId = (plan: ManusPlan | null | undefined): string =>
  String(plan?.task_id ?? "").trim();

const createEmptyManusPlan = (goal = ""): ManusPlan => ({
  goal,
  status: "running",
  round_index: 0,
  completed_steps: 0,
  failure_reason: "",
  final_answer: "",
  steps: [],
});

// 优先使用显式 run_id，其次回退到 plan.task_id，保证所有运行态事件都能落到对应计划。
const normalizePlanRunId = (runId: string, fallbackPlan: ManusPlan | null | undefined = null): string => {
  const normalized = String(runId ?? "").trim();
  if (normalized) {
    return normalized;
  }
  return getPlanRunId(fallbackPlan);
};

const getPlanByRunId = (runId: string): ManusPlan | null => {
  const normalized = String(runId ?? "").trim();
  if (!normalized) {
    return null;
  }
  return manusPlansByRunId.value[normalized] ?? null;
};

const setPlanByRunId = (runId: string, plan: ManusPlan): ManusPlan => {
  const normalized = normalizePlanRunId(runId, plan);
  if (!normalized) {
    return plan;
  }
  plan.task_id = normalized;
  manusPlansByRunId.value = {
    ...manusPlansByRunId.value,
    [normalized]: plan,
  };
  return plan;
};

const ensurePlanForRun = (runId = "", goal = ""): ManusPlan => {
  const normalized = String(runId ?? "").trim();
  if (!normalized) {
    if (!manusPlan.value) {
      manusPlan.value = createEmptyManusPlan(goal);
    }
    return manusPlan.value;
  }
  const existing = getPlanByRunId(normalized);
  if (existing) {
    return existing;
  }
  const created = createEmptyManusPlan(goal);
  created.task_id = normalized;
  return setPlanByRunId(normalized, created);
};

const getPlanForGreetingMessage = (message: ChatMessage | null | undefined): ManusPlan | null => {
  if (!message || message.role !== "assistant" || message.message_kind !== "greeting") {
    return null;
  }
  const runId = String(message.run_id ?? "").trim();
  if (!runId) {
    return null;
  }
  return getPlanByRunId(runId);
};

const hasGreetingMessageForRun = (runId: string): boolean => {
  const normalizedRunId = String(runId ?? "").trim();
  if (!normalizedRunId) {
    return false;
  }
  return messages.value.some(
    (msg) =>
      msg.role === "assistant"
      && msg.message_kind === "greeting"
      && String(msg.run_id ?? "").trim() === normalizedRunId,
  );
};

const isLastAssistantMessageForRun = (runId: string, index: number): boolean => {
  const normalizedRunId = String(runId ?? "").trim();
  if (!normalizedRunId || index < 0) {
    return false;
  }
  for (let idx = messages.value.length - 1; idx >= 0; idx -= 1) {
    const msg = messages.value[idx];
    if (
      msg?.role === "assistant"
      && msg.message_kind !== "greeting"
      && String(msg.run_id ?? "").trim() === normalizedRunId
    ) {
      return idx === index;
    }
  }
  return false;
};

const latestUserMessageIndex = computed(() => {
  for (let idx = messages.value.length - 1; idx >= 0; idx -= 1) {
    if (messages.value[idx]?.role === "user") {
      return idx;
    }
  }
  return -1;
});

// 当前 run 的 greeting 若暂时未产出，则退回挂到本轮 user 消息下，避免顶部任务记录完全消失。
const getInlinePlanContext = (
  message: ChatMessage | null | undefined,
  index = -1,
): { runId: string; plan: ManusPlan | null } => {
  const greetingPlan = getPlanForGreetingMessage(message);
  if (greetingPlan) {
    return {
      runId: String(message?.run_id ?? "").trim(),
      plan: greetingPlan,
    };
  }
  const messageRunId = String(message?.run_id ?? "").trim();
  if (
    message?.role === "assistant"
    && message.message_kind !== "greeting"
    && messageRunId
    && !hasGreetingMessageForRun(messageRunId)
    && isLastAssistantMessageForRun(messageRunId, index)
  ) {
    return {
      runId: messageRunId,
      plan: getPlanByRunId(messageRunId),
    };
  }
  if (message?.role !== "user" || index < 0 || index !== latestUserMessageIndex.value) {
    return { runId: "", plan: null };
  }
  const runId = String(activeRunId.value ?? "").trim();
  if (!runId || hasGreetingMessageForRun(runId)) {
    return { runId: "", plan: null };
  }
  return {
    runId,
    plan: getPlanByRunId(runId) ?? manusPlan.value,
  };
};

// 问候语下方的简版任务记录优先绑定 greeting；当前 run 没有 greeting 时，临时挂在最新用户消息下。
const shouldRenderPlanAfterMessage = (message: ChatMessage | null | undefined, index = -1): boolean =>
  Boolean(getInlinePlanContext(message, index).plan?.steps?.length);

const buildFallbackGreeting = (userRequest: string): string => {
  const cleaned = compactText(userRequest, 56);
  if (!cleaned) {
    return "已收到您的请求，正在处理中。";
  }
  return `已收到您的请求，正在处理：${cleaned}`;
};

const buildHistoryGreetingMessage = (runId: string, userContent: string): ChatMessage => ({
  role: "assistant",
  content: buildFallbackGreeting(userContent),
  message_kind: "greeting",
  stream_completed: true,
  run_id: runId || undefined,
});

// 历史消息不会持久化 greeting，因此这里按 run 回补，保证旧任务也能挂接步骤记录。
const ensureHistoryGreetingMessages = (
  historyMessages: ChatMessage[],
  runIds: string[] = [],
): ChatMessage[] => {
  if (!historyMessages.length) {
    return historyMessages;
  }
  const normalizedRunIds = [...new Set(runIds.map((item) => String(item ?? "").trim()).filter(Boolean))];
  if (!normalizedRunIds.length) {
    return historyMessages;
  }
  const greetingRunIds = new Set(
    historyMessages
      .filter((msg) => msg.role === "assistant" && msg.message_kind === "greeting")
      .map((msg) => String(msg.run_id ?? "").trim())
      .filter(Boolean),
  );
  const latestUserIndexByRun = new Map<string, number>();
  const latestUserContentByRun = new Map<string, string>();
  historyMessages.forEach((msg, index) => {
    const runId = String(msg.run_id ?? "").trim();
    if (msg.role !== "user" || !runId) {
      return;
    }
    latestUserIndexByRun.set(runId, index);
    latestUserContentByRun.set(runId, String(msg.content ?? ""));
  });
  const greetingsByIndex = new Map<number, ChatMessage[]>();
  normalizedRunIds.forEach((runId) => {
    if (greetingRunIds.has(runId)) {
      return;
    }
    const latestUserIndex = latestUserIndexByRun.get(runId);
    if (latestUserIndex === undefined) {
      return;
    }
    const row = greetingsByIndex.get(latestUserIndex) ?? [];
    row.push(buildHistoryGreetingMessage(runId, latestUserContentByRun.get(runId) ?? ""));
    greetingsByIndex.set(latestUserIndex, row);
  });
  if (!greetingsByIndex.size) {
    return historyMessages;
  }
  const nextMessages: ChatMessage[] = [];
  historyMessages.forEach((msg, index) => {
    nextMessages.push(msg);
    const extraGreetings = greetingsByIndex.get(index) ?? [];
    if (extraGreetings.length) {
      nextMessages.push(...extraGreetings);
    }
  });
  return nextMessages;
};

const isStartedGreetingStepStatus = (status: string): boolean => {
  const normalized = String(status ?? "").trim().toLowerCase();
  return [
    "active",
    "running",
    "done",
    "completed",
    "failed",
    "aborted",
    "paused",
    "needs_user_input",
    "waiting_human",
  ].includes(normalized);
};

const greetingPlanStepsForMessage = (message: ChatMessage | null | undefined, index = -1): ManusPlanStep[] => {
  const steps = getInlinePlanContext(message, index).plan?.steps ?? [];
  if (!steps.length) {
    return [];
  }
  const lastStartedIndex = steps.reduce((lastIndex, step, index) => (
    isStartedGreetingStepStatus(step.status) ? index : lastIndex
  ), -1);
  if (lastStartedIndex >= 0) {
    return steps.slice(0, lastStartedIndex + 1);
  }
  return steps[0] ? [steps[0]] : [];
};

const compactText = (value: unknown, maxLen = 72): string => {
  const raw = String(value ?? "").replace(/\s+/g, " ").trim();
  if (!raw) {
    return "";
  }
  if (raw.length <= maxLen) {
    return raw;
  }
  return `${raw.slice(0, Math.max(1, maxLen - 1)).trim()}…`;
};

const pickOperationDetail = (request: Record<string, unknown>): string => {
  const keyOrder = [
    "query",
    "keyword",
    "keywords",
    "prompt",
    "goal",
    "objective",
    "task",
    "url",
    "path",
    "file_path",
    "target",
  ];
  for (const key of keyOrder) {
    const value = request[key];
    if (typeof value === "string" && value.trim()) {
      return compactText(value, 84);
    }
    if (Array.isArray(value) && value.length) {
      const candidate = value
        .map((item) => String(item ?? "").trim())
        .filter(Boolean)
        .join("，");
      if (candidate) {
        return compactText(candidate, 84);
      }
    }
  }
  return "";
};

const formatOperationAction = (toolName: string): string => {
  const normalized = normalizeToolName(toolName);
  if (normalized === TAVILY_SEARCH_TOOL_NAME) {
    return "正在搜索网络";
  }
  if (normalized === "file_write") {
    return "正在写入文件";
  }
  if (normalized === "file_read") {
    return "正在读取文件";
  }
  if (normalized.startsWith("browser_session_")) {
    return "正在执行浏览器操作";
  }
  if (normalized.startsWith("mcp_")) {
    return "正在调用 MCP 工具";
  }
  if (normalized) {
    return `正在执行 ${normalized}`;
  }
  return "正在执行操作";
};

const callStatus = (call: ManusCall): string => {
  const response = call.response;
  if (!response || typeof response !== "object" || Array.isArray(response) || !Object.keys(response).length) {
    return "active";
  }
  const success = (response as Record<string, unknown>).success;
  if (success === false) {
    return "failed";
  }
  return "done";
};

const stepOperationItems = (step: ManusPlanStep | null | undefined): PlanOperationItem[] => {
  if (!step) {
    return [];
  }
  const calls = Array.isArray(step.calls) ? step.calls.slice(-4) : [];
  return calls.map((call, index) => ({
    key: `${step.step_id}-${call.call_id || index}-${call.round_index}`,
    status: callStatus(call),
    action: formatOperationAction(String(call.tool_name ?? "")),
    detail: pickOperationDetail((call.request ?? {}) as Record<string, unknown>),
    tool_name: String(call.tool_name ?? ""),
  }));
};

const getGreetingStepOpsKey = (runId: string, stepId: string): string => {
  const normalizedRunId = String(runId ?? "").trim();
  const normalizedStepId = String(stepId ?? "").trim();
  if (!normalizedRunId) {
    return normalizedStepId;
  }
  return `${normalizedRunId}::${normalizedStepId}`;
};

const inlinePlanRunIdForMessage = (message: ChatMessage | null | undefined, index = -1): string =>
  getInlinePlanContext(message, index).runId;

const isGreetingStepOpsExpanded = (runId: string, stepId: string): boolean => {
  const key = getGreetingStepOpsKey(runId, stepId);
  if (!key) {
    return true;
  }
  const stored = greetingStepOpsExpanded.value[key];
  return stored === undefined ? true : Boolean(stored);
};

const toggleGreetingStepOps = (runId: string, stepId: string) => {
  const key = getGreetingStepOpsKey(runId, stepId);
  if (!key) {
    return;
  }
  greetingStepOpsExpanded.value[key] = !isGreetingStepOpsExpanded(runId, stepId);
};

const statusIcon = (status: string): string => {
  const normalized = String(status ?? "").trim().toLowerCase();
  if (["done", "completed"].includes(normalized)) {
    return "✓";
  }
  if (["failed", "aborted"].includes(normalized)) {
    return "✕";
  }
  if (["active", "running", "pending", "waiting_human"].includes(normalized)) {
    return "◔";
  }
  if (normalized === "paused") {
    return "⏸";
  }
  if (normalized === "needs_user_input") {
    return "?";
  }
  return "•";
};

const operationIcon = (operation: PlanOperationItem): string => {
  const normalizedTool = normalizeToolName(operation.tool_name);
  if (normalizedTool === TAVILY_SEARCH_TOOL_NAME) {
    return "⌕";
  }
  if (normalizedTool === "file_write") {
    return "✎";
  }
  if (normalizedTool === "file_read") {
    return "☰";
  }
  if (normalizedTool.startsWith("browser_session_")) {
    return "◉";
  }
  if (normalizedTool.startsWith("mcp_")) {
    return "◇";
  }
  if (normalizedTool) {
    return "⚙";
  }
  return "•";
};

const statusLabel = (status: string) => {
  const mapping: Record<string, string> = {
    idle: "空闲",
    pending: "待执行",
    active: "执行中",
    done: "已完成",
    failed: "失败",
    skipped: "跳过",
    stopped: "已停止",
    waiting_human: "人工接管中",
    completed: "已完成",
    running: "执行中",
    aborted: "已终止",
    paused: "已暂停",
    needs_user_input: "需用户确认",
  };
  return mapping[status] || status;
};

const formatTaskClock = (raw: string | null | undefined): string => {
  const text = String(raw ?? "").trim();
  if (!text) {
    return "";
  }
  const dt = new Date(text);
  if (Number.isNaN(dt.getTime())) {
    return "";
  }
  return dt.toLocaleTimeString("zh-CN", {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
};

const taskPreviewText = (task: SessionTaskItem): string => {
  const domain = String(task.last_domain ?? "").trim();
  const normalizedDomain = domain.toLowerCase();
  if (
    domain &&
    !["tech", "general", "default", "unknown", "other"].includes(normalizedDomain) &&
    domain.length > 4
  ) {
    return domain;
  }
  const rawTitle = String(task.title ?? "").trim();
  if (!rawTitle) {
    return "";
  }
  if (rawTitle.length <= 28) {
    return rawTitle;
  }
  return `${rawTitle.slice(0, 28)}...`;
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

const formatFileSize = (size: number) => {
  const bytes = Number(size ?? 0);
  if (!Number.isFinite(bytes) || bytes < 0) {
    return "";
  }
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KB`;
  }
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
};

const buildDownloadUrlBySessionFile = (sessionId: string, runId: string, relativePath: string) => {
  const sid = String(sessionId ?? "").trim();
  const rid = String(runId ?? "").trim();
  const rel = String(relativePath ?? "").trim();
  if (!sid || !rel) {
    return "";
  }
  const query = new URLSearchParams({
    session_id: sid,
    path: rel,
  });
  if (rid) {
    query.set("run_id", rid);
  }
  return `/api/files/download?${query.toString()}`;
};

const parseSessionFilePath = (path: string): { session_id: string; run_id: string; relative_path: string } => {
  const text = String(path ?? "").trim();
  if (!text) {
    return { session_id: "", run_id: "", relative_path: "" };
  }
  const normalized = text.replace(/\\/g, "/");
  const marker = "/session_files/";
  const idx = normalized.indexOf(marker);
  if (idx < 0) {
    return { session_id: "", run_id: "", relative_path: "" };
  }
  const tail = normalized.slice(idx + marker.length);
  const parts = tail.split("/").filter(Boolean);
  if (!parts.length) {
    return { session_id: "", run_id: "", relative_path: "" };
  }
  const session_id = String(parts[0] ?? "").trim();
  const run_id = String(parts[1] ?? "").trim();
  const relative_path = parts.length > 2 ? parts.slice(2).join("/").trim() : "";
  if (!session_id) {
    return { session_id: "", run_id: "", relative_path: "" };
  }
  // backward compatibility: old format /session_files/{session}/{relative_path}
  if (!run_id && parts.length >= 2) {
    return {
      session_id,
      run_id: "",
      relative_path: parts.slice(1).join("/").trim(),
    };
  }
  return {
    session_id,
    run_id,
    relative_path,
  };
};

const generatedFileKey = (item: GeneratedFileItem): string =>
  `${item.session_id}|${item.run_id}|${item.relative_path}|${item.path}|${item.download_url}`;

const mergeGeneratedFiles = (
  base: GeneratedFileItem[],
  incoming: GeneratedFileItem[],
): GeneratedFileItem[] => {
  if (!incoming.length) {
    return [...base];
  }
  const merged = [...base];
  const seen = new Set(merged.map((item) => generatedFileKey(item)));
  for (const row of incoming) {
    const key = generatedFileKey(row);
    if (seen.has(key)) {
      continue;
    }
    seen.add(key);
    merged.push(row);
  }
  return merged;
};

const inferFileKind = (name: string): string => {
  const lower = String(name ?? "").toLowerCase();
  if (lower.endsWith(".md") || lower.endsWith(".markdown")) return "markdown";
  if (lower.endsWith(".html") || lower.endsWith(".htm")) return "html";
  if (lower.endsWith(".css")) return "css";
  if (lower.endsWith(".js") || lower.endsWith(".jsx")) return "javascript";
  if (lower.endsWith(".ts") || lower.endsWith(".tsx")) return "typescript";
  if (lower.endsWith(".json")) return "json";
  if (lower.endsWith(".vue")) return "vue";
  if (/\.(py|java|go|rs|cpp|c|h)$/.test(lower)) return "code";
  if (/\.(png|jpe?g|gif|webp|svg|bmp|ico)$/.test(lower)) return "image";
  if (/\.(zip|tar|gz|rar|7z)$/.test(lower)) return "archive";
  return "file";
};

const inferFileIconText = (name: string): string => {
  const kind = inferFileKind(name);
  if (kind === "markdown") return "M";
  if (kind === "html") return "</>";
  if (kind === "css") return "CSS";
  if (kind === "javascript") return "JS";
  if (kind === "typescript") return "TS";
  if (kind === "json") return "JSON";
  if (kind === "vue") return "V";
  if (kind === "image") return "IMG";
  if (kind === "archive") return "ZIP";
  return "FILE";
};

const getNormalizedFileName = (pathLike: string): string => {
  const raw = String(pathLike ?? "").trim();
  if (!raw) {
    return "";
  }
  const segments = raw.split("/");
  return String(segments[segments.length - 1] ?? "").trim().toLowerCase();
};

const getFileExtension = (pathLike: string): string => {
  const fileName = getNormalizedFileName(pathLike);
  if (!fileName) {
    return "";
  }
  const dotIndex = fileName.lastIndexOf(".");
  if (dotIndex <= 0) {
    return "";
  }
  return fileName.slice(dotIndex);
};

const isTextLikeFile = (pathLike: string): boolean => {
  const fileName = getNormalizedFileName(pathLike);
  if (!fileName) {
    return true;
  }
  if (TEXT_PREVIEW_BASENAMES.has(fileName)) {
    return true;
  }
  return TEXT_PREVIEW_EXTENSIONS.has(getFileExtension(fileName));
};

const isHtmlPreviewFile = (pathLike: string): boolean => {
  const lower = String(pathLike ?? "").toLowerCase();
  return lower.endsWith(".html") || lower.endsWith(".htm");
};

const isMarkdownPreviewFile = (pathLike: string): boolean => {
  const lower = String(pathLike ?? "").toLowerCase();
  return lower.endsWith(".md") || lower.endsWith(".markdown");
};

const supportsRichPreview = (pathLike: string): boolean =>
  isHtmlPreviewFile(pathLike) || isMarkdownPreviewFile(pathLike);

const escapeHtml = (raw: string): string =>
  String(raw ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/\"/g, "&quot;")
    .replace(/'/g, "&#39;");

const sanitizeMarkdownLink = (rawUrl: string): string => {
  const text = String(rawUrl ?? "").trim();
  if (!text) {
    return "";
  }
  if (text.startsWith("/") || text.startsWith("./") || text.startsWith("../") || text.startsWith("#")) {
    return text;
  }
  try {
    const url = new URL(text, window.location.origin);
    if (["http:", "https:", "mailto:"].includes(url.protocol)) {
      return url.toString();
    }
    return "";
  } catch {
    return "";
  }
};

const renderMarkdownInline = (line: string): string => {
  let text = escapeHtml(line);
  text = text.replace(/`([^`\n]+)`/g, "<code>$1</code>");
  text = text.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  text = text.replace(/__([^_]+)__/g, "<strong>$1</strong>");
  text = text.replace(/\*([^*\n]+)\*/g, "<em>$1</em>");
  text = text.replace(/_([^_\n]+)_/g, "<em>$1</em>");
  text = text.replace(/~~([^~]+)~~/g, "<del>$1</del>");
  text = text.replace(/\[([^\]]+)\]\(([^)]+)\)/g, (_m, label: string, href: string) => {
    const safeHref = sanitizeMarkdownLink(href);
    if (!safeHref) {
      return label;
    }
    return `<a href="${escapeHtml(safeHref)}" target="_blank" rel="noopener noreferrer">${label}</a>`;
  });
  return text;
};

const renderMarkdownToHtml = (markdown: string): string => {
  const lines = String(markdown ?? "").replace(/\r\n?/g, "\n").split("\n");
  const html: string[] = [];
  let paragraph: string[] = [];
  let inCodeFence = false;
  let codeFenceMarker = "";
  let codeFenceLang = "";
  let codeLines: string[] = [];
  let listMode: "ul" | "ol" | null = null;

  const flushParagraph = () => {
    if (!paragraph.length) {
      return;
    }
    html.push(`<p>${paragraph.map((line) => renderMarkdownInline(line)).join("<br />")}</p>`);
    paragraph = [];
  };

  const closeList = () => {
    if (!listMode) {
      return;
    }
    html.push(listMode === "ul" ? "</ul>" : "</ol>");
    listMode = null;
  };

  for (const rawLine of lines) {
    const line = String(rawLine ?? "");
    const trimmed = line.trim();

    if (inCodeFence) {
      if (trimmed.startsWith(codeFenceMarker)) {
        const languageClass = codeFenceLang ? ` class="language-${escapeHtml(codeFenceLang)}"` : "";
        html.push(`<pre><code${languageClass}>${escapeHtml(codeLines.join("\n"))}</code></pre>`);
        inCodeFence = false;
        codeFenceMarker = "";
        codeFenceLang = "";
        codeLines = [];
      } else {
        codeLines.push(line);
      }
      continue;
    }

    const fenceStart = trimmed.match(/^(```|~~~)\s*([a-zA-Z0-9_-]+)?\s*$/);
    if (fenceStart) {
      flushParagraph();
      closeList();
      inCodeFence = true;
      codeFenceMarker = fenceStart[1];
      codeFenceLang = String(fenceStart[2] ?? "").trim();
      codeLines = [];
      continue;
    }

    if (!trimmed) {
      flushParagraph();
      closeList();
      continue;
    }

    const headingMatch = trimmed.match(/^(#{1,6})\s+(.+)$/);
    if (headingMatch) {
      flushParagraph();
      closeList();
      const level = headingMatch[1].length;
      html.push(`<h${level}>${renderMarkdownInline(headingMatch[2])}</h${level}>`);
      continue;
    }

    if (/^(-{3,}|\*{3,}|_{3,})$/.test(trimmed)) {
      flushParagraph();
      closeList();
      html.push("<hr />");
      continue;
    }

    const quoteMatch = trimmed.match(/^>\s?(.*)$/);
    if (quoteMatch) {
      flushParagraph();
      closeList();
      html.push(`<blockquote>${renderMarkdownInline(quoteMatch[1])}</blockquote>`);
      continue;
    }

    const unorderedMatch = trimmed.match(/^[-*+]\s+(.+)$/);
    if (unorderedMatch) {
      flushParagraph();
      if (listMode !== "ul") {
        closeList();
        html.push("<ul>");
        listMode = "ul";
      }
      html.push(`<li>${renderMarkdownInline(unorderedMatch[1])}</li>`);
      continue;
    }

    const orderedMatch = trimmed.match(/^\d+\.\s+(.+)$/);
    if (orderedMatch) {
      flushParagraph();
      if (listMode !== "ol") {
        closeList();
        html.push("<ol>");
        listMode = "ol";
      }
      html.push(`<li>${renderMarkdownInline(orderedMatch[1])}</li>`);
      continue;
    }

    closeList();
    paragraph.push(line);
  }

  flushParagraph();
  closeList();
  if (inCodeFence) {
    const languageClass = codeFenceLang ? ` class="language-${escapeHtml(codeFenceLang)}"` : "";
    html.push(`<pre><code${languageClass}>${escapeHtml(codeLines.join("\n"))}</code></pre>`);
  }
  return html.join("\n");
};

const buildMarkdownPreviewDocument = (markdown: string): string => {
  const body = renderMarkdownToHtml(markdown).trim();
  const content = body || "<p class=\"md-empty\">(empty markdown)</p>";
  return `<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <style>
    :root { color-scheme: light; }
    body {
      margin: 0;
      padding: 20px;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      font-size: 15px;
      line-height: 1.65;
      color: #1d2735;
      background: #ffffff;
    }
    .md-root { max-width: 900px; margin: 0 auto; }
    h1, h2, h3, h4, h5, h6 { line-height: 1.3; margin: 1.1em 0 0.55em; color: #152238; }
    h1 { font-size: 1.85em; border-bottom: 1px solid #e8eef6; padding-bottom: 0.35em; }
    h2 { font-size: 1.5em; border-bottom: 1px solid #edf1f7; padding-bottom: 0.3em; }
    h3 { font-size: 1.25em; }
    p { margin: 0.7em 0; }
    ul, ol { margin: 0.65em 0 0.65em 1.25em; padding: 0; }
    li { margin: 0.25em 0; }
    blockquote {
      margin: 0.9em 0;
      padding: 0.3em 1em;
      color: #4d6076;
      border-left: 3px solid #d6e0ee;
      background: #f7faff;
    }
    pre {
      margin: 0.9em 0;
      padding: 12px 14px;
      overflow: auto;
      border-radius: 10px;
      border: 1px solid #ecf0f6;
      background: #f8fafc;
      color: #223249;
      font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", "Courier New", monospace;
      font-size: 13px;
      line-height: 1.55;
    }
    code {
      padding: 0.15em 0.35em;
      border-radius: 6px;
      background: #f1f5fa;
      color: #1a3559;
      font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", "Courier New", monospace;
      font-size: 0.92em;
    }
    pre code { padding: 0; background: transparent; border-radius: 0; }
    a { color: #2a66c4; text-decoration: underline; text-underline-offset: 2px; }
    hr { border: 0; border-top: 1px solid #ecf0f6; margin: 1.1em 0; }
    .md-empty { color: #8a9ab0; }
  </style>
</head>
<body>
  <article class="md-root">${content}</article>
</body>
</html>`;
};

const fileTypeDisplayLabel = (name: string): string => {
  const kind = inferFileKind(name);
  if (kind === "markdown") return "Markdown";
  if (kind === "html" || kind === "css" || kind === "javascript" || kind === "typescript" || kind === "json") {
    return "代码";
  }
  if (kind === "vue") return "Vue";
  if (kind === "image") return "图片";
  if (kind === "archive") return "压缩包";
  if (kind === "code") return "代码";
  return "文件";
};

const formatRelativeTime = (raw: string | undefined): string => {
  const text = String(raw ?? "").trim();
  if (!text) {
    return "";
  }
  const ts = Date.parse(text);
  if (!Number.isFinite(ts)) {
    return "";
  }
  const seconds = Math.max(0, Math.floor((Date.now() - ts) / 1000));
  if (seconds < 60) return "刚刚";
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes} 分钟前`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} 小时前`;
  const days = Math.floor(hours / 24);
  return `${days} 天前`;
};

const fileTypeMetaText = (file: GeneratedFileItem): string => {
  const typeLabel = fileTypeDisplayLabel(file.name);
  const size = formatFileSize(file.size);
  return size ? `${typeLabel} · ${size}` : typeLabel;
};

const formatGeneratedFileMeta = (file: GeneratedFileItem): string => fileTypeMetaText(file);

const pickSessionIdFromFiles = (files: GeneratedFileItem[]): string =>
  String(files.find((item) => String(item.session_id ?? "").trim())?.session_id ?? currentSessionId.value ?? "").trim();

const pickRunIdFromFiles = (files: GeneratedFileItem[]): string =>
  String(files.find((item) => String(item.run_id ?? "").trim())?.run_id ?? "").trim();

const triggerDownloadByUrl = (url: string, filename?: string) => {
  const link = document.createElement("a");
  link.href = url;
  if (filename) {
    link.download = filename;
  }
  link.rel = "noreferrer";
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
};

const downloadGeneratedFile = (file: GeneratedFileItem) => {
  if (!file.download_url) {
    return;
  }
  triggerDownloadByUrl(file.download_url, file.name);
};

const buildArchiveDownloadUrl = (sessionId: string, runId: string): string => {
  const query = new URLSearchParams({ session_id: sessionId });
  if (runId) {
    query.set("run_id", runId);
  }
  return `/api/files/download-archive?${query.toString()}`;
};

const downloadSessionArchiveByFiles = (files: GeneratedFileItem[]) => {
  const sessionId = pickSessionIdFromFiles(files);
  const runId = pickRunIdFromFiles(files);
  if (!sessionId) {
    return;
  }
  const downloadName = runId ? `${sessionId}-${runId}.zip` : `${sessionId}.zip`;
  triggerDownloadByUrl(buildArchiveDownloadUrl(sessionId, runId), downloadName);
};

const closeTaskFilesModal = () => {
  taskFilesModalVisible.value = false;
  taskFilesModalLoading.value = false;
  taskFilesModalError.value = "";
  taskFilesModalFiles.value = [];
  taskFilesModalSessionId.value = "";
};

const openImagePreview = (url: string, title = "") => {
  const nextUrl = String(url ?? "").trim();
  if (!nextUrl) {
    return;
  }
  imagePreviewUrl.value = nextUrl;
  imagePreviewTitle.value = String(title ?? "").trim();
  imagePreviewVisible.value = true;
};

const closeImagePreview = () => {
  imagePreviewVisible.value = false;
  imagePreviewUrl.value = "";
  imagePreviewTitle.value = "";
};

const openGeneratedFile = async (file: GeneratedFileItem) => {
  const previewPath = file.relative_path || file.name || file.path || "";
  if (inferFileKind(previewPath) === "image" && file.download_url) {
    openImagePreview(file.download_url, file.name || previewPath);
    return;
  }
  ensureRightPanelFile();
  stopFilePreviewStreaming();
  filePreviewRawRequest.value = null;
  filePreviewRawResponse.value = null;
  filePreviewPath.value = file.relative_path || file.name || file.path || "";
  filePreviewError.value = "";
  filePreviewStatus.value = "running";
  filePreviewContent.value = "";
  filePreviewTab.value = supportsRichPreview(previewPath) ? "preview" : "source";
  if (!isTextLikeFile(previewPath)) {
    filePreviewContent.value = FILE_PREVIEW_UNSUPPORTED_MESSAGE;
    filePreviewTab.value = "source";
    filePreviewStatus.value = "done";
    return;
  }
  try {
    const resp = await fetch(file.download_url);
    if (!resp.ok) {
      throw new Error(`读取文件失败: ${resp.status}`);
    }
    const text = await resp.text();
    filePreviewContent.value = text;
    filePreviewStatus.value = "done";
  } catch (err) {
    filePreviewStatus.value = "failed";
    filePreviewError.value = String((err as Error)?.message || err || "读取文件失败");
  }
};

const previewFileFromModal = (file: GeneratedFileItem) => {
  closeTaskFilesModal();
  void openGeneratedFile(file);
};

const openAllSessionFiles = async (files: GeneratedFileItem[]) => {
  const sessionId = pickSessionIdFromFiles(files);
  const runId = pickRunIdFromFiles(files);
  if (!sessionId) {
    return;
  }
  taskFilesModalVisible.value = true;
  taskFilesModalLoading.value = true;
  taskFilesModalError.value = "";
  taskFilesModalSessionId.value = sessionId;
  taskFilesModalFiles.value = [];
  try {
    const query = new URLSearchParams({ session_id: sessionId });
    if (runId) {
      query.set("run_id", runId);
    }
    const resp = await fetch(`/api/files/list?${query.toString()}`);
    if (!resp.ok) {
      throw new Error(`加载失败: ${resp.status}`);
    }
    const data = (await resp.json()) as Record<string, unknown>;
    taskFilesModalFiles.value = normalizeGeneratedFiles(data.files);
  } catch (err) {
    taskFilesModalError.value = String((err as Error)?.message || err || "加载文件列表失败");
  } finally {
    taskFilesModalLoading.value = false;
  }
};

const normalizeGeneratedFiles = (raw: unknown): GeneratedFileItem[] => {
  if (!Array.isArray(raw)) {
    return [];
  }
  const rows: GeneratedFileItem[] = [];
  for (const item of raw) {
    if (!item || typeof item !== "object" || Array.isArray(item)) {
      continue;
    }
    const row = item as Record<string, unknown>;
    const path = String(row.path ?? "").trim();
    const parsed = parseSessionFilePath(path);
    const session_id =
      String(row.session_id ?? "").trim() || parsed.session_id || String(currentSessionId.value ?? "").trim();
    const run_id = String(row.run_id ?? "").trim() || parsed.run_id;
    const relative_path = String(row.relative_path ?? "").trim() || parsed.relative_path;
    const downloadUrl =
      String(row.download_url ?? "").trim() || buildDownloadUrlBySessionFile(session_id, run_id, relative_path);
    const name =
      String(row.name ?? "").trim() ||
      (relative_path ? relative_path.split("/").pop() ?? "" : path ? path.split("/").pop() ?? "" : "");
    if (!downloadUrl || !name) {
      continue;
    }
    rows.push({
      session_id,
      run_id,
      path,
      relative_path,
      name,
      size: Number(row.size ?? 0),
      download_url: downloadUrl,
      updated_at: String(row.updated_at ?? "").trim() || undefined,
    });
  }
  return rows;
};

const chatAttachmentKey = (item: ChatAttachmentItem): string =>
  `${item.session_id}|${item.attachment_id}|${item.relative_path}|${item.name}`;

const normalizeChatAttachments = (raw: unknown): ChatAttachmentItem[] => {
  if (!Array.isArray(raw)) {
    return [];
  }
  const rows: ChatAttachmentItem[] = [];
  const seen = new Set<string>();
  for (const item of raw) {
    if (!item || typeof item !== "object" || Array.isArray(item)) {
      continue;
    }
    const row = item as Record<string, unknown>;
    const attachment_id = String(row.attachment_id ?? "").trim();
    const session_id = String(row.session_id ?? currentSessionId.value ?? "").trim();
    const name = String(row.name ?? "").trim();
    const relative_path = String(row.relative_path ?? "").trim();
    const download_url = String(row.download_url ?? "").trim();
    const kind = String(row.kind ?? "").trim().toLowerCase();
    if (!name || !relative_path || !download_url || (kind !== "image" && kind !== "document")) {
      continue;
    }
    const normalized: ChatAttachmentItem = {
      attachment_id,
      session_id,
      name,
      mime_type: String(row.mime_type ?? "").trim(),
      size: Number(row.size ?? 0) || 0,
      kind: kind as ChatAttachmentItem["kind"],
      relative_path,
      download_url,
      extraction_status: (() => {
        const value = String(row.extraction_status ?? "").trim().toLowerCase();
        return value === "supported" || value === "unsupported"
          ? (value as ChatAttachmentItem["extraction_status"])
          : undefined;
      })(),
      source: String(row.source ?? "").trim() || undefined,
    };
    const key = chatAttachmentKey(normalized);
    if (seen.has(key)) {
      continue;
    }
    seen.add(key);
    rows.push(normalized);
  }
  return rows;
};

const buildChatMessageParts = (
  content: string,
  attachments: ChatAttachmentItem[],
): ChatMessagePart[] => {
  const rows: ChatMessagePart[] = [];
  const text = String(content ?? "").trim();
  if (text) {
    rows.push({ type: "text", text });
  }
  attachments.forEach((attachment) => {
    rows.push({
      type: attachment.kind === "image" ? "image_attachment" : "document_attachment",
      attachment_id: attachment.attachment_id,
      name: attachment.name,
      mime_type: attachment.mime_type,
      kind: attachment.kind,
    });
  });
  return rows;
};

const buildUserChatMessage = (
  content: string,
  attachments: ChatAttachmentItem[],
): ChatMessage => {
  const text = String(content ?? "").trim();
  const normalizedAttachments = normalizeChatAttachments(attachments);
  return {
    role: "user",
    content: text,
    parts: buildChatMessageParts(text, normalizedAttachments),
    attachments: normalizedAttachments.length ? normalizedAttachments : undefined,
  };
};

const inferAttachmentKind = (file: File): ChatAttachmentItem["kind"] =>
  file.type.startsWith("image/") || inferFileKind(file.name) === "image" ? "image" : "document";

const resetPendingAttachments = () => {
  pendingAttachments.value = [];
  composerAttachmentError.value = "";
};

const queuePendingFiles = (files: File[], source: PendingAttachmentItem["source"]) => {
  if (!files.length) {
    return;
  }
  composerAttachmentError.value = "";
  const remaining = Math.max(0, MAX_CHAT_ATTACHMENTS - pendingAttachments.value.length);
  if (remaining <= 0) {
    composerAttachmentError.value = `单条消息最多添加 ${MAX_CHAT_ATTACHMENTS} 个附件`;
    return;
  }
  const accepted = files.slice(0, remaining);
  const next = [...pendingAttachments.value];
  accepted.forEach((file, index) => {
    next.push({
      client_id: `${Date.now()}-${index}-${Math.random().toString(16).slice(2, 8)}`,
      name: file.name || `attachment-${Date.now()}`,
      source,
      file,
      status: "pending",
      attachment: {
        attachment_id: "",
        session_id: String(currentSessionId.value ?? "").trim(),
        name: file.name || `attachment-${Date.now()}`,
        mime_type: file.type || "",
        size: file.size || 0,
        kind: inferAttachmentKind(file),
        relative_path: "",
        download_url: "",
        source,
      },
    });
  });
  if (files.length > accepted.length) {
    composerAttachmentError.value = `超出数量限制，仅保留前 ${remaining} 个附件`;
  }
  pendingAttachments.value = next;
};

const openAttachmentPicker = () => {
  attachmentInputRef.value?.click();
};

const removePendingAttachment = (clientId: string) => {
  pendingAttachments.value = pendingAttachments.value.filter((item) => item.client_id !== clientId);
  if (!pendingAttachments.value.length) {
    composerAttachmentError.value = "";
  }
};

const onAttachmentInputChange = (event: Event) => {
  const input = event.target as HTMLInputElement | null;
  const files = input?.files ? Array.from(input.files) : [];
  queuePendingFiles(files, "picker");
  if (input) {
    input.value = "";
  }
};

const handleComposerPaste = (event: ClipboardEvent) => {
  const clipboardItems = Array.from(event.clipboardData?.items ?? []);
  const imageFiles = clipboardItems
    .filter((item) => item.kind === "file" && item.type.startsWith("image/"))
    .map((item, index) => {
      const file = item.getAsFile();
      if (!file) {
        return null;
      }
      const extension = file.type.split("/")[1] || "png";
      const name = file.name || `pasted-image-${Date.now()}-${index}.${extension}`;
      return new File([file], name, { type: file.type || "image/png" });
    })
    .filter((item): item is File => Boolean(item));
  if (!imageFiles.length) {
    return;
  }
  event.preventDefault();
  queuePendingFiles(imageFiles, "paste");
};

const extractErrorMessage = async (resp: Response): Promise<string> => {
  try {
    const data = await resp.json() as Record<string, unknown>;
    const detail = String(data.detail ?? "").trim();
    if (detail) {
      return detail;
    }
  } catch {
    // noop
  }
  return `请求失败: ${resp.status}`;
};

const uploadPendingAttachments = async (sessionId: string): Promise<ChatAttachmentItem[]> => {
  if (!pendingAttachments.value.length) {
    return [];
  }
  const uploaded: ChatAttachmentItem[] = [];
  const next = [...pendingAttachments.value];
  for (let index = 0; index < next.length; index += 1) {
    const item = next[index];
    if (item.attachment?.download_url) {
      uploaded.push(item.attachment);
      continue;
    }
    if (!item.file) {
      next[index] = { ...item, status: "failed", error: "缺少本地文件，无法上传" };
      pendingAttachments.value = next;
      throw new Error("缺少本地文件，无法上传");
    }
    next[index] = { ...item, status: "uploading", error: "" };
    pendingAttachments.value = [...next];
    const formData = new FormData();
    formData.append("session_id", sessionId);
    formData.append("source", item.source);
    formData.append("file", item.file, item.name);
    const resp = await fetch("/api/files/upload", {
      method: "POST",
      body: formData,
    });
    if (!resp.ok) {
      const errorMessage = await extractErrorMessage(resp);
      next[index] = { ...item, status: "failed", error: errorMessage };
      pendingAttachments.value = [...next];
      throw new Error(errorMessage);
    }
    const data = await resp.json() as { attachment?: ChatAttachmentItem };
    const attachments = normalizeChatAttachments(data.attachment ? [data.attachment] : []);
    const attachment = attachments[0];
    if (!attachment) {
      next[index] = { ...item, status: "failed", error: "上传成功但返回数据无效" };
      pendingAttachments.value = [...next];
      throw new Error("上传成功但返回数据无效");
    }
    next[index] = {
      ...item,
      status: "uploaded",
      error: "",
      attachment,
    };
    pendingAttachments.value = [...next];
    uploaded.push(attachment);
  }
  return uploaded;
};

const hasComposerPayload = computed(() =>
  Boolean(taskInput.value.trim()) || pendingAttachments.value.length > 0,
);

const formatChatAttachmentMeta = (attachment: ChatAttachmentItem): string => {
  const size = formatFileSize(attachment.size);
  const base = attachment.kind === "image" ? "图片" : "附件";
  return size ? `${base} · ${size}` : base;
};

const pendingAttachmentStatusLabel = (item: PendingAttachmentItem): string => {
  if (item.status === "uploading") return "上传中";
  if (item.status === "uploaded") return "已就绪";
  if (item.status === "failed") return item.error || "上传失败";
  return item.source === "paste" ? "已粘贴" : "待上传";
};

const openChatAttachment = (attachment: ChatAttachmentItem) => {
  if (!attachment.download_url) {
    return;
  }
  if (attachment.kind === "image") {
    openImagePreview(attachment.download_url, attachment.name);
    return;
  }
  triggerDownloadByUrl(attachment.download_url, attachment.name);
};

const downloadChatAttachment = (attachment: ChatAttachmentItem) => {
  if (!attachment.download_url) {
    return;
  }
  triggerDownloadByUrl(attachment.download_url, attachment.name);
};

const attachGeneratedFilesToLatestAssistant = (files: GeneratedFileItem[]) => {
  if (!files.length) {
    return;
  }
  const index = [...messages.value]
    .map((msg, idx) => ({ msg, idx }))
    .reverse()
    .find((item) => item.msg.role === "assistant" && item.msg.message_kind !== "greeting")?.idx;
  if (index === undefined) {
    messages.value = [
      ...messages.value,
      {
        role: "assistant",
        content: "已生成以下文件：",
        generated_files: files,
      },
    ];
    return;
  }
  const target = messages.value[index];
  const existing = Array.isArray(target.generated_files) ? target.generated_files : [];
  const merged = mergeGeneratedFiles(existing, files);
  messages.value[index] = {
    ...target,
    generated_files: merged,
  };
};

const getCurrentElapsedSeconds = (): number | undefined => {
  if (!currentRunStartedAtMs.value) {
    return undefined;
  }
  const elapsed = Math.round((Date.now() - currentRunStartedAtMs.value) / 1000);
  return Math.max(0, elapsed);
};

const findRunAssistantMessageIndex = (runId: string): number => {
  const normalizedRunId = String(runId ?? "").trim();
  if (!normalizedRunId) {
    return -1;
  }
  return messages.value.findIndex(
    (msg) =>
      msg.role === "assistant"
      && msg.message_kind !== "greeting"
      && String(msg.run_id ?? "").trim() === normalizedRunId,
  );
};

const appendAssistantMessage = (
  content: string,
  elapsedSeconds?: number,
  options: { runId?: string; messageKind?: ChatMessage["message_kind"] } = {},
) => {
  const text = String(content ?? "").trim();
  if (!text) {
    return;
  }
  const message: ChatMessage = {
    role: "assistant",
    content: text,
  };
  const normalizedRunId = String(options.runId ?? "").trim();
  if (normalizedRunId) {
    message.run_id = normalizedRunId;
  }
  if (options.messageKind) {
    message.message_kind = options.messageKind;
  }
  const elapsed = elapsedSeconds ?? getCurrentElapsedSeconds();
  if (Number.isFinite(elapsed)) {
    message.elapsed_seconds = Number(elapsed);
  }
  messages.value = [...messages.value, message];
};

const upsertGreetingAssistantMessage = (
  runId: string,
  content: string,
  options: { appendDelta?: boolean; completed?: boolean } = {},
) => {
  const normalizedRunId = String(runId ?? "").trim();
  if (!normalizedRunId) {
    return;
  }
  const incoming = String(content ?? "");
  if (!incoming && !options.completed) {
    return;
  }

  const index = messages.value.findIndex(
    (msg) => msg.role === "assistant" && msg.message_kind === "greeting" && msg.run_id === normalizedRunId,
  );
  if (index < 0) {
    if (!incoming) {
      return;
    }
    const message: ChatMessage = {
      role: "assistant",
      content: incoming,
      message_kind: "greeting",
      run_id: normalizedRunId,
      stream_completed: Boolean(options.completed),
    };
    messages.value = [...messages.value, message];
    return;
  }

  const current = messages.value[index];
  const nextContent = options.appendDelta ? `${current.content}${incoming}` : incoming || current.content;
  const nextMessage: ChatMessage = {
    ...current,
    content: nextContent,
    stream_completed: Boolean(options.completed) || Boolean(current.stream_completed),
  };
  messages.value[index] = nextMessage;
  messages.value = [...messages.value];
};

const upsertFinalStreamingAssistantMessage = (
  runId: string,
  content: string,
  options: { appendDelta?: boolean; completed?: boolean } = {},
) => {
  const normalizedRunId = String(runId ?? "").trim();
  if (!normalizedRunId) {
    return;
  }
  const incoming = String(content ?? "");
  if (!incoming && !options.completed) {
    return;
  }

  const streamingIndex = messages.value.findIndex(
    (msg) => msg.role === "assistant" && msg.message_kind === "final_streaming" && msg.run_id === normalizedRunId,
  );
  const index = streamingIndex >= 0 ? streamingIndex : findRunAssistantMessageIndex(normalizedRunId);
  if (index < 0) {
    if (!incoming) {
      return;
    }
    const message: ChatMessage = {
      role: "assistant",
      content: incoming,
      message_kind: "final_streaming",
      run_id: normalizedRunId,
      stream_completed: Boolean(options.completed),
    };
    const elapsed = getCurrentElapsedSeconds();
    if (Number.isFinite(elapsed)) {
      message.elapsed_seconds = Number(elapsed);
    }
    messages.value = [...messages.value, message];
    return;
  }

  const current = messages.value[index];
  const nextContent = options.appendDelta ? `${current.content}${incoming}` : incoming || current.content;
  const nextMessage: ChatMessage = {
    ...current,
    content: nextContent,
    message_kind:
      current.message_kind && current.message_kind !== "greeting"
        ? current.message_kind
        : "final_streaming",
    run_id: normalizedRunId,
    stream_completed: Boolean(options.completed) || Boolean(current.stream_completed),
  };
  messages.value[index] = nextMessage;
  messages.value = [...messages.value];
};

const hasFinalStreamingAssistantMessage = (runId: string): boolean => {
  const normalizedRunId = String(runId ?? "").trim();
  if (!normalizedRunId) {
    return false;
  }
  return findRunAssistantMessageIndex(normalizedRunId) >= 0;
};

const isFilePanelTool = (name: unknown): boolean => {
  const normalized = normalizeToolName(name);
  return normalized ? FILE_PANEL_TOOLS.has(normalized) : false;
};

const guessFilePath = (value: unknown): string => {
  return String(value ?? "").trim();
};

const isObjectRecord = (value: unknown): value is Record<string, unknown> =>
  !!value && typeof value === "object" && !Array.isArray(value);

const extractFileToolArgs = (requestPayload: Record<string, unknown>) => {
  const toolArgs = isObjectRecord(requestPayload.tool_args) ? requestPayload.tool_args : requestPayload;
  const path =
    guessFilePath(toolArgs.path) ||
    guessFilePath(toolArgs.file_path) ||
    guessFilePath(requestPayload.path) ||
    guessFilePath(requestPayload.file_path);
  const contentRaw =
    toolArgs.content ?? requestPayload.content ?? toolArgs.text ?? requestPayload.text ?? "";
  const content =
    typeof contentRaw === "string"
      ? contentRaw
      : contentRaw === null || contentRaw === undefined
        ? ""
        : formatJson(contentRaw);
  return { path, content };
};

const extractTavilyQueryFromRequest = (
  requestPayload: Record<string, unknown> | null | undefined,
): string => {
  const payload = isObjectRecord(requestPayload) ? requestPayload : {};
  const toolArgs = isObjectRecord(payload.tool_args) ? payload.tool_args : payload;
  return String(toolArgs.query ?? payload.query ?? "").trim();
};

const sanitizeTavilyUrl = (rawUrl: unknown): string => {
  const text = String(rawUrl ?? "").trim();
  if (!text) {
    return "";
  }
  try {
    const url = new URL(text);
    if (["http:", "https:"].includes(url.protocol)) {
      return url.toString();
    }
    return "";
  } catch {
    return "";
  }
};

const normalizeTavilyResults = (rawResults: unknown): TavilySearchResultItem[] => {
  if (!Array.isArray(rawResults)) {
    return [];
  }
  const rows: TavilySearchResultItem[] = [];
  for (const item of rawResults) {
    if (!isObjectRecord(item)) {
      continue;
    }
    const url = sanitizeTavilyUrl(item.url ?? item.link ?? "");
    const title = String(item.title ?? item.name ?? "").trim() || url || "未命名结果";
    const content = String(item.content ?? item.snippet ?? item.summary ?? "").trim();
    const scoreNumber = Number(item.score ?? item.relevance_score ?? NaN);
    const score = Number.isFinite(scoreNumber) ? scoreNumber : null;
    const published_date = String(
      item.published_date ?? item.published ?? item.published_at ?? "",
    ).trim();
    let host = String(item.host ?? item.domain ?? "").trim();
    if (!host && url) {
      try {
        host = new URL(url).host;
      } catch {
        host = "";
      }
    }
    rows.push({
      title,
      url,
      content,
      score,
      published_date,
      host,
    });
  }
  return rows;
};

const formatTavilyScore = (score: number | null): string => {
  if (score === null || !Number.isFinite(score)) {
    return "";
  }
  return `相关度 ${(score * 100).toFixed(1)}%`;
};

const formatTavilyPublishedDate = (raw: string): string => {
  const text = String(raw ?? "").trim();
  if (!text) {
    return "";
  }
  const ts = Date.parse(text);
  if (!Number.isFinite(ts)) {
    return text;
  }
  return new Date(ts).toLocaleDateString("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  });
};

const canPreviewAsHtml = computed(() => {
  return isHtmlPreviewFile(filePreviewPath.value);
});
const canPreviewAsMarkdown = computed(() => isMarkdownPreviewFile(filePreviewPath.value));
const supportsTextFilePreview = computed(() => isTextLikeFile(filePreviewPath.value));
const canPreviewAsRich = computed(() => canPreviewAsHtml.value || canPreviewAsMarkdown.value);
const richPreviewReady = computed(() => canPreviewAsRich.value && filePreviewContent.value.length > 0);
const richPreviewSrcdoc = computed(() => {
  if (canPreviewAsHtml.value) {
    return filePreviewContent.value;
  }
  if (canPreviewAsMarkdown.value) {
    return buildMarkdownPreviewDocument(filePreviewContent.value);
  }
  return "";
});
const richPreviewFrameKey = computed(
  () =>
    `${filePreviewPath.value}|${filePreviewStatus.value}|${filePreviewContent.value.length}|${
      canPreviewAsMarkdown.value ? "md" : "html"
    }`,
);

const normalizeNoVncUrl = (rawUrl: unknown): string => {
  const text = String(rawUrl ?? "").trim();
  if (!text) {
    return "";
  }
  try {
    const url = new URL(text, window.location.origin);
    // 优先使用本地缩放，避免在小视口下出现滚动条。
    url.searchParams.set("autoconnect", "true");
    url.searchParams.set("resize", "scale");
    url.searchParams.set("view_only", "0");
    return url.toString();
  } catch {
    return text;
  }
};

const safeParseJson = (value: unknown): Record<string, unknown> | null => {
  if (!value) {
    return null;
  }
  if (typeof value === "object" && !Array.isArray(value)) {
    return value as Record<string, unknown>;
  }
  if (typeof value !== "string") {
    return null;
  }
  const text = value.trim();
  if (!text) {
    return null;
  }
  try {
    const parsed = JSON.parse(text);
    if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
      return parsed as Record<string, unknown>;
    }
    return null;
  } catch {
    return null;
  }
};

const extractResponseObject = (responsePayload: Record<string, unknown>): Record<string, unknown> | null => {
  const output = responsePayload.output;
  const direct = safeParseJson(output);
  if (direct) {
    return direct;
  }
  const content = responsePayload.content;
  if (!Array.isArray(content) || content.length === 0) {
    return null;
  }
  for (const item of content) {
    if (!item || typeof item !== "object") {
      continue;
    }
    const text = (item as Record<string, unknown>).text;
    const parsed = safeParseJson(text);
    if (parsed) {
      return parsed;
    }
  }
  return null;
};

const ensureRightPanelFile = () => {
  if (browserHitlAutoCloseTimer) {
    clearTimeout(browserHitlAutoCloseTimer);
    browserHitlAutoCloseTimer = null;
  }
  browserHitlVisible.value = false;
  tavilySearchVisible.value = false;
  rightPanelMode.value = "file";
  filePreviewVisible.value = true;
};

const ensureRightPanelSearch = () => {
  if (browserHitlAutoCloseTimer) {
    clearTimeout(browserHitlAutoCloseTimer);
    browserHitlAutoCloseTimer = null;
  }
  stopFilePreviewStreaming();
  browserHitlVisible.value = false;
  filePreviewVisible.value = false;
  rightPanelMode.value = "search";
  tavilySearchVisible.value = true;
};

const stopFilePreviewStreaming = () => {
  if (filePreviewStreamTimer) {
    clearInterval(filePreviewStreamTimer);
    filePreviewStreamTimer = null;
  }
};

const streamFilePreviewContent = (content: string) => {
  stopFilePreviewStreaming();
  const target = String(content ?? "");
  if (!target) {
    filePreviewContent.value = "";
    return;
  }
  filePreviewContent.value = "";
  const total = target.length;
  filePreviewStreamTimer = setInterval(() => {
    const currentLen = filePreviewContent.value.length;
    if (currentLen >= total) {
      stopFilePreviewStreaming();
      return;
    }
    const remaining = total - currentLen;
    const chunkSize = Math.max(24, Math.ceil(remaining / 16));
    filePreviewContent.value = target.slice(0, Math.min(total, currentLen + chunkSize));
    if (filePreviewContent.value.length >= total) {
      stopFilePreviewStreaming();
    }
  }, 18);
};

const applyFileWriteRequest = (requestPayload: Record<string, unknown>) => {
  const { path, content } = extractFileToolArgs(requestPayload);
  if (!path && !content) {
    return;
  }
  ensureRightPanelFile();
  filePreviewRawRequest.value = requestPayload;
  filePreviewRawResponse.value = null;
  const previewPath = path || filePreviewPath.value;
  filePreviewPath.value = previewPath;
  filePreviewStatus.value = "running";
  filePreviewError.value = "";
  if (!previewPath || supportsRichPreview(previewPath)) {
    filePreviewTab.value = "preview";
  } else {
    filePreviewTab.value = "source";
  }
  if (previewPath && !isTextLikeFile(previewPath)) {
    stopFilePreviewStreaming();
    filePreviewContent.value = FILE_PREVIEW_UNSUPPORTED_MESSAGE;
    return;
  }
  if (content) {
    streamFilePreviewContent(content);
    return;
  }
  stopFilePreviewStreaming();
  filePreviewContent.value = "";
};

const applyTavilySearchRequest = (requestPayload: Record<string, unknown>) => {
  const query = extractTavilyQueryFromRequest(requestPayload);
  ensureRightPanelSearch();
  tavilySearchQuery.value = query;
  tavilySearchStatus.value = "running";
  tavilySearchError.value = "";
  tavilySearchAnswer.value = "";
  tavilySearchResults.value = [];
};

const extractGeneratedFilesFromResponsePayload = (
  responsePayload: Record<string, unknown>,
): GeneratedFileItem[] => {
  const parsed = extractResponseObject(responsePayload);
  if (!parsed) {
    return [];
  }
  const direct = normalizeGeneratedFiles([parsed]);
  if (direct.length) {
    return direct;
  }
  if (Array.isArray(parsed.files)) {
    const rows = normalizeGeneratedFiles(parsed.files);
    if (rows.length) {
      return rows;
    }
  }
  const data = parsed.data;
  if (data && typeof data === "object" && !Array.isArray(data)) {
    const rows = normalizeGeneratedFiles([data]);
    if (rows.length) {
      return rows;
    }
  }
  return [];
};

const collectRunGeneratedFiles = (files: GeneratedFileItem[]) => {
  if (!files.length) {
    return;
  }
  runGeneratedFiles.value = mergeGeneratedFiles(runGeneratedFiles.value, files);
};

const applyFileWriteResponse = (
  toolName: string,
  success: unknown,
  responsePayload: Record<string, unknown>,
  fallbackRequest: Record<string, unknown> | null,
) => {
  ensureRightPanelFile();
  filePreviewRawResponse.value = responsePayload;
  const parsed = extractResponseObject(responsePayload);
  if (parsed) {
    const path = guessFilePath(parsed.path) || guessFilePath(parsed.file_path);
    if (path) {
      filePreviewPath.value = path;
    }
    const parsedContent = parsed.content;
    if (parsedContent !== undefined && parsedContent !== null) {
      const renderedContent =
        typeof parsedContent === "string" ? parsedContent : formatJson(parsedContent);
      stopFilePreviewStreaming();
      filePreviewContent.value = renderedContent;
    }
  }
  if (!filePreviewPath.value && fallbackRequest) {
    const fallback = extractFileToolArgs(fallbackRequest);
    if (fallback.path) {
      filePreviewPath.value = fallback.path;
    }
  }
  const previewPath = String(filePreviewPath.value ?? "").trim();
  const supportsTextPreview = !previewPath || isTextLikeFile(previewPath);
  if (filePreviewContent.value.length === 0 && fallbackRequest) {
    const fallback = extractFileToolArgs(fallbackRequest);
    if (supportsTextPreview && fallback.content) {
      filePreviewContent.value = fallback.content;
    }
  }
  const ok = Boolean(success);
  filePreviewStatus.value = ok ? "done" : "failed";
  if (!supportsTextPreview) {
    stopFilePreviewStreaming();
    filePreviewContent.value = FILE_PREVIEW_UNSUPPORTED_MESSAGE;
  }
  if (!ok) {
    const defaultMessage =
      toolName === "file_read"
        ? "读取失败"
        : toolName === "file_write"
          ? "写入失败"
          : "文件操作失败";
    filePreviewError.value = String(
      responsePayload.error ?? responsePayload.error_message ?? defaultMessage,
    );
  }
  const generated = extractGeneratedFilesFromResponsePayload(responsePayload);
  if (generated.length) {
    collectRunGeneratedFiles(generated);
  }
};

const applyTavilySearchResponse = (
  success: unknown,
  responsePayload: Record<string, unknown>,
  fallbackRequest: Record<string, unknown> | null,
) => {
  ensureRightPanelSearch();
  const fallbackQuery = extractTavilyQueryFromRequest(fallbackRequest);
  const parsed = extractResponseObject(responsePayload);
  const query = String(parsed?.query ?? fallbackQuery ?? "").trim();
  const answer = String(parsed?.answer ?? responsePayload.answer ?? "").trim();
  const results = normalizeTavilyResults(parsed?.results ?? responsePayload.results);
  const parsedError = String((parsed?.error ?? "") || "").trim();
  const responseError = String(responsePayload.error ?? responsePayload.error_message ?? "").trim();
  const ok = Boolean(success) && !parsedError && !responseError;
  tavilySearchQuery.value = query;
  tavilySearchAnswer.value = answer;
  tavilySearchResults.value = results;
  tavilySearchStatus.value = ok ? "done" : "failed";
  tavilySearchError.value = ok ? "" : parsedError || responseError || "Tavily 搜索失败";

  if (!results.length && !answer && responsePayload.output !== undefined && responsePayload.output !== null) {
    tavilySearchAnswer.value = formatJson(responsePayload.output);
  }
};

const ensureBrowserHitlVisible = () => {
  if (browserHitlAutoCloseTimer) {
    clearTimeout(browserHitlAutoCloseTimer);
    browserHitlAutoCloseTimer = null;
  }
  filePreviewVisible.value = false;
  tavilySearchVisible.value = false;
  rightPanelMode.value = "browser";
  browserHitlVisible.value = true;
};

const applyBrowserHitlSnapshot = (snapshot: Record<string, unknown>) => {
  ensureBrowserHitlVisible();
  browserHitlRaw.value = snapshot;

  const sessionCandidate = snapshot.session;
  const session =
    sessionCandidate && typeof sessionCandidate === "object" && !Array.isArray(sessionCandidate)
      ? (sessionCandidate as Record<string, unknown>)
      : null;
  const merged = session ?? snapshot;

  const sessionId = String(merged.session_id ?? merged.sessionId ?? "").trim();
  if (sessionId) {
    browserHitlSessionId.value = sessionId;
  }
  const status = String(merged.status ?? "").trim().toLowerCase();
  if (status) {
    browserHitlStatus.value = status;
  }
  const novncUrl = normalizeNoVncUrl(
    snapshot.novnc_url ?? merged.novnc_url ?? browserHitlNovncUrl.value ?? "",
  );
  if (novncUrl) {
    browserHitlNovncUrl.value = novncUrl;
  }
  const error = String(merged.error ?? snapshot.error ?? "").trim();
  browserHitlError.value = error;

  if (status && BROWSER_HITL_TERMINAL_STATUSES.has(status)) {
    const currentSessionId = browserHitlSessionId.value;
    browserHitlAutoCloseTimer = setTimeout(() => {
      // 仅在当前会话仍处于终态时自动收起，避免与下一次浏览器任务冲突。
      if (
        browserHitlSessionId.value === currentSessionId &&
        BROWSER_HITL_TERMINAL_STATUSES.has(String(browserHitlStatus.value || "").toLowerCase())
      ) {
        browserHitlVisible.value = false;
      }
      browserHitlAutoCloseTimer = null;
    }, BROWSER_HITL_AUTO_CLOSE_DELAY_MS);
  }
};

const applyBrowserHitlToolResponse = (toolName: string, responsePayload: Record<string, unknown>) => {
  if (!isBrowserHitlTool(toolName)) {
    return;
  }
  const parsed = extractResponseObject(responsePayload);
  if (parsed) {
    applyBrowserHitlSnapshot(parsed);
    return;
  }
  applyBrowserHitlSnapshot({
    tool_name: toolName,
    response: responsePayload,
  });
};

const fetchBrowserHitlConfig = async () => {
  try {
    const resp = await fetch("/api/browser-hitl/config");
    if (!resp.ok) {
      return;
    }
    const data = (await resp.json()) as Record<string, unknown>;
    const novncUrl = normalizeNoVncUrl(data.novnc_url ?? "");
    if (novncUrl) {
      browserHitlNovncUrl.value = novncUrl;
    }
  } catch {
    // ignore
  }
};

const fetchMcpServers = async () => {
  mcpServersLoading.value = true;
  mcpServersError.value = "";
  try {
    const resp = await fetch("/api/mcp/servers");
    if (!resp.ok) {
      throw new Error(`加载失败: ${resp.status}`);
    }
    const data = (await resp.json()) as MCPServerListResponse;
    const rows = Array.isArray(data.servers) ? data.servers : [];
    mcpServers.value = rows
      .filter((item) => item && typeof item === "object")
      .map((item) => ({
        server_id: String(item.server_id ?? "").trim(),
        name: String(item.name ?? "").trim(),
        description: String(item.description ?? "").trim(),
        transport: String(item.transport ?? "").trim().toLowerCase(),
        enabled: Boolean(item.enabled ?? true),
        risk_level: normalizeRiskLevel(item.risk_level),
        hitl_required: Boolean(item.hitl_required ?? false),
        tools_declared_count: Number(item.tools_declared_count ?? 0),
        tool_names: Array.isArray(item.tool_names)
          ? item.tool_names.map((name) => String(name ?? "").trim()).filter(Boolean)
          : [],
      }))
      .filter((item) => Boolean(item.server_id));
  } catch (err) {
    mcpServers.value = [];
    mcpServersError.value = String((err as Error)?.message || err || "加载失败");
  } finally {
    mcpServersLoading.value = false;
  }
};

const openSettingsModal = async (tab: SettingsTab = "mcp") => {
  settingsModalVisible.value = true;
  settingsActiveTab.value = tab;
  if (tab === "mcp" && !mcpServers.value.length && !mcpServersLoading.value) {
    await fetchMcpServers();
  }
};

const closeSettingsModal = () => {
  settingsModalVisible.value = false;
};

const switchSettingsTab = async (tab: SettingsTab) => {
  settingsActiveTab.value = tab;
  if (tab === "mcp" && !mcpServers.value.length && !mcpServersLoading.value) {
    await fetchMcpServers();
  }
};

const summarizeMcpTools = (server: MCPServerItem): string => {
  const toolNames = Array.isArray(server.tool_names)
    ? server.tool_names.map((item) => String(item ?? "").trim()).filter(Boolean)
    : [];
  if (!toolNames.length) {
    return "该服务未声明工具列表，请在 MCP 配置中补充 tools。";
  }
  const preview = toolNames.slice(0, 4).join("、");
  if (toolNames.length <= 4) {
    return `工具：${preview}`;
  }
  return `工具：${preview} 等 ${toolNames.length} 个`;
};

const refreshBrowserHitlStatus = async () => {
  const sessionId = browserHitlSessionId.value.trim();
  if (!sessionId) {
    return;
  }
  browserHitlBusy.value = true;
  try {
    const resp = await fetch(`/api/browser-hitl/sessions/${sessionId}`);
    if (!resp.ok) {
      throw new Error(`刷新失败: ${resp.status}`);
    }
    const data = (await resp.json()) as Record<string, unknown>;
    applyBrowserHitlSnapshot(data);
  } catch (err) {
    browserHitlError.value = String((err as Error)?.message || err || "刷新失败");
  } finally {
    browserHitlBusy.value = false;
  }
};

const controlBrowserHitl = async (action: BrowserHitlAction) => {
  const sessionId = browserHitlSessionId.value.trim();
  if (!sessionId) {
    return;
  }
  browserHitlBusy.value = true;
  try {
    const resp = await fetch(`/api/browser-hitl/sessions/${sessionId}/${action}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    });
    if (!resp.ok) {
      const text = await resp.text();
      throw new Error(text || `操作失败: ${resp.status}`);
    }
    const data = (await resp.json()) as Record<string, unknown>;
    applyBrowserHitlSnapshot(data);
  } catch (err) {
    browserHitlError.value = String((err as Error)?.message || err || "操作失败");
  } finally {
    browserHitlBusy.value = false;
  }
};

const maybeStopBrowserHitlOnRunEnd = () => {
  if (!cancelRequested.value) {
    return;
  }
  const sessionId = browserHitlSessionId.value.trim();
  if (!sessionId) {
    return;
  }
  const status = String(browserHitlStatus.value || "").toLowerCase();
  if (["done", "failed", "stopped"].includes(status)) {
    return;
  }
  void controlBrowserHitl("stop");
};

const closeRightPanel = () => {
  browserHitlVisible.value = false;
  filePreviewVisible.value = false;
  tavilySearchVisible.value = false;
  rightPanelMode.value = "none";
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
    return messages.value.some((msg) => msg.role === "assistant" && msg.message_kind !== "greeting");
  }
  return messages.value
    .slice(latestUserIndex + 1)
    .some((msg) => msg.role === "assistant" && msg.message_kind !== "greeting");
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

const toggleTaskSection = () => {
  taskSectionCollapsed.value = !taskSectionCollapsed.value;
};

const isEditableTarget = (target: EventTarget | null): boolean => {
  if (!(target instanceof HTMLElement)) {
    return false;
  }
  const tag = target.tagName.toLowerCase();
  if (tag === "input" || tag === "textarea" || tag === "select") {
    return true;
  }
  return Boolean(target.closest("[contenteditable='true']"));
};

const onGlobalShortcutKeydown = (event: KeyboardEvent) => {
  if (event.isComposing) {
    return;
  }
  if (event.key === "Escape" && imagePreviewVisible.value) {
    event.preventDefault();
    closeImagePreview();
    return;
  }
  if (isEditableTarget(event.target)) {
    return;
  }
  if (!(event.metaKey || event.ctrlKey)) {
    return;
  }
  if (event.key.toLowerCase() !== "k") {
    return;
  }
  event.preventDefault();
  void createSession();
};

const resetBrowserHitlPanel = () => {
  if (browserHitlAutoCloseTimer) {
    clearTimeout(browserHitlAutoCloseTimer);
    browserHitlAutoCloseTimer = null;
  }
  browserHitlVisible.value = false;
  browserHitlSessionId.value = "";
  browserHitlStatus.value = "idle";
  browserHitlError.value = "";
  browserHitlBusy.value = false;
  browserHitlRaw.value = null;
};

const resetFilePreviewPanel = () => {
  stopFilePreviewStreaming();
  filePreviewVisible.value = false;
  filePreviewPath.value = "";
  filePreviewStatus.value = "idle";
  filePreviewError.value = "";
  filePreviewTab.value = "preview";
  filePreviewContent.value = "";
  filePreviewRawRequest.value = null;
  filePreviewRawResponse.value = null;
};

const resetTavilySearchPanel = () => {
  tavilySearchVisible.value = false;
  tavilySearchStatus.value = "idle";
  tavilySearchQuery.value = "";
  tavilySearchAnswer.value = "";
  tavilySearchError.value = "";
  tavilySearchResults.value = [];
};

const resetChatView = () => {
  messages.value = [];
  manusPlan.value = null;
  manusPlansByRunId.value = {};
  planBackfilledFromHistory.value = false;
  expandedSteps.value = {};
  greetingStepOpsExpanded.value = {};
  planPanelExpanded.value = true;
  taskInput.value = "";
  resetBrowserHitlPanel();
  resetFilePreviewPanel();
  resetTavilySearchPanel();
  runGeneratedFiles.value = [];
  closeTaskFilesModal();
  closeImagePreview();
  rightPanelMode.value = "none";
};

const extractThrownErrorMessage = (error: unknown, fallback = "请求失败，请稍后重试") => {
  if (error instanceof Error) {
    const message = String(error.message || "").trim();
    return message || fallback;
  }
  const message = String(error || "").trim();
  return message || fallback;
};

const ensureAuthenticatedUserId = () => {
  const userId = Number(currentUserId.value);
  if (!Number.isFinite(userId) || userId <= 0) {
    throw new Error("当前未登录");
  }
  return userId;
};

const resetAuthenticatedWorkspaceState = () => {
  requestVersion.value += 1;
  clearWsRuntime();
  sending.value = false;
  creatingSession.value = false;
  loadingTasks.value = false;
  stopThinkingAnimation();
  currentSessionId.value = null;
  sessionTasks.value = [];
  taskTotal.value = 0;
  resetChatView();
  closeSettingsModal();
  mcpServers.value = [];
  mcpServersError.value = "";
};

const loadSessionTasks = async () => {
  loadingTasks.value = true;
  try {
    const resp = await fetch("/api/messages/sessions?limit=100");
    if (!resp.ok) {
      throw new Error(`加载任务失败: ${resp.status}`);
    }
    const data = (await resp.json()) as SessionTaskListResponse;
    sessionTasks.value = data.sessions ?? [];
    taskTotal.value = Number(data.total ?? sessionTasks.value.length ?? 0);
  } catch (err) {
    console.error("加载任务失败", err);
    sessionTasks.value = [];
    taskTotal.value = 0;
  } finally {
    loadingTasks.value = false;
  }
};

const loadSessionMessages = async (sessionId: string) => {
  resetPendingAttachments();
  if (!sessionId) {
    messages.value = [];
    manusPlan.value = null;
    manusPlansByRunId.value = {};
    planBackfilledFromHistory.value = false;
    expandedSteps.value = {};
    return;
  }
  try {
    const resp = await fetch(`/api/messages/sessions/${sessionId}/messages?limit=500`);
    if (!resp.ok) {
      throw new Error(`加载会话历史失败: ${resp.status}`);
    }
    const data = (await resp.json()) as SessionMessageListResponse;
    const history = Array.isArray(data.messages) ? data.messages : [];
    if (currentSessionId.value !== sessionId) {
      return;
    }
    const rawTaskPlans =
      data.task_plans && typeof data.task_plans === "object" && !Array.isArray(data.task_plans)
        ? (data.task_plans as Record<string, Record<string, unknown>>)
        : {};
    const latestPlanRaw =
      data.latest_plan && typeof data.latest_plan === "object" && !Array.isArray(data.latest_plan)
        ? (data.latest_plan as Record<string, unknown>)
        : null;
    let normalizedMessages = history
      .filter((item) => String(item.content ?? "").trim())
      .map((item) => {
        const role = String(item.role ?? "").toLowerCase();
        const normalizedRole: ChatMessage["role"] =
          role === "user" || role === "assistant" || role === "system" ? role : "assistant";
        const attachments = normalizeChatAttachments(item.attachments);
        const generatedFiles = normalizeGeneratedFiles(item.generated_files);
        return {
          role: normalizedRole,
          content: String(item.content ?? ""),
          attachments: attachments.length ? attachments : undefined,
          parts: attachments.length ? buildChatMessageParts(String(item.content ?? ""), attachments) : undefined,
          run_id: String(item.run_id ?? "").trim() || undefined,
          generated_files: generatedFiles.length ? generatedFiles : undefined,
        };
      });
    const normalizedPlansByRunId: Record<string, ManusPlan> = {};
    Object.entries(rawTaskPlans).forEach(([runId, rawPlan]) => {
      if (!runId || !rawPlan || typeof rawPlan !== "object" || Array.isArray(rawPlan)) {
        return;
      }
      normalizedPlansByRunId[runId] = normalizePlanFromPayload(rawPlan as Record<string, unknown>);
    });
    if (latestPlanRaw) {
      const latestPlanTaskId = String(latestPlanRaw.task_id ?? latestPlanRaw.run_id ?? "").trim();
      const normalizedPlan = normalizePlanFromPayload(latestPlanRaw);
      if (latestPlanTaskId) {
        normalizedPlansByRunId[latestPlanTaskId] = normalizedPlan;
      }
      const historyRunIds = [
        ...new Set(
          normalizedMessages
            .map((item) => String(item.run_id ?? "").trim())
            .filter(Boolean)
            .concat(Object.keys(normalizedPlansByRunId)),
        ),
      ];
      normalizedMessages = ensureHistoryGreetingMessages(normalizedMessages, historyRunIds);
      messages.value = normalizedMessages;
      manusPlan.value = normalizedPlan;
      manusPlansByRunId.value = normalizedPlansByRunId;
      planBackfilledFromHistory.value = true;
      const nextExpanded: Record<string, boolean> = {};
      normalizedPlan.steps.forEach((step) => {
        nextExpanded[step.step_id] = false;
      });
      expandedSteps.value = nextExpanded;
    } else {
      const historyRunIds = [
        ...new Set(
          normalizedMessages
            .map((item) => String(item.run_id ?? "").trim())
            .filter(Boolean)
            .concat(Object.keys(normalizedPlansByRunId)),
        ),
      ];
      normalizedMessages = ensureHistoryGreetingMessages(normalizedMessages, historyRunIds);
      messages.value = normalizedMessages;
      manusPlan.value = null;
      manusPlansByRunId.value = normalizedPlansByRunId;
      planBackfilledFromHistory.value = false;
      expandedSteps.value = {};
    }
  } catch (err) {
    console.error("加载会话历史失败", err);
    messages.value = [];
    manusPlan.value = null;
    manusPlansByRunId.value = {};
    planBackfilledFromHistory.value = false;
    expandedSteps.value = {};
  }
};

const waitUntilTaskCanContinue = async (
  sessionId: string,
  options: { timeoutMs?: number; intervalMs?: number } = {},
) => {
  const timeoutMs = Math.max(1000, Number(options.timeoutMs ?? 12000));
  const intervalMs = Math.max(200, Number(options.intervalMs ?? 700));
  const startedAt = Date.now();

  while (Date.now() - startedAt <= timeoutMs) {
    if (currentSessionId.value !== sessionId) {
      return {
        ready: false,
        taskId: "",
        status: "unknown",
      };
    }
    await loadSessionMessages(sessionId);
    const plan = manusPlan.value;
    const taskId = String(plan?.task_id ?? "").trim();
    const status = String(plan?.status ?? "").trim().toLowerCase();
    if (taskId && (Boolean(plan?.can_continue) || status === "paused")) {
      return {
        ready: true,
        taskId,
        status,
      };
    }
    await new Promise<void>((resolve) => {
      window.setTimeout(resolve, intervalMs);
    });
  }

  const plan = manusPlan.value;
  return {
    ready: false,
    taskId: String(plan?.task_id ?? "").trim(),
    status: String(plan?.status ?? "").trim().toLowerCase() || "unknown",
  };
};

const openTaskSession = async (sessionId: string) => {
  if (!sessionId) {
    return;
  }
  const isSameSession = sessionId === currentSessionId.value;
  requestVersion.value += 1;
  clearWsRuntime();
  sending.value = false;
  stopThinkingAnimation();
  if (!isSameSession) {
    currentSessionId.value = sessionId;
    resetChatView();
  }
  await loadSessionMessages(sessionId);
};

const deleteTaskSession = async (sessionId: string) => {
  try {
    const resp = await fetch(`/api/messages/sessions/${sessionId}`, { method: "DELETE" });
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

const normalizeSessionCreateResponse = (raw: unknown): SessionCreateResponse | null => {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    return null;
  }
  const payload = raw as Record<string, unknown>;
  const sessionIdRaw = payload.session_id ?? payload.sessionId;
  const userIdRaw = payload.user_id ?? payload.userId ?? payload.uid ?? currentUserId.value;
  const session_id = String(sessionIdRaw ?? "").trim();
  const parsedUser = Number(userIdRaw);
  if (!session_id || !Number.isFinite(parsedUser)) {
    return null;
  }
  return {
    session_id,
    user_id: parsedUser,
  };
};

const requestCreateSession = async (): Promise<SessionCreateResponse> => {
  const requestVariants: Array<{
    label: string;
    url: string;
    init: RequestInit;
  }> = [
    {
      label: "json.empty",
      url: "/api/sessions",
      init: {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      },
    },
    {
      label: "empty-body",
      url: "/api/sessions",
      init: {
        method: "POST",
      },
    },
    {
      label: "query.user_id",
      url: "/api/sessions?user_id=deprecated",
      init: {
        method: "POST",
      },
    },
    {
      label: "json.legacy",
      url: "/api/sessions",
      init: {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ userId: ensureAuthenticatedUserId() }),
      },
    },
  ];

  let lastErrorDetail = "";
  for (const variant of requestVariants) {
    const resp = await fetch(variant.url, variant.init);
    const rawText = await resp.text();
    if (!resp.ok) {
      const detail = rawText.trim();
      lastErrorDetail = `${variant.label}: ${resp.status}${detail ? ` ${detail}` : ""}`;
      continue;
    }
    let parsed: unknown = null;
    try {
      parsed = rawText ? JSON.parse(rawText) : null;
    } catch (err) {
      lastErrorDetail = `${variant.label}: 响应非 JSON (${String(err)})`;
      continue;
    }
    const normalized = normalizeSessionCreateResponse(parsed);
    if (normalized) {
      return normalized;
    }
    lastErrorDetail = `${variant.label}: 响应缺少 session_id/user_id`;
  }

  throw new Error(`创建会话失败，尝试多种入参后仍失败: ${lastErrorDetail || "unknown error"}`);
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
    const data = await requestCreateSession();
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

const bootstrapWorkspaceAfterAuth = async () => {
  resetAuthenticatedWorkspaceState();
  await fetchBrowserHitlConfig();
  await fetchMcpServers();
  await loadSessionTasks();
  if (sessionTasks.value.length > 0) {
    await openTaskSession(sessionTasks.value[0].session_id);
    return;
  }
  await createSession({ preserveComposerState: true, bumpRequestVersion: false });
};

const enterAuthenticatedWorkspace = async (user: AuthUser) => {
  currentUser.value = user;
  currentUserId.value = Number(user.id);
  authError.value = "";
  authStatus.value = "checking";
  try {
    await bootstrapWorkspaceAfterAuth();
  } finally {
    authStatus.value = "authenticated";
  }
};

const onAuthTabUpdate = (tab: "login" | "register") => {
  authActiveTab.value = tab;
  authError.value = "";
  if (tab === "register") {
    authMessage.value = "";
  }
};

const onAuthLogin = async (payload: LoginPayload) => {
  authBusy.value = true;
  authError.value = "";
  authMessage.value = "";
  try {
    const user = await loginWithPassword(payload);
    authPrefilledMobile.value = String(payload.mobile || "").trim();
    await enterAuthenticatedWorkspace(user);
  } catch (error) {
    authError.value = extractThrownErrorMessage(error, "登录失败，请稍后重试");
    authStatus.value = "anonymous";
  } finally {
    authBusy.value = false;
  }
};

const onAuthRegister = async (payload: RegisterPayload) => {
  authBusy.value = true;
  authError.value = "";
  authMessage.value = "";
  try {
    const response = await registerWithInvite(payload);
    authPrefilledMobile.value = String(payload.mobile || "").trim();
    authActiveTab.value = "login";
    authMessage.value = response.message || "注册成功，请登录";
  } catch (error) {
    authError.value = extractThrownErrorMessage(error, "注册失败，请稍后重试");
  } finally {
    authBusy.value = false;
  }
};

const onLogout = async () => {
  authBusy.value = true;
  try {
    await logoutCurrentUser();
  } catch (error) {
    console.error("退出登录失败", error);
  } finally {
    currentUser.value = null;
    currentUserId.value = null;
    authStatus.value = "anonymous";
    authActiveTab.value = "login";
    authError.value = "";
    authMessage.value = "";
    authPrefilledMobile.value = "";
    resetAuthenticatedWorkspaceState();
    authBusy.value = false;
  }
};

onMounted(async () => {
  window.addEventListener("keydown", onGlobalShortcutKeydown);
  const authState = await bootstrapAuthState(fetchCurrentUser);
  if (authState.status === "authenticated" && authState.user) {
    authPrefilledMobile.value = authState.user.mobile;
    await enterAuthenticatedWorkspace(authState.user);
    return;
  }
  currentUser.value = null;
  currentUserId.value = null;
  authStatus.value = "anonymous";
});

onUnmounted(() => {
  window.removeEventListener("keydown", onGlobalShortcutKeydown);
  clearWsRuntime();
  stopThinkingAnimation();
  if (browserHitlAutoCloseTimer) {
    clearTimeout(browserHitlAutoCloseTimer);
    browserHitlAutoCloseTimer = null;
  }
  if (taskListScrollTimer) {
    clearTimeout(taskListScrollTimer);
    taskListScrollTimer = null;
  }
  stopFilePreviewStreaming();
  closeTaskFilesModal();
  closeImagePreview();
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
  pauseRequested.value = false;
};

const resolveEnvelopeRunId = (envelope: WsEnvelope, payload: Record<string, unknown>): string => {
  const fromEnvelope = String(envelope.run_id ?? "").trim();
  if (fromEnvelope) {
    return fromEnvelope;
  }
  const fromPayload = String(payload.task_id ?? payload.run_id ?? "").trim();
  if (fromPayload) {
    return fromPayload;
  }
  if (activeRunId.value) {
    return String(activeRunId.value).trim();
  }
  return getPlanRunId(manusPlan.value);
};

const upsertStep = (plan: ManusPlan, stepId: string): ManusPlanStep => {
  let step = plan.steps.find((item) => item.step_id === stepId);
  if (!step) {
    step = {
      step_id: stepId,
      objective: stepId,
      completion_criteria: "",
      status: "pending",
      result_summary: "",
      last_error: "",
      calls: [],
    };
    plan.steps = [...plan.steps, step];
  }
  return step;
};

const recomputePlanCounters = (plan: ManusPlan | null | undefined) => {
  if (!plan) {
    return;
  }
  plan.completed_steps = plan.steps.filter(
    (step) => step.status === "done" || step.status === "completed",
  ).length;
};

const normalizePlanFromPayload = (payload: Record<string, unknown>): ManusPlan => {
  const rawSteps = Array.isArray(payload.steps) ? payload.steps : [];
  return {
    task_id: String(payload.task_id ?? payload.run_id ?? ""),
    base_goal: String(payload.base_goal ?? ""),
    goal: String(payload.goal ?? ""),
    status: String(payload.status ?? "running"),
    can_continue: Boolean(payload.can_continue ?? false),
    resume_from_task_id: String(payload.resume_from_task_id ?? ""),
    root_task_id: String(payload.root_task_id ?? ""),
    attempt_no: Number(payload.attempt_no ?? 1),
    round_index: Number(payload.round_index ?? 0),
    completed_steps: Number(payload.completed_steps ?? 0),
    failure_reason: String(payload.failure_reason ?? ""),
    final_answer: String(payload.final_answer ?? ""),
    steps: rawSteps.map((raw, idx) => {
      const row = (raw ?? {}) as Record<string, unknown>;
      const rawCalls = Array.isArray(row.calls) ? row.calls : [];
      return {
        step_id: String(row.step_id ?? `s${idx + 1}`),
        objective: String(row.objective ?? ""),
        completion_criteria: String(row.completion_criteria ?? ""),
        status: String(row.status ?? "pending"),
        result_summary: String(row.result_summary ?? ""),
        last_error: String(row.last_error ?? ""),
        calls: rawCalls.map((rawCall, callIndex) => {
          const call = (rawCall ?? {}) as Record<string, unknown>;
          const mcpMeta = toMcpCallMetaFromRow(call);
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
            tool_source: mcpMeta.tool_source,
            tool_server_id: mcpMeta.tool_server_id,
            risk_level: mcpMeta.risk_level,
            hitl_required: mcpMeta.hitl_required,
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
  const runId = resolveEnvelopeRunId(envelope, payload);
  if (Number.isFinite(envelope.seq)) {
    lastReceivedSeq.value = Math.max(lastReceivedSeq.value, Number(envelope.seq));
  }

  if (envelope.type === "run.accepted") {
    return;
  }

  if (envelope.type === "plan.created") {
    const plan = normalizePlanFromPayload(payload);
    const planRunId = normalizePlanRunId(runId, plan);
    manusPlan.value = setPlanByRunId(planRunId, plan);
    planBackfilledFromHistory.value = false;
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
    const plan = ensurePlanForRun(runId);
    manusPlan.value = plan;
    const step = upsertStep(plan, stepId);
    step.status = String(payload.status ?? "active");
    plan.status = "running";
    return;
  }

  if (envelope.type === "tool.request") {
    const stepId = String(payload.step_id ?? "");
    if (!stepId) {
      return;
    }
    const plan = ensurePlanForRun(runId);
    manusPlan.value = plan;
    const step = upsertStep(plan, stepId);
    const callId = String(payload.call_id ?? `${stepId}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`);
    const existing = step.calls.find((item) => item.call_id === callId);
    if (existing) {
      existing.method = "tool.call";
      existing.tool_name = String(payload.tool_name ?? existing.tool_name ?? "");
      existing.round_index = Number(payload.round_index ?? existing.round_index ?? 0);
      const requestPayload = (payload.request ?? existing.request ?? {}) as Record<string, unknown>;
      existing.request = requestPayload;
      const mcpMeta = resolveMcpCallMeta(payload, requestPayload, null, existing);
      existing.tool_source = mcpMeta.tool_source;
      existing.tool_server_id = mcpMeta.tool_server_id;
      existing.risk_level = mcpMeta.risk_level;
      existing.hitl_required = mcpMeta.hitl_required;
      const currentToolName = String(payload.tool_name ?? existing.tool_name ?? "");
      if (isBrowserHitlTool(currentToolName)) {
        ensureBrowserHitlVisible();
      }
      if (normalizeToolName(currentToolName) === TAVILY_SEARCH_TOOL_NAME) {
        applyTavilySearchRequest(requestPayload);
      } else if (isFilePanelTool(currentToolName)) {
        applyFileWriteRequest(requestPayload);
      }
      return;
    }
    const requestedToolName = String(payload.tool_name ?? "");
    const requestPayload = (payload.request ?? {}) as Record<string, unknown>;
    const mcpMeta = resolveMcpCallMeta(payload, requestPayload, null, null);
    if (isBrowserHitlTool(requestedToolName)) {
      ensureBrowserHitlVisible();
    }
    if (normalizeToolName(requestedToolName) === TAVILY_SEARCH_TOOL_NAME) {
      applyTavilySearchRequest(requestPayload);
    } else if (isFilePanelTool(requestedToolName)) {
      applyFileWriteRequest(requestPayload);
    }
    step.calls = [
      ...step.calls,
      {
        call_id: callId,
        round_index: Number(payload.round_index ?? 0),
        method: "tool.call",
        tool_name: String(payload.tool_name ?? ""),
        request: requestPayload,
        response: {},
        tool_source: mcpMeta.tool_source,
        tool_server_id: mcpMeta.tool_server_id,
        risk_level: mcpMeta.risk_level,
        hitl_required: mcpMeta.hitl_required,
      },
    ];
    return;
  }

  if (envelope.type === "tool.response") {
    const stepId = String(payload.step_id ?? "");
    if (!stepId) {
      return;
    }
    const plan = ensurePlanForRun(runId);
    manusPlan.value = plan;
    const step = upsertStep(plan, stepId);
    const callId = String(payload.call_id ?? "");
    const matchedById = callId ? step.calls.find((item) => item.call_id === callId) : undefined;
    const matchedByFallback = [...step.calls].reverse().find(
      (item) =>
        item.tool_name === String(payload.tool_name ?? "") &&
        Number(item.round_index ?? 0) === Number(payload.round_index ?? 0) &&
        isEmptyObject(item.response),
    );
    const target = matchedById ?? matchedByFallback;
    const responseBody = (payload.response ?? {}) as Record<string, unknown>;
    const responsePayload = {
      success: payload.success ?? false,
      duration_ms: payload.duration_ms ?? 0,
      response: responseBody,
    } as Record<string, unknown>;
    const toolName = String(payload.tool_name ?? "");
    const mcpMeta = resolveMcpCallMeta(
      payload,
      (target?.request ?? null) as Record<string, unknown> | null,
      responseBody,
      target,
    );
    if (normalizeToolName(toolName) === TAVILY_SEARCH_TOOL_NAME) {
      applyTavilySearchResponse(
        payload.success,
        responseBody,
        (target?.request ?? null) as Record<string, unknown> | null,
      );
    } else if (isFilePanelTool(toolName)) {
      applyFileWriteResponse(
        toolName,
        payload.success,
        responseBody,
        (target?.request ?? null) as Record<string, unknown> | null,
      );
    }
    applyBrowserHitlToolResponse(
      toolName,
      responseBody,
    );
    if (target) {
      target.method = "tool.call";
      target.response = responsePayload;
      target.tool_source = mcpMeta.tool_source;
      target.tool_server_id = mcpMeta.tool_server_id;
      target.risk_level = mcpMeta.risk_level;
      target.hitl_required = mcpMeta.hitl_required;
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
        tool_source: mcpMeta.tool_source,
        tool_server_id: mcpMeta.tool_server_id,
        risk_level: mcpMeta.risk_level,
        hitl_required: mcpMeta.hitl_required,
      },
    ];
    return;
  }

  if (envelope.type.startsWith("tool.stream")) {
    const toolName = String(payload.tool_name ?? "");
    if (!isFilePanelTool(toolName)) {
      return;
    }
    const delta = String(payload.delta ?? payload.chunk ?? payload.content_chunk ?? "");
    if (!delta) {
      return;
    }
    ensureRightPanelFile();
    filePreviewStatus.value = "running";
    filePreviewContent.value += delta;
    if (filePreviewTab.value !== "source" && !canPreviewAsRich.value) {
      filePreviewTab.value = "source";
    }
    return;
  }

  if (envelope.type === "assistant.greeting.delta") {
    const runId = String(envelope.run_id ?? "").trim();
    const text = payload.text === undefined ? "" : String(payload.text);
    const delta = payload.delta === undefined ? "" : String(payload.delta);
    upsertGreetingAssistantMessage(runId, text || delta, {
      appendDelta: !text && !!delta,
      completed: false,
    });
    return;
  }

  if (envelope.type === "assistant.greeting.completed") {
    const runId = String(envelope.run_id ?? "").trim();
    const text = payload.text === undefined ? "" : String(payload.text);
    upsertGreetingAssistantMessage(runId, text, { completed: true });
    return;
  }

  if (envelope.type === "assistant.final.delta") {
    const runId = String(envelope.run_id ?? "").trim();
    const text = payload.text === undefined ? "" : String(payload.text);
    const delta = payload.delta === undefined ? "" : String(payload.delta);
    upsertFinalStreamingAssistantMessage(runId, text || delta, {
      appendDelta: !text && !!delta,
      completed: false,
    });
    return;
  }

  if (envelope.type === "assistant.final.completed") {
    const runId = String(envelope.run_id ?? "").trim();
    const text = payload.text === undefined ? "" : String(payload.text);
    upsertFinalStreamingAssistantMessage(runId, text, { completed: true });
    return;
  }

  if (envelope.type === "step.updated") {
    const stepId = String(payload.step_id ?? "");
    if (!stepId) {
      return;
    }
    const plan = ensurePlanForRun(runId);
    manusPlan.value = plan;
    const step = upsertStep(plan, stepId);
    if (payload.status !== undefined) {
      step.status = String(payload.status);
    }
    if (payload.result_summary !== undefined) {
      step.result_summary = String(payload.result_summary ?? "");
    }
    if (payload.error !== undefined) {
      step.last_error = String(payload.error ?? "");
    }
    recomputePlanCounters(plan);
    return;
  }

  if (envelope.type === "assistant.final") {
    const runId = String(envelope.run_id ?? "").trim();
    const text = String(payload.text ?? "").trim();
    if (text) {
      if (hasFinalStreamingAssistantMessage(runId)) {
        upsertFinalStreamingAssistantMessage(runId, text, { completed: true });
      } else {
        appendAssistantMessage(text, undefined, { runId });
      }
      const plan = ensurePlanForRun(runId);
      manusPlan.value = plan;
      plan.final_answer = text;
    }
    stopThinkingAnimation();
    return;
  }

  if (envelope.type === "run.completed") {
    const plan = ensurePlanForRun(runId);
    manusPlan.value = plan;
    plan.task_id = normalizePlanRunId(runId, plan);
    plan.status = String(payload.status ?? "completed");
    plan.can_continue = false;
    plan.completed_steps = Number(payload.completed_steps ?? plan.completed_steps ?? 0);
    const finalAnswer = String(payload.final_answer ?? "").trim();
    if (finalAnswer) {
      plan.final_answer = finalAnswer;
    }
    if (!hasAssistantReplyAfterLastUser()) {
      const fallbackAnswer = buildPlanFinalAnswer(plan).trim();
      if (fallbackAnswer) {
        appendAssistantMessage(fallbackAnswer);
      }
    }
    const generatedFiles = mergeGeneratedFiles(
      normalizeGeneratedFiles(payload.generated_files),
      runGeneratedFiles.value,
    );
    if (generatedFiles.length) {
      attachGeneratedFilesToLatestAssistant(generatedFiles);
    }
    runGeneratedFiles.value = [];
    maybeStopBrowserHitlOnRunEnd();
    return;
  }

  if (envelope.type === "run.paused") {
    const plan = ensurePlanForRun(runId);
    manusPlan.value = plan;
    plan.task_id = normalizePlanRunId(runId, plan);
    plan.status = "paused";
    plan.can_continue = true;
    plan.failure_reason = String(payload.message ?? "已暂停");
    stopThinkingAnimation();
    return;
  }

  if (envelope.type === "run.error") {
    const plan = ensurePlanForRun(runId);
    manusPlan.value = plan;
    plan.task_id = normalizePlanRunId(runId, plan);
    plan.can_continue = false;
    const code = String(payload.code ?? "").toUpperCase();
    if (code === "CANCELLED") {
      plan.status = "aborted";
      plan.failure_reason = String(payload.message ?? "已取消");
    } else if (code === "NEEDS_USER_INPUT") {
      plan.status = "needs_user_input";
      plan.failure_reason = String(payload.message ?? "需要补充信息");
    } else {
      plan.status = "failed";
      plan.failure_reason = String(payload.message ?? "执行失败");
      maybeStopBrowserHitlOnRunEnd();
    }
    if (code === "CANCELLED") {
      maybeStopBrowserHitlOnRunEnd();
    }
    runGeneratedFiles.value = [];
    stopThinkingAnimation();
    return;
  }
};

const pauseCurrentRun = () => {
  if (!sending.value || !activeRunId.value) {
    return;
  }
  pauseRequested.value = true;
  const ws = wsConnection.value;
  if (!ws || ws.readyState !== WebSocket.OPEN) {
    return;
  }
  if (manusPlan.value) {
    manusPlan.value.status = "paused";
    manusPlan.value.can_continue = true;
    manusPlan.value.failure_reason = "暂停中...";
  }
  ws.send(
    JSON.stringify({
      type: "run.pause",
      run_id: activeRunId.value,
    }),
  );
  try {
    ws.close();
  } catch {
    // noop
  }
};

const onSendButtonClick = () => {
  if (sending.value) {
    pauseCurrentRun();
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
  const authenticatedUserId = ensureAuthenticatedUserId();
  const payload = {
    user_id: authenticatedUserId,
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
  const generatedFiles = normalizeGeneratedFiles(data.context?.generated_files);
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
    appendAssistantMessage(assistantReply);
  }
  if (generatedFiles.length) {
    attachGeneratedFilesToLatestAssistant(generatedFiles);
  }
  runGeneratedFiles.value = [];
};

const sendChatByWs = async (
  optimisticMessages: ChatMessage[],
  currentVersion: number,
  requestSessionId: string,
  forceNewIntent: boolean,
  options: { resumeFromTaskId?: string } = {},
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
  const maxSessionBusyRetries = 6;
  let reconnectTimes = 0;
  let sessionBusyRetries = 0;
  let pendingSessionBusyRetry = false;
  let finished = false;
  let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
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
          user_id: ensureAuthenticatedUserId(),
          session_id: requestSessionId,
          force_new_intent: forceNewIntent,
          resume_from_task_id: options.resumeFromTaskId || undefined,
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
      if (envelope.type === "run.error") {
        const code = String(envelope.payload?.code ?? "").toUpperCase();
        if (code === "SESSION_BUSY") {
          if (sessionBusyRetries >= maxSessionBusyRetries) {
            fail("当前会话仍有任务在运行，请稍后重试或新建会话", false);
            return;
          }
          sessionBusyRetries += 1;
          pendingSessionBusyRetry = true;
          try {
            ws.close();
          } catch {
            // noop
          }
          return;
        }
      }
      reconnectTimes = 0;
      if (!receivedAnyEvent) {
        receivedAnyEvent = true;
      }
      handleWsEnvelope(envelope);
      if (envelope.type === "run.completed") {
        succeed();
        return;
      }
      if (envelope.type === "run.error") {
        const code = String(envelope.payload?.code ?? "").toUpperCase();
        if (code === "CANCELLED" || code === "NEEDS_USER_INPUT") {
          succeed();
          return;
        }
        fail(String(envelope.payload?.message ?? "执行失败"), false);
      }
      if (envelope.type === "run.paused") {
        succeed();
        return;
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
      if (pendingSessionBusyRetry) {
        pendingSessionBusyRetry = false;
        const delay = Math.min(1600, 250 * sessionBusyRetries);
        reconnectTimer = setTimeout(() => connect(false), delay);
        return;
      }
      if (cancelRequested.value || pauseRequested.value) {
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
  if ((!content && !pendingAttachments.value.length) || sending.value) {
    return;
  }

  // 每次发送都开启新的 run/plan；“新任务 or 旧任务补充”由后端根据输入语义判断。
  const forceNewIntent = false;
  const currentVersion = ++requestVersion.value;
  sending.value = true;
  currentRunStartedAtMs.value = Date.now();
  runGeneratedFiles.value = [];
  cancelRequested.value = false;
  pauseRequested.value = false;
  activeRunId.value = null;
  lastReceivedSeq.value = 0;

  try {
    await ensureSession();
    if (!currentSessionId.value) {
      throw new Error("会话未初始化");
    }
    const requestSessionId = currentSessionId.value;
    const uploadedAttachments = await uploadPendingAttachments(requestSessionId);
    const userMessage = buildUserChatMessage(content, uploadedAttachments);
    const optimisticMessages = [...messages.value, userMessage];
    messages.value = optimisticMessages;
    taskInput.value = "";
    resetPendingAttachments();
    manusPlan.value = null;
    planBackfilledFromHistory.value = false;
    expandedSteps.value = {};
    greetingStepOpsExpanded.value = {};
    planPanelExpanded.value = true;
    startThinkingAnimation();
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
      const fallbackMessages = [...messages.value];
      messages.value = [
        ...fallbackMessages,
        { role: "assistant", content: "请求失败，请稍后重试。" },
      ];
    }
    console.error("发送失败", err);
  } finally {
    if (currentVersion === requestVersion.value) {
      sending.value = false;
      currentRunStartedAtMs.value = null;
      runGeneratedFiles.value = [];
      stopThinkingAnimation();
    }
  }
};

const continuePausedTask = async () => {
  if (sending.value || continueRequested.value) {
    return;
  }
  continueRequested.value = true;

  try {
    if (!manusPlan.value) {
      return;
    }
    const sessionId = String(currentSessionId.value ?? "").trim();
    if (!sessionId) {
      return;
    }

    let resumeFromTaskId = String(manusPlan.value.task_id ?? "").trim();
    if (!resumeFromTaskId) {
      return;
    }

    const initialStatus = String(manusPlan.value.status ?? "").trim().toLowerCase();
    const readyNow = Boolean(manusPlan.value.can_continue) || initialStatus === "paused";
    if (!readyNow) {
      if (manusPlan.value) {
        manusPlan.value.failure_reason = "正在等待暂停状态同步，稍后自动继续...";
      }
      const waited = await waitUntilTaskCanContinue(sessionId);
      if (!waited.ready || !waited.taskId) {
        if (manusPlan.value) {
          const status = String(manusPlan.value.status ?? "").trim().toLowerCase();
          manusPlan.value.failure_reason = status === "running"
            ? "暂停仍在处理中，请稍后再试继续。"
            : "任务尚未进入可继续状态，请稍后重试。";
        }
        return;
      }
      resumeFromTaskId = waited.taskId;
    }

    const currentVersion = ++requestVersion.value;
    sending.value = true;
    currentRunStartedAtMs.value = Date.now();
    runGeneratedFiles.value = [];
    cancelRequested.value = false;
    pauseRequested.value = false;
    activeRunId.value = null;
    lastReceivedSeq.value = 0;
    if (manusPlan.value) {
      manusPlan.value.status = "running";
      manusPlan.value.can_continue = false;
      manusPlan.value.failure_reason = "";
    }
    startThinkingAnimation();

    try {
      await ensureSession();
      if (!currentSessionId.value) {
        throw new Error("会话未初始化");
      }
      const requestSessionId = currentSessionId.value;
      await sendChatByWs(
        [...messages.value],
        currentVersion,
        requestSessionId,
        false,
        { resumeFromTaskId },
      );
      await loadSessionTasks();
    } catch (err) {
      if (currentVersion !== requestVersion.value) {
        return;
      }
      if (manusPlan.value) {
        manusPlan.value.status = "paused";
        manusPlan.value.can_continue = true;
        manusPlan.value.failure_reason = "继续任务失败，请稍后重试。";
      }
      console.error("继续任务失败", err);
    } finally {
      if (currentVersion === requestVersion.value) {
        sending.value = false;
        currentRunStartedAtMs.value = null;
        runGeneratedFiles.value = [];
        stopThinkingAnimation();
        pauseRequested.value = false;
      }
    }
  } finally {
    continueRequested.value = false;
  }
};
    return {
      taskInput,
      attachmentInputRef,
      pendingAttachments,
      composerAttachmentError,
      authStatus,
      authActiveTab,
      authBusy,
      authError,
      authMessage,
      authPrefilledMobile,
      authLoadingTitle,
      authLoadingSubtitle,
      currentSessionId,
      currentUser,
      currentUserInitial,
      creatingSession,
      sending,
      loadingTasks,
      sidebarCollapsed,
      messages,
      hasMessages,
      manusPlan,
      planPanelExpanded,
      sessionTasks,
      taskTotal,
      taskListScrolling,
      taskSectionCollapsed,
      mcpServers,
      mcpServersLoading,
      mcpServersError,
      mcpServerCount,
      settingsModalVisible,
      settingsActiveTab,
      settingsTabTitle,
      rightPanelMode,
      filePreviewPath,
      filePreviewStatus,
      filePreviewError,
      filePreviewTab,
      filePreviewContent,
      FILE_PREVIEW_UNSUPPORTED_MESSAGE,
      tavilySearchStatus,
      tavilySearchQuery,
      tavilySearchAnswer,
      tavilySearchError,
      tavilySearchResults,
      taskFilesModalVisible,
      taskFilesModalLoading,
      taskFilesModalError,
      taskFilesModalFiles,
      imagePreviewVisible,
      imagePreviewUrl,
      imagePreviewTitle,
      thinkingText,
      thinkingElapsedSeconds,
      rightPanelVisible,
      hasPlanPanel,
      shouldRenderPlanAfterMessage,
      progressCurrent,
      progressTotal,
      progressHeadline,
      progressIcon,
      greetingPlanStepsForMessage,
      inlinePlanRunIdForMessage,
      stepOperationItems,
      isGreetingStepOpsExpanded,
      toggleGreetingStepOps,
      statusIcon,
      operationIcon,
      canContinueTask,
      canPreviewAsHtml,
      canPreviewAsMarkdown,
      supportsTextFilePreview,
      richPreviewReady,
      richPreviewSrcdoc,
      richPreviewFrameKey,
      CHAT_ATTACHMENT_ACCEPT,
      hasComposerPayload,
      statusLabel,
      formatTaskClock,
      taskPreviewText,
      formatJson,
      isMcpCall,
      formatRiskLabel,
      summarizeMcpTools,
      formatTavilyScore,
      formatTavilyPublishedDate,
      inferFileKind,
      inferFileIconText,
      formatGeneratedFileMeta,
      formatChatAttachmentMeta,
      formatRelativeTime,
      pendingAttachmentStatusLabel,
      onAuthTabUpdate,
      onAuthLogin,
      onAuthRegister,
      onLogout,
      createSession,
      openTaskSession,
      deleteTaskSession,
      onTaskListScroll,
      toggleTaskSection,
      openSettingsModal,
      closeSettingsModal,
      switchSettingsTab,
      openAttachmentPicker,
      onAttachmentInputChange,
      handleComposerPaste,
      removePendingAttachment,
      onSendButtonClick,
      continuePausedTask,
      openChatAttachment,
      downloadChatAttachment,
      openGeneratedFile,
      downloadGeneratedFile,
      openAllSessionFiles,
      downloadSessionArchiveByFiles,
      isStepExpanded,
      toggleStep,
      closeRightPanel,
      browserHitlStatus,
      browserHitlNovncUrl,
      refreshBrowserHitlStatus,
      browserHitlBusy,
      browserHitlSessionId,
      controlBrowserHitl,
      browserHitlError,
      closeTaskFilesModal,
      closeImagePreview,
      previewFileFromModal,
    };
  },
});
