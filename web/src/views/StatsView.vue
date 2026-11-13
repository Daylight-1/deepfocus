<script setup>
import { computed } from 'vue';

// 统计页：接 /checkins?days=14 后换成真实数据
const daily = [60, 0, 120, 45, 90, 0, 90, 30, 150, 0, 75, 110, 45, 90];
const maxVal = computed(() => Math.max(...daily, 60));

const bars = computed(() => {
  const today = new Date();
  return daily.map((v, i) => {
    const h = v === 0 ? 4 : Math.max(6, Math.round((v / maxVal.value) * 104));
    const d = new Date(today);
    d.setDate(d.getDate() - (daily.length - 1 - i));
    return {
      v,
      h,
      day: d.getDate(),
      cls: v === 0 ? 'z' : i === daily.length - 1 ? 't' : '',
    };
  });
});

const subjects = [
  { n: 'LangGraph', v: 14.2 },
  { n: 'MySQL', v: 9.6 },
  { n: 'FastAPI', v: 6.4 },
  { n: '项目实战', v: 5.8 },
  { n: '复盘', v: 2.4 },
];
const subjectTotal = subjects.reduce((a, b) => a + b.v, 0);
const subjectRows = computed(() =>
  subjects.map((s) => ({ ...s, p: Math.round((s.v / subjectTotal) * 100) }))
);

const mastery = [
  { n: '超步三阶段', v: 92 },
  { n: 'reducer 合并', v: 85 },
  { n: '条件边与路由', v: 78 },
  { n: '中断与恢复', v: 64 },
  { n: '检查点隔离', v: 48 },
  { n: 'Send 扇出', v: 41 },
];
function masteryColor(v) {
  return v >= 80 ? '#8fd8a4' : v >= 60 ? '#e0c070' : '#f08c8c';
}
</script>

<template>
  <div class="product-page--narrow" style="margin: 0 auto">
    <header class="product-header">
      <div>
        <div class="product-eyebrow">Insights</div>
        <h1 class="product-title">学习统计</h1>
        <p class="product-subtitle">近 14 天的节奏、科目分布与知识点掌握。</p>
      </div>
    </header>

    <div class="metric-strip">
      <div class="metric">
        <div class="v">38.4<small>h</small></div>
        <div class="k">累计学习</div>
      </div>
      <div class="metric">
        <div class="v">47<small>题</small></div>
        <div class="k">出题数</div>
      </div>
      <div class="metric hi">
        <div class="v">81<small>%</small></div>
        <div class="k">正确率</div>
      </div>
    </div>

    <div class="product-panel">
      <div class="panel-head"><h2>近 14 天</h2><span>分钟</span></div>
      <div class="chart">
        <div v-for="(b, i) in bars" :key="i" class="bar" :class="b.cls">
          <div class="v">{{ b.v || '' }}</div>
          <div class="c" :style="{ height: b.h + 'px' }"></div>
          <div class="d">{{ b.day }}</div>
        </div>
      </div>
    </div>

    <div class="product-panel">
      <div class="panel-head"><h2>科目分布</h2><span>本周</span></div>
      <div>
        <div v-for="s in subjectRows" :key="s.n" class="hb">
          <div class="lb"><span>{{ s.n }}</span><i>{{ s.v }}h · {{ s.p }}%</i></div>
          <div class="tr"><em :style="{ width: s.p + '%' }"></em></div>
        </div>
      </div>
    </div>

    <div class="product-panel">
      <div class="panel-head"><h2>知识点掌握</h2><span>按答题记录估算</span></div>
      <div>
        <div v-for="k in mastery" :key="k.n" class="hb">
          <div class="lb"><span>{{ k.n }}</span><i>{{ k.v }}%</i></div>
          <div class="tr">
            <em :style="{ width: k.v + '%', background: masteryColor(k.v) }"></em>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
