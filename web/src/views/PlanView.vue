<script setup>
/* 本周计划页（2026-11-26 v2 打磨）
 * 数据：GET /plans/current?space_id + GET /plans?space_id
 * 能做的：手动新建（同周幂等覆盖）、删除；AI 排计划走聊天里的确认卡。
 * 视觉：7 列彩色周视图（参考图的课表块），科目按名字映射到固定粉彩色。
 */
import { computed, onMounted, reactive, ref, watch } from 'vue';
import { plansApi, subjectsApi } from '../api';
import { app, spaceName } from '../store/app';
import Icon from '../components/Icon.vue';
import SubjectRail from '../components/SubjectRail.vue';
import Modal from '../components/Modal.vue';

const loading = ref(true);
const error = ref('');
const plan = ref(null);
const history = ref([]);
const subjectNames = ref([]);   // 供输入框提示（科目是空间内的分类）
const pendingDelete = ref(null);
const detailItem = ref(null);      // 正在看全文的那一项
const previewPlan = ref(null);     // 正在看另一份生效计划（只读）
const view = ref(localStorage.getItem('df.planView') || 'week');   // week | list

function setView(v) {
  view.value = v;
  try {
    localStorage.setItem('df.planView', v);
  } catch (e) {}
}
const deleting = ref(false);

/* ── 新建 / 编辑计划 ── */
const creating = ref(false);
const saving = ref(false);
const formError = ref('');
const formMode = ref('create');       // create | edit
const editingPlanId = ref(null);      // 非空 = 正在编辑这份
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
const histRows = computed(() =>
  history.value.filter(
    (p) => p.plan_id !== plan.value?.plan_id && p.status !== 'approved',
  )
);
/* 同一科目可能同时有好几份 approved（起始日不同、日期区间有重叠），
 * 页面只展示「覆盖今天、起始日最新」的那一份；剩下的必须在这里露出来，
 * 否则左侧 rail 的计数（含全部版本）会比页面上能看到的行多。 */
const otherActiveRows = computed(() =>
  history.value.filter(
    (p) => p.plan_id !== plan.value?.plan_id && p.status === 'approved',
  )
);

/* 2026-11-28 起计划按「天」算：直接展示计划里有的天，不补满 7 天 */
const weekDays = computed(() => days.value);
const planDayCount = computed(() => days.value.length);
const planRangeText = computed(() => {
  if (!days.value.length) return '';
  const first = days.value[0].date;
  const last = days.value[days.value.length - 1].date;
  const label = `${fmtDate(first)} ~ ${fmtDate(last)}`;
  return `${label} · ${planDayCount.value} 天`;
});

const pad = (n) => String(n).padStart(2, '0');
const ymd = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

function fmtDate(s) {
  if (!s) return '';
  const [, m, d] = s.split('-');
  return `${Number(m)} 月 ${Number(d)} 日`;
}

function fmtRange(weekStart, dayCount = 7) {
  if (!weekStart) return '';
  const start = new Date(`${weekStart}T00:00:00`);
  const end = new Date(start);
  end.setDate(end.getDate() + Math.max(0, dayCount - 1));
  return `${pad(start.getMonth() + 1)}-${pad(start.getDate())} ~ ${pad(end.getMonth() + 1)}-${pad(end.getDate())}`;
}

/* 预览用：把一天里的条目拼成一行 */
function dayItemsText(day) {
  const items = day?.items || [];
  if (!items.length) return '无安排';
  return items
    .map((it) => `${it.subject || '（未写科目）'} ${it.minutes || 0}′${it.detail ? ` ${it.detail}` : ''}`)
    .join('；');
}

function dowOf(iso) {
  if (!iso) return '';
  const d = new Date(`${iso}T00:00:00`);
  return DOW[(d.getDay() + 6) % 7];
}

function createDaysFor(startStr) {
  const start = new Date(`${startStr}T00:00:00`);
  return Array.from({ length: 7 }, (_, i) => {
    const d = new Date(start);
    d.setDate(d.getDate() + i);
    return { date: ymd(d), dow: DOW[i], items: [] };
  });
}

