/* 应用状态（先用本地数据，接后端后只改这里）
 *
 * 和 legacy 的 js/store.js 对应，但换成了响应式对象：
 * 页面直接读 app.spaces / app.convs，改动会触发视图更新。
 */
import { reactive } from 'vue';

const LS = {
  spaces: 'df.spaces',
  convs: 'df.convs',
  space: 'df.space',
  scene: 'df.scene',
};

function readJSON(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    return raw == null ? fallback : JSON.parse(raw);
  } catch (e) {
    return fallback;
  }
}

function readText(key, fallback) {
  try {
    return localStorage.getItem(key) ?? fallback;
  } catch (e) {
    return fallback;
  }
}

const DEFAULT_SPACES = ['LangGraph', 'MySQL', 'FastAPI', '项目', '复盘'];

const DEFAULT_CONVS = {
  LangGraph: [
    {
      id: 'demo',
      title: '子图与检查点（示例）',
      when: '20:12',
      msgs: [
        { who: 'me', text: '子图的检查点为什么是隔离的？父图的 thread_id 不是同一个吗？' },
        {
          who: 'ai',
          text: 'thread_id 是同一个，隔离的是命名空间，不是线程。\n\n子图有自己的 checkpoint_ns，父图和子图各写各的键，所以看起来像两份存档。',
        },
      ],
    },
  ],
};

const spaces = readJSON(LS.spaces, null) || DEFAULT_SPACES;
const convs = readJSON(LS.convs, null) || DEFAULT_CONVS;

export const app = reactive({
  /* 视图 */
  entered: false,
  page: 'chat', // today | chat | plan | bank | docs | stats

  /* 主题 */
  scene: readText(LS.scene, 'white'),

  /* 数据 */
  spaces: Array.isArray(spaces) && spaces.length ? spaces : DEFAULT_SPACES,
  convs,

  /* 聊天页选中态 */
  openSpace: readText(LS.space, null) || (spaces[0] ?? 'LangGraph'),
  activeConv: null,
  expanded: {},
});

/* ── 数据改动（暂时写本地；接后端时把这些方法改成 fetch） ── */

export function saveSpaces() {
  try { localStorage.setItem(LS.spaces, JSON.stringify(app.spaces)); } catch (e) {}
}

export function saveConvs() {
  try { localStorage.setItem(LS.convs, JSON.stringify(app.convs)); } catch (e) {}
}

export function selectSpace(name) {
  app.openSpace = name;
  try { localStorage.setItem(LS.space, name); } catch (e) {}
}

export function convsOf(space) {
  if (!app.convs[space]) app.convs[space] = [];
  return app.convs[space];
}

export function setScene(k) {
  app.scene = k;
  document.documentElement.setAttribute('data-scene', k);
  try { localStorage.setItem(LS.scene, k); } catch (e) {}
}
