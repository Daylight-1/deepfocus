<script setup>
/* 本周计划页（2026-11-26 v2 打磨）
 * 数据：GET /plans/current?space_id + GET /plans?space_id
 * 能做的：手动新建（同周幂等覆盖）、删除；AI 排计划走聊天里的确认卡。
 * 视觉：7 列彩色周视图（参考图的课表块），科目按名字映射到固定粉彩色。
 */
import { computed, onMounted, reactive, ref, watch } from 'vue';
import { plansApi } from '../api';
import { app, spaceName } from '../store/app';
import Icon from '../components/Icon.vue';
import Modal from '../components/Modal.vue';

const loading = ref(true);
const error = ref('');
const plan = ref(null);
const history = ref([]);
const pendingDelete = ref(null);
const deleting = ref(false);

/* ── 新建计划 ── */
const creating = ref(false);
const saving = ref(false);
const formError = ref('');
const DOW = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];
const form = reactive({ weekStart: '', note: '', days: [] });

const PASTELS = ['mint', 'peach', 'lilac', 'sky', 'rose'];
/* 科目配色：按它在计划里出现的顺序分配，保证同一份计划里不同科目颜色不同 */
const toneMap = computed(() => {
  const map = {};
  let i = 0;
  for (const d of plan.value?.days || []) {
    for (const it of d.items || []) {
      const s = (it.subject || '').trim();
      if (s && !(s in map)) map[s] = PASTELS[i++ % PASTELS.length];
    }
  }
  return map;
});
function toneOf(name) {
  const s = String(name || '').trim();
  return toneMap.value[s] || PASTELS[0];
}

const days = computed(() => plan.value?.days || []);
const totalMinutes = computed(() =>
  days.value.reduce((s, d) => s + (d.items || []).reduce((n, i) => n + (i.minutes || 0), 0), 0)
);
const totalHours = computed(() => (totalMinutes.value / 60).toFixed(1));
const itemCount = computed(() => days.value.reduce((n, d) => n + (d.items || []).length, 0));
const histRows = computed(() => history.value.filter((p) => p.plan_id !== plan.value?.plan_id));

/* 周视图固定 7 列：计划里只存"有安排的天"，缺的日子在这里补齐 */
const weekDays = computed(() => {
  const byDate = new Map(days.value.map((d) => [d.date, d]));
  const start = plan.value?.week_start ? new Date(`${plan.value.week_start}T00:00:00`) : null;
  if (!start) return days.value;
  return Array.from({ length: 7 }, (_, i) => {
    const d = new Date(start);
    d.setDate(d.getDate() + i);
    const date = ymd(d);
    return byDate.get(date) || { date, dow: DOW[i], items: [] };
  });
});

const pad = (n) => String(n).padStart(2, '0');
const ymd = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

function fmtDate(s) {
  if (!s) return '';
  const [, m, d] = s.split('-');
  return `${Number(m)} 月 ${Number(d)} 日`;
}

function fmtRange(weekStart) {
  if (!weekStart) return '';
  const start = new Date(`${weekStart}T00:00:00`);
  const end = new Date(start);
  end.setDate(end.getDate() + 6);
  return `${pad(start.getMonth() + 1)}-${pad(start.getDate())} ~ ${pad(end.getMonth() + 1)}-${pad(end.getDate())}`;
}

const weekIsMonday = computed(
  () => !!form.weekStart && new Date(`${form.weekStart}T00:00:00`).getDay() === 1
);

watch(
  () => form.weekStart,
  (v) => {
    if (!v) {
      form.days = [];
      return;
    }
    const start = new Date(`${v}T00:00:00`);
    form.days = Array.from({ length: 7 }, (_, i) => {
      const d = new Date(start);
      d.setDate(d.getDate() + i);
      return { date: ymd(d), dow: DOW[i], items: [] };
    });
  }
);

function openCreate() {
  creating.value = true;
  formError.value = '';
  const now = new Date();
  const daysToMon = (8 - now.getDay()) % 7 || 7;
  const next = new Date(now);
  next.setDate(next.getDate() + daysToMon);
  form.weekStart = ymd(next);
  form.note = '';
}

function dayMinutes(day) {
  return (day.items || []).reduce((n, i) => n + (Number(i.minutes) || 0), 0);
}

