<script setup>
/* 应用外壳 v2「玻璃悬浮」（2026-11-26）
 *
 * 结构：
 *   左：独立的图标 rail（品牌 / 导航图标 / 底部工具），磨砂玻璃 + 大圆角
 *   右：一整块玻璃面板（顶部面包屑：空间 › 页面，下面滚动内容）
 *
 * 为什么这样：
 *   - 参考图的层级是"背景渐变 → 悬浮层 → 内容"，所以 rail 与主面板是两张分开的卡片；
 *   - 空间是记忆边界，放在面包屑第一位（"默认空间 › 对话"），任何页面都能看到；
 *   - 图标 rail 只留图标，省出 200px 给内容。
 */
import { computed, onMounted, ref } from 'vue';
import { app, loadSpaces, openConversation, setScene } from './store/app';
import Icon from './components/Icon.vue';
import SpaceBar from './components/SpaceBar.vue';
import SideNav from './components/SideNav.vue';
import CommandPalette from './components/CommandPalette.vue';
import ChatView from './views/ChatView.vue';
import TodayView from './views/TodayView.vue';
import PlanView from './views/PlanView.vue';
import BankView from './views/BankView.vue';
import DocsView from './views/DocsView.vue';
import StatsView from './views/StatsView.vue';
import OpsView from './views/OpsView.vue';
import MemoryView from './views/MemoryView.vue';
import SettingsView from './views/SettingsView.vue';
import ProfileView from './views/ProfileView.vue';
import LoginView from './views/LoginView.vue';
import { clearToken, getToken } from './api/token';
import { docsApi } from './api';

const PAGES = [
  { kind: 'page', key: 'today', label: '今天', hint: '计时 · 打卡', icon: 'clock', kbd: 'T' },
  { kind: 'page', key: 'chat', label: '对话', hint: '问 AI · 让 AI 排计划', icon: 'chat', kbd: 'C' },
  { kind: 'page', key: 'plan', label: '计划', hint: '本周计划 · 彩色周视图', icon: 'check', kbd: 'P' },
  { kind: 'page', key: 'docs', label: '资料', hint: '上传资料 · 写笔记', icon: 'folder', kbd: 'D' },
  { kind: 'page', key: 'memory', label: '记忆', hint: '全局 / 本空间记忆', icon: 'spark', kbd: 'M' },
  { kind: 'page', key: 'stats', label: '统计', hint: '近 14 天节奏与科目', icon: 'insight', kbd: 'S' },
  { kind: 'page', key: 'bank', label: '题库', hint: '出题 · 错题本', icon: 'book', kbd: 'B' },
  { kind: 'page', key: 'ops', label: '运维', hint: '检索与工具指标', icon: 'gear', kbd: 'O' },
  { kind: 'theme', key: 'theme', label: '切换亮/暗主题', hint: '当前：跟随设置', icon: 'spark' },
];

/* 面板除了跳页面，还搜**当前空间的对话和资料**（2026-12-08）——
 * 原来只列 9 个页面，顶栏却写着"搜索"，点开发现只能跳转，等于挂错招牌。
 * 资料名要异步取（打开面板时拉一次，不阻塞打开），对话直接用 store 里的缓存。 */
const paletteDocs = ref([]);

async function loadPaletteDocs() {
  if (!app.openSpaceId) return;
  try {
    const data = await docsApi.list(app.openSpaceId);
    paletteDocs.value = data.documents || [];
  } catch (e) {
    paletteDocs.value = [];
  }
}

const paletteItems = computed(() => {
  // ⚠️ 必须做 Array.isArray 防御：`convsBySpace[spaceId]` 在"还没加载过 / 接口返回了非数组"时
  // 不是数组，而 computed 里抛错会**整页白屏**（2026-12-08 实测：mock 少配一个接口就炸了）。
  const rawConvs = app.convsBySpace[app.openSpaceId];
  const convs = (Array.isArray(rawConvs) ? rawConvs : []).slice(0, 20).map((c) => ({
    kind: 'conv',
    key: `conv-${c.id}`,
    convId: c.id,
    label: c.title || '未命名对话',
    hint: '打开这段对话',
    icon: 'chat',
  }));
  const rawDocs = Array.isArray(paletteDocs.value) ? paletteDocs.value : [];
  const docs = rawDocs.slice(0, 20).map((d) => ({
    kind: 'doc',
    key: `doc-${d.id}`,
    label: d.origin_filename || d.source_name,
    hint: `资料 · ${d.chunk_count} 块${d.status && d.status !== 'done' ? ` · ${d.status}` : ''}`,
    icon: 'file',
  }));
  return [...PAGES, ...convs, ...docs];
});

