<script setup>
/* 运维监控页（2026-11-26 v2）
 * 数据：GET /admin/metrics
 * 三条显示纪律：分位数优先（不看均值）、N/A 不显示 0、empty（缺内容）与 degraded（真故障）分开说。
 */
import { computed, onMounted, ref } from 'vue';
import { adminApi } from '../api';
import { ApiError } from '../api/http';
import Icon from '../components/Icon.vue';

const HOUR_OPTIONS = [
  { label: '1 小时', value: 1 },
  { label: '24 小时', value: 24 },
  { label: '7 天', value: 168 },
];

const hours = ref(24);
const data = ref(null);
const toolData = ref(null);
const loading = ref(false);
const error = ref('');

async function load() {
  loading.value = true;
  error.value = '';
  try {
    const [rag, tools] = await Promise.all([
      adminApi.metrics(hours.value),
      adminApi.tools(hours.value),
    ]);
    data.value = rag;
    toolData.value = tools;
  } catch (e) {
    error.value = e instanceof ApiError ? `${e.code}：${e.message}` : String(e);
    data.value = null;
    toolData.value = null;
  } finally {
    loading.value = false;
  }
}

function pick(h) {
  if (h === hours.value) return;
  hours.value = h;
  load();
}

onMounted(load);

const empty = computed(() => !loading.value && data.value && data.value.total_requests === 0);

function ms(v) {
  return v === null || v === undefined ? 'N/A' : `${Math.round(v)}ms`;
}
function pct(v) {
  return v === null || v === undefined ? 'N/A' : `${(v * 100).toFixed(1)}%`;
}
function num(v, d = 1) {
  return v === null || v === undefined ? 'N/A' : Number(v).toFixed(d);
}

const p95Slow = computed(() => {
  const v = data.value?.latency_ms?.p95;
  return typeof v === 'number' && v > 800;
});

const statusBars = computed(() => {
  const s = data.value?.status;
  const total = data.value?.total_requests || 0;
  if (!s || !total) return [];
  return [
    { k: 'ok', label: '正常', n: s.ok, p: (s.ok / total) * 100, color: '#5fb98a' },
    { k: 'empty', label: '零召回', n: s.empty, p: (s.empty / total) * 100, color: '#d9b45f' },
    { k: 'degraded', label: '失败', n: s.degraded, p: (s.degraded / total) * 100, color: '#d0666e' },
  ];
});

const latencyRows = computed(() => {
  const l = data.value?.latency_ms;
  if (!l) return [];
  const max = l.max || 1;
  return [
    { k: 'P50', d: '一半请求比它快', v: l.p50 },
    { k: 'P95', d: '运维阈值 800ms', v: l.p95 },
    { k: 'P99', d: '长尾', v: l.p99 },
    { k: 'MAX', d: '最慢的一次', v: l.max },
  ].map((r) => ({ ...r, p: r.v ? Math.max(2, (r.v / max) * 100) : 0 }));
});
</script>

