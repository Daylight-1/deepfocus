<script setup>
import { computed, onMounted, ref } from 'vue';
import { app, loadSpaces, setScene } from './store/app';
import { audio, SOUNDS } from './lib/audio';
import Icon from './components/Icon.vue';
import SpaceBar from './components/SpaceBar.vue';
import ChatView from './views/ChatView.vue';
import TodayView from './views/TodayView.vue';
import PlanView from './views/PlanView.vue';
import BankView from './views/BankView.vue';
import DocsView from './views/DocsView.vue';
import StatsView from './views/StatsView.vue';
import OpsView from './views/OpsView.vue';
import MemoryView from './views/MemoryView.vue';
import LoginView from './views/LoginView.vue';
import { clearToken, getToken } from './api/token';

const NAV = [
  { key: 'today', label: '今天', icon: 'clock' },
  { key: 'chat', label: '对话', icon: 'chat' },
  { key: 'plan', label: '计划', icon: 'check' },
  { key: 'bank', label: '题库', icon: 'book' },
  { key: 'docs', label: '资料', icon: 'folder' },
  { key: 'stats', label: '统计', icon: 'insight' },
  { key: 'memory', label: '记忆', icon: 'spark' },
  { key: 'ops', label: '运维', icon: 'gear' },
];

const VIEWS = {
  today: TodayView,
  chat: ChatView,
  plan: PlanView,
  bank: BankView,
  docs: DocsView,
  stats: StatsView,
  memory: MemoryView,
  ops: OpsView,
};

const currentView = computed(() => VIEWS[app.page] || TodayView);

/* 登录门：token 在 localStorage 里，没有就先登录。
 * App.vue 是唯一入口，所以判断放在这一层，各视图不用各自操心。
 */
const authed = ref(!!getToken());

function onLogin() {
  authed.value = true;
  app.entered = true; // 首次登录直接进工作台，不再过一次入场页
}

function logout() {
  // 无状态方案的代价：后端不知道这个 token 作废了，
  // 撕票只是让它从这台设备上消失（到期前仍可能被别人使用）。
  clearToken();
  authed.value = false;
  app.entered = false;
}

/* 右上角工具 */
const sceneMenu = ref(false);
const soundMenu = ref(false);
const noticeMenu = ref(false);
const vol = ref(audio.vol);
const playing = ref(false);

const SCENES = [
  { k: 'white', n: '亮色', c: '#ffffff' },
  { k: 'dark', n: '暗色', c: '#0d0f0e' },
];

function go(page) {
  app.page = page;
  location.hash = page;
  closeMenus();
}

function closeMenus() {
  sceneMenu.value = false;
  soundMenu.value = false;
  noticeMenu.value = false;
}

function toggleSceneMenu() {
  const v = !sceneMenu.value;
  closeMenus();
  sceneMenu.value = v;
}

function pickScene(k) {
  setScene(k);
  sceneMenu.value = false;
}

function toggleSoundMenu() {
  const v = !soundMenu.value;
  closeMenus();
  soundMenu.value = v;
}

function pickSound(k) {
  audio.set(k);
  playing.value = k !== 'none';
  soundMenu.value = false;
}

function onVol(e) {
  vol.value = Number(e.target.value);
  audio.setVol(vol.value);
}

async function toggleFullscreen() {
  try {
    if (!document.fullscreenElement) await document.documentElement.requestFullscreen();
    else await document.exitFullscreen();
  } catch (e) {}
}

function toggleNotice() {
  const v = !noticeMenu.value;
  closeMenus();
  noticeMenu.value = v;
}

onMounted(() => {
  // 空间是全局上下文：所有页面都要知道"现在在哪个空间"，所以在这里统一加载一次
  if (getToken()) loadSpaces();
  document.documentElement.setAttribute('data-scene', app.scene);
  const h = (location.hash || '').replace('#', '');
  if (NAV.some((n) => n.key === h)) app.page = h;
  app.entered = true;
  // http.js 验到 401 UNAUTHORIZED 时会发这个事件：token 过期/被改 → 回登录页
  window.addEventListener('df:unauthorized', () => {
    authed.value = false;
    app.entered = false;
  });
  document.addEventListener('click', (e) => {
    if (!e.target.closest('.tools') && !e.target.closest('.atomic-nav')) closeMenus();
  });
});
</script>

