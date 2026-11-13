<script setup>
/* 今日页：计时器 + 指标条 + 学习轨迹
 * 计时逻辑沿用 legacy：点开始 → 长按 1.4 秒结束（松手取消）→ 满 30 分钟才计入
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue';
import { app } from '../store/app';

const MIN_SAVE = 30 * 60; // 满 30 分钟才计入

const sec = ref(0);
const running = ref(false);
const holding = ref(false);
const todayMin = ref(0);
const justStopped = ref(false);

const toastText = ref('');
let toastTimer = null;
let tickId = null;
let holdTimer = null;
let wakeLock = null;

function toast(text) {
  toastText.value = text;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (toastText.value = ''), 2200);
}

const clock = computed(() => {
  const s = sec.value;
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const ss = s % 60;
  const pad = (n) => String(n).padStart(2, '0');
  return h > 0 ? `${pad(h)}:${pad(m)}:${pad(ss)}` : `${pad(m)}:${pad(ss)}`;
});

const hint = computed(() => {
  if (holding.value) return '松手取消 · 按满停止';
  if (running.value) {
    const left = Math.max(0, MIN_SAVE - sec.value);
    return left > 0
      ? `还差 ${Math.ceil(left / 60)} 分钟计入统计`
      : `已达 ${Math.floor(sec.value / 60)} 分钟 · 长按结束`;
  }
  return todayMin.value > 0 ? `今天已计入 ${todayMin.value} 分钟` : '点开始，专注满 30 分钟才计入';
});

const todayLabel = computed(() => {
  const d = new Date();
  return `Today · ${d.getMonth() + 1} 月 ${d.getDate()} 日`;
});

async function acquireWake() {
  try {
    if ('wakeLock' in navigator) wakeLock = await navigator.wakeLock.request('screen');
  } catch (e) {}
}

function releaseWake() {
  try { wakeLock && wakeLock.release(); } catch (e) {}
  wakeLock = null;
}

function startFocus() {
  running.value = true;
  sec.value = 0;
  acquireWake();
  clearInterval(tickId);
  tickId = setInterval(() => { sec.value++; }, 1000);
}

function stopFocus(cancelled) {
  justStopped.value = true;
  setTimeout(() => (justStopped.value = false), 350);
  running.value = false;
  clearInterval(tickId);
  tickId = null;
  releaseWake();

  const mins = Math.floor(sec.value / 60);
  if (cancelled) {
    toast(`已取消 · ${clock.value} 不计入`);
  } else if (sec.value >= MIN_SAVE) {
    todayMin.value += mins;
    toast(`计入 ${mins} 分钟 · ${app.openSpace}`);
    // TODO 接后端：POST /api/v1/checkins {date, subject, duration_minutes}
  } else {
    toast(`不足 30 分钟（${mins} 分钟）· 不计入`);
  }
  sec.value = 0;
}

function onBtnClick() {
  if (justStopped.value) return;
  if (!running.value) startFocus();
}

function onDown() {
  if (!running.value || holding.value) return;
  holding.value = true;
  holdTimer = setTimeout(() => {
    holdTimer = null;
    holding.value = false;
    stopFocus(false);
  }, 1400);
}

function onUp() {
  if (!holding.value) return;
  holding.value = false;
  if (holdTimer) {
    clearTimeout(holdTimer);
    holdTimer = null;
    toast('按住 1.4 秒才会结束 · 刚才松手了');
  }
}

/* 学习轨迹：52 周 × 7 天（当前是装饰数据，接 /checkins 后换成真实记录） */
const heat = ref([]);
function buildHeat() {
  const cols = [];
  for (let c = 0; c < 52; c++) {
    const rows = [];
    for (let r = 0; r < 7; r++) {
      const v = Math.random();
      let lv = '';
      if (c > 49 && r > 4) lv = '';
      else if (v > 0.86) lv = 'l4';
      else if (v > 0.66) lv = 'l3';
      else if (v > 0.44) lv = 'l2';
      else if (v > 0.22) lv = 'l1';
      rows.push(lv);
    }
    cols.push(rows);
  }
  heat.value = cols;
}

function onVisibility() {
  if (document.visibilityState === 'visible' && running.value) acquireWake();
}

onMounted(() => {
  buildHeat();
  document.addEventListener('visibilitychange', onVisibility);
});

onBeforeUnmount(() => {
  clearInterval(tickId);
  clearTimeout(holdTimer);
  clearTimeout(toastTimer);
  releaseWake();
  document.removeEventListener('visibilitychange', onVisibility);
});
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
      <div class="big" :class="{ running }">{{ clock }}</div>
      <div class="unit" :class="{ warn: !running && sec > 0 && sec < MIN_SAVE }">{{ hint }}</div>

      <button class="pick">
        <span>{{ app.openSpace }}</span>
        <span class="ar">▾</span>
      </button>

      <div style="display: flex; justify-content: center; margin-top: 1.6rem">
        <button
          class="btn-sticker"
          :class="{ running, holding }"
          style="min-width: 170px"
          @click="onBtnClick"
          @mousedown="onDown"
          @mouseup="onUp"
          @mouseleave="onUp"
          @touchstart.passive="onDown"
          @touchend="onUp"
          @touchcancel="onUp"
        >
          <span class="hold-fill"></span>
          <span>{{ running ? '长按结束' : '开始专注' }}</span>
        </button>
      </div>
    </div>

    <div class="metric-strip">
      <div class="metric hi">
        <div class="v">{{ todayMin }}<small>分</small></div>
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
      <div class="heat">
        <div v-for="(col, ci) in heat" :key="ci" class="hcol">
          <div v-for="(lv, ri) in col" :key="ri" class="hc" :class="lv"></div>
        </div>
      </div>
    </div>

    <!-- 轻提示 -->
    <transition name="fade">
      <div v-if="toastText" class="df-toast">{{ toastText }}</div>
    </transition>
  </div>
</template>

<style scoped>
.df-toast {
  position: fixed;
  left: 50%;
  bottom: 88px;
  transform: translateX(-50%);
  padding: 0.55rem 1.1rem;
  border-radius: 999px;
  background: rgba(16, 32, 24, 0.88);
  color: #fff;
  font-size: 0.85rem;
  z-index: 90;
  pointer-events: none;
}
.fade-enter-active,
.fade-leave-active {
  transition: opacity 0.2s ease;
}
.fade-enter-from,
.fade-leave-to {
  opacity: 0;
}
</style>