<template>
  <div class="product-page--narrow">
    <header class="product-header">
      <div>
        <h1 class="product-title">运维监控</h1>
        <p class="product-subtitle">检索层和工具调用快不快、稳不稳、知识库够不够 —— 数据来自 df_trace。</p>
      </div>
      <div class="ops-range">
        <button
          v-for="o in HOUR_OPTIONS"
          :key="o.value"
          class="ops-pill"
          :class="{ on: o.value === hours }"
          :disabled="loading"
          @click="pick(o.value)"
        >
          {{ o.label }}
        </button>
      </div>
    </header>

    <p v-if="error" class="ops-err">{{ error }}</p>

    <div v-if="loading" class="kpi-grid">
      <div v-for="i in 4" :key="i" class="sk" style="height: 104px; border-radius: var(--r-lg)"></div>
    </div>

    <template v-else-if="data">
      <div v-if="empty" class="df-empty">
        <b>最近 {{ data.window_hours }} 小时没有检索请求</b>
        <span>换个更长的时间窗口，或者先去「对话」问几句。</span>
      </div>

      <template v-else>
        <div class="kpi-grid">
          <div class="kpi">
            <span class="kpi-badge lilac"><Icon name="insight" :size="14" /></span>
            <b>{{ data.total_requests }}<i>次</i></b>
            <span class="kpi-k">检索请求</span>
          </div>
          <div class="kpi" :class="{ warn: p95Slow }">
            <span class="kpi-badge" :class="p95Slow ? 'rose' : 'mint'"><Icon name="clock" :size="14" /></span>
            <b>{{ ms(data.latency_ms.p95) }}</b>
            <span class="kpi-k">P95 延迟{{ p95Slow ? ' · 超过 800ms' : '' }}</span>
          </div>
          <div class="kpi">
            <span class="kpi-badge peach"><Icon name="x" :size="14" /></span>
            <b>{{ pct(data.rates.degraded) }}</b>
            <span class="kpi-k">失败率</span>
          </div>
          <div class="kpi">
            <span class="kpi-badge sky"><Icon name="search" :size="14" /></span>
            <b>{{ pct(data.rates.zero_recall) }}</b>
            <span class="kpi-k">零召回率</span>
          </div>
        </div>

        <section class="product-panel">
          <div class="panel-head"><h2>延迟分位数</h2><span>平均值会被偶发的慢请求带偏，所以只看分位</span></div>
          <div v-for="r in latencyRows" :key="r.k" class="bar-row">
            <span class="bar-lab"><b>{{ r.k }}</b><i>{{ r.d }}</i></span>
            <span class="bar-track"><em :style="{ width: r.p + '%' }"></em></span>
            <span class="bar-val">{{ ms(r.v) }}</span>
          </div>
        </section>

        <section class="product-panel">
          <div class="panel-head"><h2>检索状态分布</h2><span>零召回不是故障，是知识库缺内容</span></div>
          <div v-for="b in statusBars" :key="b.k" class="bar-row">
            <span class="bar-lab"><b>{{ b.label }}</b><i>{{ b.k }}</i></span>
            <span class="bar-track"><em :style="{ width: b.p + '%', background: b.color }"></em></span>
            <span class="bar-val">{{ b.n }} 次 · {{ b.p.toFixed(1) }}%</span>
          </div>
        </section>

        <section class="product-panel">
          <div class="panel-head"><h2>上下文规模</h2><span>按节回填的开关直接影响这两个数</span></div>
          <div class="bar-row">
            <span class="bar-lab"><b>平均给模型几条</b></span>
            <span class="bar-track"><em :style="{ width: '100%' }"></em></span>
            <span class="bar-val">{{ num(data.context.avg_chunks, 2) }} 条</span>
          </div>
          <div class="bar-row">
            <span class="bar-lab"><b>其中回填补的</b></span>
            <span class="bar-track"><em :style="{ width: '100%', background: '#8f7fd0' }"></em></span>
            <span class="bar-val">{{ num(data.context.avg_backfilled, 2) }} 条</span>
          </div>
          <div class="bar-row">
            <span class="bar-lab"><b>回填生效率</b></span>
            <span class="bar-track"><em :style="{ width: '100%', background: '#5fa8c8' }"></em></span>
            <span class="bar-val">{{ pct(data.context.backfill_rate) }}</span>
          </div>
        </section>

        <section class="product-panel">
          <div class="panel-head"><h2>系统提示</h2><span>空 = 一切正常</span></div>
          <ul v-if="data.health && data.health.length" class="ops-notes">
            <li v-for="(n, i) in data.health" :key="i">{{ n }}</li>
          </ul>
          <p v-else class="ops-ok">一切正常，没有需要处理的项。</p>
        </section>
      </template>

      <!-- 工具调用（2026-11-30）：和检索分开算；denied 是用户取消，不是失败 -->
      <section v-if="toolData" class="product-panel tool-panel">
        <div class="panel-head">
          <h2>工具调用</h2>
          <span>df_trace kind='tool' · 模型自己决定调几次</span>
        </div>

        <template v-if="toolData.total_calls === 0">
          <p class="ops-ok">最近 {{ toolData.window_hours }} 小时没有工具调用。</p>
        </template>

        <template v-else>
          <div class="tool-stats">
            <span><b>{{ toolData.total_calls }}</b> 次调用</span>
            <span><b>{{ ms(toolData.latency_ms.p95) }}</b> P95</span>
            <span><b>{{ pct(toolData.rates.degraded) }}</b> 失败</span>
            <span><b>{{ pct(toolData.rates.denied) }}</b> 用户取消</span>
            <span><b>{{ num(toolData.result_chars.avg, 0) }}</b> 平均返回字数</span>
          </div>

          <div class="tool-table">
            <div class="tt-row tt-hd">
              <span>工具</span><span>次数</span><span>成功</span><span>失败</span>
              <span>取消</span><span>P95</span><span>平均返回</span>
            </div>
            <div v-for="t in toolData.by_tool" :key="t.tool" class="tt-row">
              <span class="tt-name">{{ t.tool }}</span>
              <span>{{ t.total }}</span>
              <span>{{ pct(t.total ? t.ok / t.total : 0) }}</span>
              <span :class="{ 'tt-bad': t.degraded }">{{ t.degraded }}</span>
              <span>{{ t.denied }}</span>
              <span>{{ ms(t.p95) }}</span>
              <span>{{ num(t.avg_result_chars, 0) }}</span>
            </div>
          </div>

          <ul v-if="toolData.health && toolData.health.length" class="ops-notes tool-notes">
            <li v-for="(n, i) in toolData.health" :key="i">{{ n }}</li>
          </ul>
          <p v-else class="ops-ok">工具调用正常，没有需要处理的项。</p>
        </template>
      </section>
    </template>
  </div>
