<script setup>
/* 今日页（2026-11-26 v2 打磨）
 * 计时逻辑沿用：点开始 → 长按 1.4 秒结束（松手取消）→ 满 30 分钟才计入。
 * 视觉：一张大玻璃计时卡 + 三张指标卡 + 一张热力图卡；空间由面包屑决定，页内不再重复选。
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue';
import { addCheckin, app, loadCheckins, loadSpaces, spaceName } from '../store/app';
import Icon from '../components/Icon.vue';

const MIN_SAVE = 30 * 60; // 满 30 分钟才计入

const sec = ref(0);
const running = ref(false);
const todayMin = ref(0);
const justStopped = ref(false);

const toastText = ref('');
let toastTimer = null;
let tickId = null;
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
  if (running.value) {
    const left = Math.max(0, MIN_SAVE - sec.value);
    return left > 0
      ? `还差 ${Math.ceil(left / 60)} 分钟才计入`
      : `已达 ${Math.floor(sec.value / 60)} 分钟 · 可以结束了`;
  }
  return todayMin.value > 0 ? `今天已计入 ${todayMin.value} 分钟` : '点开始，专注满 30 分钟才计入';
});

async function acquireWake() {
  try {
    if ('wakeLock' in navigator) wakeLock = await navigator.wakeLock.request('screen');
  } catch (e) {}
}

function releaseWake() {
  try {
    wakeLock && wakeLock.release();
  } catch (e) {}
  wakeLock = null;
}

function startFocus() {
  if (running.value) return;          // 防双击重复开
  running.value = true;
  sec.value = 0;
  acquireWake();
  clearInterval(tickId);
  tickId = setInterval(() => {
    sec.value++;
  }, 1000);
}

/* 结束：save=true → 满 30 分钟才记录；save=false → 直接丢弃（取消） */
function stopFocus(save) {
  if (!running.value) return;         // 已经停了，别重复结算
  running.value = false;
  clearInterval(tickId);
  tickId = null;
  releaseWake();

  const mins = Math.floor(sec.value / 60);
  if (save && sec.value >= MIN_SAVE) {
    todayMin.value += mins;
    const subject = spaceName(app.openSpaceId) || '未分类';
    toast(`计入 ${mins} 分钟 · ${subject}`);
    addCheckin({ subject, durationMinutes: mins });
  } else if (save) {
    toast(`不足 30 分钟（${mins} 分钟）· 未计入`);
  } else {
    toast(`已取消 · ${clock.value} 不计入`);
  }
  sec.value = 0;
}

/* 学习轨迹：用 /checkins?days=364 的 by_date 生成 52 周 × 7 天 */
const heat = ref([]);

function levelOf(min) {
  if (!min) return '';
  if (min >= 120) return 'l4';
  if (min >= 60) return 'l3';
  if (min >= 30) return 'l2';
  return 'l1';
}

function buildHeat() {
  const days = app.checkinByDate || [];
  if (!days.length) {
    heat.value = [];
    return;
  }
  const cols = [];
  let col = new Array(new Date(days[0].date).getDay()).fill(null);
  for (const d of days) {
    col.push(levelOf(d.minutes));
    if (col.length === 7) {
      cols.push(col);
      col = [];
    }
  }
  if (col.length) {
    while (col.length < 7) col.push(null);
    cols.push(col);
  }
  heat.value = cols;
}

const todayFromApi = computed(() => {
  const days = app.checkinByDate || [];
  return days.length ? days[days.length - 1].minutes : 0;
});

const streakDays = computed(() => (app.checkinSummary ? app.checkinSummary.streak : 0));
const totalHours = computed(() => {
  const s = app.checkinSummary || {};
  return Math.round(((s.total_minutes || 0) / 60) * 10) / 10;
});
const activeDays = computed(() => (app.checkinSummary ? app.checkinSummary.days_active : 0));

function onVisibility() {
  if (document.visibilityState === 'visible' && running.value) acquireWake();
}

onMounted(async () => {
  if (!app.spaces.length) await loadSpaces();
  await loadCheckins(364);
  todayMin.value = todayFromApi.value;
  buildHeat();
  document.addEventListener('visibilitychange', onVisibility);
});

