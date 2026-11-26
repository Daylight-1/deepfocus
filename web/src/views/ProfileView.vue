<script setup>
/* 个人主页（2026-11-26）
 * 和「设置」分开：这里看"我是谁、学了多久"，设置页只管配置。
 * 入口在侧栏底部的头像菜单（参考 Linear / GitHub 的做法）。
 */
import { computed, onMounted, ref } from 'vue';
import { app, loadCheckins, loadSpaces, spaceName } from '../store/app';
import { settingsApi } from '../api';
import Icon from '../components/Icon.vue';

const account = ref({ username: '', user_id: null, created_at: null });
const loading = ref(true);

const initial = computed(() => (account.value.username || '?').slice(0, 1).toUpperCase());
const joined = computed(() => {
  if (!account.value.created_at) return '—';
  const d = new Date(account.value.created_at);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
});

const totalHours = computed(() => {
  const s = app.checkinSummary || {};
  return Math.round(((s.total_minutes || 0) / 60) * 10) / 10;
});
const streak = computed(() => (app.checkinSummary ? app.checkinSummary.streak : 0));
const activeDays = computed(() => (app.checkinSummary ? app.checkinSummary.days_active : 0));

async function load() {
  loading.value = true;
  try {
    account.value = await settingsApi.account();
    if (!app.spaces.length) await loadSpaces();
    await loadCheckins(364);
  } catch (e) {
    /* 页面能开就行，账号读失败不阻断 */
  } finally {
    loading.value = false;
  }
}

function go(page) {
  app.page = page;
  location.hash = page;
}

onMounted(load);
</script>

<template>
  <div class="product-page--narrow">
    <header class="profile-hd">
      <span class="pf-av">{{ initial }}</span>
      <div class="pf-info">
        <h1 class="product-title">{{ account.username || '—' }}</h1>
        <p class="product-subtitle">加入于 {{ joined }} · 当前空间：{{ spaceName(app.openSpaceId) || '未选择' }}</p>
      </div>
      <div class="pf-acts">
        <button class="btn-ghost" @click="go('settings')"><Icon name="gear" :size="13" /> 设置</button>
      </div>
    </header>

    <div class="kpi-grid">
      <div class="kpi">
        <span class="kpi-badge mint"><Icon name="clock" :size="14" /></span>
        <b>{{ totalHours }}<i>h</i></b>
        <span class="kpi-k">累计学习</span>
      </div>
      <div class="kpi">
        <span class="kpi-badge peach"><Icon name="check" :size="14" /></span>
        <b>{{ streak }}<i>天</i></b>
        <span class="kpi-k">连续打卡</span>
      </div>
      <div class="kpi">
        <span class="kpi-badge lilac"><Icon name="insight" :size="14" /></span>
        <b>{{ activeDays }}<i>天</i></b>
        <span class="kpi-k">有记录的天数</span>
      </div>
      <div class="kpi">
        <span class="kpi-badge sky"><Icon name="folder" :size="14" /></span>
        <b>{{ app.spaces.length }}<i>个</i></b>
        <span class="kpi-k">学习空间</span>
      </div>
    </div>

    <section class="product-panel">
      <div class="panel-head"><h2>我的学习空间</h2><span>{{ app.spaces.length }} 个</span></div>
      <div v-for="s in app.spaces" :key="s.id" class="pf-space" :class="{ on: s.id === app.openSpaceId }">
        <span class="pf-dot"></span>
        <span class="pf-nm">{{ s.name }}</span>
        <span class="pf-tag">{{ s.id === app.openSpaceId ? '当前' : '' }}</span>
      </div>
      <p v-if="!app.spaces.length" class="pf-empty">还没有空间，去设置页新建一个。</p>
    </section>

    <section class="product-panel">
      <div class="panel-head"><h2>账号</h2><span>数据只属于你自己</span></div>
      <div class="pf-row"><span>用户 ID</span><b>{{ account.user_id ?? '—' }}</b></div>
      <div class="pf-row"><span>空间隔离</span><b>已开启（资料/对话/计划/记忆互不可见）</b></div>
    </section>
  </div>
</template>

<style scoped>
.profile-hd { display: flex; align-items: center; gap: 16px; padding: 6px 0 18px; }
.pf-av {
  width: 56px; height: 56px; flex: none;
  border-radius: 18px;
  background: var(--accent-solid); color: var(--ink-invert);
  display: inline-flex; align-items: center; justify-content: center;
  font-size: 20px; font-weight: 700;
  box-shadow: var(--shadow-soft);
}
.pf-info { flex: 1; min-width: 0; }
.pf-acts { flex: none; }

.kpi-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin-bottom: 16px; }
.kpi {
  display: flex; flex-direction: column; gap: 8px;
  padding: 16px 18px; border-radius: var(--r-lg);
  background: rgba(255, 255, 255, 0.55); border: 1px solid var(--glass-border);
}
html[data-scene="dark"] .kpi { background: rgba(255, 255, 255, 0.05); }
.kpi-badge { width: 28px; height: 28px; border-radius: 9px; display: inline-flex; align-items: center; justify-content: center; color: var(--ink); }
.kpi-badge.mint { background: var(--mint); }
.kpi-badge.peach { background: var(--peach); }
.kpi-badge.lilac { background: var(--lilac); }
.kpi-badge.sky { background: var(--sky); }
.kpi b { font-size: 24px; font-weight: 600; letter-spacing: -0.02em; line-height: 1.1; }
.kpi b i { font-style: normal; font-size: 12px; color: var(--ink-3); margin-left: 3px; font-weight: 500; }
.kpi-k { font-size: 11.5px; color: var(--ink-3); }

.product-panel { margin-bottom: 12px; }
.pf-space {
  display: flex; align-items: center; gap: 10px;
  padding: 9px 10px; border-radius: 10px; font-size: 12.5px;
}
.pf-space.on { background: rgba(20, 22, 26, 0.05); }
.pf-dot { width: 7px; height: 7px; border-radius: 50%; background: var(--ink-3); }
.pf-space.on .pf-dot { background: var(--accent-solid); }
.pf-nm { color: var(--ink); }
.pf-tag { margin-left: auto; font-size: 10.5px; color: var(--ink-3); }
.pf-empty { font-size: 12px; color: var(--ink-3); }
.pf-row { display: flex; justify-content: space-between; gap: 12px; padding: 8px 0; font-size: 12.5px; border-bottom: 1px solid var(--glass-line); }
.pf-row:last-child { border-bottom: none; }
.pf-row span { color: var(--ink-3); }
.pf-row b { color: var(--ink); font-weight: 550; }
@media (max-width: 900px) { .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
</style>