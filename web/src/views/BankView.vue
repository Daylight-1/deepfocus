<script setup>
/* 题库（2026-11-28 v2，参考 GitHub 开源项目重做）
 *
 * 借鉴：
 *  - 错笺 cuojian：一轮练习有终点（队列空/满 N 题/手动结束 → 结算页）；
 *    答错排回队尾；每次作答**重新打乱选项**（按内容判定，防背字母）。
 *  - 408-quiz：间隔复习 1/3/7/14/30/60 天 + 学习仪表盘。
 *  - exameow：AI 出题 + 练习模式 + 错题追踪。
 *
 * 页面结构：科目栏 | 主区（KPI → 练习/错题本）
 */
import { computed, onMounted, ref, watch } from 'vue';
import { app, spaceName } from '../store/app';
import { questionsApi } from '../api';
import Icon from '../components/Icon.vue';
import SubjectRail from '../components/SubjectRail.vue';
import Modal from '../components/Modal.vue';

const activeSubject = ref('all');
const tab = ref('practice');       // practice / bank / mistakes
const loading = ref(false);
const error = ref('');
const toast = ref('');

const subjectOverview = ref([]);
const pool = ref([]);              // 该科目全部题目
const due = ref([]);               // 今天该复习的错题
const mistakes = ref([]);          // 错题本全量
const openId = ref(null);          // 题库里展开的那道题（默认都不展开，答案不白给）
const openMistakeId = ref(null);   // 错题本里展开的那条
const pendingDelete = ref(null);   // 待删除的题目
const pendingDeleteMistake = ref(null);   // 待删除的错题记录
const deleting = ref(false);

function toggleQ(id) {
  openId.value = openId.value === id ? null : id;
}

function toggleMistake(id) {
  openMistakeId.value = openMistakeId.value === id ? null : id;
}

function askDeleteQuestion(q) {
  pendingDelete.value = q;
}

function askDeleteMistake(m) {
  pendingDeleteMistake.value = m;
}

async function doDeleteMistake() {
  const m = pendingDeleteMistake.value;
  if (!m || deleting.value) return;
  deleting.value = true;
  try {
    await questionsApi.removeMistake(m.id);
    pendingDeleteMistake.value = null;
    if (openMistakeId.value === m.id) openMistakeId.value = null;
    await loadAll();
    toast.value = '已从错题本移除';
    setTimeout(() => (toast.value = ''), 2000);
  } catch (e) {
    error.value = e.message || '删除失败';
  } finally {
    deleting.value = false;
  }
}

async function doDeleteQuestion() {
  const q = pendingDelete.value;
  if (!q || deleting.value) return;
  deleting.value = true;
  try {
    await questionsApi.remove(q.id);
    pendingDelete.value = null;
    if (openId.value === q.id) openId.value = null;
    await loadAll();
    toast.value = '已删除这道题';
    setTimeout(() => (toast.value = ''), 2000);
  } catch (e) {
    error.value = e.message || '删除失败';
  } finally {
    deleting.value = false;
  }
}

/* ---------- 一轮练习的状态 ---------- */
const session = ref(null);         // { queue: [...], idx, total, right, wrong, startedAt, mode }
const result = ref(null);          // 当前题的判分结果
const picked = ref(null);          // 用户点的显示下标
const count = ref(5);
const mode = ref('mixed');         // new / review / mixed

const subjectId = computed(() =>
  activeSubject.value === 'all' || activeSubject.value === 'none'
    ? null
    : Number(activeSubject.value),
);

const current = computed(() => (session.value ? session.value.queue[session.value.idx] : null));
const progress = computed(() => {
  const s = session.value;
  if (!s || !s.total) return 0;
  return Math.round((Math.min(s.idx, s.total) / s.total) * 100);
});
const accuracy = computed(() => {
  const s = session.value;
  if (!s) return 0;
  const done = s.right + s.wrong;
  return done ? Math.round((s.right / done) * 100) : 0;
});

const stats = computed(() => {
  const total = pool.value.length;
  const mastered = mistakes.value.filter((m) => m.mastery >= 2).length;
  return {
    total,
    due: due.value.length,
    wrong: mistakes.value.length,
    rate: mistakes.value.length ? Math.round((mastered / mistakes.value.length) * 100) : 0,
  };
});

