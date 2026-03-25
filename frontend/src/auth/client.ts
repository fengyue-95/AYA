export type AuthUser = {
  id: number;
  mobile: string;
  email: string;
  username: string;
};

export type LoginPayload = {
  mobile: string;
  password: string;
};

export type RegisterPayload = {
  mobile: string;
  email: string;
  username: string;
  password: string;
  invite_code: string;
};

type RegisterResponse = {
  success: boolean;
  message: string;
};

const AUTH_ERROR_MAP: Record<string, string> = {
  "mobile already exists": "该手机号已注册",
  "email already exists": "该邮箱已被使用",
  "username already exists": "该用户名已被占用",
  "invite code not found": "邀请码不存在",
  "invite code disabled": "邀请码已停用",
  "invite code exhausted": "邀请码已达到使用上限",
  "invalid mobile or password": "手机号或密码错误",
  UNAUTHENTICATED: "登录状态已失效，请重新登录",
};

const DEFAULT_ERROR_MESSAGE = "请求失败，请稍后重试";

function normalizeAuthErrorMessage(raw: string): string {
  const text = String(raw || "").trim();
  if (!text) {
    return DEFAULT_ERROR_MESSAGE;
  }
  return AUTH_ERROR_MAP[text] ?? text;
}

async function readErrorMessage(response: Response): Promise<string> {
  const contentType = String(response.headers.get("content-type") || "");
  try {
    if (contentType.includes("application/json")) {
      const payload = (await response.json()) as {
        detail?: string;
        message?: string;
      };
      return normalizeAuthErrorMessage(String(payload.detail || payload.message || ""));
    }
    const text = await response.text();
    return normalizeAuthErrorMessage(text);
  } catch {
    return DEFAULT_ERROR_MESSAGE;
  }
}

async function requestAuthJson<T>(url: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers || {});
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const response = await fetch(url, {
    ...init,
    headers,
    credentials: "include",
  });
  if (!response.ok) {
    throw new Error(await readErrorMessage(response));
  }
  return (await response.json()) as T;
}

export async function fetchCurrentUser(): Promise<AuthUser> {
  return requestAuthJson<AuthUser>("/api/auth/me");
}

export async function loginWithPassword(payload: LoginPayload): Promise<AuthUser> {
  return requestAuthJson<AuthUser>("/api/auth/login", {
    method: "POST",
    body: JSON.stringify({
      mobile: String(payload.mobile || "").trim(),
      password: payload.password,
    }),
  });
}

export async function registerWithInvite(payload: RegisterPayload): Promise<RegisterResponse> {
  return requestAuthJson<RegisterResponse>("/api/auth/register", {
    method: "POST",
    body: JSON.stringify({
      mobile: String(payload.mobile || "").trim(),
      email: String(payload.email || "").trim(),
      username: String(payload.username || "").trim(),
      password: payload.password,
      invite_code: String(payload.invite_code || "").trim(),
    }),
  });
}

export async function logoutCurrentUser(): Promise<void> {
  await requestAuthJson("/api/auth/logout", {
    method: "POST",
  });
}
