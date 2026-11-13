<script setup>
import { computed, onMounted } from 'vue';
import { app, setScene } from './store/app';
import ChatView from './views/ChatView.vue';
import TodayView from './views/TodayView.vue';
import PlanView from './views/PlanView.vue';
import BankView from './views/BankView.vue';
import DocsView from './views/DocsView.vue';
import StatsView from './views/StatsView.vue';

const NAV = [
  { key: 'today', label: '今天' },
  { key: 'chat', label: '对话' },
  { key: 'plan', label: '计划' },
  { key: 'bank', label: '题库' },
  { key: 'docs', label: '资料' },
  { key: 'stats', label: '统计' },
];

const VIEWS = {
  today: TodayView,
  chat: ChatView,
  plan: PlanView,
  bank: BankView,
  docs: DocsView,
  stats: StatsView,
};

const currentView = computed(() => VIEWS[app.page] || TodayView);

function go(page) {
  app.page = page;
  location.hash = page;
}

onMounted(() => {
  document.documentElement.setAttribute('data-scene', app.scene);
  const h = (location.hash || '').replace('#', '');
  if (NAV.some((n) => n.key === h)) app.page = h;
  // 开发期：默认直接进工作台（省一次点击）
  app.entered = true;
});
</script>

<template>
  <!-- 入场页 -->
  <div v-if="!app.entered" id="splash">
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
        :title="app.scene === 'dark' ? '切换到浅色' : '切换到深色'"
        @click="setScene(app.scene === 'dark' ? 'white' : 'dark')"
      >
        <i></i>
      </button>
    </nav>

    <section class="product-page on">
      <component :is="currentView" />
    </section>
  </template>
</template>