const subjectRail = computed(() => {
  const rows = subjectOverview.value;
  const list = rows
    .filter((s) => s.id !== null)
    .map((s) => ({ key: String(s.id), name: s.name, n: s.questions ?? 0 }));
  const unc = rows.find((s) => s.id === null);
  const total = list.reduce((n, s) => n + s.n, 0) + (unc ? (unc.questions ?? 0) : 0);
  return [
    { key: 'all', name: '全部科目', n: total },
    ...list,
    { key: 'none', name: '未分类', n: unc ? (unc.questions ?? 0) : 0 },
  ];
});

/* ---------- 数据加载 ---------- */
async function loadAll() {
  if (!app.openSpaceId) return;
  loading.value = true;
  error.value = '';
  try {
    const [ov, qs, ms, dq] = await Promise.all([
      questionsApi.subjects(app.openSpaceId),
      questionsApi.list(app.openSpaceId, subjectId.value),
      questionsApi.mistakes(app.openSpaceId, subjectId.value),
      questionsApi.due(app.openSpaceId, subjectId.value),
    ]);
    subjectOverview.value = ov;
    pool.value = qs;
    mistakes.value = ms;
    due.value = dq;
  } catch (e) {
    error.value = e.message || '加载失败';
  } finally {
    loading.value = false;
  }
}

async function generate() {
  if (!app.openSpaceId || loading.value) return;
  loading.value = true;
  error.value = '';
  try {
    await questionsApi.generate(app.openSpaceId, subjectId.value, count.value);
    toast.value = `已生成 ${count.value} 道题`;
    setTimeout(() => (toast.value = ''), 2000);
    await loadAll();
  } catch (e) {
    error.value = e.message || '出题失败';
  } finally {
    loading.value = false;
  }
}

function pickSubject(key) {
  activeSubject.value = key;
  session.value = null;
  result.value = null;
  picked.value = null;
  loadAll();
}

/* ---------- 组一轮题 ---------- */
/* 打乱选项：参考 cuojian —— 每次作答重排，防止背「选 A」。
   这里在组队时打乱并**记住映射**，判分时换算回原始下标。 */
function shuffleQuestion(q) {
  const order = q.options.map((_, i) => i);
  for (let i = order.length - 1; i > 0; i -= 1) {
    const j = Math.floor(Math.random() * (i + 1));
    [order[i], order[j]] = [order[j], order[i]];
  }
  return {
    ...q,
    order,                                      // 显示位置 → 原始下标
    shown: order.map((i) => q.options[i]),      // 显示出来的选项
  };
}

function buildQueue() {
  const newOnes = [...pool.value].sort(() => Math.random() - 0.5);
  const reviewOnes = [...due.value].sort(() => Math.random() - 0.5);
  const take = Number(count.value);
  let pickedOnes = [];

  if (mode.value === 'review') {
    pickedOnes = reviewOnes.slice(0, take);
  } else if (mode.value === 'new') {
    pickedOnes = newOnes.slice(0, take);
  } else {
    const half = Math.ceil(take / 2);
    pickedOnes = [...reviewOnes.slice(0, half), ...newOnes.slice(0, take - half)];
    if (!pickedOnes.length) pickedOnes = newOnes.slice(0, take);
  }
  return pickedOnes.map(shuffleQuestion);
}

function startSession() {
  const queue = buildQueue();
  if (!queue.length) {
    error.value =
      mode.value === 'review'
        ? '今天没有待复习的错题，换「新题」或「混合」试试'
        : '这个科目还没有题目，先点右上角「AI 出题」';
    return;
  }
  error.value = '';
  session.value = {
    queue,
    idx: 0,
    total: queue.length,
    // 封顶：一轮最多比原题多 3 道（每道题最多回流一次），否则一直答错就永远结束不了
    cap: queue.length + Math.min(3, queue.length),
    requeued: [],
    right: 0,
    wrong: 0,
    startedAt: Date.now(),
    mode: mode.value,
  };
  result.value = null;
  picked.value = null;
  tab.value = 'practice';
}

