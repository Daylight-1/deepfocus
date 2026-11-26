<script setup>
/* 学习统计（2026-11-26 v2 打磨）
 * 数据：GET /checkins?days=14&space_id=（后端已按 by_date / by_subject 聚合）
 * 视觉：四张指标卡 + 14 天柱状图 + 科目彩色胶囊（参考图的粉彩块）
 * 为什么没有"知识点掌握"：题库/错题后端还没有接口，假数字比留空更糟。
 */
import { computed, onMounted, ref, watch } from 'vue';
import { checkinsApi } from '../api';
import { app, spaceName } from '../store/app';
import Icon from '../components/Icon.vue';

const DAYS = 14;
const loading = ref(true);
const error = ref('');
const summary = ref(null);

const pad = (n) => String(n).padStart(2, '0');
const ymd = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

/* by_date 只包含"有打卡的天"，缺的日子补 0，否则柱子会挤在一起 */
const bars = computed(() => {
  const map = new Map((summary.value?.by_date || []).map((r) => [r.date, r.minutes]));
  const out = [];
  const today = new Date();
  for (let i = DAYS - 1; i >= 0; i--) {
    const d = new Date(today);
    d.setDate(d.getDate() - i);
    const v = map.get(ymd(d)) || 0;
    out.push({ v, day: d.getDate(), today: i === 0 });
  }
  return out;
});

const maxVal = computed(() => Math.max(...bars.value.map((b) => b.v), 60));
const barRows = computed(() =>
  bars.value.map((b) => ({
    ...b,
    h: b.v === 0 ? 3 : Math.max(8, Math.round((b.v / maxVal.value) * 100)),
  }))
);

const totalHours = computed(() => ((summary.value?.total_minutes || 0) / 60).toFixed(1));
const streak = computed(() => summary.value?.streak || 0);
const activeDays = computed(() => summary.value?.days_active || 0);
const avgMinutes = computed(() => {
  const days = activeDays.value || 1;
  return Math.round((summary.value?.total_minutes || 0) / days);
});

const PASTELS = ['mint', 'peach', 'lilac', 'sky', 'rose'];

const subjectRows = computed(() => {
  const rows = summary.value?.by_subject || [];
  const total = rows.reduce((a, r) => a + (r.minutes || 0), 0) || 1;
  return rows.map((r, i) => ({
    n: r.subject,
    v: ((r.minutes || 0) / 60).toFixed(1),
    m: r.minutes || 0,
    p: Math.round(((r.minutes || 0) / total) * 100),
    c: PASTELS[i % PASTELS.length],
  }));
});

async function load() {
  loading.value = true;
  error.value = '';
  try {
    const data = await checkinsApi.list(DAYS, app.openSpaceId);
    summary.value = data?.summary || null;
  } catch (e) {
    error.value = e.message || '加载失败';
  } finally {
    loading.value = false;
  }
}

onMounted(load);
watch(() => app.openSpaceId, load);
</script>

<template>
  <div class="product-page--narrow">
    <header class="product-header">
      <div>
        <h1 class="product-title">学习统计</h1>
        <p class="product-subtitle">
          近 {{ DAYS }} 天的节奏与科目分布 · {{ spaceName(app.openSpaceId) || '全部空间' }}
        </p>
      </div>
      <button class="btn-ghost" :disabled="loading" @click="load">刷新</button>
    </header>

    <p v-if="error" class="st-err">{{ error }}</p>

    <div class="kpi-grid">
      <div class="kpi">
        <span class="kpi-badge mint"><Icon name="clock" :size="14" /></span>
        <b>{{ totalHours }}<i>h</i></b>
        <span class="kpi-k">累计学习（{{ DAYS }} 天）</span>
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
        <span class="kpi-badge sky"><Icon name="spark" :size="14" /></span>
        <b>{{ avgMinutes }}<i>分</i></b>
        <span class="kpi-k">有记录日均</span>
      </div>
    </div>

    <section class="product-panel">
      <div class="panel-head"><h2>每天投入</h2><span>分钟 · 近 {{ DAYS }} 天</span></div>
      <div v-if="loading" class="sk-list">
        <div class="sk sk-row"></div>
      </div>
      <div v-else class="chart">
        <div v-for="(b, i) in barRows" :key="i" class="bar" :class="{ today: b.today }">
          <div class="v">{{ b.v || '' }}</div>
          <div class="c" :style="{ height: b.h + '%' }"></div>
          <div class="d">{{ b.day }}</div>
        </div>
      </div>
    </section>

    <section class="product-panel">
      <div class="panel-head"><h2>科目分布</h2><span>近 {{ DAYS }} 天</span></div>
      <p v-if="loading" class="st-rest">加载中…</p>
      <div v-else-if="!subjectRows.length" class="df-empty">
        <b>还没有打卡记录</b>
        <span>去「今天」开一次 30 分钟的专注，这里就会有数据。</span>
      </div>
      <div v-else class="subj-list">
        <div v-for="s in subjectRows" :key="s.n" class="subj">
          <span class="subj-dot" :class="s.c"></span>
          <span class="subj-nm">{{ s.n }}</span>
          <span class="subj-bar"><i :class="s.c" :style="{ width: s.p + '%' }"></i></span>
          <span class="subj-v">{{ s.v }}h · {{ s.p }}%</span>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.st-err { font-size: 12.5px; color: var(--danger); margin: 0 0 12px; }