watch(
  () => form.weekStart,
  (v) => {
    // 编辑模式不能重铺：会把已加载的 days 冲掉（2026-11-30 的坑）
    if (formMode.value === 'edit') return;
    form.days = v ? createDaysFor(v) : [];
  }
);

function closeForm() {
  creating.value = false;
  editingPlanId.value = null;
  formMode.value = 'create';
  formError.value = '';
}

function openCreate() {
  formMode.value = 'create';
  editingPlanId.value = null;
  creating.value = true;
  formError.value = '';
  const now = new Date();
  const daysToMon = (8 - now.getDay()) % 7 || 7;
  const next = new Date(now);
  next.setDate(next.getDate() + daysToMon);
  form.weekStart = ymd(next);
  form.days = createDaysFor(form.weekStart);   // 起始日没变时 watch 不触发，这里兜底
  form.note = '';
}

/* 把库里那份计划灌进表单。⚠️ steps/refs 是数组，表单里用多行文本编辑，
 * 提交时再拆回数组（见 submitPlan）——直接 v-model 数组会得到字符串。 */
function openEdit() {
  if (!plan.value) return;
  formMode.value = 'edit';
  editingPlanId.value = plan.value.plan_id;
  creating.value = true;
  formError.value = '';
  form.weekStart = plan.value.week_start;
  form.note = plan.value.note || '';
  form.days = (plan.value.days || []).map((d) => ({
    date: d.date,
    dow: d.dow || dowOf(d.date),
    items: (d.items || []).map((it) => ({
      subject: it.subject || '',
      minutes: it.minutes || 60,
      detail: it.detail || '',
      reason: it.reason || '',
      stepsText: (it.steps || []).join('\n'),
      refsText: (it.refs || []).join('\n'),
    })),
  }));
}

/* 编辑时补一天：接在最后一天后面；超过 31 天就提示 */
function addDay() {
  formError.value = '';
  if (!form.weekStart) return (formError.value = '先选起始日');
  if (form.days.length >= 31) return (formError.value = '一个计划最多 31 天');
  const last = form.days.length ? new Date(`${form.days[form.days.length - 1].date}T00:00:00`) : new Date(`${form.weekStart}T00:00:00`);
  const next = new Date(last);
  next.setDate(next.getDate() + 1);
  const span = Math.round((next - new Date(`${form.weekStart}T00:00:00`)) / 86400000);
  if (span < 0 || span >= 31) return (formError.value = '日期要落在起始日之后 31 天内');
  form.days.push({ date: ymd(next), dow: dowOf(ymd(next)), items: [] });
}

function dayMinutes(day) {
  return (day.items || []).reduce((n, i) => n + (Number(i.minutes) || 0), 0);
}

function splitLines(text) {
  return String(text || '')
    .split('\n')
    .map((s) => s.trim())
    .filter(Boolean);
}