async function choose(shownIndex) {
  const q = current.value;
  if (!q || result.value || loading.value) return;
  picked.value = shownIndex;
  loading.value = true;
  try {
    const originalIndex = q.order[shownIndex];
    // due 列表里的 `id` 是错题记录 id，判分必须用 question_id
    const res = await questionsApi.answer(q.question_id ?? q.id, originalIndex);
    result.value = res;
    if (res.correct) session.value.right += 1;
    else {
      session.value.wrong += 1;
      // 参考 cuojian：答错排回队尾，隔几道再出现一次；
      // 但**每道题只回流一次**且总数封顶，保证一轮一定结束（之前条件写错会无限加）。
      const qid = q.question_id ?? q.id;
      const s = session.value;
      if (s.queue.length < s.cap && !s.requeued.includes(qid)) {
        s.requeued.push(qid);
        s.queue.push(shuffleQuestion(q));
        s.total += 1;
      }
      await loadAll();
    }
  } catch (e) {
    error.value = e.message || '判分失败';
  } finally {
    loading.value = false;
  }
}

/* 手动结束这一轮（参考 cuojian：一轮要有终点，也可能用户想提前收工） */
function endSession() {
  const s = session.value;
  if (!s) return;
  s.idx = s.queue.length;
  result.value = null;
  picked.value = null;
}

function next() {
  const s = session.value;
  if (!s) return;
  s.idx += 1;
  result.value = null;
  picked.value = null;
  if (s.idx >= s.queue.length) {
    s.idx = s.queue.length;
  }
}

const finished = computed(
  () => session.value && session.value.idx >= session.value.queue.length,
);
const elapsedText = computed(() => {
  const s = session.value;
  if (!s) return '';
  const sec = Math.round((Date.now() - s.startedAt) / 1000);
  return `${Math.floor(sec / 60)} 分 ${sec % 60} 秒`;
});

