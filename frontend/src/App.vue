<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue";

const taskInput = ref("");
const currentSessionId = ref<string | null>(null);
const currentUserId = ref<number | null>(null);
const creatingSession = ref(false);
const sending = ref(false);
const loadingTasks = ref(false);
const sidebarCollapsed = ref(false);

const DEFAULT_USER_ID = 19950617;

type ChatMessage = {
  role: "system" | "user" | "assistant";
  content: string;
  generated_files?: GeneratedFileItem[];
  elapsed_seconds?: number;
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
};

type ManusPlanStep = {
  step_id: string;
  objective: string;
  completion_criteria: string;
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

type SessionMessageItem = {
  role: string;
  content: string;
  run_id?: string | null;
  generated_files?: GeneratedFileItem[];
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

type BrowserHitlAction = "pause_for_human" | "resume" | "stop";
type FilePreviewTab = "preview" | "source";
type RightPanelMode = "none" | "browser" | "file";

const BROWSER_HITL_TOOLS = new Set([
  "browser_session_start",
  "browser_session_status",
  "browser_session_control",
  "browser_session_result",
]);
const BROWSER_HITL_TERMINAL_STATUSES = new Set(["done", "failed", "stopped"]);
const BROWSER_HITL_AUTO_CLOSE_DELAY_MS = 600;
const FILE_PANEL_TOOLS = new Set(["file_write", "file_read"]);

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
const taskSectionCollapsed = ref(false);
let taskListScrollTimer: ReturnType<typeof setTimeout> | null = null;
const wsConnection = ref<WebSocket | null>(null);
const activeRunId = ref<string | null>(null);
const lastReceivedSeq = ref(0);
const cancelRequested = ref(false);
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
const runGeneratedFiles = ref<GeneratedFileItem[]>([]);
const taskFilesModalVisible = ref(false);
const taskFilesModalLoading = ref(false);
const taskFilesModalError = ref("");
const taskFilesModalSessionId = ref("");
const taskFilesModalFiles = ref<GeneratedFileItem[]>([]);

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
const rightPanelVisible = computed(() => browserHitlVisible.value || filePreviewVisible.value);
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
  if (lower.endsWith(".md")) return "markdown";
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

const isTextLikeFile = (name: string): boolean => {
  const kind = inferFileKind(name);
  return [
    "markdown",
    "html",
    "css",
    "javascript",
    "typescript",
    "json",
    "vue",
    "code",
    "file",
  ].includes(kind);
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

const openGeneratedFile = async (file: GeneratedFileItem) => {
  ensureRightPanelFile();
  filePreviewRawRequest.value = null;
  filePreviewRawResponse.value = null;
  filePreviewPath.value = file.relative_path || file.name || file.path || "";
  filePreviewError.value = "";
  filePreviewStatus.value = "running";
  filePreviewContent.value = "";
  filePreviewTab.value = (file.name || "").toLowerCase().endsWith(".html") ? "preview" : "source";
  try {
    const resp = await fetch(file.download_url);
    if (!resp.ok) {
      throw new Error(`读取文件失败: ${resp.status}`);
    }
    if (!isTextLikeFile(file.name)) {
      filePreviewContent.value = "当前文件类型不支持文本预览，请直接下载查看。";
      filePreviewTab.value = "source";
      filePreviewStatus.value = "done";
      return;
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

const attachGeneratedFilesToLatestAssistant = (files: GeneratedFileItem[]) => {
  if (!files.length) {
    return;
  }
  const index = [...messages.value]
    .map((msg, idx) => ({ msg, idx }))
    .reverse()
    .find((item) => item.msg.role === "assistant")?.idx;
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

const appendAssistantMessage = (content: string, elapsedSeconds?: number) => {
  const text = String(content ?? "").trim();
  if (!text) {
    return;
  }
  const message: ChatMessage = {
    role: "assistant",
    content: text,
  };
  const elapsed = elapsedSeconds ?? getCurrentElapsedSeconds();
  if (Number.isFinite(elapsed)) {
    message.elapsed_seconds = Number(elapsed);
  }
  messages.value = [...messages.value, message];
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

const canPreviewAsHtml = computed(() => {
  const path = filePreviewPath.value.toLowerCase();
  return path.endsWith(".html") || path.endsWith(".htm");
});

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
  rightPanelMode.value = "file";
  filePreviewVisible.value = true;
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
  filePreviewPath.value = path || filePreviewPath.value;
  filePreviewStatus.value = "running";
  filePreviewError.value = "";
  if (!path || canPreviewAsHtml.value) {
    filePreviewTab.value = "preview";
  } else {
    filePreviewTab.value = "source";
  }
  if (content) {
    streamFilePreviewContent(content);
    return;
  }
  stopFilePreviewStreaming();
  filePreviewContent.value = "";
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
  if (filePreviewContent.value.length === 0 && fallbackRequest) {
    const fallback = extractFileToolArgs(fallbackRequest);
    if (fallback.content) {
      filePreviewContent.value = fallback.content;
    }
  }
  const ok = Boolean(success);
  filePreviewStatus.value = ok ? "done" : "failed";
  if (!ok) {
    filePreviewError.value = String(responsePayload.error ?? responsePayload.error_message ?? "写入失败");
  }
  const generated = extractGeneratedFilesFromResponsePayload(responsePayload);
  if (generated.length) {
    collectRunGeneratedFiles(generated);
  }
};

const ensureBrowserHitlVisible = () => {
  if (browserHitlAutoCloseTimer) {
    clearTimeout(browserHitlAutoCloseTimer);
    browserHitlAutoCloseTimer = null;
  }
  filePreviewVisible.value = false;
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

const resetChatView = () => {
  messages.value = [];
  manusPlan.value = null;
  expandedSteps.value = {};
  planPanelExpanded.value = true;
  taskInput.value = "";
  resetBrowserHitlPanel();
  resetFilePreviewPanel();
  runGeneratedFiles.value = [];
  closeTaskFilesModal();
  rightPanelMode.value = "none";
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
        const generatedFiles = normalizeGeneratedFiles(item.generated_files);
        return {
          role: normalizedRole,
          content: String(item.content ?? ""),
          generated_files: generatedFiles.length ? generatedFiles : undefined,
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

const normalizeSessionCreateResponse = (raw: unknown): SessionCreateResponse | null => {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    return null;
  }
  const payload = raw as Record<string, unknown>;
  const sessionIdRaw = payload.session_id ?? payload.sessionId;
  const userIdRaw = payload.user_id ?? payload.userId ?? payload.uid ?? DEFAULT_USER_ID;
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

const requestCreateSession = async (userId: number): Promise<SessionCreateResponse> => {
  const requestVariants: Array<{
    label: string;
    url: string;
    init: RequestInit;
  }> = [
    {
      label: "json.user_id",
      url: "/api/sessions",
      init: {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ user_id: userId }),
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
      url: `/api/sessions?user_id=${encodeURIComponent(String(userId))}`,
      init: {
        method: "POST",
      },
    },
    {
      label: "json.userId",
      url: "/api/sessions",
      init: {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ userId: userId }),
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
    const data = await requestCreateSession(currentUserId.value ?? DEFAULT_USER_ID);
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
  window.addEventListener("keydown", onGlobalShortcutKeydown);
  currentUserId.value = DEFAULT_USER_ID;
  await fetchBrowserHitlConfig();
  await createSession();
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
      const currentToolName = String(payload.tool_name ?? existing.tool_name ?? "");
      if (isBrowserHitlTool(currentToolName)) {
        ensureBrowserHitlVisible();
      }
      if (isFilePanelTool(currentToolName)) {
        applyFileWriteRequest((payload.request ?? existing.request ?? {}) as Record<string, unknown>);
      }
      return;
    }
    const requestedToolName = String(payload.tool_name ?? "");
    if (isBrowserHitlTool(requestedToolName)) {
      ensureBrowserHitlVisible();
    }
    if (isFilePanelTool(requestedToolName)) {
      applyFileWriteRequest((payload.request ?? {}) as Record<string, unknown>);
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
    const toolName = String(payload.tool_name ?? "");
    if (isFilePanelTool(toolName)) {
      applyFileWriteResponse(
        payload.success,
        (payload.response ?? {}) as Record<string, unknown>,
        (target?.request ?? null) as Record<string, unknown> | null,
      );
    }
    applyBrowserHitlToolResponse(
      toolName,
      (responsePayload.response ?? {}) as Record<string, unknown>,
    );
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
    if (filePreviewTab.value !== "source" && !canPreviewAsHtml.value) {
      filePreviewTab.value = "source";
    }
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
      appendAssistantMessage(text);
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

  if (envelope.type === "run.error") {
    const plan = ensureManusPlan();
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
  const firstEventTimeoutMs = 5000;
  let reconnectTimes = 0;
  let sessionBusyRetries = 0;
  let pendingSessionBusyRetry = false;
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
        if (code === "CANCELLED" || code === "NEEDS_USER_INPUT") {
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
      if (pendingSessionBusyRetry) {
        pendingSessionBusyRetry = false;
        const delay = Math.min(1600, 250 * sessionBusyRetries);
        reconnectTimer = setTimeout(() => connect(false), delay);
        return;
      }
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

  // 每次发送都开启新的 run/plan；“新任务 or 旧任务补充”由后端根据输入语义判断。
  const forceNewIntent = false;
  const currentVersion = ++requestVersion.value;
  sending.value = true;
  currentRunStartedAtMs.value = Date.now();
  runGeneratedFiles.value = [];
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
      currentRunStartedAtMs.value = null;
      runGeneratedFiles.value = [];
      stopThinkingAnimation();
    }
  }
};
</script>

<template>
  <div class="manus-shell" :class="{ 'sidebar-collapsed': sidebarCollapsed }">
    <aside class="sidebar">
<!--      <button type="button" class="sidebar-panel-btn" aria-label="侧边栏">-->
<!--        <span class="sidebar-panel-icon">◫</span>-->
<!--      </button>-->
      <div class="nav-group">
        <button class="nav-item nav-item-create" @click="createSession" :disabled="creatingSession">
          <span class="create-left">
            <span class="nav-plus">+</span>
            <span>新建任务</span>
          </span>
          <span class="create-shortcuts" aria-hidden="true">
            <span class="hotkey-chip">⌘</span>
            <span class="hotkey-chip">K</span>
          </span>
        </button>
      </div>

      <div class="section">
        <div class="section-header">
          <span class="section-title-wrap">
            <span>所有任务</span>
            <span class="section-count">{{ taskTotal }}</span>
          </span>
          <button
            type="button"
            class="section-chevron-btn"
            :aria-label="taskSectionCollapsed ? '展开所有任务' : '折叠所有任务'"
            @click="toggleTaskSection"
          >
            <span class="section-chevron" :class="{ collapsed: taskSectionCollapsed }">▾</span>
          </button>
        </div>
        <div
          v-if="!taskSectionCollapsed"
          class="task-list"
          :class="{ scrolling: taskListScrolling }"
          @scroll.passive="onTaskListScroll"
        >
          <div v-if="loadingTasks" class="task-empty">加载中...</div>
          <template v-else-if="sessionTasks.length > 0">
            <div
              v-for="task in sessionTasks"
              :key="task.session_id"
              class="task-item"
              :class="{ active: task.session_id === currentSessionId }"
              :title="task.title"
              role="button"
              tabindex="0"
              @click="openTaskSession(task.session_id)"
              @keydown.enter.prevent="openTaskSession(task.session_id)"
              @keydown.space.prevent="openTaskSession(task.session_id)"
            >
<!--              <span class="task-avatar"></span>-->
              <span class="task-main">
                <span class="task-top">
                  <span class="task-title">{{ task.title }}</span>
                  <span class="task-time">{{ formatTaskClock(task.updated_at ?? task.created_at) }}</span>
                </span>
                <span v-if="taskPreviewText(task)" class="task-subtitle">{{ taskPreviewText(task) }}</span>
              </span>
              <button
                type="button"
                class="task-hover-delete"
                title="删除会话"
                aria-label="删除会话"
                @click.stop="deleteTaskSession(task.session_id)"
              >
                <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                  <path
                    d="M9 3h6l1 2h4v2H4V5h4l1-2Zm-2 6h2v9H7V9Zm4 0h2v9h-2V9Zm4 0h2v9h-2V9ZM6 21h12a1 1 0 0 0 1-1V7H5v13a1 1 0 0 0 1 1Z"
                  />
                </svg>
              </button>
            </div>
          </template>
          <div v-else class="task-empty">暂无任务</div>
        </div>
      </div>

    </aside>

    <main class="main" :class="{ 'hitl-open': rightPanelVisible }">
      <header class="topbar">
        <div class="top-left">
          <button
            class="icon-btn sidebar-toggle-btn"
            :title="sidebarCollapsed ? '展开侧边栏' : '隐藏侧边栏'"
            :aria-label="sidebarCollapsed ? '展开侧边栏' : '隐藏侧边栏'"
            @click="sidebarCollapsed = !sidebarCollapsed"
          >
            {{ sidebarCollapsed ? "▸" : "◂" }}
          </button>
          <span class="plan-name">AYA</span>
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
        <section v-else class="chat-view" :class="{ 'hitl-open': rightPanelVisible }">
          <div class="chat-layout" :class="{ 'with-hitl': rightPanelVisible }">
            <div class="chat-primary">
              <div class="chat-scroll">
                <div
                  v-for="(msg, index) in messages"
                  :key="`${msg.role}-${index}`"
                  class="chat-bubble"
                  :class="msg.role"
                >
                  <div
                    v-if="msg.role === 'assistant' && msg.elapsed_seconds !== undefined"
                    class="chat-bubble-meta"
                  >
                    {{ msg.elapsed_seconds }} 秒
                  </div>
                  <div class="chat-bubble-text">{{ msg.content }}</div>
                  <div v-if="msg.generated_files?.length" class="chat-file-list">
                    <div class="chat-file-grid">
                      <div
                        v-for="(file, fileIndex) in msg.generated_files"
                        :key="`${index}-file-${fileIndex}-${file.download_url}`"
                        class="chat-file-card"
                        role="button"
                        tabindex="0"
                        @click="openGeneratedFile(file)"
                        @keydown.enter.prevent="openGeneratedFile(file)"
                        @keydown.space.prevent="openGeneratedFile(file)"
                      >
                        <span class="chat-file-icon" :class="`is-${inferFileKind(file.name)}`">{{ inferFileIconText(file.name) }}</span>
                        <span class="chat-file-main">
                          <span class="chat-file-name">{{ file.name }}</span>
                          <span class="chat-file-size">
                            {{ formatGeneratedFileMeta(file) }}
                          </span>
                        </span>
                        <span class="chat-file-actions">
                          <button class="chat-file-action-btn" type="button" @click.stop="openGeneratedFile(file)">
                            <svg
                              xmlns="http://www.w3.org/2000/svg"
                              viewBox="0 0 24 24"
                              fill="none"
                              stroke="currentColor"
                              stroke-width="2"
                              stroke-linecap="round"
                              stroke-linejoin="round"
                              class="chat-file-action-icon"
                              aria-hidden="true"
                            >
                              <path d="M2.062 12.348a1 1 0 0 1 0-.696 10.75 10.75 0 0 1 19.876 0 1 1 0 0 1 0 .696 10.75 10.75 0 0 1-19.876 0" />
                              <circle cx="12" cy="12" r="3" />
                            </svg>
                          </button>
                          <button class="chat-file-action-btn" type="button" @click.stop="downloadGeneratedFile(file)">
                            ⤓
                          </button>
                        </span>
                      </div>
                      <button
                        class="chat-file-all-card"
                        type="button"
                        @click="openAllSessionFiles(msg.generated_files)"
                      >
                        <span class="chat-file-icon is-folder">📁</span>
                        <span class="chat-file-main">
                          <span class="chat-file-name">查看此任务中的所有文件</span>
                        </span>
                      </button>
                      <button
                        v-if="msg.generated_files.length > 1"
                        class="chat-file-zip-card"
                        type="button"
                        @click="downloadSessionArchiveByFiles(msg.generated_files)"
                      >
                        <span class="chat-file-icon is-archive">ZIP</span>
                        <span class="chat-file-main">
                          <span class="chat-file-name">下载本任务全部文件（ZIP）</span>
                        </span>
                      </button>
                    </div>
                  </div>
                </div>
                <div v-if="sending" class="thinking-timer">{{ thinkingElapsedSeconds }} 秒</div>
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
            </div>

            <transition name="hitl-drawer">
              <aside v-if="rightPanelVisible" class="browser-hitl-wrap">
                <template v-if="rightPanelMode === 'browser'">
                  <div class="browser-hitl-head">
                    <div class="browser-hitl-meta">
                      <span class="status-pill" :class="`status-${browserHitlStatus}`">
                        {{ statusLabel(browserHitlStatus) }}
                      </span>
                      <a
                        v-if="browserHitlNovncUrl"
                        class="hitl-link"
                        :href="browserHitlNovncUrl"
                        target="_blank"
                        rel="noreferrer"
                      >
                        新标签打开 noVNC
                      </a>
                    </div>
                    <button class="icon-btn browser-hitl-close" @click="closeRightPanel">
                      ×
                    </button>
                  </div>
                  <div class="browser-hitl-actions">
                    <button class="circle-btn hitl-btn" :disabled="browserHitlBusy" @click="refreshBrowserHitlStatus">
                      刷新状态
                    </button>
                    <button
                      class="circle-btn hitl-btn"
                      :disabled="browserHitlBusy || !browserHitlSessionId || browserHitlStatus === 'waiting_human'"
                      @click="controlBrowserHitl('pause_for_human')"
                    >
                      人工接管
                    </button>
                    <button
                      class="circle-btn hitl-btn"
                      :disabled="browserHitlBusy || !browserHitlSessionId || browserHitlStatus === 'running'"
                      @click="controlBrowserHitl('resume')"
                    >
                      恢复自动
                    </button>
                    <button
                      class="circle-btn hitl-btn danger"
                      :disabled="browserHitlBusy || !browserHitlSessionId || ['done','failed','stopped'].includes(browserHitlStatus)"
                      @click="controlBrowserHitl('stop')"
                    >
                      停止
                    </button>
                  </div>

                  <div v-if="browserHitlError" class="browser-hitl-error">错误：{{ browserHitlError }}</div>
                  <div class="browser-hitl-iframe-wrap">
                    <iframe
                      v-if="browserHitlNovncUrl"
                      class="browser-hitl-iframe"
                      :src="browserHitlNovncUrl"
                      title="browser-hitl-novnc"
                    />
                    <div v-else class="browser-hitl-placeholder">等待工具返回 noVNC 地址...</div>
                  </div>
                </template>

                <template v-else-if="rightPanelMode === 'file'">
                  <div class="browser-hitl-head">
                    <div class="file-preview-meta">
                      <span class="file-preview-title">{{ filePreviewPath || "文件写入中" }}</span>
                      <span class="status-pill" :class="`status-${filePreviewStatus}`">
                        {{ statusLabel(filePreviewStatus) }}
                      </span>
                    </div>
                    <button class="icon-btn browser-hitl-close" @click="closeRightPanel">×</button>
                  </div>
                  <div class="file-preview-actions">
                    <button
                      class="circle-btn hitl-btn"
                      :class="{ active: filePreviewTab === 'preview' }"
                      @click="filePreviewTab = 'preview'"
                    >
                      预览
                    </button>
                    <button
                      class="circle-btn hitl-btn"
                      :class="{ active: filePreviewTab === 'source' }"
                      @click="filePreviewTab = 'source'"
                    >
                      源码
                    </button>
                  </div>
                  <div v-if="filePreviewError" class="browser-hitl-error">错误：{{ filePreviewError }}</div>
                  <div class="file-preview-content">
                    <iframe
                      v-if="filePreviewTab === 'preview' && canPreviewAsHtml"
                      class="file-preview-iframe"
                      :srcdoc="filePreviewContent"
                      sandbox="allow-scripts allow-forms allow-modals"
                      title="file-preview-html"
                    />
                    <pre
                      v-else-if="filePreviewTab === 'preview'"
                      class="file-preview-text"
                    >{{ filePreviewContent }}</pre>
                    <pre v-else class="file-preview-source">{{ filePreviewContent }}</pre>
                  </div>
                </template>
              </aside>
            </transition>
          </div>
        </section>
      </div>

      <div
        v-if="taskFilesModalVisible"
        class="task-files-modal-overlay"
        @click.self="closeTaskFilesModal"
      >
        <div class="task-files-modal">
          <div class="task-files-modal-head">
            <h3>此任务中的所有文件</h3>
            <button type="button" class="task-files-modal-close" @click="closeTaskFilesModal">×</button>
          </div>
          <div class="task-files-modal-body">
            <div v-if="taskFilesModalLoading" class="task-files-modal-empty">加载中...</div>
            <div v-else-if="taskFilesModalError" class="task-files-modal-empty error">{{ taskFilesModalError }}</div>
            <div v-else-if="!taskFilesModalFiles.length" class="task-files-modal-empty">暂无文件</div>
            <div v-else class="task-files-modal-list">
              <div
                v-for="(file, idx) in taskFilesModalFiles"
                :key="`${taskFilesModalSessionId}-${idx}-${file.relative_path}-${file.name}`"
                class="task-files-modal-item"
                @click="previewFileFromModal(file)"
                @keydown.enter.prevent="previewFileFromModal(file)"
                @keydown.space.prevent="previewFileFromModal(file)"
                role="button"
                tabindex="0"
              >
                <span class="task-files-item-left">
                  <span class="chat-file-icon" :class="`is-${inferFileKind(file.name)}`">{{ inferFileIconText(file.name) }}</span>
                  <span class="task-files-item-meta">
                    <span class="task-files-item-name">{{ file.name }}</span>
                    <span class="task-files-item-sub">{{ formatRelativeTime(file.updated_at) || formatGeneratedFileMeta(file) }}</span>
                  </span>
                </span>
                <span class="task-files-item-actions">
                  <button
                    type="button"
                    class="chat-file-action-btn"
                    @click.stop="downloadGeneratedFile(file)"
                  >
                    ⤓
                  </button>
                </span>
              </div>
            </div>
          </div>
          <div v-if="taskFilesModalFiles.length > 1" class="task-files-modal-foot">
            <button
              type="button"
              class="task-files-download-zip"
              @click="downloadSessionArchiveByFiles(taskFilesModalFiles)"
            >
              下载全部文件（ZIP）
            </button>
          </div>
        </div>
      </div>

    </main>
  </div>
</template>

<style scoped>
.manus-shell {
  --sidebar-width: 360px;
  display: grid;
  grid-template-columns: var(--sidebar-width) minmax(0, 1fr);
  height: 100vh;
  min-height: 0;
  overflow: hidden;
  transition: grid-template-columns 0.22s ease;
}

.manus-shell.sidebar-collapsed {
  --sidebar-width: 0px;
}

.sidebar {
  border-right: 1px solid #cad7ef;
  padding: 18px 22px;
  display: flex;
  flex-direction: column;
  gap: 14px;
  overflow: hidden;
  transition: padding 0.22s ease, opacity 0.18s ease, border-color 0.18s ease;
}

.manus-shell.sidebar-collapsed .sidebar {
  opacity: 0;
  pointer-events: none;
  border-right-color: transparent;
  padding-left: 0;
  padding-right: 0;
}

.sidebar-panel-btn {
  width: 40px;
  height: 40px;
  border-radius: 10px;
  border: 1px solid #c8d5ee;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: #5f6f90;
  font-size: 21px;
  cursor: pointer;
  padding: 0;
}

.sidebar-panel-icon {
  transform: translateY(-1px);
}

.nav-group {
  display: grid;
  gap: 8px;
  margin-top: 2px;
  margin-bottom: 8px;
}

.nav-item {
  background: #f7f9ff;
  border: 1px solid #d1dcf1;
  text-align: left;
  padding: 10px 14px;
  border-radius: 16px;
  display: flex;
  align-items: center;
  justify-content: flex-start;
  gap: 10px;
  color: #1f2b42;
  cursor: pointer;
  font-size: 14px;
  font-weight: 500;
}

.nav-item-create {
  justify-content: space-between;
  min-height: 64px;
  padding: 12px 14px;
}

.create-left {
  display: inline-flex;
  align-items: center;
  gap: 14px;
  min-width: 0;
}

.nav-plus {
  width: 20px;
  height: 20px;
  border-radius: 999px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: #1f2b42;
  font-size: 24px;
  line-height: 1;
  font-weight: 500;
  transform: translateY(-1px);
}

.create-shortcuts {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin-left: 8px;
}

.hotkey-chip {
  min-width: 34px;
  height: 34px;
  border-radius: 9px;
  border: 1px solid #ccd6eb;
  color: #8191af;
  font-size: 18px;
  font-weight: 700;
  line-height: 1;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  box-shadow: inset 0 -1px 0 rgba(80, 100, 140, 0.08);
}

.section {
  display: grid;
  gap: 2px;
  color: #6a6a6a;
  margin-top: 2px;
}

.section-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 18px;
  letter-spacing: 0.01em;
  color: #5e6f92;
  font-weight: 700;
  padding: 12px 0;
  border-top: 1px solid #cfdbf0;
  border-bottom: 1px solid #cfdbf0;
}

.section-title-wrap {
  display: inline-flex;
  align-items: center;
  gap: 10px;
}

.section-count {
  min-width: 22px;
  height: 22px;
  border-radius: 999px;
  padding: 0 8px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  background: #eef3ff;
  border: 1px solid #cad6ef;
  color: #6d7ea0;
  font-size: 12px;
  font-weight: 700;
  line-height: 1;
}

.section-chevron {
  font-size: 20px;
  color: #7585a5;
  display: inline-flex;
  transition: transform 0.18s ease;
}

.section-chevron.collapsed {
  transform: rotate(-90deg);
}

.section-chevron-btn {
  width: 36px;
  height: 36px;
  border: none;
  border-radius: 10px;
  background: transparent;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  padding: 0;
}

.section-chevron-btn:hover {
  background: rgba(31, 58, 108, 0.06);
}

.task-list {
  display: grid;
  gap: 2px;
  max-height: min(80vh, calc(100vh - 240px));
  overflow-y: auto;
  padding: 8px 0 6px;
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
  border-radius: 14px;
  background: transparent;
  display: flex;
  align-items: center;
  gap: 14px;
  color: #2a3346;
  font-size: 14px;
  line-height: 1.25;
  cursor: pointer;
  text-align: left;
  overflow: hidden;
  transition: background-color 0.2s ease;
  min-height: 68px;
  position: relative;
}

.task-item.active {
  background: rgba(236, 243, 255, 0.92);
}

.task-avatar {
  width: 64px;
  height: 64px;
  border-radius: 999px;
  background: #d5e0f5;
  color: #515f79;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 28px;
  flex: 0 0 auto;
}

.task-main {
  min-width: 0;
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 6px;
  overflow: hidden;
}

.task-top {
  display: flex;
  align-items: baseline;
  gap: 14px;
  min-width: 0;
}

.task-title {
  flex: 1 1 auto;
  min-width: 0;
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 15px;
  font-weight: 500;
  color: #1f2a3e;
  line-height: 1.15;
}

.task-time {
  flex: 0 0 auto;
  font-size: 15px;
  color: #7686a5;
  font-weight: 600;
}

.task-subtitle {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 13px;
  color: #7485a5;
  line-height: 1.2;
}

.task-hover-delete {
  width: 40px;
  height: 40px;
  border-radius: 12px;
  border: 1px solid #c8d5ee;
  background: #f7f9ff;
  color: #7b88a3;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 0;
  cursor: pointer;
  flex: 0 0 auto;
  opacity: 0;
  pointer-events: none;
  transition: opacity 0.18s ease, background-color 0.18s ease, color 0.18s ease;
}

.task-hover-delete svg {
  width: 18px;
  height: 18px;
  fill: currentColor;
}

.task-item:hover .task-hover-delete,
.task-item:focus-within .task-hover-delete {
  opacity: 1;
  pointer-events: auto;
}

.task-hover-delete:hover {
  color: #d94b4b;
  background: #fff1f1;
  border-color: #f0bbbb;
}

.task-empty {
  font-size: 14px;
  color: #8392ad;
  padding: 8px 2px;
}

.main {
  padding: 22px 42px 36px;
  display: flex;
  flex-direction: column;
  gap: 24px;
  height: 100vh;
  min-height: 0;
  position: relative;
  overflow: hidden;
}

.main.hitl-open {
  padding-top: 0;
  padding-right: 0;
  padding-bottom: 0;
}

.main.hitl-open .topbar {
  top: 14px;
  left: 18px;
  right: auto;
  z-index: 8;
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
  gap: 8px;
  font-weight: 600;
  font-size: 18px;
}

.sidebar-toggle-btn {
  width: 34px;
  height: 34px;
  padding: 0;
  border-radius: 999px;
  font-size: 16px;
  line-height: 1;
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
  flex: 1;
  min-height: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  overflow: hidden;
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
  width: 100%;
  margin: 80px auto 0;
  height: calc(100vh - 140px);
  min-height: 0;
  overflow: hidden;
}

.chat-view.hitl-open {
  margin-top: 0;
  height: 100vh;
}

.chat-view.hitl-open .chat-primary {
  padding-top: 72px;
}

.chat-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  width: min(980px, 100%);
  margin: 0 auto;
  height: 100%;
  min-height: 0;
  gap: 14px;
  overflow: hidden;
}

.chat-layout.with-hitl {
  width: 100%;
  max-width: none;
  grid-template-columns: minmax(0, 1fr) clamp(500px, 46vw, 980px);
}

.chat-view.hitl-open .chat-layout.with-hitl {
  height: 100vh;
  gap: 0;
}

.chat-primary {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
  min-height: 0;
}

.chat-layout:not(.with-hitl) .chat-primary {
  width: min(900px, 100%);
  margin: 0 auto;
}

.task-progress-wrap {
  border: 1px solid rgba(22, 22, 22, 0.08);
  background: #f4f4f4;
  border-radius: 22px;
  box-shadow: var(--shadow-mini);
  overflow: hidden;
}

.browser-hitl-wrap {
  position: relative;
  width: 100%;
  min-width: 0;
  min-height: 0;
  height: 100%;
  border: 1px solid rgba(22, 22, 22, 0.12);
  background: #f9f9f8;
  border-radius: 16px;
  box-shadow: 0 18px 40px rgba(0, 0, 0, 0.2);
  padding: 12px 12px 10px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  overflow: hidden;
}

.chat-view.hitl-open .browser-hitl-wrap {
  border-top: 0;
  border-right: 0;
  border-bottom: 0;
  border-radius: 0;
  box-shadow: none;
}

.browser-hitl-close {
  width: 30px;
  height: 30px;
  font-size: 22px;
  line-height: 1;
  border-radius: 999px;
  border: 1px solid rgba(22, 22, 22, 0.14);
  background: #fff;
  cursor: pointer;
  color: #4f4f4f;
}

.browser-hitl-close:hover {
  color: #111;
  border-color: rgba(22, 22, 22, 0.28);
}

.browser-hitl-head {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  align-items: center;
}

.browser-hitl-meta {
  display: inline-flex;
  gap: 10px;
  align-items: center;
}

.file-preview-meta {
  display: inline-flex;
  gap: 10px;
  align-items: center;
  min-width: 0;
}

.file-preview-title {
  font-size: 13px;
  font-weight: 600;
  color: #313131;
  max-width: 42ch;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.hitl-link {
  font-size: 12px;
  color: #1269d6;
  text-decoration: none;
}

.hitl-link:hover {
  text-decoration: underline;
}

.browser-hitl-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

.hitl-btn {
  border-radius: 10px;
  width: auto;
  min-height: 32px;
  padding: 6px 10px;
  font-size: 12px;
}

.hitl-btn.danger {
  color: #cf1322;
  border-color: #f5b5b1;
}

.hitl-btn.active {
  color: #0958d9;
  border-color: #91d5ff;
  background: #e6f7ff;
}

.browser-hitl-error {
  color: #cf1322;
  font-size: 12px;
}

.browser-hitl-iframe-wrap {
  border: 1px solid rgba(22, 22, 22, 0.08);
  border-radius: 14px;
  background: #101114;
  overflow: hidden;
  flex: 1;
  min-height: 0;
}

.browser-hitl-iframe {
  width: 100%;
  height: 100%;
  min-height: 0;
  border: none;
  display: block;
}

.browser-hitl-placeholder {
  min-height: 220px;
  color: #c9d1d9;
  font-size: 13px;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 14px;
}

.file-preview-actions {
  display: flex;
  gap: 8px;
}

.file-preview-content {
  border: 1px solid rgba(22, 22, 22, 0.08);
  border-radius: 14px;
  background: #fff;
  overflow: hidden;
  flex: 1;
  min-height: 0;
}

.file-preview-iframe {
  width: 100%;
  height: 100%;
  min-height: 0;
  border: none;
  display: block;
  background: #fff;
}

.file-preview-text,
.file-preview-source {
  margin: 0;
  height: 100%;
  min-height: 0;
  overflow: auto;
  padding: 14px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", "Courier New", monospace;
  font-size: 12px;
  line-height: 1.45;
  white-space: pre-wrap;
  word-break: break-word;
}

.file-preview-source {
  background: #fafafa;
}

.hitl-drawer-enter-active,
.hitl-drawer-leave-active {
  transition: transform 0.24s ease, opacity 0.24s ease;
}

.hitl-drawer-enter-from,
.hitl-drawer-leave-to {
  transform: translateX(24px);
  opacity: 0;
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
  min-height: 0;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 4px 8px 12px;
  scrollbar-width: none;
  -ms-overflow-style: none;
}

.chat-scroll::-webkit-scrollbar {
  width: 0;
  height: 0;
}

.thinking-line {
  color: #7f7f7f;
  font-size: 15px;
  padding: 4px 6px;
}

.thinking-timer {
  color: #7f7f7f;
  font-size: 13px;
  padding: 4px 6px 0;
}

.chat-bubble {
  max-width: min(92ch, 100%);
  padding: 6px 0;
  border-radius: 0;
  background: transparent;
  border: none;
  box-shadow: none;
  font-size: 15px;
  line-height: 1.5;
  white-space: pre-wrap;
  word-break: break-word;
}

.chat-bubble-text {
  white-space: pre-wrap;
  word-break: break-word;
}

.chat-bubble-meta {
  font-size: 12px;
  color: #8090ad;
  margin-bottom: 6px;
}

.chat-file-list {
  margin-top: 12px;
}

.chat-file-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
  gap: 12px;
}

.chat-file-card,
.chat-file-all-card,
.chat-file-zip-card {
  display: flex;
  align-items: center;
  gap: 12px;
  border: 1px solid #ced8eb;
  background: #f7f9ff;
  color: #243550;
  text-decoration: none;
  border-radius: 16px;
  padding: 6px 8px;
  min-height: 66px;
  width: 100%;
  text-align: left;
  transition: all 0.18s ease;
}

.chat-file-card,
.chat-file-all-card,
.chat-file-zip-card {
  cursor: pointer;
  font: inherit;
}

.chat-file-card:hover,
.chat-file-all-card:hover,
.chat-file-zip-card:hover {
  border-color: #7ca2ee;
  background: #edf3ff;
}

.chat-file-icon {
  width: 42px;
  height: 42px;
  border-radius: 10px;
  background: linear-gradient(180deg, #53a4ff 0%, #2d7ce4 100%);
  color: #fff;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 17px;
  font-weight: 700;
  flex: 0 0 auto;
  letter-spacing: 0.2px;
  line-height: 1;
}

.chat-file-icon.is-markdown {
  background: linear-gradient(180deg, #2aa8ef 0%, #147fd0 100%);
}

.chat-file-icon.is-css {
  background: linear-gradient(180deg, #4784ff 0%, #2b61d3 100%);
}

.chat-file-icon.is-javascript,
.chat-file-icon.is-typescript {
  background: linear-gradient(180deg, #f1c64f 0%, #d49e22 100%);
}

.chat-file-icon.is-html {
  background: linear-gradient(180deg, #f38b69 0%, #d16342 100%);
}

.chat-file-icon.is-json,
.chat-file-icon.is-vue {
  background: linear-gradient(180deg, #4fc99f 0%, #2d9b77 100%);
}

.chat-file-icon.is-image {
  background: linear-gradient(180deg, #bf73ff 0%, #8d44cd 100%);
}

.chat-file-icon.is-folder {
  background: linear-gradient(180deg, #6aa3ff 0%, #dce1eb 100%);
}

.chat-file-icon.is-archive {
  background: linear-gradient(180deg, #6f9aff 0%, #dce1eb 100%);
}

.chat-file-main {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
  flex: 1;
}

.chat-file-name {
  font-weight: 500;
  font-size: 13px;
  line-height: 1.2;
  color: #213049;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.chat-file-size {
  color: #6d7f9f;
  flex: 0 0 auto;
  font-size: 14px;
}

.chat-file-actions {
  display: inline-flex;
  gap: 8px;
  margin-left: auto;
}

.chat-file-action-btn {
  width: 38px;
  height: 38px;
  border: 1px solid #cad6ec;
  background: #f5f8ff;
  color: #61749a;
  border-radius: 12px;
  font-size: 17px;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  transition: all 0.18s ease;
}

.chat-file-action-icon {
  width: 16px;
  height: 16px;
  flex: 0 0 auto;
}

.chat-file-action-btn:hover {
  border-color: #94afe3;
  color: #3b5a96;
  background: #eef4ff;
}

.task-files-modal-overlay {
  position: fixed;
  inset: 0;
  background: rgba(23, 31, 47, 0.45);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 36;
  backdrop-filter: blur(1px);
}

.task-files-modal {
  width: min(600px, calc(100vw - 96px));
  height: min(760px, calc(100vh - 64px));
  background: rgba(244, 247, 255, 0.92);
  border-radius: 28px;
  border: 1px solid #d2dcef;
  box-shadow: 0 24px 56px rgba(18, 40, 78, 0.2);
  padding: 28px 30px 24px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.task-files-modal-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.task-files-modal-head h3 {
  margin: 0;
  font-size: 20px;
  line-height: 1.15;
  color: #142033;
  letter-spacing: -0.01em;
}

.task-files-modal-close {
  width: 42px;
  height: 42px;
  border: none;
  background: transparent;
  color: #7e90b2;
  font-size: 34px;
  line-height: 1;
  cursor: pointer;
}

.task-files-modal-close:hover {
  color: #5f739d;
}

.task-files-modal-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding-right: 6px;
}

.task-files-modal-empty {
  font-size: 16px;
  color: #5f6f8c;
  padding-top: 12px;
}

.task-files-modal-empty.error {
  color: #d13f3f;
}

.task-files-modal-list {
  display: grid;
  gap: 10px;
}

.task-files-modal-item {
  border: none;
  background: transparent;
  display: flex;
  align-items: center;
  justify-content: space-between;
  border-radius: 14px;
  padding: 6px 4px;
  cursor: pointer;
}

.task-files-modal-item:hover {
  background: rgba(112, 140, 198, 0.12);
}

.task-files-item-left {
  display: inline-flex;
  align-items: center;
  gap: 14px;
  min-width: 0;
}

.task-files-item-meta {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.task-files-item-name {
  font-size: 18px;
  line-height: 1.2;
  font-weight: 460;
  color: #1d2c46;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.task-files-item-sub {
  font-size: 14px;
  line-height: 1.2;
  color: #7a8bad;
}

.task-files-item-actions {
  display: inline-flex;
  align-items: center;
}

.task-files-modal-foot {
  display: flex;
  justify-content: flex-end;
  padding-top: 6px;
}

.task-files-download-zip {
  border: 1px solid #96afe0;
  background: #eaf1ff;
  color: #274374;
  border-radius: 12px;
  padding: 10px 14px;
  font-size: 14px;
  font-weight: 600;
  cursor: pointer;
}

.task-files-download-zip:hover {
  border-color: #5f83cf;
  background: #dce8ff;
}

.chat-bubble.user {
  align-self: flex-end;
  background: rgba(255, 255, 255, 0.95);
  border-radius: 18px;
  padding: 10px 14px;
}

.chat-bubble.assistant {
  align-self: flex-start;
  background: transparent;
}

.composer {
  display: flex;
  justify-content: center;
  padding-bottom: 10px;
}

@media (max-width: 1200px) {
  .manus-shell {
    --sidebar-width: 220px;
  }

  .chat-layout.with-hitl {
    grid-template-columns: minmax(0, 1fr) minmax(420px, 48vw);
  }
}

@media (max-width: 900px) {
  .manus-shell {
    --sidebar-width: 0px;
    grid-template-columns: 1fr;
  }

  .sidebar {
    display: none;
  }

  .sidebar-toggle-btn {
    display: none;
  }

  .call-grid {
    grid-template-columns: 1fr;
  }

  .chat-view {
    height: auto;
    min-height: calc(100vh - 120px);
  }

  .chat-layout,
  .chat-layout.with-hitl {
    width: 100%;
    grid-template-columns: 1fr;
  }

  .chat-layout:not(.with-hitl) .chat-primary {
    width: 100%;
  }

  .browser-hitl-wrap {
    height: min(70vh, 640px);
    min-height: 360px;
  }

  .browser-hitl-head {
    width: 100%;
    align-items: flex-start;
  }

  .browser-hitl-iframe {
    min-height: 220px;
  }

  .task-files-modal {
    width: calc(50vw - 20px);
    height: calc(50vh - 24px);
    border-radius: 18px;
    padding: 18px 16px 14px;
  }

  .task-files-modal-item {
    padding-right: 0;
  }

  .task-files-item-name {
    font-size: 16px;
  }

  .task-files-item-sub {
    font-size: 13px;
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