async function submitPlan() {
  formError.value = '';
  if (!form.weekStart) return (formError.value = '先选起始日');

  const start = new Date(`${form.weekStart}T00:00:00`);
  const picked = [];
  let prev = '';

  for (const d of form.days) {
    if (!d.date) continue;
    const items = [];
    for (const it of d.items || []) {
      const subject = (it.subject || '').trim();
      if (!subject) continue;   // 空行直接忽略（用户加了一项没填科目）

      const minutes = Number(it.minutes);
      if (!Number.isFinite(minutes) || minutes < 15 || minutes > 240) {
        return (formError.value = `「${subject}」的时长要 15~240 分钟`);
      }
      if (subject.length > 50) return (formError.value = '科目名不能超过 50 字');
      if ((it.detail || '').length > 300) return (formError.value = '具体内容不能超过 300 字');

      const steps = splitLines(it.stepsText);
      const refs = splitLines(it.refsText);
      if (steps.length > 4) return (formError.value = '每项最多 4 条具体动作');
      if (refs.length > 3) return (formError.value = '每项最多 3 个笔记文件名');
      if ([...steps, ...refs].some((s) => s.length > 120)) {
        return (formError.value = '动作 / 笔记名每条不能超过 120 字');
      }

      items.push({
        subject,
        minutes,
        detail: (it.detail || '').trim(),
        steps,
        refs,
        reason: (it.reason || '').trim(),
      });
    }
    if (!items.length) continue;   // 这一天没排东西 = 不提交这天

    if (prev && d.date <= prev) return (formError.value = '日期必须严格递增，不能重复');
    const span = Math.round((new Date(`${d.date}T00:00:00`) - start) / 86400000);
    if (span < 0 || span >= 31) return (formError.value = '日期要落在起始日之后 31 天内');
    if (items.reduce((n, i) => n + i.minutes, 0) > 480) {
      return (formError.value = '单日合计不能超过 8 小时');
    }

    prev = d.date;
    picked.push({ date: d.date, dow: dowOf(d.date), items });
  }

  if (!picked.length) return (formError.value = '至少排一天、至少一项');
  if ((form.note || '').length > 120) return (formError.value = '备注不能超过 120 字');

  saving.value = true;
  try {
    const payload = { days: picked, note: form.note || '' };
    if (editingPlanId.value) {
      // PATCH 不支持改起始日：要换起始日就新建一份（同起始日会覆盖旧版）
      await plansApi.update(editingPlanId.value, payload);
    } else {
      await plansApi.create({ start_date: form.weekStart, space_id: app.openSpaceId, ...payload });
    }
    closeForm();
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
      plansApi.current(
        app.openSpaceId,
        activeSubject.value === 'all' || activeSubject.value === 'none'
          ? null
          : Number(activeSubject.value),
      ),
      plansApi.list(
        100,
        app.openSpaceId,
        activeSubject.value === 'all' || activeSubject.value === 'none'
          ? null
          : Number(activeSubject.value),
      ),
    ]);
    // 后端 current 不带科目时返回"最当前"的那份，所以要按选中的科目再滤一次
    const curSid = cur && cur.plan_id ? (cur.subject_id ?? null) : null;
    const match =
      activeSubject.value === 'all' ||
      (activeSubject.value === 'none' && curSid === null) ||
      String(curSid) === activeSubject.value;
    plan.value = cur && cur.plan_id && match ? cur : null;
    const sid = activeSubject.value;
    history.value = (all || []).filter((p) => {
      if (sid === 'all') return true;
      if (sid === 'none') return (p.subject_id ?? null) === null;
      return String(p.subject_id) === sid;
    });
    await loadOverview();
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

/* 2026-11-28：计划按科目分组（侧栏第二层） */
const subjectOverview = ref([]);
const activeSubject = ref('all');   // 'all' | subject_id 字符串

async function onCreateSubject(name) {
  try {
    await subjectsApi.create(app.openSpaceId, name);
    await loadOverview();
  } catch (e) {
    error.value = e.message || '新建科目失败';
  }
}

async function loadOverview() {
  if (!app.openSpaceId) return;
  try {
    subjectOverview.value = await subjectsApi.overview(app.openSpaceId);
  } catch (e) {
    subjectOverview.value = [];
  }
}

const subjectRail = computed(() => {
  const rows = subjectOverview.value;
  // ⚠️ 计数必须来自 overview（该科目全量），**不能**用 history —— 它已经被科目过滤了，
  //    否则切一次科目就把所有数字改塌（实测踩到）。
  const list = rows
    .filter((s) => s.id !== null)
    .map((s) => ({ key: String(s.id), name: s.name, n: s.plans || 0 }));
  const unc = rows.find((s) => s.id === null);
  const total = list.reduce((n, s) => n + s.n, 0) + (unc ? (unc.plans || 0) : 0);
  return [
    { key: 'all', name: '全部科目', n: total },
    ...list,
    { key: 'none', name: '未分类', n: unc ? (unc.plans || 0) : 0 },
  ];
});

function pickSubject(key) {
  activeSubject.value = key;
  load();
}

async function loadSubjects() {
  if (!app.openSpaceId) return;
  try {
    const rows = await subjectsApi.list(app.openSpaceId);
    subjectNames.value = (rows || []).map((s) => s.name);
  } catch (e) {
    subjectNames.value = [];
  }
}

