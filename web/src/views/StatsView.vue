<script setup>
/* 学习统计：接 GET /checkins?days=14 的 summary（后端已按 by_date / by_subject 聚合好）
 *
 * 为什么不再有"知识点掌握"面板：那组数据来自题库/错题，后端还没有对应接口
 * （BankView 目前也是原型）。留着假数字比留空更糟 —— 用户会当成真的。
 */
import { computed, onMounted, ref, watch } from 'vue';
import { checkinsApi } from '../api';
import { app } from '../store/app';

const DAYS = 14;
const loading = ref(true);
const error = ref('');
const summary = ref(null);

const pad = (n) => String(n).padStart(2, '0');
const ymd = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

/* by_date 只包含"有打卡的天"，缺的日子要补 0，否则柱子会挤在一起 */
const bars = computed(() => {
  const map = new Map((summary.value?.by_date || []).map((r) => [r.date, r.minutes]));
  const out = [];
  const today = new Date();
  for (let i = DAYS - 1; i >= 0; i--) {
    const d = new Date(today);
    d.setDate(d.getDate() - i);
    const v = map.get(ymd(d)) || 0;
    out.push({ v, day: d.getDate(), cls: v === 0 ? 'z' : i === 0 ? 't' : '' });
  }
  return out;
});

const maxVal = computed(() => Math.max(...bars.value.map((b) => b.v), 60));
const barRows = computed(() =>
  bars.value.map((b) => ({ ...b, h: b.v === 0 ? 4 : Math.max(6, Math.round((b.v / maxVal.value) * 104)) }))
);

const totalHours = computed(() => ((summary.value?.total_minutes || 0) / 60).toFixed(1));
const streak = computed(() => summary.value?.streak || 0);
const activeDays = computed(() => summary.value?.days_active || 0);

const subjectRows = computed(() => {
  const rows = summary.value?.by_subject || [];
  const total = rows.reduce((a, r) => a + (r.minutes || 0), 0) || 1;
  return rows.map((r) => ({
    n: r.subject,
    v: ((r.minutes || 0) / 60).toFixed(1),
    p: Math.round(((r.minutes || 0) / total) * 100),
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
// 换空间 → 统计只算这个空间
watch(() => app.openSpaceId, load);
</script>

<template>
  <div class="product-page--narrow" style="margin: 0 auto">
    <header class="product-header">
      <div>
        <h1 class="product-title">学习统计</h1>
        <p class="product-subtitle">近 {{ DAYS }} 天的节奏与科目分布（来自打卡记录）。</p>
      </div>
      <button class="btn-ghost" :disabled="loading" @click="load">刷新</button>
    </header>

    <p v-if="error" class="st-err">{{ error }}</p>

    <div class="metric-strip">
      <div class="metric">
        <div class="v">{{ totalHours }}<small>h</small></div>
        <div class="k">累计学习</div>
      </div>
      <div class="metric">
        <div class="v">{{ streak }}<small>天</small></div>
        <div class="k">连续打卡</div>
      </div>
      <div class="metric hi">
        <div class="v">{{ activeDays }}<small>天</small></div>
        <div class="k">有记录的天数</div>
      </div>
    </div>

    <div class="product-panel">
      <div class="panel-head"><h2>近 {{ DAYS }} 天</h2><span>分钟</span></div>
      <div v-if="loading" class="sk-list">
        <div class="sk sk-row"></div>
      </div>
      <div v-else class="chart">
        <div v-for="(b, i) in barRows" :key="i" class="bar" :class="b.cls">
          <div class="v">{{ b.v || '' }}</div>
          <div class="c" :style="{ height: b.h + 'px' }"></div>
          <div class="d">{{ b.day }}</div>
        </div>
      </div>
    </div>

    <div class="product-panel">
      <div class="panel-head"><h2>科目分布</h2><span>近 {{ DAYS }} 天</span></div>
      <p v-if="loading" class="st-rest">加载中…</p>
      <p v-else-if="!subjectRows.length" class="st-rest">还没有打卡记录，先去「今日」记一笔。</p>
      <div v-else>
        <div v-for="s in subjectRows" :key="s.n" class="hb">
          <div class="lb"><span>{{ s.n }}</span><i>{{ s.v }}h · {{ s.p }}%</i></div>
          <div class="tr"><em :style="{ width: s.p + '%' }"></em></div>
        </div>
      </div>
    </div>

    <div class="product-panel">
      <div class="panel-head"><h2>知识点掌握</h2><span>待上线</span></div>
      <p class="st-rest">
        这块要用题库/错题数据估算，后端还没有对应接口（「题库」页也还是原型）。<br />
        与其显示编出来的百分比，不如先空着 —— 等题库接口落地再接。
      </p>
    </div>
  </div>
</template>

<style scoped>
.st-err {
  font-size: 0.76rem;
  color: #f08c8c;
  margin: 0 0 0.8rem;
}
.st-rest {
  font-size: 0.72rem;
  color: var(--text-heading-muted);
  line-height: 1.9;
  margin: 0.2rem 0;
}
</style>