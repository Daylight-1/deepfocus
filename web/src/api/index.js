/* 接口定义：一张表一个模块，形状对齐 docs/API.md v3.18 */
import { request, streamSSE } from './http';

/* 鉴权：登录换 token（docs/API.md §7.1）
 * 失败时后端统一返回 401 INVALID_CREDENTIALS / "用户名或密码错误"，
 * 前端直接展示 err.message 即可，不需要自己编文案。
 */
export const authApi = {
  login: (username, password) =>
    request('/auth/login', { method: 'POST', body: { username, password } }),
  /* 注册即登录：后端 201 直接返回和 login 一样的 TokenOut。
   * 失败：409 USERNAME_EXISTS（用户名被占）/ 403 FORBIDDEN（后端关了注册开关）/
   *       422 INVALID_INPUT（密码不足 8 位等）
   */
  register: (username, password) =>
    request('/auth/register', { method: 'POST', body: { username, password } }),
};

export const spacesApi = {
  list: () => request('/spaces'),
  create: (name) => request('/spaces', { method: 'POST', body: { name } }),
  remove: (spaceId) => request(`/spaces/${spaceId}`, { method: 'DELETE' }),
};

export const convApi = {
  list: (spaceId, subjectId) =>
    request(`/spaces/${spaceId}/conversations${subjectId ? `?subject_id=${subjectId}` : ''}`),
  create: (spaceId, title, subjectId) =>
    request(`/spaces/${spaceId}/conversations`, {
      method: 'POST',
      body: { title: title || null, subject_id: subjectId ?? null },
    }),
  messages: (convId) => request(`/conversations/${convId}/messages`),
  remove: (convId) => request(`/conversations/${convId}`, { method: 'DELETE' }),
  /* 发消息走 SSE：onEvent 收到 skill / title / sources / thought / stage / pending_approval / error / end */
  send: (convId, content, { skill, onEvent, signal } = {}) =>
    streamSSE(
      `/conversations/${convId}/messages`,
      skill ? { content, skill } : { content },
      { onEvent, signal },
    ),
  /* 这个会话有没有等着人点头的中断（刷新后靠它把确认卡捞回来） */
  pending: (convId) => request(`/conversations/${convId}/pending`),
  /* 答完卡片后的讲解：不产生用户消息，模型拿到的是系统级作答上下文 */
  // 一轮卡片全部答完才调（后端一次讲评所有题）
  quizFollowup: (convId, answers, { onEvent, signal } = {}) =>
    streamSSE(
      `/conversations/${convId}/quiz-followup`,
      { answers },
      { onEvent, signal },
    ),
  /* 确认卡：approve = 按这版存；reject = 不要这版（message 是给模型的理由，它会据此重排）。
   * 也是 SSE —— 确认之后模型还要说一句话，流式推回来。 */
  resume: (convId, decision, message, { onEvent, signal, days } = {}) =>
    streamSSE(
      `/conversations/${convId}/resume`,
      { decision, message: message || null, days: days || null },
      { onEvent, signal },
    ),
};

export const questionsApi = {
  generate: (spaceId, subjectId, count, topic = '', types = ['single']) =>
    request(`/spaces/${spaceId}/questions/generate`, {
      method: 'POST',
      body: { subject_id: subjectId ?? null, count, topic, types },
    }),
  list: (spaceId, subjectId, { type = '', tag = '' } = {}) => {
    const q = new URLSearchParams();
    if (spaceId) q.set('space_id', spaceId);
    if (subjectId) q.set('subject_id', subjectId);
    if (type) q.set('question_type', type);
    if (tag) q.set('tag', tag);
    const qs = q.toString();
    return request(`/questions${qs ? `?${qs}` : ''}`);
  },
  /* 题库里出现过的知识点标签 + 题数（筛选器用） */
  tags: (spaceId, subjectId) => {
    const q = new URLSearchParams();
    if (spaceId) q.set('space_id', spaceId);
    if (subjectId) q.set('subject_id', subjectId);
    const qs = q.toString();
    return request(`/questions/tags${qs ? `?${qs}` : ''}`);
  },
  answer: (questionId, answer) =>
    request(`/questions/${questionId}/answer`, {
      method: 'POST',
      // 兼容旧调用：数字 = 单选 choice
      body: typeof answer === 'number' ? { choice: answer } : answer,
    }),
  remove: (questionId) => request(`/questions/${questionId}`, { method: 'DELETE' }),
  mistakes: (spaceId, subjectId) =>
    request(`/mistakes?space_id=${spaceId}${subjectId ? `&subject_id=${subjectId}` : ''}`),
  removeMistake: (mistakeId) => request(`/mistakes/${mistakeId}`, { method: 'DELETE' }),
  due: (spaceId, subjectId) =>
    request(`/mistakes/due?space_id=${spaceId}${subjectId ? `&subject_id=${subjectId}` : ''}`),
  subjects: (spaceId) => request(`/spaces/${spaceId}/subjects/overview`),
};

export const checkinsApi = {
  create: (payload) => request('/checkins', { method: 'POST', body: payload }),
  /* spaceId 不给 = 全部空间（旧行为）；给了只统计那个空间 */
  list: (days = 7, spaceId) =>
    request(`/checkins?days=${days}${spaceId ? `&space_id=${spaceId}` : ''}`),
};