async function submitPlan() {
  formError.value = '';
  if (!form.weekStart) return (formError.value = '先选起始周');
  if (!weekIsMonday.value) return (formError.value = '起始周必须是周一');
  const picked = form.days
    .map((d) => ({ ...d, items: d.items.filter((i) => (i.subject || '').trim() && Number(i.minutes) > 0) }))
    .filter((d) => d.items.length);
  if (!picked.length) return (formError.value = '至少排一天');
  if (picked.some((d) => dayMinutes(d) > 480)) return (formError.value = '单日合计不能超过 8 小时');

  saving.value = true;
  try {
    await plansApi.create({ week_start: form.weekStart, days: picked, note: form.note || '' });
    creating.value = false;
    await load();
  } catch (e) {
    formError.value = e.message || '保存失败';
  } finally {
    saving.value = false;
  }
}

async function load() {
  loading.value = true;
  error.value = '';
  try {
    const [cur, all] = await Promise.all([
      plansApi.current(app.openSpaceId),
      plansApi.list(20, app.openSpaceId),
    ]);
    plan.value = cur && cur.plan_id ? cur : null;
    history.value = all || [];
  } catch (e) {
    error.value = e.message || '加载失败';
  } finally {
    loading.value = false;
  }
}

async function confirmDelete() {
  if (!pendingDelete.value) return;
  deleting.value = true;
  try {
    await plansApi.remove(pendingDelete.value.plan_id);
    pendingDelete.value = null;
    await load();
  } catch (e) {
    error.value = e.message || '删除失败';
  } finally {
    deleting.value = false;
  }
}

onMounted(load);
watch(() => app.openSpaceId, load);
</script>

<template>
  <div class="product-page--narrow">
    <header class="product-header">
      <div>
        <h1 class="product-title">本周计划</h1>
        <p class="product-subtitle">
          <template v-if="plan">
            {{ fmtRange(plan.week_start) }} · 共 {{ totalHours }} 小时 / {{ itemCount }} 项 · {{ spaceName(app.openSpaceId) }}
          </template>
          <template v-else>
            想让 AI 排，直接在「对话」里说一句，它排完会让你确认；也可以自己排一份。
          </template>
        </p>
      </div>
      <div class="plan-tools">
        <button class="btn-ghost" :disabled="loading" @click="load">刷新</button>
        <button class="btn-ghost" @click="creating ? (creating = false) : openCreate()">
          {{ creating ? '收起' : '新建计划' }}
        </button>
      </div>
    </header>

    <p v-if="error" class="plan-err">{{ error }}</p>

    <!-- 新建表单 -->
    <section v-if="creating" class="plan-form">
      <div class="pf-row">
        <label>起始周（周一）
          <input v-model="form.weekStart" type="date" />
        </label>
        <label class="grow">备注
          <input v-model="form.note" maxlength="120" placeholder="例如：总计 8 小时，周末留给复盘" />
        </label>
      </div>
      <p v-if="form.weekStart && !weekIsMonday" class="pf-err">起始日不是周一，后端会拒绝（422）</p>

      <div v-for="d in form.days" :key="d.date" class="pf-day">
        <div class="pf-day-hd">
          <b>{{ d.dow }}</b><span>{{ fmtDate(d.date) }}</span><i>{{ dayMinutes(d) }} 分钟</i>
        </div>
        <div v-for="(it, ii) in d.items" :key="ii" class="pf-item">
          <input v-model="it.subject" class="w-sub" placeholder="科目" maxlength="50" />
          <input v-model.number="it.minutes" class="w-min" type="number" min="15" max="240" step="5" />
          <input v-model="it.reason" class="grow" placeholder="为什么排这项（可空）" maxlength="120" />
          <button class="pf-x" title="删掉这项" @click="d.items.splice(ii, 1)">×</button>
        </div>
        <button class="pf-add" @click="d.items.push({ subject: '', minutes: 60, reason: '' })">＋ 加一项</button>
      </div>

      <p v-if="formError" class="pf-err">{{ formError }}</p>
      <div class="pf-actions">
        <button class="btn-ghost" @click="creating = false">取消</button>
        <button class="btn-ghost" :disabled="saving" @click="submitPlan">
          {{ saving ? '保存中…' : '保存计划' }}
        </button>
      </div>
    </section>

    <div v-if="loading" class="day-board">
      <div v-for="i in 7" :key="i" class="sk" style="height: 168px; border-radius: var(--r-lg)"></div>
    </div>

    <!-- 空态 -->
    <div v-else-if="!plan" class="df-empty">
      <b>这一周还没有生效的计划</b>
      <span>
        在「对话」里说一句「帮我排下周」，AI 会查你的打卡和科目，排完让你确认；<br />
        也可以点右上角「新建计划」自己排一份。同一周只保留一份生效计划，再存会覆盖旧版。
      </span>
    </div>

    <!-- 周视图 -->
    <template v-else>
      <div class="plan-summary">
        <div class="ps-item"><span class="ps-badge mint"><Icon name="clock" :size="13" /></span><b>{{ totalHours }}<i>h</i></b><span>本周总投入</span></div>
        <div class="ps-item"><span class="ps-badge peach"><Icon name="check" :size="13" /></span><b>{{ itemCount }}<i>项</i></b><span>安排条目</span></div>
        <div class="ps-item"><span class="ps-badge lilac"><Icon name="insight" :size="13" /></span><b>{{ days.length }}<i>/7</i></b><span>有安排的天数</span></div>
        <div class="ps-note" v-if="plan.note">{{ plan.note }}</div>
      </div>

      <div class="day-board">
        <article v-for="day in weekDays" :key="day.date" class="day-col" :class="{ empty: !(day.items || []).length }">
          <header class="dc-hd">
            <b>{{ day.dow }}</b>
            <span>{{ fmtDate(day.date) }}</span>
            <i>{{ dayMinutes(day) }}′</i>
          </header>
          <div class="dc-body">
            <div v-for="(it, i) in day.items || []" :key="i" class="ev" :class="toneOf(it.subject)">
              <span class="ev-s">{{ it.subject }}</span>
              <span class="ev-m">{{ it.minutes }}′</span>
              <span v-if="it.reason" class="ev-r">{{ it.reason }}</span>
            </div>
            <p v-if="!(day.items || []).length" class="dc-none">无安排</p>
          </div>
        </article>
      </div>

      <div class="plan-foot">
        <div class="product-panel" style="flex: 1">
          <div class="panel-head"><h2>历史版本</h2><span>{{ histRows.length }} 版</span></div>
          <p v-if="!histRows.length" class="pf-rest">还没有被替换过的版本。</p>
          <div v-for="h in histRows" :key="h.plan_id" class="p-hist" @click="pendingDelete = h" :title="`删除历史版本 #${h.plan_id}`">
            <span class="pi">{{ fmtRange(h.week_start) }}</span>
            <span class="pt">{{ h.status }}</span>
            <span class="pm">{{ (h.days || []).length }} 天</span>
            <Icon name="trash" :size="12" />
          </div>
        </div>
        <button class="plan-del" @click="pendingDelete = plan">
          <Icon name="trash" :size="13" /> 删除这份计划
        </button>
      </div>
    </template>

    <Modal
      :open="!!pendingDelete"
      title="删除计划"
      :description="pendingDelete ? `计划 #${pendingDelete.plan_id}（${fmtRange(pendingDelete.week_start)}）会被永久删除，不能恢复。` : ''"
      confirm-text="删除"
      danger
      @confirm="confirmDelete"
      @cancel="pendingDelete = null"
    />
  </div>
