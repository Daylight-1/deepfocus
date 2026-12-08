/* 应用状态：真实数据来自后端，界面偏好仍存本地
 *
 * 约定：
 *   - spaces / conversations 都带 id，一切按 id 走（name 可改，id 不变）
 *   - convsBySpace 是缓存：切换空间时按需拉取
 *   - 界面偏好（主题）永远留 localStorage
 */
import { reactive } from 'vue';
import { spacesApi, convApi, checkinsApi } from '../api';

const LS = { scene: 'df.scene' };

function readText(key, fallback) {
  try {
    return localStorage.getItem(key) ?? fallback;
  } catch (e) {
    return fallback;
  }
}

export const app = reactive({
  /* 视图 */
  entered: false,
  page: 'chat',

  /* 主题 */
  scene: readText(LS.scene, 'white'),

  /* 数据 */
  spaces: [],
  convsBySpace: {}, // { [spaceId]: Conversation[] }
  openSpaceId: null,
  activeConvId: null,
  messages: [], // 当前对话的消息
  expanded: {},
  visitedSpaces: [],   // 进过对话的空间 id：文件夹常亮

  /* 打卡 */
  checkinSummary: null,
  checkinByDate: [], // [{date, minutes}] 按日期升序

  /* 状态 */
  loading: false,
  loadingSpaces: false,
  loadingConvs: false,
  sending: false,
  error: '',
});

export function spaceName(id) {
  const s = app.spaces.find((x) => x.id === id);
  return s ? s.name : '';
}

export function conversationsOf(spaceId) {
  return app.convsBySpace[spaceId] || [];
}

export function activeConversation() {
  const list = conversationsOf(app.openSpaceId);
  return list.find((c) => c.id === app.activeConvId) || null;
}

export function setScene(k) {
  app.scene = k;
  document.documentElement.setAttribute('data-scene', k);
  try { localStorage.setItem(LS.scene, k); } catch (e) {}
}

function setError(e) {
  app.error = e && e.message ? e.message : String(e);
  setTimeout(() => (app.error = ''), 3000);
}

/* ── 空间 ── */

export async function loadSpaces() {
  try {
    app.loading = true;
    if (!app.spaces.length) app.loadingSpaces = true;
    app.spaces = await spacesApi.list();
    if (!app.openSpaceId || !app.spaces.some((s) => s.id === app.openSpaceId)) {
      app.openSpaceId = app.spaces.length ? app.spaces[0].id : null;
    }
    if (app.openSpaceId) {
      app.expanded[app.openSpaceId] = true;
      await loadConversations(app.openSpaceId);
    }
  } catch (e) {
    setError(e);
  } finally {
    app.loading = false;
    app.loadingSpaces = false;
  }
}

export async function createSpace(name) {
  try {
    const space = await spacesApi.create(name);
    app.spaces.unshift(space);
    return space;
  } catch (e) {
    setError(e);
    return null;
  }
}

export async function removeSpace(id) {
  try {
    await spacesApi.remove(id);
    app.spaces = app.spaces.filter((s) => s.id !== id);
    delete app.convsBySpace[id];
    if (app.openSpaceId === id) {
      app.openSpaceId = app.spaces.length ? app.spaces[0].id : null;
      app.activeConvId = null;
      app.messages = [];
    }
  } catch (e) {
    setError(e);
  }
}

/* ── 对话 ── */

export async function loadConversations(spaceId, { silent = false } = {}) {
  /* silent：发完消息顺手刷新列表时用。
     ⚠️ 不能切骨架屏 —— 列表会被整块替换掉，界面"闪一下"（2026-11-29 用户反馈）。 */
  try {
    if (!silent) app.loadingConvs = true;
    const list = await convApi.list(spaceId);
    app.convsBySpace[spaceId] = list;
  } catch (e) {
    setError(e);
  } finally {
    if (!silent) app.loadingConvs = false;
  }
}

export async function openSpace(spaceId) {
  app.openSpaceId = spaceId;
  app.expanded[spaceId] = true;
  app.activeConvId = null;
  app.messages = [];
  await loadConversations(spaceId);
}

export async function createConversation(spaceId, subjectId = null) {
  try {
    markVisited(spaceId);
    const conv = await convApi.create(
      spaceId,
      null,
      subjectId === null || subjectId === undefined ? null : Number(subjectId),
    );
    const list = app.convsBySpace[spaceId] || (app.convsBySpace[spaceId] = []);
    list.unshift(conv);
    app.expanded[spaceId] = true;
    app.openSpaceId = spaceId;
    app.activeConvId = conv.id;
    app.messages = [];
    return conv;
  } catch (e) {
    setError(e);
    return null;
  }
}

export function markVisited(spaceId) {
  if (spaceId && !app.visitedSpaces.includes(spaceId)) app.visitedSpaces.push(spaceId);
}

export async function openConversation(spaceId, convId) {
  markVisited(spaceId);
  app.activeConvId = convId;
  app.messages = [];
  try {
    const list = await convApi.messages(convId);
    // sources 是后端落库的引用明细；现在还没存，返回 undefined 时自然退化成「无角标」
    app.messages = list.map((m) => ({
      role: m.role,
      content: m.content,
      when: timeOf(m.created_at),
      interrupted: !!m.interrupted,
      sources: m.sources || undefined,
      // 出题卡片 / 讲解（2026-11-28）：刷新后靠 meta 恢复，否则"出题记录又没了"
      quiz: (m.meta && m.meta.quiz) || undefined,
      answers: (m.meta && m.meta.answers) || undefined,
      explain: (m.meta && m.meta.explain) || undefined,
      // 这一轮用了哪个技能（2026-12-08）：后端把技能名写进 meta.skill
      skill: (m.meta && m.meta.skill) || undefined,
    }));

    // 刷新/切走再回来：中断还在，但消息列表里没有卡片（中断时没产出正文）。
    // 这里把"待确认"捞回来，否则用户看不到卡片、也没法确认。
    const res = await convApi.pending(convId).catch(() => null);
    if (res && res.pending) {
      app.messages.push({
        role: 'assistant',
        content: '',
        when: '',
        streaming: false,
        approval: res.pending,
      });
    }
  } catch (e) {
    setError(e);
  }
}

/* ── 打卡 ── */

export async function loadCheckins(days = 364) {
  try {
    const data = await checkinsApi.list(days);
    app.checkinSummary = data.summary;
    app.checkinByDate = data.summary.by_date;
  } catch (e) {
    setError(e);
  }
}

export async function addCheckin({ subject, durationMinutes }) {
  const d = new Date();
  const date = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  try {
    await checkinsApi.create({
      date,
      subject,
      duration_minutes: durationMinutes,
      space_id: app.openSpaceId,
    });
    await loadCheckins(364);
    return true;
  } catch (e) {
    setError(e);
    return false;
  }
}

export function timeOf(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
}

/* 开发期把 store 挂到 window，方便 e2e / 手查（生产构建会被 tree-shake 掉） */
if (import.meta.env.DEV) window.__app = app;