.kpi-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin-bottom: 16px; }
.kpi {
  display: flex; flex-direction: column; gap: 8px;
  padding: 16px 18px; border-radius: var(--r-lg);
  background: rgba(255, 255, 255, 0.55);
  border: 1px solid var(--glass-border);
}
html[data-scene="dark"] .kpi { background: rgba(255, 255, 255, 0.05); }
.kpi-badge { width: 28px; height: 28px; border-radius: 9px; display: inline-flex; align-items: center; justify-content: center; color: var(--ink); }
.kpi-badge.mint { background: var(--mint); }
.kpi-badge.peach { background: var(--peach); }
.kpi-badge.lilac { background: var(--lilac); }
.kpi-badge.sky { background: var(--sky); }
.kpi b { font-size: 26px; font-weight: 600; letter-spacing: -0.025em; line-height: 1.05; }
.kpi b i { font-style: normal; font-size: 12px; color: var(--ink-3); margin-left: 3px; font-weight: 500; }
.kpi-k { font-size: 11.5px; color: var(--ink-3); }

.chart { display: flex; align-items: flex-end; gap: 8px; height: 168px; padding-top: 8px; }
.bar { flex: 1; display: flex; flex-direction: column; align-items: center; gap: 6px; height: 100%; justify-content: flex-end; }
.bar .v { font-size: 10.5px; color: var(--ink-3); font-variant-numeric: tabular-nums; }
.bar .c {
  width: 100%; max-width: 26px; border-radius: 7px 7px 4px 4px;
  background: linear-gradient(180deg, #8fd3b0, #4fa87c);
  transition: height 260ms ease, filter 160ms;
}
html[data-scene="dark"] .bar .c { background: linear-gradient(180deg, #2f6b52, #1f4a39); }
.bar:hover .c { filter: brightness(1.06); }
.bar.today .c { background: linear-gradient(180deg, #1d1f24, #14161a); }
html[data-scene="dark"] .bar.today .c { background: linear-gradient(180deg, #e9edf2, #c9cfd8); }
.bar .d { font-size: 10.5px; color: var(--ink-3); font-variant-numeric: tabular-nums; }
.bar.today .d { color: var(--ink); font-weight: 600; }

.subj-list { display: flex; flex-direction: column; gap: 10px; }
.subj { display: flex; align-items: center; gap: 10px; font-size: 12.5px; }
.subj-dot { width: 8px; height: 8px; border-radius: 50%; flex: none; }
.subj-nm { width: 120px; flex: none; color: var(--ink); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.subj-bar { flex: 1; height: 8px; border-radius: 999px; background: rgba(20, 22, 26, 0.06); overflow: hidden; }
html[data-scene="dark"] .subj-bar { background: rgba(255, 255, 255, 0.08); }
.subj-bar i { display: block; height: 100%; border-radius: 999px; }
.subj-v { width: 92px; flex: none; text-align: right; color: var(--ink-3); font-variant-numeric: tabular-nums; }
.st-rest { font-size: 12.5px; color: var(--ink-3); }

.mint { background: #d6f1e2; }
.peach { background: #ffe7d7; }
.lilac { background: #e6e2ff; }
.sky { background: #d9ecfb; }
.rose { background: #ffe0e2; }
.subj-dot.mint, .subj-bar i.mint { background: #4fa87c; }
.subj-dot.peach, .subj-bar i.peach { background: #e08a5b; }
.subj-dot.lilac, .subj-bar i.lilac { background: #7b6fd1; }
.subj-dot.sky, .subj-bar i.sky { background: #4a90c8; }
.subj-dot.rose, .subj-bar i.rose { background: #d0666e; }

@media (max-width: 900px) {
  .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .subj-nm { width: 84px; }
  .subj-v { width: 74px; }
}
</style>