onMounted(loadAll);
watch(() => app.openSpaceId, () => {
  session.value = null;
  loadAll();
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
        :creatable="false"
        @update:model-value="pickSubject"
      />
    </aside>

    <div class="split-body">
      <div class="product-page--narrow">
        <header class="product-header">
          <div>
            <h1 class="product-title">题库</h1>
            <p class="product-subtitle">
              AI 从你的笔记出题 · 答错自动进错题本 · 间隔复习 · {{ spaceName(app.openSpaceId) }}
            </p>
          </div>
          <div class="qb-tools">
            <div class="seg">
              <button
                v-for="n in [5, 8, 10]"
                :key="n"
                class="seg-item"
                :class="{ on: count === n }"
                @click="count = n"
              >{{ n }} 道</button>
            </div>
            <button class="btn-primary qb-gen" :disabled="loading" @click="generate">
              <Icon name="spark" :size="13" /> {{ loading ? '生成中…' : 'AI 出题' }}
            </button>
          </div>
        </header>

        <p v-if="error" class="qb-err">{{ error }}</p>
        <p v-if="toast" class="qb-toast">{{ toast }}</p>

        <!-- KPI 仪表盘 -->
        <section class="qb-kpis">
          <div class="qb-kpi"><b>{{ stats.total }}</b><span>题目总数</span></div>
          <div class="qb-kpi" :class="{ hot: stats.due > 0 }"><b>{{ stats.due }}</b><span>今日待复习</span></div>
          <div class="qb-kpi"><b>{{ stats.wrong }}</b><span>错题本</span></div>
          <div class="qb-kpi"><b>{{ stats.rate }}%</b><span>掌握率（≥2 级）</span></div>
        </section>

        <div class="qb-tabs seg">
          <button class="seg-item" :class="{ on: tab === 'practice' }" @click="tab = 'practice'">练习</button>
          <button class="seg-item" :class="{ on: tab === 'bank' }" @click="tab = 'bank'">
            题库<i>{{ pool.length }}</i>
          </button>
          <button class="seg-item" :class="{ on: tab === 'mistakes' }" @click="tab = 'mistakes'">
            错题本<i>{{ mistakes.length }}</i>
          </button>
        </div>

        <!-- ============ 练习 ============ -->
        <template v-if="tab === 'practice'">
          <!-- 未开始：选模式 -->
          <section v-if="!session" class="qb-card">
            <div class="qb-start">
              <h2>开始一轮练习</h2>
              <p>一轮有进度和结算；答错的题会排回队尾再出现一次，并进错题本。</p>
              <div class="qb-modes">
                <button
                  class="qb-mode"
                  :class="{ on: mode === 'mixed' }"
                  @click="mode = 'mixed'"
                >
                  <b>混合</b><span>待复习 + 新题</span>
                </button>
                <button class="qb-mode" :class="{ on: mode === 'new' }" @click="mode = 'new'">
                  <b>新题</b><span>随机抽题库</span>
                </button>
                <button class="qb-mode" :class="{ on: mode === 'review' }" @click="mode = 'review'">
                  <b>复习</b><span>今天该复习的（{{ stats.due }}）</span>
                </button>
              </div>
              <button class="btn-primary qb-go" @click="startSession">开始练习</button>
            </div>
          </section>

          <!-- 进行中 -->
          <section v-else-if="!finished" class="qb-card">
            <div class="qb-progress">
              <div class="qb-bar"><i :style="{ width: progress + '%' }"></i></div>
              <span>
                第 {{ session.idx + 1 }} / {{ session.total }} 题 · 对 {{ session.right }} / 错 {{ session.wrong }}
                <button class="qb-quit" @click="endSession">结束这一轮</button>
              </span>
            </div>

            <p v-if="current.source_heading" class="qb-src">出处：{{ current.source_heading }}</p>
            <h2 class="qb-stem">{{ current.stem }}</h2>

            <div class="qb-opts">
              <button
                v-for="(opt, oi) in current.shown"
                :key="oi"
                class="qb-opt"
                :class="{
                  picked: picked === oi,
                  right: result && current.order[oi] === result.answer_index,
                  wrong: result && picked === oi && !result.correct,
                }"
                :disabled="!!result"
                @click="choose(oi)"
              >
                <b>{{ 'ABCD'[oi] }}</b>
                <span>{{ opt }}</span>
              </button>
            </div>

            <div v-if="result" class="qb-result" :class="{ ok: result.correct }">
              <b>{{ result.correct ? '答对了' : '答错了 · 已加入错题本' }}</b>
              <p v-if="result.explanation">{{ result.explanation }}</p>
              <button class="btn-ghost" @click="next">
                {{ session.idx + 1 >= session.queue.length ? '看结算' : '下一题' }}
              </button>
            </div>
          </section>

          <!-- 结算 -->
          <section v-else class="qb-card qb-done">
            <h2>这一轮结束了</h2>
            <div class="qb-done-nums">
              <div><b class="ok">{{ session.right }}</b><span>答对</span></div>
              <div><b class="bad">{{ session.wrong }}</b><span>答错</span></div>
              <div><b>{{ accuracy }}%</b><span>正确率</span></div>
              <div><b>{{ elapsedText }}</b><span>用时</span></div>
            </div>
            <p class="qb-done-tip">
              答错的题已经进错题本，明天会自动出现在「今日待复习」里。
            </p>
            <div class="qb-done-act">
              <button class="btn-primary" @click="session = null; startSession()">再来一轮</button>
              <button class="btn-ghost" @click="session = null; tab = 'mistakes'">看错题本</button>
              <button class="btn-ghost" @click="session = null">回到开始</button>
            </div>
          </section>
        </template>

        <!-- ============ 题库（看所有题和答案） ============ -->
        <section v-else-if="tab === 'bank'" class="qb-card">
          <div v-if="!pool.length" class="qb-empty">
            <b>这个科目还没有题</b>
            <span>点右上角「AI 出题」，它会从该科目的笔记里出单选题。</span>
          </div>
          <article
            v-for="(q, qi) in pool"
            :key="q.id"
            class="qb-item"
            :class="{ open: openId === q.id }"
          >
            <button class="qb-item-hd" @click="toggleQ(q.id)">
              <span class="qb-item-no">{{ qi + 1 }}</span>
              <span class="qb-item-stem">{{ q.stem }}</span>
              <span class="qb-item-toggle">{{ openId === q.id ? '收起' : '看答案' }}</span>
            </button>
            <div v-if="openId === q.id" class="qb-item-body">
              <div class="qb-item-opts">
                <span
                  v-for="(opt, oi) in q.options"
                  :key="oi"
                  class="qb-item-opt"
                  :class="{ right: oi === q.answer_index }"
                >
                  <b>{{ 'ABCD'[oi] }}</b>{{ opt }}
                  <i v-if="oi === q.answer_index" class="qb-pick">正确答案</i>
                </span>
              </div>
              <p v-if="q.explanation" class="qb-item-exp">解析：{{ q.explanation }}</p>
              <p v-if="q.source_heading" class="qb-item-src">出处：{{ q.source_heading }}</p>
              <button class="qb-item-del" @click="askDeleteQuestion(q)">删除这道题</button>
            </div>
          </article>
        </section>

        <!-- ============ 错题本 ============ -->
        <section v-else class="qb-card">
          <div v-if="!mistakes.length" class="qb-empty">
            <b>错题本是空的</b>
            <span>做题答错后会自动出现在这里；答对一次掌握度升一级，间隔复习拉长。</span>
          </div>
          <article
            v-for="m in mistakes"
            :key="m.id"
            class="qb-mis"
            :class="{ open: openMistakeId === m.id }"
          >
            <button class="qb-mis-hd" @click="toggleMistake(m.id)">
              <span class="qb-mis-stem">{{ m.stem }}</span>
              <span class="qb-mastery" :class="'m' + m.mastery">
                {{ ['未掌握', '入门', '熟悉', '熟练'][m.mastery] }}
              </span>
              <span class="qb-item-toggle">{{ openMistakeId === m.id ? '收起' : '看答案' }}</span>
            </button>
            <div v-if="openMistakeId === m.id" class="qb-mis-body">
              <div class="qb-item-opts">
                <span
                  v-for="(opt, oi) in m.options"
                  :key="oi"
                  class="qb-item-opt"
                  :class="{
                    right: oi === m.answer_index,
                    wrongpick: String(oi) === String(m.wrong_answer),
                  }"
                >
                  <b>{{ 'ABCD'[oi] }}</b>{{ opt }}
                  <i v-if="oi === m.answer_index" class="qb-pick">正确答案</i>
                  <i v-else-if="String(oi) === String(m.wrong_answer)" class="qb-pick-bad">你选的</i>
                </span>
              </div>
              <p v-if="m.explanation" class="qb-mis-exp">解析：{{ m.explanation }}</p>
              <p class="qb-mis-ans">错 {{ m.wrong_count }} 次</p>
              <button class="qb-item-del" @click="askDeleteMistake(m)">从错题本移除</button>
            </div>
          </article>
        </section>
      </div>
    </div>

    <Modal
      :open="!!pendingDeleteMistake"
      title="从错题本移除？"
      :description="pendingDeleteMistake ? '只移出错题本，题目仍保留在题库里。' : ''"
      confirm-text="移除"
      cancel-text="取消"
      danger
      @confirm="doDeleteMistake"
      @cancel="pendingDeleteMistake = null"
    />

    <Modal
      :open="!!pendingDelete"
      title="删除这道题？"
      :description="pendingDelete ? '题目和它的错题记录会一起删除，无法恢复。' : ''"
      confirm-text="删除"
      cancel-text="取消"
      danger
      @confirm="doDeleteQuestion"
      @cancel="pendingDelete = null"
    />
  </div>
