<script setup>
/* 今日页（2026-11-26 v3）
 * 计时逻辑：开始 → 运行中「结束 / 取消」→ 满 30 分钟才计入。
 * 新增：空间内的科目（打卡写的是科目，不是空间名）；可在这里新建/删除科目。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { addCheckin, app, loadCheckins, loadSpaces, spaceName } from '../store/app';
import { subjectsApi } from '../api';
import Icon from '../components/Icon.vue';
import Modal from '../components/Modal.vue';

const MIN_SAVE = 30 * 60; // 满 30 分钟才计入

const sec = ref(0);
const running = ref(false);
const todayMin = ref(0);

const toastText = ref('');
let toastTimer = null;
let tickId = null;
let wakeLock = null;

/* —— 科目 —— */
const subjects = ref([]);
const subject = ref('');
const creating = ref(false);
const pendingDelete = ref(null);
const subjError = ref('');

async function loadSubjects() {
  if (!app.openSpaceId) return;
  try {
    subjects.value = (await subjectsApi.list(app.openSpaceId)) || [];
    if (!subjects.value.some((s) => s.name === subject.value)) {
      subject.value = subjects.value.length ? subjects.value[0].name : '';
    }
  } catch (e) {
    subjError.value = e.message || '科目加载失败';
  }
}

async function createSubject(name) {
  const text = (name || '').trim();
  creating.value = false;
  if (!text || !app.openSpaceId) return;
  try {
    const s = await subjectsApi.create(app.openSpaceId, text);
    await loadSubjects();
    subject.value = s.name;
    toast(`已新建科目「${s.name}」`);
  } catch (e) {
    subjError.value = e.message || '新建失败';
  }
}

async function removeSubject() {
  const s = pendingDelete.value;
  pendingDelete.value = null;
  if (!s) return;
  try {
    await subjectsApi.remove(app.openSpaceId, s.id);
    await loadSubjects();
    toast(`已删除科目「${s.name}」`);
  } catch (e) {
    subjError.value = e.message || '删除失败';
  }
}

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
  if (!subject.value) return '先在下面新建一个科目，再开始计时';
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
  if (running.value) return;
  if (!subject.value) {
    toast('先选一个科目');
    return;
  }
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
  if (!running.value) return;
  running.value = false;
  clearInterval(tickId);
  tickId = null;
  releaseWake();

  const mins = Math.floor(sec.value / 60);
  if (save && sec.value >= MIN_SAVE) {
    todayMin.value += mins;
    toast(`计入 ${mins} 分钟 · ${subject.value}`);
    addCheckin({ subject: subject.value, durationMinutes: mins });
  } else if (save) {
    toast(`不足 30 分钟（${mins} 分钟）· 未计入`);
  } else {
    toast(`已取消 · ${clock.value} 不计入`);
  }
  sec.value = 0;
}

/* 学习轨迹 */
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
  await Promise.all([loadCheckins(364), loadSubjects()]);
  todayMin.value = todayFromApi.value;
  buildHeat();
  document.addEventListener('visibilitychange', onVisibility);
});

