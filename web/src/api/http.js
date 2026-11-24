/* HTTP 层：统一带 Bearer token、统一错误格式、统一处理 401
 *
 * 鉴权：token 存在 localStorage（见 api/token.js），每个请求手动放进
 * Authorization 头 —— 浏览器不会自动带，这点和 cookie 不同。
 *
 * SSE 走 fetch 而不是 EventSource：EventSource 不能自定义请求头，
 * 带不了 Authorization。
 *
 * 开发期由 Vite 代理 /api → 127.0.0.1:8000，所以不需要 CORS。
 */

import { clearToken, getToken } from './token';

const BASE = '/api/v1';

export class ApiError extends Error {
  constructor(code, message, requestId) {
    super(message);
    this.code = code;
    this.requestId = requestId;
  }
}

function withAuth(extra) {
  const t = getToken();
  return {
    ...(t ? { Authorization: `Bearer ${t}` } : {}),
    ...(extra || {}),
  };
}

function authHeaders(extra) {
  return { 'Content-Type': 'application/json', ...withAuth(extra) };
}

/* 两种错误格式都要认：
 *   本项目统一格式 → { error: { code, message, request_id } }
 *   FastAPI 原生   → { detail: "..." }（HTTPException 抛出来的）
 * 只认第一种的话，上传失败时前端只会显示"请求失败"，真实原因丢了。
 */
function toApiError(data, status) {
  const raw = data && (data.error || data.detail);
  if (raw && typeof raw === 'object') {
    return new ApiError(raw.code || 'HTTP_' + status, raw.message || '请求失败', raw.request_id);
  }
  return new ApiError('HTTP_' + status, typeof raw === 'string' ? raw : '请求失败');
}

/* 401 有两种 code，处理方式完全不同，不能一视同仁：
 *   UNAUTHORIZED        token 缺失/无效/过期 → 清本地 token，通知 App 回登录页
 *   INVALID_CREDENTIALS 登录时账号密码错     → 留在登录页显示错误，清 token 反而会闪屏
 * 只认 code，不认 message 文案（文案会改，码不会）。
 */
function rethrow(err) {
  if (err && err.code === 'UNAUTHORIZED') {
    clearToken();
    window.dispatchEvent(new Event('df:unauthorized'));
  }
  throw err;
}

export async function request(path, { method = 'GET', body, headers } = {}) {
  // FormData 不能手动设 Content-Type：boundary 是浏览器生成的，
  // 写死 application/json 会让后端解析失败；JSON.stringify 更会把它变成 "{}"
  const isForm = typeof FormData !== 'undefined' && body instanceof FormData;
  const res = await fetch(BASE + path, {
    method,
    headers: isForm ? withAuth(headers) : authHeaders(headers),
    body: body === undefined ? undefined : isForm ? body : JSON.stringify(body),
  });

  if (res.status === 204) return null;

  const data = await res.json().catch(() => null);
  if (!res.ok) rethrow(toApiError(data, res.status));
  return data;
}

/* SSE：POST + fetch 流式读取
 * 关键点：
 *   - 按空行切事件（事件会跨 chunk 断开，必须缓存）
 *   - decode(stream: true) 避免中文被切在多字节中间
 *   - 服务端取消时（AbortController）静默退出
 */
export async function streamSSE(path, body, { onEvent, signal } = {}) {
  const res = await fetch(BASE + path, {
    method: 'POST',
    headers: authHeaders({ Accept: 'text/event-stream' }),
    body: JSON.stringify(body),
    signal,
  });

  if (!res.ok) {
    const data = await res.json().catch(() => null);
    rethrow(toApiError(data, res.status));
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder('utf-8');
  let buf = '';

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });

    let idx;
    while ((idx = buf.indexOf('\n\n')) !== -1) {
      const raw = buf.slice(0, idx);
      buf = buf.slice(idx + 2);
      if (!raw.startsWith('data:')) continue;
      const payload = raw.slice(5).trim();
      if (!payload) continue;
      try {
        onEvent && onEvent(JSON.parse(payload));
      } catch (e) {
        // 半截 JSON 不该出现，但也不能因此中断整条流
      }
    }
  }
}