</template>

<style scoped>
.plan-tools { display: inline-flex; gap: 8px; }
.plan-err { font-size: 12.5px; color: var(--danger); margin: 0 0 12px; }
.pf-rest { font-size: 12px; color: var(--ink-3); margin: 0 0 6px; }

/* 概要 */
.plan-summary {
  display: flex; align-items: center; gap: 22px; flex-wrap: wrap;
  padding: 14px 18px; margin-bottom: 14px;
  border-radius: var(--r-lg);
  background: rgba(255, 255, 255, 0.55);
  border: 1px solid var(--glass-border);
}
.ps-item { display: inline-flex; align-items: center; gap: 8px; font-size: 12.5px; color: var(--ink-3); }
.ps-badge { width: 26px; height: 26px; border-radius: 9px; display: inline-flex; align-items: center; justify-content: center; color: var(--ink); }
.ps-badge.mint { background: var(--mint); }
.ps-badge.peach { background: var(--peach); }
.ps-badge.lilac { background: var(--lilac); }
.ps-item b { font-size: 18px; font-weight: 600; color: var(--ink); letter-spacing: -0.02em; }
.ps-item b i { font-style: normal; font-size: 11px; color: var(--ink-3); margin-left: 2px; }
.ps-note { margin-left: auto; font-size: 12px; color: var(--ink-3); }