</template>

<style scoped>
.ops-range { display: inline-flex; gap: 6px; }
.ops-pill {
  height: 30px; padding: 0 14px; border-radius: 999px;
  border: 1px solid var(--glass-line); background: rgba(255, 255, 255, 0.6);
  color: var(--ink-2); font-size: 12.5px; cursor: pointer; transition: 160ms;
}
.ops-pill:hover { background: #fff; color: var(--ink); }
.ops-pill.on { background: var(--accent-solid); border-color: transparent; color: var(--ink-invert); }
.ops-err { font-size: 12.5px; color: var(--danger); margin: 0 0 12px; }

.kpi-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin-bottom: 14px; }
.kpi {
  display: flex; flex-direction: column; gap: 8px;
  padding: 16px 18px; border-radius: var(--r-lg);
  background: rgba(255, 255, 255, 0.55); border: 1px solid var(--glass-border);
}
html[data-scene="dark"] .kpi { background: rgba(255, 255, 255, 0.05); }
.kpi.warn { border-color: rgba(208, 102, 110, 0.4); }
.kpi-badge { width: 28px; height: 28px; border-radius: 9px; display: inline-flex; align-items: center; justify-content: center; color: var(--ink); }
.kpi-badge.mint { background: var(--mint); }
.kpi-badge.peach { background: var(--peach); }
.kpi-badge.lilac { background: var(--lilac); }
.kpi-badge.sky { background: var(--sky); }
.kpi-badge.rose { background: var(--rose); }
.kpi b { font-size: 24px; font-weight: 600; letter-spacing: -0.02em; line-height: 1.1; }
.kpi b i { font-style: normal; font-size: 12px; color: var(--ink-3); margin-left: 3px; font-weight: 500; }
.kpi-k { font-size: 11.5px; color: var(--ink-3); }

.bar-row { display: flex; align-items: center; gap: 12px; padding: 7px 0; font-size: 12.5px; }
.bar-lab { width: 210px; flex: none; display: flex; align-items: baseline; gap: 8px; }
.bar-lab b { font-weight: 550; color: var(--ink); }
.bar-lab i { font-style: normal; font-size: 10.5px; color: var(--ink-3); }
.bar-track { flex: 1; height: 9px; border-radius: 999px; background: rgba(20, 22, 26, 0.06); overflow: hidden; }
html[data-scene="dark"] .bar-track { background: rgba(255, 255, 255, 0.08); }
.bar-track em {
  display: block; height: 100%; border-radius: 999px;
  background: linear-gradient(90deg, #9dcfb4, #4fa87c);
}
.bar-val { width: 128px; flex: none; text-align: right; color: var(--ink-3); font-variant-numeric: tabular-nums; }

.ops-notes { margin: 0; padding-left: 18px; font-size: 12.5px; color: var(--ink-2); line-height: 1.9; }
.ops-ok { font-size: 12.5px; color: var(--ink-3); }

/* 工具调用（2026-11-30） */
.tool-panel { margin-top: 14px; }
.tool-stats { display: flex; flex-wrap: wrap; gap: 18px; padding: 2px 0 10px; font-size: 12px; color: var(--ink-3); }
.tool-stats b { color: var(--ink); font-size: 15px; margin-right: 4px; font-variant-numeric: tabular-nums; }
.tool-table { overflow-x: auto; }
.tt-row {
  display: grid;
  grid-template-columns: 1.6fr .55fr .65fr .55fr .55fr .75fr .9fr;
  gap: 8px; min-width: 620px; align-items: center;
  padding: 7px 0; border-bottom: 1px solid var(--glass-line);
  font-size: 12px;
}
.tt-hd { color: var(--ink-3); font-size: 10.5px; letter-spacing: .04em; }
.tt-row span:nth-child(n+2) { text-align: right; font-variant-numeric: tabular-nums; }
.tt-name { font-weight: 550; color: var(--ink); }
.tt-bad { color: var(--danger); }
.tool-notes { margin-top: 10px; }

@media (max-width: 900px) {
  .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .bar-lab { width: 120px; }
  .bar-val { width: 96px; }
}
</style>