/* 资料库：列表 + 上传（multipart）+ 单篇详情（含原文）+ 删除 */
/* 资料库按空间：传了 spaceId 就走 /spaces/{id}/...，不传兼容旧的全局接口 */
export const docsApi = {
  list: (spaceId) => request(spaceId ? `/spaces/${spaceId}/documents` : '/documents'),
  detail: (id) => request(`/documents/${id}`),
  /* 处理失败的资料重新排队（2026-12-08 异步入库）：原文件还在服务端 uploads/ 里 */
  retry: (id) => request(`/documents/${id}/retry`, { method: 'POST' }),
  remove: (id) => request(`/documents/${id}`, { method: 'DELETE' }),
  update: (id, content) =>
    request(`/documents/${id}`, { method: 'PATCH', body: { content } }),
  upload: (file, spaceId, subjectId) => {
    const fd = new FormData();
    fd.append('file', file);
    const qs = subjectId ? `?subject_id=${subjectId}` : '';
    return request(
      spaceId ? `/spaces/${spaceId}/documents${qs}` : `/documents${qs}`,
      { method: 'POST', body: fd },
    );
  },
  /* 手写笔记：标题 + markdown → 同一套切分/向量化入资料库（同标题=覆盖） */
  createNote: (spaceId, title, content, subjectId) =>
    request(`/spaces/${spaceId}/notes`, {
      method: 'POST',
      body: { title, content, subject_id: subjectId ?? null },
    }),
};

/* 计划（docs/API.md §2.5，v3.22）：用户直接读写，不经过模型。
 * ⚠️ §2.2/§2.3 的 generate / confirm 是 AI 生成那条路（SSE + 中断确认），
 * 后端还没落地（P3），这里先不封装，避免前端接一个 404。
 */
export const plansApi = {
  list: (limit = 20, spaceId, subjectId = null) => {
    const q = new URLSearchParams();
    q.set('limit', String(limit));
    if (spaceId) q.set('space_id', spaceId);
    if (subjectId) q.set('subject_id', subjectId);
    return request(`/plans?${q.toString()}`);
  },
  /* 没有生效计划时后端返回 plan_id=null（不是 404），见 API.md §2.4 */
  current: (spaceId, subjectId) => {
    const q = new URLSearchParams();
    if (spaceId) q.set('space_id', spaceId);
    if (subjectId) q.set('subject_id', subjectId);
    const qs = q.toString();
    return request(`/plans/current${qs ? `?${qs}` : ''}`);
  },
  /* 幂等：同一 week_start 已有生效计划时旧版转 superseded，不会堆出两份 */
  create: (payload) => request('/plans', { method: 'POST', body: payload }),
  update: (planId, payload) => request(`/plans/${planId}`, { method: 'PATCH', body: payload }),
  remove: (planId) => request(`/plans/${planId}`, { method: 'DELETE' }),
};

/* 记忆（三层作用域）：global 跨空间 / space 本空间 / session 本会话。
 * 只做"看 / 改 / 删"——写入是对话里 AI 调工具做的，前端不新建记忆。 */
export const memoryApi = {
  list: ({ scope, spaceId, conversationId } = {}) => {
    const q = new URLSearchParams();
    if (scope) q.set('scope', scope);
    if (spaceId) q.set('space_id', spaceId);
    if (conversationId) q.set('conversation_id', conversationId);
    const qs = q.toString();
    return request(`/memories${qs ? `?${qs}` : ''}`);
  },
  update: (memoryId, payload) =>
    request(`/memories/${memoryId}`, { method: 'PATCH', body: payload }),
  remove: (memoryId) => request(`/memories/${memoryId}`, { method: 'DELETE' }),
};

/* 运维：检索层指标快照
 * hours 上限 720（30 天）—— 后端 Query(ge=1, le=720) 会拦，前端也保持一致，
 * 免得用户选了 90 天却拿到 422 说不清原因。
 */
export const adminApi = {
  metrics: (hours = 24) => request(`/admin/metrics?hours=${hours}`),
  /* 工具调用维度（2026-11-30）：和检索分开算，denied 是用户取消不是失败 */
  tools: (hours = 24) => request(`/admin/metrics/tools?hours=${hours}`),
};

/* 空间内的科目：打卡、计划、统计都按它聚合 */
export const subjectsApi = {
  list: (spaceId) => request(`/spaces/${spaceId}/subjects`),
  overview: (spaceId) => request(`/spaces/${spaceId}/subjects/overview`),
  create: (spaceId, name) =>
    request(`/spaces/${spaceId}/subjects`, { method: 'POST', body: { name } }),
  remove: (spaceId, subjectId) =>
    request(`/spaces/${spaceId}/subjects/${subjectId}`, { method: 'DELETE' }),
};

/* 技能（2026-12-08）：名字/描述/版本 + 加载失败的技能及原因。
 * 输入框打 `/` 弹出的就是它；技能本身是随代码分发的静态资产，只读。 */
export const skillsApi = {
  list: () => request('/skills'),
};

/* 用户设置：账号 / 自带模型 Key（BYOK） */
export const settingsApi = {
  account: () => request('/settings/account'),
  getLlm: () => request('/settings/llm'),
  saveLlm: (payload) => request('/settings/llm', { method: 'PUT', body: payload }),
  clearLlm: () => request('/settings/llm', { method: 'DELETE' }),
};

/* 我的模型目录 + 用当前 Key 探测供应商可用模型 */
export const modelsApi = {
  list: () => request('/settings/models'),
  add: (payload) => request('/settings/models', { method: 'POST', body: payload }),
  remove: (pk) => request(`/settings/models/${pk}`, { method: 'DELETE' }),
  available: () => request('/settings/models/available'),
};