/* 7 列周视图 */
.day-board { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 10px; }
.day-col {
  display: flex; flex-direction: column; gap: 10px;
  padding: 12px 10px; min-height: 176px;
  border-radius: var(--r-lg);
  background: rgba(255, 255, 255, 0.5);
  border: 1px solid var(--glass-border);
  transition: transform 180ms ease, box-shadow 180ms ease;
}
html[data-scene="dark"] .day-col { background: rgba(255, 255, 255, 0.05); }
.day-col:hover { transform: translateY(-2px); box-shadow: var(--shadow-float); }
.day-col.empty { background: rgba(255, 255, 255, 0.3); }
.dc-hd { display: flex; flex-direction: column; gap: 2px; }
.dc-hd b { font-size: 12.5px; font-weight: 600; }
.dc-hd span { font-size: 10.5px; color: var(--ink-3); }
.dc-hd i { font-style: normal; font-size: 10.5px; color: var(--ink-3); font-variant-numeric: tabular-nums; }
.dc-body { display: flex; flex-direction: column; gap: 6px; }
.dc-none { font-size: 11px; color: var(--ink-3); opacity: 0.7; margin: 4px 0 0; }

.ev {
  display: flex; flex-direction: column; gap: 2px;
  padding: 8px 10px; border-radius: 12px;
  color: var(--ink);
}
.ev-s { font-size: 11.5px; font-weight: 600; }
.ev-m { font-size: 10.5px; opacity: 0.72; font-variant-numeric: tabular-nums; }
.ev-r { font-size: 10px; opacity: 0.66; line-height: 1.5; }
.ev.mint { background: var(--mint); }
.ev.peach { background: var(--peach); }
.ev.lilac { background: var(--lilac); }
.ev.sky { background: var(--sky); }
.ev.rose { background: var(--rose); }

.plan-foot { display: flex; align-items: flex-start; gap: 12px; margin-top: 14px; }
.plan-del {
  height: 34px; padding: 0 16px; border-radius: var(--r-pill);
  border: 1px solid var(--glass-line); background: rgba(255, 255, 255, 0.6);
  color: var(--danger); font-size: 12.5px; cursor: pointer;
  display: inline-flex; align-items: center; gap: 6px; transition: 160ms;
}
.plan-del:hover { background: var(--rose); border-color: transparent; }
.p-hist {
  display: flex; align-items: center; gap: 10px; padding: 8px 10px; border-radius: 10px;
  font-size: 12px; color: var(--ink-3); cursor: pointer; transition: background 140ms;
}
.p-hist:hover { background: rgba(255, 255, 255, 0.6); }
.p-hist .pi { flex: 1; color: var(--ink); font-variant-numeric: tabular-nums; }
.p-hist .pt { font-size: 10.5px; padding: 2px 8px; border-radius: 999px; background: rgba(20, 22, 26, 0.05); }
.p-hist .pm { font-variant-numeric: tabular-nums; }

/* 新建表单 */
.plan-form {
  padding: 16px; margin-bottom: 14px; border-radius: var(--r-lg);
  background: rgba(255, 255, 255, 0.6); border: 1px solid var(--glass-border);
}
.pf-row { display: flex; gap: 12px; flex-wrap: wrap; margin-bottom: 8px; }
.pf-row label { display: flex; flex-direction: column; gap: 4px; font-size: 11.5px; color: var(--ink-3); }
.pf-row label.grow { flex: 1; min-width: 12rem; }
.plan-form input {
  height: 34px; padding: 0 12px; border-radius: 10px; font-size: 12.5px;
}
.pf-day { margin-top: 10px; padding-top: 10px; border-top: 1px solid var(--glass-line); }
.pf-day-hd { display: flex; align-items: baseline; gap: 8px; margin-bottom: 6px; }
.pf-day-hd b { font-size: 12px; }
.pf-day-hd span { font-size: 10.5px; color: var(--ink-3); }
.pf-day-hd i { margin-left: auto; font-style: normal; font-size: 10.5px; color: var(--ink-3); }
.pf-item { display: flex; gap: 6px; margin-bottom: 6px; align-items: center; }
.pf-item .w-sub { width: 8rem; }
.pf-item .w-min { width: 5rem; }
.pf-item .grow { flex: 1; min-width: 6rem; }
.pf-x {
  width: 28px; height: 28px; border-radius: 9px; border: 1px solid var(--glass-line);
  background: transparent; color: var(--ink-3); cursor: pointer;
}
.pf-x:hover { color: var(--danger); background: var(--rose); }
.pf-add {
  height: 28px; padding: 0 12px; border-radius: 999px; font-size: 11.5px;
  border: 1px dashed rgba(20, 22, 26, 0.18); background: transparent; color: var(--ink-3); cursor: pointer;
}
.pf-err { font-size: 12px; color: var(--danger); margin: 8px 0 0; }
.pf-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 12px; }

@media (max-width: 1200px) {
  .day-board { grid-template-columns: repeat(4, minmax(0, 1fr)); }
}
@media (max-width: 900px) {
  .day-board { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .plan-foot { flex-direction: column; }
}
</style>