onMounted(async () => {
  await load();
  await loadSubjects();
  await loadOverview();
});
watch(() => app.openSpaceId, async () => {
  await load();
  await loadSubjects();
});
</script>

<template>
  <div class="split-page">
    <aside class="split-rail">
      <SubjectRail
        flat
        v-model="activeSubject"
        :items="subjectRail"
        title="科目"
        @create="onCreateSubject"
        @update:model-value="pickSubject"
      />
    </aside>

    <div class="split-body">
      <div class="product-page--narrow">
    <header class="product-header">
      <div>
        <h1 class="product-title">学习计划</h1>
        <p class="product-subtitle">
          <template v-if="plan">
            {{ planRangeText }} · 共 {{ totalHours }} 小时 / {{ itemCount }} 项 · {{ spaceName(app.openSpaceId) }}
          </template>
          <template v-else>
            想让 AI 排，直接在「对话」里说一句，它排完会让你确认；也可以自己排一份。
          </template>
        </p>
      </div>
      <div class="plan-tools">
        <button v-if="plan" class="btn-ghost" @click="openEdit">编辑</button>
        <button class="btn-ghost" :disabled="loading" @click="load">刷新</button>
        <div class="seg">
          <button class="seg-item" :class="{ on: view === 'week' }" @click="setView('week')">周视图</button>
          <button class="seg-item" :class="{ on: view === 'list' }" @click="setView('list')">列表</button>
        </div>
        <button class="btn-ghost" @click="creating ? closeForm() : openCreate()">
          {{ creating ? '收起' : '新建计划' }}
        </button>
      </div>
    </header>

    <p v-if="error" class="plan-err">{{ error }}</p>

    <!-- 新建 / 编辑表单 -->
    <section v-if="creating" class="plan-form">
      <div class="pf-title">
        <b>{{ editingPlanId ? `编辑计划 #${editingPlanId}` : '新建计划' }}</b>
        <span v-if="editingPlanId">起始日不可改；要换起始日就新建一份（同起始日会覆盖旧版）</span>
      </div>
      <div class="pf-row">
        <label>起始日（不必是周一）
          <input v-model="form.weekStart" type="date" :disabled="!!editingPlanId" />
        </label>
        <label class="grow">备注
          <input v-model="form.note" maxlength="120" placeholder="例如：总计 8 小时，周末留给复盘" />
        </label>
      </div>

      <div v-for="(d, di) in form.days" :key="di" class="pf-day">
        <div class="pf-day-hd">
          <b>{{ dowOf(d.date) }}</b>
          <input v-model="d.date" class="pf-date" type="date" @change="d.dow = dowOf(d.date)" />
          <i>{{ dayMinutes(d) }} 分钟</i>
        </div>
        <div v-for="(it, ii) in d.items" :key="ii" class="pf-item-wrap">
          <div class="pf-item">
            <input v-model="it.subject" class="w-sub" placeholder="科目" maxlength="50" list="subject-options" />
            <input v-model.number="it.minutes" class="w-min" type="number" min="15" max="240" step="5" />
            <input v-model="it.detail" class="grow" placeholder="具体学什么（章节/知识点）" maxlength="300" />
            <input v-model="it.reason" class="grow" placeholder="为什么排这项（可空）" maxlength="120" />
            <button class="pf-x" title="删掉这项" @click="d.items.splice(ii, 1)">×</button>
          </div>
          <div class="pf-item-extra">
            <textarea v-model="it.stepsText" rows="2" placeholder="具体动作，每行一条（最多 4 条）"></textarea>
            <textarea v-model="it.refsText" rows="2" placeholder="笔记文件名，每行一个（最多 3 个）"></textarea>
          </div>
        </div>
        <button class="pf-add" @click="d.items.push({ subject: '', minutes: 60, reason: '', detail: '', stepsText: '', refsText: '' })">＋ 加一项</button>
      </div>

      <button class="pf-add pf-add-day" @click="addDay">＋ 加一天</button>

      <p v-if="formError" class="pf-err">{{ formError }}</p>
      <div class="pf-actions">
        <button class="btn-ghost" @click="closeForm">取消</button>
        <button class="btn-ghost" :disabled="saving" @click="submitPlan">
          {{ saving ? '保存中…' : (editingPlanId ? '保存修改' : '保存计划') }}
        </button>
      </div>
    </section>

    <div v-if="loading" class="day-board">
      <div v-for="i in 7" :key="i" class="sk" style="height: 168px; border-radius: var(--r-lg)"></div>
    </div>

    <!-- 空态 -->
    <div v-else-if="!plan" class="df-empty">
      <b>这段时间还没有生效的计划</b>
      <span>
        在「对话」里说一句「帮我排下周」，AI 会查你的打卡和科目，排完让你确认；<br />
        也可以点右上角「新建计划」自己排一份。起始日不必是周一，同一周只保留一份生效计划，再存会覆盖旧版。
      </span>
    </div>

    <!-- 周视图 -->
    <template v-else>
      <div class="plan-summary">
        <div class="ps-item"><span class="ps-badge mint"><Icon name="clock" :size="13" /></span><b>{{ totalHours }}<i>h</i></b><span>本周总投入</span></div>
        <div class="ps-item"><span class="ps-badge peach"><Icon name="check" :size="13" /></span><b>{{ itemCount }}<i>项</i></b><span>安排条目</span></div>
        <div class="ps-item"><span class="ps-badge lilac"><Icon name="insight" :size="13" /></span><b>{{ days.length }}<i>天</i></b><span>有安排的天数</span></div>
        <div class="ps-note" v-if="plan.note">{{ plan.note }}</div>
      </div>

      <div v-if="view === 'week'" class="day-board">
        <article v-for="day in weekDays" :key="day.date" class="day-col" :class="{ empty: !(day.items || []).length }">
          <header class="dc-hd">
            <b>{{ day.dow }}</b>
            <span>{{ fmtDate(day.date) }}</span>
            <i>{{ dayMinutes(day) }}′</i>
          </header>
          <div class="dc-body">
            <button
              v-for="(it, i) in day.items || []"
              :key="i"
              class="ev"
              :class="toneOf(it.subject)"
              :title="it.detail || it.subject"
              @click="detailItem = { ...it, date: day.date, dow: day.dow }"
            >
              <span class="ev-s">{{ it.subject }}</span>
              <span class="ev-m">{{ it.minutes }}′</span>
              <span v-if="it.detail" class="ev-d">{{ it.detail }}</span>
              <span v-if="it.reason" class="ev-r">{{ it.reason }}</span>
            </button>
            <p v-if="!(day.items || []).length" class="dc-none">无安排</p>
          </div>
        </article>
      </div>

      <!-- 列表视图：每项一行，detail 全文，点开看详情 -->
      <div v-else class="plan-list">
        <section v-for="day in weekDays" :key="'l' + day.date" class="pl-day">
          <div class="pl-hd">
            <b>{{ day.dow }}</b>
            <span>{{ fmtDate(day.date) }}</span>
            <i>{{ dayMinutes(day) }} 分钟</i>
          </div>
          <p v-if="!(day.items || []).length" class="pl-none">无安排</p>
          <button
            v-for="(it, i) in day.items || []"
            :key="i"
            class="pl-item"
            @click="detailItem = { ...it, date: day.date, dow: day.dow }"
          >
            <span class="pl-subj" :class="toneOf(it.subject)">{{ it.subject }}</span>
            <span class="pl-main">
              <b>{{ it.detail || '（没写具体内容）' }}</b>
              <i v-if="it.reason">{{ it.reason }}</i>
            </span>
            <span class="pl-min">{{ it.minutes }}′</span>
          </button>
        </section>
      </div>

      <div v-if="otherActiveRows.length" class="plan-foot">
        <div class="product-panel" style="flex: 1">
          <div class="panel-head"><h2>其他生效计划</h2><span>{{ otherActiveRows.length }} 份</span></div>
          <p class="pf-rest">
            同一科目还有别的计划在生效（起始日不同、日期有重叠）；上面只展示覆盖今天、起始日最新的那一份。
            点一行可以查看内容，右侧垃圾桶可删除。
          </p>
          <div
            v-for="h in otherActiveRows"
            :key="h.plan_id"
            class="p-hist"
            @click="previewPlan = h"
            :title="`查看计划 #${h.plan_id}`"
          >
            <span class="pi">{{ fmtRange(h.week_start, (h.days || []).length || 1) }}</span>
            <span class="pt">生效中</span>
            <span class="pm">{{ (h.days || []).length }} 天</span>
            <button class="p-hist-x" title="删除这份计划" @click.stop="pendingDelete = h">
              <Icon name="trash" :size="12" />
            </button>
            <Icon name="book" :size="12" />
          </div>
        </div>
      </div>

      <div class="plan-foot">
        <div class="product-panel" style="flex: 1">
          <div class="panel-head"><h2>历史版本</h2><span>{{ histRows.length }} 版</span></div>
          <p v-if="!histRows.length" class="pf-rest">还没有被替换过的版本。</p>
          <div v-for="h in histRows" :key="h.plan_id" class="p-hist" @click="pendingDelete = h" :title="`删除历史版本 #${h.plan_id}`">
            <span class="pi">{{ fmtRange(h.week_start, (h.days || []).length || 1) }}</span>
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

    <!-- 没有生效计划，但可能有历史/其他版本：不能把“左边 2”变成看不见的记录 -->
    <div v-if="!loading && !plan && (histRows.length || otherActiveRows.length)" class="plan-foot">
      <div class="product-panel" style="flex: 1">
        <div v-if="otherActiveRows.length" class="panel-head">
          <h2>其他生效计划</h2><span>{{ otherActiveRows.length }} 份</span>
        </div>
        <p v-if="otherActiveRows.length" class="pf-rest">这是同一科目下其他在生效的计划。</p>
        <div
          v-for="h in otherActiveRows"
          :key="'a' + h.plan_id"
          class="p-hist"
          @click="previewPlan = h"
          :title="`查看计划 #${h.plan_id}`"
        >
          <span class="pi">{{ fmtRange(h.week_start, (h.days || []).length || 1) }}</span>
          <span class="pt">生效中</span>
          <span class="pm">{{ (h.days || []).length }} 天</span>
          <button class="p-hist-x" title="删除这份计划" @click.stop="pendingDelete = h">
            <Icon name="trash" :size="12" />
          </button>
          <Icon name="book" :size="12" />
        </div>
        <div v-if="histRows.length" class="panel-head" :style="otherActiveRows.length ? 'margin-top: 10px' : ''">
          <h2>历史版本</h2><span>{{ histRows.length }} 版</span>
        </div>
        <p v-if="histRows.length" class="pf-rest">当前没有生效计划，下面是这个科目保存过的旧版本（点一行可删除）。</p>
        <div v-for="h in histRows" :key="'h' + h.plan_id" class="p-hist" @click="pendingDelete = h" :title="`删除历史版本 #${h.plan_id}`">
          <span class="pi">{{ fmtRange(h.week_start, (h.days || []).length || 1) }}</span>
          <span class="pt">{{ h.status }}</span>
          <span class="pm">{{ (h.days || []).length }} 天</span>
          <Icon name="trash" :size="12" />
        </div>
      </div>
    </div>

    <datalist id="subject-options">
      <option v-for="n in subjectNames" :key="n" :value="n" />
    </datalist>

    <Modal
      :open="!!detailItem"
      :title="detailItem ? `${detailItem.dow || ''} ${fmtDate(detailItem.date)} · ${detailItem.subject}` : ''"
      :description="detailItem ? `时长 ${detailItem.minutes} 分钟` : ''"
      confirm-text="关闭"
      @confirm="detailItem = null"
      @cancel="detailItem = null"
    >
      <div class="dt">
        <div class="dt-row"><span>具体内容</span><p>{{ detailItem && detailItem.detail ? detailItem.detail : '（模型/表单没写具体内容）' }}</p></div>
        <div class="dt-row" v-if="detailItem && (detailItem.steps || []).length">
          <span>具体动作</span>
          <ol class="dt-steps"><li v-for="(s, i) in detailItem.steps" :key="i">{{ s }}</li></ol>
        </div>
        <div class="dt-row" v-if="detailItem && (detailItem.refs || []).length">
          <span>相关笔记</span>
          <p>{{ (detailItem.refs || []).join('、') }}</p>
        </div>
        <div class="dt-row" v-if="detailItem && detailItem.reason"><span>为什么排</span><p>{{ detailItem.reason }}</p></div>
      </div>
    </Modal>

    <Modal
      :open="!!previewPlan"
      :title="previewPlan ? `计划 #${previewPlan.plan_id}` : ''"
      :description="previewPlan ? `${fmtRange(previewPlan.week_start, (previewPlan.days || []).length || 1)} · ${(previewPlan.days || []).length} 天 · ${previewPlan.status === 'approved' ? '生效中' : '历史版本'}` : ''"
      confirm-text="关闭"
      @confirm="previewPlan = null"
      @cancel="previewPlan = null"
    >
      <div class="dt">
        <div v-for="d in previewPlan?.days || []" :key="d.date" class="dt-row">
          <span>{{ d.dow || dowOf(d.date) }} {{ fmtDate(d.date) }}</span>
          <p>{{ dayItemsText(d) }}</p>
        </div>
        <div class="dt-row" v-if="previewPlan?.note"><span>备注</span><p>{{ previewPlan.note }}</p></div>
      </div>
    </Modal>

    <Modal
      :open="!!pendingDelete"
      title="删除计划"
      :description="pendingDelete ? `计划 #${pendingDelete.plan_id}（${fmtRange(pendingDelete.week_start, (pendingDelete.days || []).length || 1)}）会被永久删除，不能恢复。` : ''"
      confirm-text="删除"
      danger
      @confirm="confirmDelete"
      @cancel="pendingDelete = null"
    />
      </div>
    </div>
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
.ev-d { font-size: 10px; opacity: 0.8; line-height: 1.5; }
.ev-r { font-size: 10px; opacity: 0.55; line-height: 1.5; }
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
.p-hist-x {
  display: inline-flex; align-items: center; justify-content: center;
  width: 22px; height: 22px; padding: 0; border: 0; border-radius: 7px;
  background: transparent; color: var(--ink-3); cursor: pointer;
}
.p-hist-x:hover { background: rgba(214, 69, 69, 0.1); color: var(--danger); }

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
.plan-form input:disabled { opacity: 0.6; cursor: not-allowed; }
.plan-form textarea {
  padding: 8px 10px; border-radius: 10px; font-size: 12px; line-height: 1.5;
  font-family: inherit; resize: vertical;
}
.pf-title { display: flex; align-items: baseline; gap: 10px; margin-bottom: 10px; }
.pf-title b { font-size: 13px; }
.pf-title span { font-size: 11px; color: var(--ink-3); }
.pf-date { width: 9.5rem; }
.pf-item-wrap { margin-bottom: 8px; padding-bottom: 8px; border-bottom: 1px dashed var(--glass-line); }
.pf-item-wrap:last-child { border-bottom: none; padding-bottom: 0; }
.pf-item-extra { display: flex; gap: 6px; margin-top: 6px; }
.pf-item-extra textarea { flex: 1; min-width: 8rem; }
.pf-add-day { margin-top: 10px; }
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

