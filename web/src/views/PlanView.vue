<script setup>
/* 本周计划页
 *
 * 数据来源：GET /plans/current（当前生效）+ GET /plans（含历史版本）
 * 用户能做的：**手动新建**（POST /plans，同周幂等覆盖）、删除（DELETE）
 *
 * 为什么没有「让 AI 重排」：AI 排计划走聊天（说一句"帮我排下周"，模型查统计/科目后给草案，
 * 在对话里弹确认卡）。这里只负责"看"和"手动建"，不再另开一条生成链路。
 * 为什么没有勾选完成：`df_study_plan.days` 里只有 date/dow/items(subject,minutes,reason)，
 * 没有完成状态；编一个假的进度条不如没有。
 */
import { computed, onMounted, reactive, ref, watch } from 'vue';
import { plansApi } from '../api';
import { app } from '../store/app';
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

const days = computed(() => plan.value?.days || []);
const totalMinutes = computed(() =>
  days.value.reduce((s, d) => s + (d.items || []).reduce((n, i) => n + (i.minutes || 0), 0), 0)
);
const totalHours = computed(() => (totalMinutes.value / 60).toFixed(1));
const itemCount = computed(() => days.value.reduce((n, d) => n + (d.items || []).length, 0));
const histRows = computed(() => history.value.filter((p) => p.plan_id !== plan.value?.plan_id));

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

/* 起始周必须是周一（后端 422 也拦，这里先提示，别让人白填一遍） */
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
  // 默认给"下周一"，省得每次都手点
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
// 换空间 → 换一套计划
watch(() => app.openSpaceId, load);
</script>

<template>
  <div class="product-page--narrow" style="margin: 0 auto">
    <header class="product-header">
      <div>
        <h1 class="product-title">本周计划</h1>
        <p class="product-subtitle">
          <template v-if="plan">
            {{ fmtRange(plan.week_start) }} · 共 {{ totalHours }} 小时 / {{ itemCount }} 项
          </template>
          <template v-else>
            这里显示你生效中的周计划；想让 AI 排，直接在「对话」里说一句，它排完会让你确认。
          </template>
        </p>
      </div>
      <div style="display: flex; gap: 0.5rem">
        <button class="btn-ghost" :disabled="loading" @click="load">刷新</button>
        <button class="btn-ghost" @click="creating ? (creating = false) : openCreate()">
          {{ creating ? '收起' : '新建计划' }}
        </button>
      </div>
    </header>

    <p v-if="error" class="plan-err">{{ error }}</p>

    <!-- ── 手动新建 ── -->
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

    <!-- 加载骨架 -->
    <div v-if="loading" class="sk-list">
      <div v-for="i in 4" :key="'sk' + i" class="sk sk-row"></div>
    </div>

    <!-- 空态 -->
    <div v-else-if="!plan" class="plan-empty">
      <b>这周还没有生效的计划</b>
      <span>
        在「对话」里说一句「帮我排下周」，AI 会查你的打卡和科目，排完让你确认；<br />
        也可以点右上角「新建计划」自己排一份。<br />
        同一周只保留一份生效计划：再存一次会覆盖旧的，旧版转成历史版本。
      </span>
    </div>

    <!-- 有计划 -->
    <div v-else class="plan-wrap">
      <div>
        <section v-for="day in days" :key="day.date" class="p-day">
          <div class="p-day-hd">
            <b>{{ day.dow || '' }} {{ fmtDate(day.date) }}</b>
            <span>{{ dayMinutes(day) }} 分钟</span>
          </div>
          <div v-for="(it, i) in day.items || []" :key="i" class="p-item">
            <span class="sj">
              {{ it.subject }}
              <span v-if="it.reason" class="rs">{{ it.reason }}</span>
            </span>
            <span class="mn">{{ it.minutes }}′</span>
          </div>
          <p v-if="!(day.items || []).length" class="p-rest">这天没有安排</p>
        </section>
      </div>

      <div>
        <div class="prog-box">
          <div class="top"><b>{{ totalHours }} h</b><span>本周总投入</span></div>
          <div class="prog-list">
            <div class="r"><span>生效计划</span><b>#{{ plan.plan_id }}</b></div>
            <div class="r"><span>起始周</span><b>{{ plan.week_start }}</b></div>
            <div class="r"><span>有安排的天数</span><b>{{ days.length }} / 7</b></div>
            <div class="r"><span>条目数</span><b>{{ itemCount }}</b></div>
          </div>
          <p v-if="plan.note" class="p-note">{{ plan.note }}</p>
        </div>

        <div class="product-panel" style="margin-top: 0.75rem">
          <div class="panel-head"><h2>历史版本</h2><span>{{ histRows.length }} 版</span></div>
          <p v-if="!histRows.length" class="p-rest">还没有被替换过的版本。</p>
          <div
            v-for="h in histRows"
            :key="h.plan_id"
            class="p-hist"
            @click="pendingDelete = h"
            :title="`删除历史版本 #${h.plan_id}`"
          >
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
    </div>

    <Modal
      :open="!!pendingDelete"
      title="删除计划"
      :description="
        pendingDelete
          ? `计划 #${pendingDelete.plan_id}（${fmtRange(pendingDelete.week_start)}）会被永久删除，不能恢复。`
          : ''
      "
      confirm-text="删除"
      danger
      @confirm="confirmDelete"
      @cancel="pendingDelete = null"
    />
    <p v-if="deleting" class="p-rest">正在删除…</p>
  </div>
</template>

