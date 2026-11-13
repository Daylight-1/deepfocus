<script setup>
import { computed, ref } from 'vue';

// 任务数据：接后端后来自 GET /plans/current
const tasks = ref([
  { t: '补完子图持久化策略那节笔记', src: '来自 11-02 的学习记录', mn: 45, done: true },
  { t: '跑通 Per-invocation / Per-thread 对比', src: '来自薄弱点：检查点隔离', mn: 60, done: true },
  { t: '做 5 道检查点相关的题', src: '来自错题本（9 道）', mn: 30, done: false },
  { t: '整理子图命名空间那段的例子', src: 'AI 建议', mn: 40, done: false },
  { t: '复盘本周：写 200 字总结', src: '每周固定', mn: 20, done: false },
]);

const doneCount = computed(() => tasks.value.filter((t) => t.done).length);
const pct = computed(() => Math.round((doneCount.value / tasks.value.length) * 100));
const doingCount = computed(() => tasks.value.length - doneCount.value);

const weakPoints = ['检查点隔离', '中断恢复', 'Send 扇出', '超步三阶段'];

function toggle(i) {
  tasks.value[i].done = !tasks.value[i].done;
}
</script>

<template>
  <div class="product-page--narrow" style="margin: 0 auto">
    <header class="product-header">
      <div>
        <div class="product-eyebrow">Plan</div>
        <h1 class="product-title">本周任务</h1>
        <p class="product-subtitle">AI 按你的进度拆的任务，完成情况会回流到下周计划。</p>
      </div>
      <button class="btn-ghost">让 AI 重排</button>
    </header>

    <div class="plan-wrap">
      <div>
        <div>
          <div
            v-for="(x, i) in tasks"
            :key="i"
            class="task"
            :class="{ done: x.done }"
            @click="toggle(i)"
          >
            <span class="bx">✓</span>
            <span class="info">
              <span class="tx">{{ x.t }}</span>
              <span class="src">{{ x.src }}</span>
            </span>
            <span class="mn">{{ x.mn }}′</span>
          </div>
        </div>
      </div>

      <div>
        <div class="prog-box">
          <div class="top"><b>{{ pct }}%</b><span>本周进度</span></div>
          <div class="prog-track"><em :style="{ width: pct + '%' }"></em></div>
          <div class="prog-list">
            <div class="r"><span>已完成</span><b>{{ doneCount }}</b></div>
            <div class="r"><span>进行中</span><b>{{ doingCount }}</b></div>
            <div class="r"><span>本周投入</span><b>6.8 h</b></div>
          </div>
        </div>

        <div class="product-panel" style="margin-top: 0.75rem">
          <div class="panel-head"><h2>薄弱点</h2><span>来自错题</span></div>
          <div style="display: flex; flex-wrap: wrap; gap: 0.35rem">
            <span v-for="(w, i) in weakPoints" :key="w" class="chip" :class="{ on: i === 3 }">{{ w }}</span>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