/* 视图切换 */
.seg { display: inline-flex; gap: 3px; padding: 3px; border-radius: 999px; background: rgba(20, 22, 26, 0.05); }
.seg-item {
  height: 26px; padding: 0 12px; border-radius: 999px; border: none;
  background: transparent; color: var(--ink-3); font-size: 12px; cursor: pointer;
}
.seg-item.on { background: #fff; color: var(--ink); font-weight: 550; box-shadow: 0 1px 2px rgba(20,22,26,.12); }

/* 周视图条目：可点、detail 最多两行 */
.ev { width: 100%; text-align: left; cursor: pointer; border: none; font-family: inherit; }
.ev:hover { filter: brightness(0.98); }
.ev-d {
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
}

/* 列表视图 */
.plan-list { display: flex; flex-direction: column; gap: 10px; }
.pl-day {
  padding: 12px 14px; border-radius: var(--r-lg);
  background: rgba(255, 255, 255, 0.55); border: 1px solid var(--glass-border);
}
.pl-hd { display: flex; align-items: baseline; gap: 8px; margin-bottom: 8px; }
.pl-hd b { font-size: 12.5px; }
.pl-hd span { font-size: 11px; color: var(--ink-3); }
.pl-hd i { margin-left: auto; font-style: normal; font-size: 11px; color: var(--ink-3); }
.pl-none { font-size: 11.5px; color: var(--ink-3); margin: 0; }
.pl-item {
  display: flex; align-items: flex-start; gap: 10px; width: 100%;
  padding: 9px 0; border: none; border-top: 1px solid var(--glass-line);
  background: transparent; text-align: left; cursor: pointer; font-family: inherit;
}
.pl-item:hover .pl-main b { color: var(--ink); }
.pl-subj {
  flex: none; font-size: 10.5px; font-weight: 600; padding: 3px 9px; border-radius: 999px; color: var(--ink);
}
.pl-subj.mint { background: var(--mint); }
.pl-subj.peach { background: var(--peach); }
.pl-subj.lilac { background: var(--lilac); }
.pl-subj.sky { background: var(--sky); }
.pl-subj.rose { background: var(--rose); }
.pl-main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 3px; }
.pl-main b { font-size: 12.5px; font-weight: 500; color: var(--ink-2); line-height: 1.6; }
.pl-main i { font-style: normal; font-size: 11px; color: var(--ink-3); }
.pl-min { flex: none; font-size: 11.5px; color: var(--ink-3); font-variant-numeric: tabular-nums; }