const palette = ref(null);

function openPalette() {
  // ?. 兜底：组件没暴露 show 时不要再把整个界面炸掉（之前就是这么弹"界面出错了"的）
  palette.value?.show?.();
  loadPaletteDocs();
}

function onPalettePick(it) {
  if (!it) return;
  if (it.kind === 'theme') return toggleScene();
  if (it.kind === 'conv') {
    go('chat');
    openConversation(app.openSpaceId, it.convId);
    return;
  }
  if (it.kind === 'doc') {
    go('docs');
    return;
  }
  go(it.key);
}

const GROUPS = [
  {
    label: '学习',
    items: [
      { key: 'today', label: '今天', icon: 'clock' },
      { key: 'chat', label: '对话', icon: 'chat' },
      { key: 'plan', label: '计划', icon: 'check' },
    ],
  },
  {
    label: '知识',
    items: [
      { key: 'docs', label: '资料', icon: 'folder' },
      { key: 'memory', label: '记忆', icon: 'spark' },
    ],
  },
  {
    label: '洞察',
    items: [
      { key: 'bank', label: '题库', icon: 'book' },
      { key: 'stats', label: '统计', icon: 'insight' },
      { key: 'ops', label: '运维', icon: 'gear' },
    ],
  },
];
const NAV = GROUPS.flatMap((g) => g.items);

const VIEWS = {
  today: TodayView,
  chat: ChatView,
  plan: PlanView,
  bank: BankView,
  docs: DocsView,
  stats: StatsView,
  memory: MemoryView,
  settings: SettingsView,
  profile: ProfileView,
  ops: OpsView,
};

const currentView = computed(() => VIEWS[app.page] || TodayView);
const currentLabel = computed(() => {
  if (app.page === 'settings') return '设置';
  if (app.page === 'profile') return '个人主页';
  return (NAV.find((n) => n.key === app.page) || NAV[0]).label;
});

const authed = ref(!!getToken());

/* 侧栏：默认收起成图标栏；展开显示文字与分组（参考图里可折叠的侧边栏） */
const railOpen = ref(localStorage.getItem('df.rail') === '1');
function toggleRail() {
  railOpen.value = !railOpen.value;
  try {
    localStorage.setItem('df.rail', railOpen.value ? '1' : '0');
  } catch (e) {}
}

function onLogin() {
  authed.value = true;
  app.entered = true;
}

function logout() {
  clearToken();
  authed.value = false;
  app.entered = false;
}

function go(page) {
  app.page = page;
  location.hash = page;
}

function pickScene(k) {
  setScene(k);
}

function toggleScene() {
  setScene(app.scene === 'dark' ? 'white' : 'dark');
}

onMounted(() => {
  if (getToken()) loadSpaces();
  document.documentElement.setAttribute('data-scene', app.scene);
  const h = (location.hash || '').replace('#', '');
  if (VIEWS[h]) app.page = h;   // 设置页不在 NAV 里，但也是合法页面
  app.entered = true;
  window.addEventListener('df:unauthorized', () => {
    authed.value = false;
    app.entered = false;
  });
});
</script>

<template>
  <LoginView v-if="!authed" @success="onLogin" />

  <div v-else class="df-app" :class="{ 'rail-open': railOpen }">
    <SideNav
      :groups="GROUPS"
      :page="app.page"
      :open="railOpen"
      :scene="app.scene"
      @go="go"
      @toggle="toggleRail"
      @scene="pickScene"
      @settings="go('settings')"
      @profile="go('profile')"
      @logout="logout"
    />

    <main class="df-main">
      <header class="df-top">
        <div class="df-crumb">
          <span class="crumb-lab">空间</span>
          <SpaceBar />
          <span class="sep">›</span>
          <b>{{ currentLabel }}</b>
        </div>
        <div class="df-top-actions">
          <button class="df-kbd" title="搜索页面 / 对话 / 资料（⌘K）" @click="openPalette">
            <span>搜索</span><kbd>⌘K</kbd>
          </button>
          <button class="btn-ghost" style="height:28px;padding:0 12px" @click="go('chat')">
            开始对话
          </button>
        </div>
      </header>

      <div class="df-scroll">
        <Transition name="view" mode="out-in" :duration="220">
          <component :is="currentView" :key="app.page" />
        </Transition>
      </div>
    </main>

    <CommandPalette ref="palette" :items="paletteItems" @pick="onPalettePick" />

    <transition name="toast">
      <div v-if="app.error" class="df-error" role="alert">
        <Icon name="bell" :size="14" />
        <span>{{ app.error }}</span>
      </div>
    </transition>
  </div>
</template>