onBeforeUnmount(() => {
  clearInterval(tickId);
  clearTimeout(toastTimer);
  releaseWake();
  document.removeEventListener('visibilitychange', onVisibility);
});
</script>

<template>
  <div class="product-page--narrow">
    <header class="product-header">
      <div>
        <h1 class="product-title">今天学了多久？</h1>
        <p class="product-subtitle">记下来，轨迹会自己长出来。当前空间：{{ spaceName(app.openSpaceId) }}</p>
      </div>
      <span class="today-date">{{ new Date().getMonth() + 1 }} 月 {{ new Date().getDate() }} 日</span>
    </header>

    <div class="today-grid">
      <!-- 计时卡 -->
      <section class="timer-card" :class="{ running }">
        <div class="timer-top">
          <span class="timer-kicker">{{ running ? '正在专注' : '准备开始' }}</span>
          <span class="timer-dot" :class="{ on: running }"></span>
        </div>

        <div class="timer-big" :class="{ running }">{{ clock }}</div>
        <div class="timer-hint" :class="{ warn: !running && sec > 0 && sec < MIN_SAVE }">{{ hint }}</div>

        <div class="timer-actions">
          <template v-if="!running">
            <button class="timer-btn" @click="startFocus">开始专注</button>
          </template>
          <template v-else>
            <button class="timer-btn stop" @click="stopFocus(true)">结束</button>
            <button class="timer-btn ghost" @click="stopFocus(false)">取消</button>
          </template>
        </div>
        <p class="timer-tip">满 30 分钟才计入；「取消」直接丢弃这一轮，不记任何时长。</p>
      </section>

      <!-- 指标 -->
      <aside class="side-col">
        <div class="stat-card">
          <span class="sc-badge mint"><Icon name="clock" :size="14" /></span>
          <b>{{ todayMin }}<i>分</i></b>
          <span class="sc-k">今天已计入</span>
        </div>
        <div class="stat-card">
          <span class="sc-badge peach"><Icon name="check" :size="14" /></span>
          <b>{{ streakDays }}<i>天</i></b>
          <span class="sc-k">连续打卡</span>
        </div>
        <div class="stat-card">
          <span class="sc-badge lilac"><Icon name="insight" :size="14" /></span>
          <b>{{ totalHours }}<i>h</i></b>
          <span class="sc-k">累计投入 · {{ activeDays }} 天有记录</span>
        </div>
      </aside>
    </div>

    <section class="product-panel heat-panel">
      <div class="panel-head">
        <h2>学习轨迹</h2>
        <span>近 52 周 · 当前空间</span>
      </div>
      <div class="heat">
        <div v-for="(col, ci) in heat" :key="ci" class="hcol">
          <div v-for="(lv, ri) in col" :key="ri" class="hc" :class="lv || ''"></div>
        </div>
        <p v-if="!heat.length" class="heat-empty">还没有打卡记录，完成一次 30 分钟的专注就会出现在这里。</p>
      </div>
    </section>

    <transition name="fade">
      <div v-if="toastText" class="df-toast">{{ toastText }}</div>
    </transition>
  </div>
</template>

<style scoped>
.today-date { font-size: 12px; color: var(--ink-3); }
.today-grid { display: grid; grid-template-columns: minmax(0, 1fr) 248px; gap: 16px; margin-bottom: 16px; }