watch(() => app.openSpaceId, async (id) => {
  if (!id) return;
  await Promise.all([loadCheckins(364), loadSubjects()]);
  todayMin.value = todayFromApi.value;
  buildHeat();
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

    <!-- 科目：空间内的分类，打卡按它聚合 -->
    <section class="subj-bar">
      <span class="subj-label">科目</span>
      <button
        v-for="s in subjects"
        :key="s.id"
        class="subj-chip"
        :class="{ on: subject === s.name }"
        :title="`切换到「${s.name}」`"
        @click="subject = s.name"
      >
        {{ s.name }}
        <i class="subj-x" title="删除这个科目" @click.stop="pendingDelete = s">×</i>
      </button>
      <button class="subj-add" @click="creating = true">
        <Icon name="plus" :size="12" /> 新建科目
      </button>
      <span v-if="subjError" class="subj-err">{{ subjError }}</span>
    </section>

    <div class="today-grid">
      <section class="timer-card" :class="{ running }">
        <div class="timer-top">
          <span class="timer-kicker">{{ running ? `正在专注 · ${subject}` : '准备开始' }}</span>
          <span class="timer-dot" :class="{ on: running }"></span>
        </div>

        <div class="timer-big" :class="{ running }">{{ clock }}</div>
        <div class="timer-hint" :class="{ warn: !running && sec > 0 && sec < MIN_SAVE }">{{ hint }}</div>

        <div class="timer-actions">
          <template v-if="!running">
            <button class="timer-btn" :disabled="!subject" @click="startFocus">开始专注</button>
          </template>
          <template v-else>
            <button class="timer-btn stop" @click="stopFocus(true)">结束</button>
            <button class="timer-btn ghost" @click="stopFocus(false)">取消</button>
          </template>
        </div>
        <p class="timer-tip">满 30 分钟才计入；「取消」直接丢弃这一轮，不记任何时长。</p>
      </section>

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

    <Modal
      :open="creating"
      title="新建科目"
      description="科目是这个空间里的分类，打卡、计划、统计都按它聚合。"
      confirm-text="创建"
      with-input
      :input-max="30"
      input-placeholder="例如：LangGraph / MySQL / 复盘"
      @confirm="createSubject"
      @cancel="creating = false"
    />

    <Modal
      :open="!!pendingDelete"
      title="删除这个科目？"
      :description="pendingDelete ? `「${pendingDelete.name}」会被删掉；已记录的打卡不受影响（它们存的是文本）。` : ''"
      confirm-text="删除"
      danger
      @confirm="removeSubject"
      @cancel="pendingDelete = null"
    />
  </div>
</template>

<style scoped>
.today-date { font-size: 12px; color: var(--ink-3); }

/* 科目条 */
.subj-bar { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin: 0 0 14px; }
.subj-label { font-size: 10.5px; letter-spacing: 0.08em; text-transform: uppercase; color: var(--ink-3); margin-right: 4px; }
.subj-chip {
  display: inline-flex; align-items: center; gap: 6px;
  height: 30px; padding: 0 10px 0 12px;
  border-radius: 999px;
  border: 1px solid var(--glass-line);
  background: rgba(255, 255, 255, 0.6);
  color: var(--ink-2); font-size: 12.5px; cursor: pointer;
  transition: background 140ms, color 140ms, box-shadow 140ms;
}
.subj-chip:hover { background: #fff; color: var(--ink); box-shadow: var(--shadow-soft); }
.subj-chip.on { background: var(--accent-solid); border-color: transparent; color: var(--ink-invert); font-weight: 550; }
.subj-x {
  font-style: normal; font-size: 12px; line-height: 1;
  opacity: 0; width: 14px; height: 14px; border-radius: 50%;
  display: inline-flex; align-items: center; justify-content: center;
  transition: opacity 140ms, background 140ms;
}
.subj-chip:hover .subj-x { opacity: 0.7; }
.subj-x:hover { opacity: 1 !important; background: rgba(255, 255, 255, 0.25); }
.subj-add {
  display: inline-flex; align-items: center; gap: 5px;
  height: 30px; padding: 0 12px;
  border-radius: 999px; border: 1px dashed rgba(20, 22, 26, 0.2);
  background: transparent; color: var(--ink-3); font-size: 12px; cursor: pointer;
}
.subj-add:hover { color: var(--ink); border-color: rgba(20, 22, 26, 0.34); background: rgba(255, 255, 255, 0.6); }
.subj-err { font-size: 11.5px; color: var(--danger); }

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
  font-size: 76px; font-weight: 500; letter-spacing: -0.04em; line-height: 1.05;
  color: var(--ink); font-variant-numeric: tabular-nums;
}
.timer-hint { margin-top: 10px; font-size: 12.5px; color: var(--ink-3); }
.timer-hint.warn { color: #b7791f; }
.timer-actions { display: flex; justify-content: center; gap: 10px; margin-top: 26px; }
.timer-btn {
  height: 44px; min-width: 148px; padding: 0 26px;
  border-radius: var(--r-pill); border: 1px solid transparent;
  background: var(--accent-solid); color: var(--ink-invert);
  font-size: 13.5px; font-weight: 550; cursor: pointer;
  transition: transform 100ms ease, background 160ms ease, box-shadow 160ms ease;
}
.timer-btn:hover:not(:disabled) { background: var(--accent-solid-2); box-shadow: var(--shadow-float); }
.timer-btn:active:not(:disabled) { transform: translateY(1px); }
.timer-btn:disabled { opacity: 0.45; cursor: not-allowed; }
.timer-btn.stop { background: #b23b3b; }
.timer-btn.stop:hover { background: #9c3232; }
.timer-btn.ghost { background: transparent; border-color: var(--glass-line); color: var(--ink-2); }
.timer-btn.ghost:hover { background: rgba(20, 22, 26, 0.05); color: var(--ink); }
html[data-scene="dark"] .timer-btn.ghost:hover { background: rgba(255, 255, 255, 0.07); }
.timer-tip { margin: 14px 0 0; font-size: 11.5px; color: var(--ink-3); }

.side-col { display: flex; flex-direction: column; gap: 12px; }
.stat-card {
  display: flex; flex-direction: column; gap: 6px;
  padding: 16px 18px; border-radius: var(--r-lg);
  background: rgba(255, 255, 255, 0.55); border: 1px solid var(--glass-border);
}
html[data-scene="dark"] .stat-card { background: rgba(255, 255, 255, 0.05); }
.sc-badge { width: 26px; height: 26px; border-radius: 9px; display: inline-flex; align-items: center; justify-content: center; color: var(--ink); }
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