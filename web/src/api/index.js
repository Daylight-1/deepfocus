/* 接口定义：一张表一个模块，形状对齐 docs/API.md v3.6 */
import { request, streamSSE } from './http';

export const spacesApi = {
  list: () => request('/spaces'),
  create: (name) => request('/spaces', { method: 'POST', body: { name } }),
  remove: (spaceId) => request(`/spaces/${spaceId}`, { method: 'DELETE' }),
};

export const convApi = {
  list: (spaceId) => request(`/spaces/${spaceId}/conversations`),
  create: (spaceId, title) =>
    request(`/spaces/${spaceId}/conversations`, { method: 'POST', body: title ? { title } : {} }),
  messages: (convId) => request(`/conversations/${convId}/messages`),
  remove: (convId) => request(`/conversations/${convId}`, { method: 'DELETE' }),
  /* 发消息走 SSE：onEvent 收到 title / delta / ping / error / end */
  send: (convId, content, { onEvent, signal } = {}) =>
    streamSSE(`/conversations/${convId}/messages`, { content }, { onEvent, signal }),
};

export const checkinsApi = {
  create: (payload) => request('/checkins', { method: 'POST', body: payload }),
  list: (days = 7) => request(`/checkins?days=${days}`),
};

/* 资料库：列表 + 上传（multipart）+ 单篇详情（含原文）+ 删除 */
export const docsApi = {
  list: () => request('/documents'),
  detail: (id) => request(`/documents/${id}`),
  remove: (id) => request(`/documents/${id}`, { method: 'DELETE' }),
  upload: (file) => {
    const fd = new FormData();
    fd.append('file', file);
    return request('/documents', { method: 'POST', body: fd });
  },
};

/* 运维：检索层指标快照
 * hours 上限 720（30 天）—— 后端 Query(ge=1, le=720) 会拦，前端也保持一致，
 * 免得用户选了 90 天却拿到 422 说不清原因。
 */
export const adminApi = {
  metrics: (hours = 24) => request(`/admin/metrics?hours=${hours}`),
};