<template>
  <!-- 登录门：没有 token 时先登录，成功后由 onLogin 切进工作台 -->
  <LoginView v-if="!authed" @success="onLogin" />

  <!-- 入场页 -->
  <div v-else-if="!app.entered" id="splash">
    <nav class="sp-nav">
      <span class="sp-logo"><span class="sp-dot"></span>Deep<b>Focus</b></span>
      <span class="sp-ver">v0.1 · 学习工作台</span>
    </nav>
    <div class="sp-main">
      <div class="sp-enter">
        <div class="sp-tag"><span class="sp-spark">✦</span><span class="sp-shine">AI 驱动的学习工作台</span></div>
        <h1 class="sp-title">Deep<span>Focus</span></h1>
        <p class="sp-sub">把每一次专注都留下痕迹。计时、计划、复盘，让 AI 帮你把学习变成一段清晰可见的进步。</p>
        <button class="sp-go" @click="app.entered = true">进入工作台<span class="sp-arrow">→</span></button>
      </div>
    </div>
  </div>

  <!-- 主应用 -->
  <template v-else>
    <div class="bg-video"></div>
    <div class="bg-grid"></div>
    <div class="bg-video-overlay"></div>

    <!-- 悬浮胶囊导航：默认收起，鼠标悬停才展开 -->
    <nav class="atomic-nav">
      <div class="atomic-nav__brand">
        <span class="dot"></span>
        <span class="nm">Deep<b>Focus</b></span>
      </div>
      <div class="atomic-nav__links">
        <button
          v-for="n in NAV"
          :key="n.key"
          class="nlink"
          :class="{ on: app.page === n.key }"
          @click="go(n.key)"
        >
          {{ n.label }}
        </button>
      </div>
      <span class="nav-sep"></span>
      <button
        class="nav-theme"
        :title="app.scene === 'dark' ? '切换到亮色' : '切换到暗色'"
        @click="pickScene(app.scene === 'dark' ? 'white' : 'dark')"
      >
        <i></i>
      </button>
    </nav>

    <!-- 右上角：背景 / 音乐 / 全屏 / 通知 -->
    <div class="tools">
      <div class="tool-wrap">
      <button class="tool" :title="'背景：' + (app.scene === 'dark' ? '暗色' : '亮色')" @click.stop="toggleSceneMenu">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round">
          <rect x="3" y="3" width="18" height="18" rx="3" /><circle cx="8.5" cy="8.5" r="1.5" /><path d="M21 15l-5-5L5 21" />
        </svg>
        背景
      </button>
      <div v-if="sceneMenu" class="tool-pop">
        <div class="tp-hd">背景</div>
        <button
          v-for="s in SCENES"
          :key="s.k"
          class="topt"
          :class="{ on: app.scene === s.k }"
          @click.stop="pickScene(s.k)"
        >
          <i :style="{ background: s.c }"></i>{{ s.n }}<b v-if="app.scene === s.k">✓</b>
        </button>
      </div>
      </div>

      <div class="tool-wrap">
      <button class="tool" :class="{ playing }" title="背景音" @click.stop="toggleSoundMenu">
        <span class="bars"><i></i><i></i><i></i></span>
        音乐
      </button>
      <div v-if="soundMenu" class="tool-pop" style="min-width: 240px">
        <div class="tp-hd">背景音</div>
        <button
          v-for="s in SOUNDS"
          :key="s.k"
          class="srow"
          :class="{ on: audio.current === s.k }"
          @click.stop="pickSound(s.k)"
        >
          <span class="n">{{ s.n }}</span><span class="tag">{{ s.tag }}</span>
        </button>
        <div class="tp-vol">
          <span>音量</span>
          <input type="range" min="0" max="100" :value="vol" @input="onVol" />
          <b>{{ vol }}</b>
        </div>
      </div>
      </div>

      <div class="tool-wrap">
      <button class="tool" title="全屏" style="padding: 0 12px" @click.stop="toggleFullscreen">
        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">
          <path d="M8 3H5a2 2 0 0 0-2 2v3" /><path d="M16 3h3a2 2 0 0 1 2 2v3" />
          <path d="M8 21H5a2 2 0 0 1-2-2v-3" /><path d="M16 21h3a2 2 0 0 0 2-2v-3" />
        </svg>
      </button>
      </div>

      <div class="tool-wrap">
      <button class="tool" title="通知" style="padding: 0 12px" @click.stop="toggleNotice">
        <span class="notify-dot"></span>
        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">
          <path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9" /><path d="M13.7 21a2 2 0 0 1-3.4 0" />
        </svg>
      </button>

      <div v-if="noticeMenu" class="tool-pop" style="min-width: 220px">
        <div class="tp-hd">通知</div>
        <div class="tp-empty">暂无新通知</div>
      </div>
      </div>

      <div class="tool-wrap">
      <button class="tool" title="退出登录" style="padding: 0 12px" @click.stop="logout">
        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">
          <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" /><path d="M16 17l5-5-5-5" /><path d="M21 12H9" />
        </svg>
      </button>
      </div>
    </div>

    <!-- 窄屏底部 tab bar（替代压缩后的胶囊导航） -->
    <nav class="mobile-tabs" aria-label="主导航">
      <button
        v-for="n in NAV"
        :key="n.key"
        class="mtab"
        :class="{ on: app.page === n.key }"
        @click="go(n.key)"
      >
        <Icon :name="n.icon" :size="18" />
        <span>{{ n.label }}</span>
      </button>
    </nav>

    <!-- 空间是记忆边界：所有页面都在一个空间里，切换后资料/对话/计划/统计/记忆一起换 -->
    <SpaceBar />

    <section class="product-page on" :class="'p-' + app.page">
      <component :is="currentView" />
    </section>

    <!-- 全局错误提示：接口失败时说清"发生了什么"，而不是静默 -->
    <transition name="toast">
      <div v-if="app.error" class="df-error" role="alert">
        <Icon name="bell" :size="14" />
        <span>{{ app.error }}</span>
      </div>
    </transition>
  </template>
</template>