<style scoped>
.p-day { margin-bottom: 1.1rem; }
.p-day-hd { display: flex; align-items: baseline; justify-content: space-between; margin: 0 0 0.45rem; }
.p-day-hd b { font-size: 0.8rem; color: var(--text-heading); }
.p-day-hd span { font-size: 0.66rem; color: var(--text-heading-muted); font-variant-numeric: tabular-nums; }
.p-item {
  display: flex; align-items: flex-start; gap: 0.7rem; padding: 0.6rem 0.85rem;
  margin-bottom: 0.35rem; border-radius: 0.5rem; background: var(--surface-input-bg); border: 1px solid transparent;
}
.p-item .sj { flex: 1; min-width: 0; font-size: 0.85rem; color: var(--text-heading); line-height: 1.55; }
.p-item .rs { display: block; margin-top: 0.15rem; font-size: 0.68rem; color: var(--text-heading-muted); }
.p-item .mn { flex: none; font-size: 0.72rem; color: var(--primary); font-variant-numeric: tabular-nums; }
.p-rest { font-size: 0.7rem; color: var(--text-heading-muted); margin: 0.15rem 0; }
.p-note {
  margin: 0.9rem 0 0; padding-top: 0.75rem; border-top: 1px solid var(--surface-card-border);
  font-size: 0.72rem; color: var(--text-heading-muted); line-height: 1.7;
}
.plan-empty {
  padding: 2.4rem 1.2rem; text-align: center; border: 1px dashed var(--surface-card-border); border-radius: 0.6rem;
}
.plan-empty b { display: block; font-size: 0.92rem; color: var(--text-heading); margin-bottom: 0.5rem; }
.plan-empty span { font-size: 0.74rem; color: var(--text-heading-muted); line-height: 1.9; }
.plan-err { font-size: 0.76rem; color: #f08c8c; margin: 0 0 0.8rem; }
.p-hist {
  display: flex; align-items: center; gap: 0.55rem; padding: 0.5rem 0.6rem; border-radius: 0.4rem;
  font-size: 0.72rem; color: var(--text-heading-muted); cursor: pointer; transition: 0.16s;
}
.p-hist:hover { background: color-mix(in srgb, var(--primary) 7%, transparent); }
.p-hist .pi { flex: 1; color: var(--text-heading); font-variant-numeric: tabular-nums; }
.p-hist .pt { font-size: 0.62rem; padding: 0.05rem 0.35rem; border-radius: 999px; background: rgba(255, 255, 255, 0.07); }
.p-hist .pm { font-variant-numeric: tabular-nums; }
.plan-del {
  margin-top: 0.85rem; width: 100%; display: inline-flex; align-items: center; justify-content: center; gap: 0.4rem;
  padding: 0.6rem; border-radius: 0.5rem; border: 1px solid var(--surface-card-border);
  background: transparent; color: #f08c8c; font-size: 0.75rem; cursor: pointer; transition: 0.16s;
}
.plan-del:hover { border-color: color-mix(in srgb, #f08c8c 45%, transparent); background: color-mix(in srgb, #f08c8c 10%, transparent); }

/* ── 新建表单 ── */
.plan-form {
  padding: 1rem; margin-bottom: 1rem; border-radius: 0.6rem;
  border: 1px solid var(--surface-card-border); background: var(--surface-input-bg);
}
.pf-row { display: flex; gap: 0.8rem; flex-wrap: wrap; margin-bottom: 0.6rem; }
.pf-row label { display: flex; flex-direction: column; gap: 0.25rem; font-size: 0.7rem; color: var(--text-heading-muted); }
.pf-row label.grow { flex: 1; min-width: 12rem; }
.plan-form input {
  padding: 0.35rem 0.5rem; border-radius: 0.35rem; font-size: 0.78rem;
  border: 1px solid var(--surface-card-border); background: var(--background); color: var(--text-heading);
}
.pf-day { margin-top: 0.7rem; padding-top: 0.6rem; border-top: 1px solid var(--surface-card-border); }
.pf-day-hd { display: flex; align-items: baseline; gap: 0.5rem; margin-bottom: 0.35rem; }
.pf-day-hd b { font-size: 0.76rem; color: var(--text-heading); }
.pf-day-hd span { font-size: 0.66rem; color: var(--text-heading-muted); }
.pf-day-hd i { margin-left: auto; font-style: normal; font-size: 0.66rem; color: var(--text-heading-muted); font-variant-numeric: tabular-nums; }
.pf-item { display: flex; gap: 0.4rem; margin-bottom: 0.35rem; align-items: center; }
.pf-item .w-sub { width: 8rem; }
.pf-item .w-min { width: 5rem; }
.pf-item .grow { flex: 1; min-width: 6rem; }
.pf-x {
  width: 1.6rem; height: 1.6rem; border-radius: 0.3rem; border: 1px solid var(--surface-card-border);
  background: transparent; color: var(--text-heading-muted); cursor: pointer; line-height: 1;
}
.pf-x:hover { color: #f08c8c; border-color: color-mix(in srgb, #f08c8c 40%, transparent); }
.pf-add {
  font-size: 0.7rem; color: var(--text-heading-muted); background: transparent; border: 1px dashed var(--surface-card-border);
  padding: 0.25rem 0.6rem; border-radius: 0.35rem; cursor: pointer;
}
.pf-add:hover { color: var(--primary); border-color: color-mix(in srgb, var(--primary) 40%, transparent); }
.pf-err { font-size: 0.72rem; color: #f08c8c; margin: 0.4rem 0 0; }
.pf-actions { display: flex; justify-content: flex-end; gap: 0.5rem; margin-top: 0.8rem; }
</style>