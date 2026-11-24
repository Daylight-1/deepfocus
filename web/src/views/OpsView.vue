<script setup>
/* 运维监控页：把 /admin/metrics 的聚合指标摊开给人看。
 *
 * 为什么要有这页：
 *   原始日志（df_trace 656 条）只能一条条翻，「系统现在快不快、稳不稳」看不出来。
 *   这页把日志变成 P95、失败率、零召回率——改代码之前先知道现状。
 *
 * 三个显示纪律（和脚版本一致）：
 *   1. 分位数优先，不显示平均值（平均值会被长尾骗）
 *   2. N/A 就是 N/A，不显示 0（没有请求 ≠ 耗时 0ms）
 *   3. empty（知识库缺内容）和 degraded（真故障）必须分开说
 */
import { computed, onMounted, ref } from 'vue';
import { adminApi } from '../api';
import { ApiError } from '../api/http';

const HOUR_OPTIONS = [
  { label: '1 小时', value: 1 },
  { label: '24 小时', value: 24 },
  { label: '7 天', value: 168 },
];

const hours = ref(24);
const data = ref(null);
const loading = ref(false);
const error = ref('');

async function load() {
  loading.value = true;
  error.value = '';
  try {
    data.value = await adminApi.metrics(hours.value);
  } catch (e) {
    // 422 是参数被后端拦了（hours 超范围），单独说清楚，别只显示"请求失败"
    error.value = e instanceof ApiError ? `${e.code}：${e.message}` : String(e);
    data.value = null;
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

/* ---- 显示辅助 ---- */
const empty = computed(() => !loading.value && data.value && data.value.total_requests === 0);

function ms(v) {
  // None 显示 N/A —— 显示 0ms 会让人以为"快到不花时间"
  return v === null || v === undefined ? 'N/A' : `${Math.round(v)}ms`;
}

function pct(v) {
  return v === null || v === undefined ? 'N/A' : `${(v * 100).toFixed(1)}%`;
}

function num(v, d = 1) {
  return v === null || v === undefined ? 'N/A' : Number(v).toFixed(d);
}

/* P95 超过 800ms 标红：这是运维该动手看的门槛，不是随便定的 */
const p95Slow = computed(() => {
  const v = data.value?.latency_ms?.p95;
  return typeof v === 'number' && v > 800;
});

/* 三态占比条：ok / empty / degraded 各占多少 */
const statusBars = computed(() => {
  const s = data.value?.status;
  const total = data.value?.total_requests || 0;
  if (!s || !total) return [];
  return [
    { k: 'ok', label: '正常', n: s.ok, p: (s.ok / total) * 100, color: '#8fd8a4' },
    { k: 'empty', label: '零召回', n: s.empty, p: (s.empty / total) * 100, color: '#e0c070' },
    { k: 'degraded', label: '失败', n: s.degraded, p: (s.degraded / total) * 100, color: '#f08c8c' },
  ];
});

/* 延迟四档：条形长度按最大值归一，能一眼看出长尾 */
const latencyRows = computed(() => {
  const l = data.value?.latency_ms;
  if (!l) return [];
  const max = l.max || 1;
  return [
    { k: 'P50（一半请求比它快）', v: l.p50 },
    { k: 'P95（95% 的请求比它快）', v: l.p95 },
    { k: 'P99', v: l.p99 },
    { k: '最慢的一次', v: l.max },
  ].map((r) => ({ ...r, p: r.v ? Math.max(2, (r.v / max) * 100) : 0 }));
});
</script>

<template>
  <div class="product-page--narrow" style="margin: 0 auto">
    <header class="product-header">
      <div>
        <h1 class="product-title">运维监控</h1>
        <p class="product-subtitle">检索层快不快、稳不稳、知识库够不够。数据来自 df_trace。</p>
      </div>
      <div class="ops-range">
        <button
          v-for="o in HOUR_OPTIONS"
          :key="o.value"
          class="ops-range__btn"
          :class="{ on: o.value === hours }"
          :disabled="loading"
          @click="pick(o.value)"
        >
          {{ o.label }}
        </button>
      </div>
    </header>

    <p v-if="loading" class="ops-tip">加载中…</p>
    <p v-else-if="error" class="ops-tip ops-tip--bad">{{ error }}</p>

    <template v-else-if="data">
      <p v-if="empty" class="ops-tip">
        最近 {{ data.window_hours }} 小时没有检索请求。换个更长的时间窗口，或者先去对话页问几句。
      </p>

      <template v-else>
        <div class="metric-strip">
          <div class="metric">
            <div class="v">{{ data.total_requests }}<small>次</small></div>
            <div class="k">检索请求</div>
          </div>
          <div class="metric" :class="{ hi: !p95Slow }">
            <div class="v" :style="p95Slow ? { color: '#f08c8c' } : null">{{ ms(data.latency_ms.p95) }}</div>
            <div class="k">P95 延迟</div>
          </div>
          <div class="metric">
            <div class="v">{{ pct(data.rates.degraded) }}</div>
            <div class="k">失败率</div>
          </div>
          <div class="metric">
            <div class="v">{{ pct(data.rates.zero_recall) }}</div>
            <div class="k">零召回率</div>
          </div>
        </div>

        <!-- 延迟：看长尾，不看平均 -->
        <div class="product-panel">
          <div class="panel-head">
            <h2>延迟分位数</h2>
            <span>为什么看分位数：平均值会被偶发的慢请求拉高</span>
          </div>
          <div v-for="r in latencyRows" :key="r.k" class="hb">
            <div class="lb"><span>{{ r.k }}</span><i>{{ ms(r.v) }}</i></div>
            <div class="tr"><em :style="{ width: r.p + '%' }"></em></div>
          </div>
        </div>

        <!-- 三态：ok / empty / degraded 必须分开 -->
        <div class="product-panel">
          <div class="panel-head">
            <h2>检索状态分布</h2>
            <span>「零召回」不是故障，是知识库缺内容</span>
          </div>
          <div v-for="b in statusBars" :key="b.k" class="hb">
            <div class="lb">
              <span>{{ b.label }}（{{ b.k }}）</span>
              <i>{{ b.n }} 次 · {{ b.p.toFixed(1) }}%</i>
            </div>
            <div class="tr"><em :style="{ width: b.p + '%', background: b.color }"></em></div>
          </div>
        </div>

        <!-- 上下文：回填有没有生效 -->
        <div class="product-panel">
          <div class="panel-head">
            <h2>上下文规模</h2>
            <span>按节回填的开关状态直接影响这两个数</span>
          </div>
          <div class="hb">
            <div class="lb"><span>平均给模型几条</span><i>{{ num(data.context.avg_chunks, 2) }} 条</i></div>
          </div>
          <div class="hb">
            <div class="lb"><span>其中回填补的</span><i>{{ num(data.context.avg_backfilled, 2) }} 条</i></div>
          </div>
          <div class="hb">
            <div class="lb"><span>回填生效率</span><i>{{ pct(data.context.backfill_rate) }}</i></div>
          </div>
        </div>

        <!-- 结论区：这才是值班的人要看的 -->
        <div class="product-panel">
          <div class="panel-head">
            <h2>系统提示</h2>
            <span>空 = 一切正常</span>
          </div>
          <ul v-if="data.health && data.health.length" class="ops-notes">
            <li v-for="(n, i) in data.health" :key="i">{{ n }}</li>
          </ul>
          <p v-else class="ops-ok">一切正常，没有需要处理的项。</p>
        </div>
      </template>
    </template>
  </div>
</template>

<style scoped>
/* metric-strip 全局是 3 列；这页要 4 个指标（请求/延迟/失败/零召回），
 * 直接改成 4 列，否则第 4 个会掉到第二行、和第一行的分割线错位。
 * 窄屏（<680px）退回 2 列，避免数字被挤成换行。 */
:deep(.metric-strip) {
  grid-template-columns: repeat(4, minmax(0, 1fr));
}
@media (max-width: 680px) {
  :deep(.metric-strip) {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

.ops-range {
  display: flex;
  gap: 0.35rem;
}
.ops-range__btn {
  padding: 0.32rem 0.7rem;
  border-radius: 999px;
  border: 1px solid rgba(16, 28, 22, 0.16);
  background: transparent;
  font-size: 0.76rem;
  color: rgba(16, 28, 22, 0.62);
  cursor: pointer;
}
.ops-range__btn.on {
  background: rgba(16, 28, 22, 0.08);
  color: #101c16;
  font-weight: 600;
}
.ops-range__btn:disabled {
  opacity: 0.5;
  cursor: default;
}
.ops-tip {
  padding: 0.9rem 0;
  font-size: 0.84rem;
  color: rgba(16, 28, 22, 0.55);
}
.ops-tip--bad {
  color: #c05a5a;
}
.ops-notes {
  margin: 0;
  padding-left: 1.1rem;
  font-size: 0.82rem;
  line-height: 1.9;
  color: #8a6320;
}
.ops-ok {
  margin: 0;
  font-size: 0.82rem;
  color: #3f7a55;
}
</style>