/* HTTP 层：统一带 X-User-Id、统一错误格式
 *
 * 第一阶段鉴权是假的（固定 user=1），换成 JWT 时只改这一处。
 * 开发期由 Vite 代理 /api → 127.0.0.1:8000，所以不需要 CORS。
 */

const BASE = '/api/v1';
const USER_ID = '1';

export class ApiError extends Error {
  constructor(code, message, requestId) {
    super(message);
    this.code = code;
    this.requestId = requestId;
  }
}

function authHeaders(extra) {
  return { 'Content-Type': 'application/json', 'X-User-Id': USER_ID, ...(extra || {}) };
}

export async function request(path, { method = 'GET', body, headers } = {}) {
  const res = await fetch(BASE + path, {
    method,
    headers: authHeaders(headers),
    body: body === undefined ? undefined : JSON.stringify(body),
  });

  if (res.status === 204) return null;

  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const err = (data && data.error) || {};
    throw new ApiError(err.code || 'HTTP_' + res.status, err.message || '请求失败', err.request_id);
  }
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
    const err = (data && data.error) || {};
    throw new ApiError(err.code || 'HTTP_' + res.status, err.message || '请求失败', err.request_id);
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