/* 详情弹窗内容 */
.dt { display: flex; flex-direction: column; gap: 12px; }
.dt-row { display: flex; flex-direction: column; gap: 4px; }
.dt-row span { font-size: 11px; letter-spacing: .06em; text-transform: uppercase; color: var(--ink-3); }
.dt-row p { margin: 0; font-size: 12.5px; line-height: 1.8; color: var(--ink); }
.dt-steps { margin: 0; padding-left: 18px; font-size: 12.5px; line-height: 1.8; color: var(--ink); }

/* 科目侧栏（2026-11-28） */
.plan-wrap{display:flex;gap:1rem;align-items:flex-start;max-width:1180px;margin:0 auto;padding:0 1rem}
.plan-rail{
  flex:none;width:150px;display:flex;flex-direction:column;gap:.15rem;
  padding:.4rem;border-radius:var(--r-lg);background:var(--surface-2);
  border:1px solid var(--surface-card-border);position:sticky;top:.5rem;
}
.pr-item{
  display:flex;align-items:center;justify-content:space-between;gap:.3rem;
  padding:.35rem .45rem;border:none;border-radius:.35rem;background:transparent;
  color:var(--text-heading-muted);font-size:.74rem;cursor:pointer;text-align:left;
}
.pr-item:hover{background:var(--surface-card)}
.pr-item.on{background:var(--surface-card);color:var(--text-heading);font-weight:600}
.pr-name{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.pr-n{font-size:.68rem;opacity:.65}
.plan-wrap .product-page--narrow{flex:1;min-width:0;padding:0}
@media (max-width: 900px){.plan-wrap{flex-direction:column}.plan-rail{width:100%;flex-direction:row;flex-wrap:wrap;position:static}}

/* 第二侧边栏布局（2026-11-28）：科目栏贴页面最左、通栏高度 */
.split-page{display:flex;align-items:stretch;min-height:100%}
.split-rail{
  flex:none;width:188px;
  position:sticky;top:0;align-self:flex-start;
  max-height:calc(100vh - 56px);overflow-y:auto;
  padding:18px 12px;
  border-right:1px solid var(--glass-line);
  background:linear-gradient(180deg, rgba(255,255,255,.35), rgba(255,255,255,0));
}
.split-body{flex:1;min-width:0}
.split-body .product-page--narrow{max-width:none;margin:0;padding:22px 28px 56px}
@media (max-width: 980px){
  .split-page{flex-direction:column}
  .split-rail{width:100%;max-height:none;position:static;border-right:none;border-bottom:1px solid var(--glass-line);padding:10px 12px}
}
</style>
