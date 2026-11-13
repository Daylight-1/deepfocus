<script setup>
// 今日页：这一步只搭骨架，样式沿用 legacy 的类名
// 计时器（长按结束 / wakeLock）在下一步迁移
import { ref, computed } from 'vue';
import { app, selectSpace } from '../store/app';

const todayLabel = computed(() => {
  const d = new Date();
  return `Today · ${d.getMonth() + 1} 月 ${d.getDate()} 日`;
});

const picked = ref(app.openSpace);
</script>

<template>
  <div class="product-page--narrow" style="margin: 0 auto">
    <header class="product-header">
      <div>
        <div class="product-eyebrow">{{ todayLabel }}</div>
        <h1 class="product-title">今天学了多久？</h1>
        <p class="product-subtitle">记下来，轨迹会自己长出来。</p>
      </div>
    </header>

    <div class="today-hero">
      <div class="big">00:00</div>
      <div class="unit">点开始，专注满 30 分钟才计入</div>

      <button class="pick">
        <span>{{ picked }}</span>
        <span class="ar">▾</span>
      </button>

      <div style="display: flex; justify-content: center; margin-top: 1.6rem">
        <button class="btn-sticker" style="min-width: 170px">
          <span class="hold-fill"></span><span>开始专注</span>
        </button>
      </div>
    </div>

    <div class="metric-strip">
      <div class="metric hi">
        <div class="v">0<small>分</small></div>
        <div class="k">今天</div>
      </div>
      <div class="metric">
        <div class="v">0<small>天</small></div>
        <div class="k">连续打卡</div>
      </div>
      <div class="metric">
        <div class="v">0<small>%</small></div>
        <div class="k">任务进度</div>
      </div>
    </div>

    <div class="product-panel">
      <div class="panel-head">
        <h2>学习轨迹</h2>
        <span>近 52 周</span>
      </div>
      <div class="heat"></div>
    </div>
  </div>
</template>