</template>

<style scoped>
.split-page{display:flex;align-items:stretch;min-height:100%}
.split-rail{
  flex:none;width:188px;position:sticky;top:0;align-self:flex-start;
  max-height:calc(100vh - 56px);overflow-y:auto;padding:18px 12px;
  border-right:1px solid var(--glass-line);
}
.split-body{flex:1;min-width:0}
.split-body .product-page--narrow{max-width:none;margin:0;padding:22px 28px 56px}

.qb-tools{display:flex;align-items:center;gap:10px}
.qb-gen{padding:6px 14px;font-size:13px;display:inline-flex;align-items:center;gap:6px}

/* KPI */
.qb-kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:16px 0 12px}
.qb-kpi{padding:12px 14px;border-radius:12px;background:var(--surface-card);border:1px solid var(--surface-card-border);display:flex;flex-direction:column;gap:2px}
.qb-kpi b{font-size:22px;line-height:1.1;color:var(--text-heading);font-variant-numeric:tabular-nums}
.qb-kpi span{font-size:11.5px;color:var(--text-heading-muted)}
.qb-kpi.hot b{color:#d97706}

.qb-tabs{margin:10px 0 14px}

.qb-card{padding:20px 22px;border-radius:var(--r-lg);background:var(--surface-card);border:1px solid var(--surface-card-border)}
.qb-empty{display:flex;flex-direction:column;gap:8px;padding:16px 4px;color:var(--text-heading-muted);font-size:14px}
.qb-empty b{color:var(--text-heading);font-size:15px}

/* 开始卡 */
.qb-start h2{margin:0 0 6px;font-size:18px;color:var(--text-heading)}
.qb-start p{margin:0 0 14px;font-size:13px;color:var(--text-heading-muted);line-height:1.7}
.qb-modes{display:flex;gap:10px;margin-bottom:16px;flex-wrap:wrap}
.qb-mode{flex:1;min-width:150px;text-align:left;padding:12px 14px;border-radius:10px;cursor:pointer;border:1px solid var(--surface-card-border);background:var(--surface-2);color:var(--text-heading)}
.qb-mode b{display:block;font-size:14px;margin-bottom:2px}
.qb-mode span{font-size:11.5px;color:var(--text-heading-muted)}
.qb-mode.on{border-color:var(--primary);box-shadow:inset 2px 0 0 var(--primary)}
.qb-go{padding:7px 18px}

/* 进度 */
.qb-progress{display:flex;flex-direction:column;gap:6px;margin-bottom:14px}
.qb-bar{height:6px;border-radius:999px;background:var(--surface-2);overflow:hidden}
.qb-bar i{display:block;height:100%;background:var(--primary);transition:width .25s ease}
.qb-progress span{font-size:11.5px;color:var(--text-heading-muted)}
.qb-src{font-size:11.5px;color:var(--text-heading-muted);margin:0 0 6px}
.qb-stem{margin:0 0 16px;font-size:19px;line-height:1.65;color:var(--text-heading)}

.qb-opts{display:flex;flex-direction:column;gap:10px}
.qb-opt{display:flex;gap:12px;align-items:flex-start;padding:13px 15px;border-radius:11px;cursor:pointer;border:1px solid var(--surface-card-border);background:var(--surface-2);color:var(--text-heading);font-size:14.5px;line-height:1.55;text-align:left}
.qb-opt b{flex:none;width:22px;height:22px;border-radius:6px;background:var(--surface-card);border:1px solid var(--surface-card-border);display:inline-flex;align-items:center;justify-content:center;font-size:12px;color:var(--text-heading-muted)}
.qb-opt:hover:not(:disabled){border-color:var(--primary)}
.qb-opt.picked{border-color:var(--primary)}
.qb-opt.right{border-color:#16a34a;background:rgba(22,163,74,.09)}
.qb-opt.wrong{border-color:#dc2626;background:rgba(220,38,38,.09)}

.qb-result{margin-top:16px;padding-top:14px;border-top:1px dashed var(--surface-card-border)}
.qb-result b{font-size:14px;color:#dc2626}
.qb-result.ok b{color:#16a34a}
.qb-result p{margin:8px 0 12px;font-size:13px;line-height:1.75;color:var(--text-heading-muted)}

/* 结算 */
.qb-done{text-align:center}
.qb-done h2{margin:4px 0 16px;font-size:18px;color:var(--text-heading)}
.qb-done-nums{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-bottom:14px}
.qb-done-nums b{display:block;font-size:24px;color:var(--text-heading)}
.qb-done-nums b.ok{color:#16a34a}
.qb-done-nums b.bad{color:#dc2626}
.qb-done-nums span{font-size:11.5px;color:var(--text-heading-muted)}
.qb-done-tip{font-size:12.5px;color:var(--text-heading-muted);margin:0 0 16px}
.qb-done-act{display:flex;gap:8px;justify-content:center;flex-wrap:wrap}

/* 错题本 */
.qb-mis{padding:14px 0;border-bottom:1px dashed var(--surface-card-border)}
.qb-mis:last-child{border-bottom:none}
.qb-mis-hd{
  display:flex;gap:10px;align-items:flex-start;width:100%;padding:12px 0;
  border:none;background:transparent;cursor:pointer;text-align:left;
}
.qb-mis-stem{font-size:14px;line-height:1.6;color:var(--text-heading)}
.qb-mastery{flex:none;font-size:11px;padding:2px 9px;border-radius:999px;background:var(--surface-2);color:var(--text-heading-muted);border:1px solid var(--surface-card-border)}
.qb-mastery.m0{color:#dc2626}
.qb-mastery.m3{color:#16a34a}
.qb-mis-ans{margin-top:6px;font-size:12px;color:var(--text-heading-muted)}
.qb-mis-exp{margin:6px 0 0;font-size:12px;line-height:1.7;color:var(--text-heading-muted)}

.qb-err{color:#dc2626;font-size:13px;margin:10px 0}
.qb-toast{color:#16a34a;font-size:12.5px;margin:8px 0}

@media (max-width: 980px){
  .split-page{flex-direction:column}
  .split-rail{width:100%;max-height:none;position:static;border-right:none;border-bottom:1px solid var(--glass-line)}
  .qb-kpis{grid-template-columns:repeat(2,1fr)}
}

.qb-quit{margin-left:10px;padding:2px 8px;border-radius:6px;font-size:11px;cursor:pointer;
  border:1px solid var(--surface-card-border);background:transparent;color:var(--text-heading-muted)}
.qb-quit:hover{color:var(--text-heading)}
.qb-item{padding:14px 0;border-bottom:1px dashed var(--surface-card-border)}
.qb-item:last-child{border-bottom:none}
.qb-item-stem{font-size:14px;line-height:1.65;color:var(--text-heading);margin-bottom:8px}
.qb-item-opts{display:flex;flex-direction:column;gap:4px}
.qb-item-opt{font-size:12.5px;line-height:1.6;color:var(--text-heading-muted);display:flex;gap:6px}
.qb-item-opt b{flex:none;width:16px;color:var(--text-heading-muted)}
.qb-item-opt.right{color:#16a34a}
.qb-item-opt.right b{color:#16a34a}
.qb-item-exp{margin:8px 0 0;font-size:12px;line-height:1.7;color:var(--text-heading-muted)}
.qb-item-src{margin:4px 0 0;font-size:11px;color:var(--text-heading-muted);opacity:.8}

.qb-item{padding:0;border-bottom:1px dashed var(--surface-card-border)}
.qb-item-hd{
  display:flex;align-items:flex-start;gap:10px;width:100%;padding:12px 0;
  border:none;background:transparent;cursor:pointer;text-align:left;
}
.qb-item-no{flex:none;width:20px;font-size:11.5px;color:var(--text-heading-muted);padding-top:3px;font-variant-numeric:tabular-nums}
.qb-item-hd .qb-item-stem{flex:1;min-width:0;font-size:14px;line-height:1.6;color:var(--text-heading)}
.qb-item-toggle{flex:none;font-size:11.5px;color:var(--primary);padding-top:3px;opacity:.85}
.qb-item:hover .qb-item-toggle{opacity:1}
.qb-item-body{padding:0 0 14px 30px}
.qb-pick{margin-left:auto;font-style:normal;font-size:10.5px;color:#16a34a}

.qb-item-del{
  margin-top:10px;padding:3px 10px;border-radius:7px;font-size:11.5px;cursor:pointer;
  border:1px solid var(--surface-card-border);background:transparent;color:#dc2626;
}
.qb-item-del:hover{background:rgba(220,38,38,.08)}

.qb-mis-body{padding:0 0 14px}
.qb-pick-bad{margin-left:auto;font-style:normal;font-size:10.5px;color:#dc2626}
.qb-item-opt.wrongpick{color:#dc2626}
</style>