<script setup>
/* 本周计划页：接 GET /plans/current + GET /plans + DELETE /plans/{id}
 *
 * 为什么没有"勾选完成"：`df_study_plan.days` 里只有 date/dow/items(subject,minutes,reason)，
 * 没有完成状态。以前的勾选框是假的 —— 想去掉假数据，就得等后端加字段，别在前端编一个。
 *
 * 为什么"让 AI 排"是禁用状态：`/plans/generate`（SSE + 中断确认）还没落地（P3）。
 * 与其点下去报 404，不如显式标成待上线。
 */
import { computed, onMounted, ref } from 'vue';
import { plansApi } from '../api';
import Icon from '../components/Icon.vue';
import Modal from '../components/Modal.vue';

const loading = ref(true);
const error = ref('');
const plan = ref(null); // 当前生效计划（可能不存在）
const history = ref([]); // 含 superseded 的历史
const pendingDelete = ref(null);
const deleting = ref(false);

const days = computed(() => plan.value?.days || []);
const totalMinutes = computed(() =>
  days.value.reduce((s, d) => s + (d.items || []).reduce((n, i) => n + (i.minutes || 0), 0), 0)
);
const totalHours = computed(() => (totalMinutes.value / 60).toFixed(1));
const itemCount = computed(() => days.value.reduce((n, d) => n + (d.items || []).length, 0));
const histRows = computed(() => history.value.filter((p) => p.plan_id !== plan.value?.plan_id));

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
  const p = (n) => String(n).padStart(2, '0');
  return `${p(start.getMonth() + 1)}-${p(start.getDate())} ~ ${p(end.getMonth() + 1)}-${p(end.getDate())}`;
}

function dayMinutes(day) {
  return (day.items || []).reduce((n, i) => n + (i.minutes || 0), 0);
}

async function load() {
  loading.value = true;
  error.value = '';
  try {
    const [cur, all] = await Promise.all([plansApi.current(), plansApi.list(20)]);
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
          <template v-else>AI 按你的打卡与薄弱点排的周计划，确认后才落库。</template>
        </p>
      </div>
      <div style="display: flex; gap: 0.5rem">
        <button class="btn-ghost" :disabled="loading" @click="load">刷新</button>
        <button class="btn-ghost" disabled title="AI 生成（SSE + 中断确认）待接，P3 上线">让 AI 重排</button>
      </div>
    </header>

    <p v-if="error" class="plan-err">{{ error }}</p>

    <!-- 加载骨架 -->
    <div v-if="loading" class="sk-list">
      <div v-for="i in 4" :key="'sk' + i" class="sk sk-row"></div>
    </div>

    <!-- 空态 -->
    <div v-else-if="!plan" class="plan-empty">
      <b>这周还没有生效的计划</b>
      <span>
        等 AI 生成（<code>/plans/generate</code>，P3 上线）或先手动建一份。<br />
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
.p-day {
  margin-bottom: 1.1rem;
}
.p-day-hd {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  margin: 0 0 0.45rem;
}
.p-day-hd b {
  font-size: 0.8rem;
  color: var(--text-heading);
}
.p-day-hd span {
  font-size: 0.66rem;
  color: var(--text-heading-muted);
  font-variant-numeric: tabular-nums;
}
.p-item {
  display: flex;
  align-items: flex-start;
  gap: 0.7rem;
  padding: 0.6rem 0.85rem;
  margin-bottom: 0.35rem;
  border-radius: 0.5rem;
  background: var(--surface-input-bg);
  border: 1px solid transparent;
}
.p-item .sj {
  flex: 1;
  min-width: 0;
  font-size: 0.85rem;
  color: var(--text-heading);
  line-height: 1.55;
}
.p-item .rs {
  display: block;
  margin-top: 0.15rem;
  font-size: 0.68rem;
  color: var(--text-heading-muted);
}
.p-item .mn {
  flex: none;
  font-size: 0.72rem;
  color: var(--primary);
  font-variant-numeric: tabular-nums;
}
.p-rest {
  font-size: 0.7rem;
  color: var(--text-heading-muted);
  margin: 0.15rem 0;
}
.p-note {
  margin: 0.9rem 0 0;
  padding-top: 0.75rem;
  border-top: 1px solid var(--surface-card-border);
  font-size: 0.72rem;
  color: var(--text-heading-muted);
  line-height: 1.7;
}
.plan-empty {
  padding: 2.4rem 1.2rem;
  text-align: center;
  border: 1px dashed var(--surface-card-border);
  border-radius: 0.6rem;
}
.plan-empty b {
  display: block;
  font-size: 0.92rem;
  color: var(--text-heading);
  margin-bottom: 0.5rem;
}
.plan-empty span {
  font-size: 0.74rem;
  color: var(--text-heading-muted);
  line-height: 1.9;
}
.plan-empty code {
  font-size: 0.72rem;
  padding: 0.05rem 0.3rem;
  border-radius: 0.25rem;
  background: color-mix(in srgb, var(--primary) 12%, transparent);
  color: var(--primary);
}
.plan-err {
  font-size: 0.76rem;
  color: #f08c8c;
  margin: 0 0 0.8rem;
}
.p-hist {
  display: flex;
  align-items: center;
  gap: 0.55rem;
  padding: 0.5rem 0.6rem;
  border-radius: 0.4rem;
  font-size: 0.72rem;
  color: var(--text-heading-muted);
  cursor: pointer;
  transition: 0.16s;
}
.p-hist:hover {
  background: color-mix(in srgb, var(--primary) 7%, transparent);
}
.p-hist .pi {
  flex: 1;
  color: var(--text-heading);
  font-variant-numeric: tabular-nums;
}
.p-hist .pt {
  font-size: 0.62rem;
  padding: 0.05rem 0.35rem;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.07);
}
.p-hist .pm {
  font-variant-numeric: tabular-nums;
}
.plan-del {
  margin-top: 0.85rem;
  width: 100%;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 0.4rem;
  padding: 0.6rem;
  border-radius: 0.5rem;
  border: 1px solid var(--surface-card-border);
  background: transparent;
  color: #f08c8c;
  font-size: 0.75rem;
  cursor: pointer;
  transition: 0.16s;
}
.plan-del:hover {
  border-color: color-mix(in srgb, #f08c8c 45%, transparent);
  background: color-mix(in srgb, #f08c8c 10%, transparent);
}
</style>