.timer-card {
  position: relative;
  padding: 30px 28px 26px;
  border-radius: var(--r-xl);
  background: rgba(255, 255, 255, 0.62);
  border: 1px solid var(--glass-border);
  box-shadow: var(--shadow-soft);
  text-align: center;
  overflow: hidden;
}
html[data-scene="dark"] .timer-card { background: rgba(255, 255, 255, 0.06); }
.timer-card.running { box-shadow: var(--shadow-layer); }
.timer-top { display: flex; align-items: center; justify-content: space-between; margin-bottom: 18px; }
.timer-kicker { font-size: 11px; letter-spacing: 0.08em; text-transform: uppercase; color: var(--ink-3); }
.timer-dot { width: 8px; height: 8px; border-radius: 50%; background: rgba(20, 22, 26, 0.18); transition: background 200ms; }
.timer-dot.on { background: #2fbf71; box-shadow: 0 0 0 4px rgba(47, 191, 113, 0.16); }
.timer-big {
  font-family: var(--font-mono);
  font-size: 76px;
  font-weight: 500;
  letter-spacing: -0.04em;
  line-height: 1.05;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}
.timer-big.running { color: var(--ink); }
.timer-hint { margin-top: 10px; font-size: 12.5px; color: var(--ink-3); }
.timer-hint.warn { color: #b7791f; }
.timer-actions { display: flex; justify-content: center; gap: 10px; margin-top: 26px; }
.timer-btn {
  height: 44px;
  min-width: 148px;
  padding: 0 26px;
  border-radius: var(--r-pill);
  border: 1px solid transparent;
  background: var(--accent-solid);
  color: var(--ink-invert);
  font-size: 13.5px;
  font-weight: 550;
  cursor: pointer;
  transition: transform 100ms ease, background 160ms ease, box-shadow 160ms ease;
}
.timer-btn:hover { background: var(--accent-solid-2); box-shadow: var(--shadow-float); }
.timer-btn:active { transform: translateY(1px); }
.timer-btn.stop { background: #b23b3b; }
.timer-btn.stop:hover { background: #9c3232; }
.timer-btn.ghost {
  background: transparent;
  border-color: var(--glass-line);
  color: var(--ink-2);
}
.timer-btn.ghost:hover { background: rgba(20, 22, 26, 0.05); color: var(--ink); }
html[data-scene="dark"] .timer-btn.ghost:hover { background: rgba(255, 255, 255, 0.07); }
.timer-tip { margin: 14px 0 0; font-size: 11.5px; color: var(--ink-3); }

.side-col { display: flex; flex-direction: column; gap: 12px; }
.stat-card {
  display: flex; flex-direction: column; gap: 6px;
  padding: 16px 18px;
  border-radius: var(--r-lg);
  background: rgba(255, 255, 255, 0.55);
  border: 1px solid var(--glass-border);
}
html[data-scene="dark"] .stat-card { background: rgba(255, 255, 255, 0.05); }
.sc-badge {
  width: 26px; height: 26px; border-radius: 9px;
  display: inline-flex; align-items: center; justify-content: center;
  color: var(--ink);
}
.sc-badge.mint { background: var(--mint); }
.sc-badge.peach { background: var(--peach); }
.sc-badge.lilac { background: var(--lilac); }
.stat-card b { font-size: 24px; font-weight: 600; letter-spacing: -0.02em; line-height: 1.1; }
.stat-card b i { font-style: normal; font-size: 12px; color: var(--ink-3); margin-left: 3px; font-weight: 500; }
.sc-k { font-size: 11.5px; color: var(--ink-3); }

.heat-panel { margin-top: 4px; }
.heat { display: flex; gap: 3px; overflow-x: auto; padding-bottom: 4px; }
.hcol { display: flex; flex-direction: column; gap: 3px; }
.hc { width: 11px; height: 11px; border-radius: 3px; background: rgba(20, 22, 26, 0.06); }
html[data-scene="dark"] .hc { background: rgba(255, 255, 255, 0.07); }
.hc.l1 { background: #d7ecdf; }
.hc.l2 { background: #a9d8be; }
.hc.l3 { background: #5fb98a; }
.hc.l4 { background: #2c8a5f; }
.heat-empty { font-size: 12px; color: var(--ink-3); padding: 8px 2px; }

.df-toast {
  position: fixed; left: 50%; bottom: 88px; transform: translateX(-50%);
  padding: 0.55rem 1.1rem; border-radius: 999px;
  background: rgba(20, 22, 26, 0.86); color: #fff; font-size: 0.85rem;
  z-index: 90; pointer-events: none; backdrop-filter: blur(10px);
}
.fade-enter-active, .fade-leave-active { transition: opacity 0.2s ease; }
.fade-enter-from, .fade-leave-to { opacity: 0; }

@media (max-width: 900px) {
  .today-grid { grid-template-columns: 1fr; }
  .side-col { flex-direction: row; }
  .stat-card { flex: 1; }
  .timer-big { font-size: 56px; }
}
</style>