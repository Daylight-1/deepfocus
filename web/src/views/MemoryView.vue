<script setup>
/* 记忆页（一级页面）
 *
 * 记忆是**用户资产**：AI 在对话里自动写（自动 active），这里负责"看见 / 改 / 删"。
 * 三层作用域分开看：
 *   - 全局：跨空间有效（身份、长期目标、表达偏好）
 *   - 本空间：只对这个学习空间有效（科目组成、进度结论、决策）
 *   - 本会话：只对某一次对话有效（自动提炼，暂未上线，先留标签位）
 * 为什么必须能删：记忆喂给模型后会影响后面所有回答，删不掉就等于黑箱。
 */
import { computed, onMounted, ref, watch } from 'vue';
import { memoryApi } from '../api';
import { app } from '../store/app';
import Icon from '../components/Icon.vue';
import Modal from '../components/Modal.vue';

const TABS = [
  { key: 'all', label: '全部' },
  { key: 'global', label: '全局' },
  { key: 'space', label: '本空间' },
];

const tab = ref('all');
const loading = ref(false);
const error = ref('');
const items = ref([]);

const editing = ref(null);     // 正在改的那条
const editImportance = ref(3);
const pendingDelete = ref(null);
const saving = ref(false);

const KIND_LABEL = {
  fact: '事实',
  preference: '偏好',
  decision: '决定',
  episode: '经过',
};

const spaceName = computed(() => {
  const s = (app.spaces || []).find((x) => x.id === app.openSpaceId);
  return s ? s.name : '未选择空间';
});

const grouped = computed(() => {
  const map = { global: [], space: [], session: [] };
  for (const m of items.value) (map[m.scope] || (map[m.scope] = [])).push(m);
  return map;
});

const counts = computed(() => ({
  all: items.value.length,
  global: grouped.value.global.length,
  space: grouped.value.space.length,
}));

function fmtTime(s) {
  if (!s) return '';
  const d = new Date(s);
  const pad = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

async function load() {
  loading.value = true;
  error.value = '';
  try {
    const q = { spaceId: app.openSpaceId };
    if (tab.value !== 'all') q.scope = tab.value;
    items.value = (await memoryApi.list(q)) || [];
  } catch (e) {
    error.value = e.message || '加载失败';
  } finally {
    loading.value = false;
  }
}

watch(tab, load);
watch(() => app.openSpaceId, load);

function openEdit(m) {
  editing.value = m;
  editImportance.value = m.importance || 3;
}

async function saveEdit(text) {
  if (!editing.value || !(text || '').trim()) return;
  saving.value = true;
  try {
    await memoryApi.update(editing.value.id, {
      content: text.trim(),
      importance: Number(editImportance.value),
    });
    editing.value = null;
    await load();
  } catch (e) {
    error.value = e.message || '保存失败';
  } finally {
    saving.value = false;
  }
}

async function confirmDelete() {
  if (!pendingDelete.value) return;
  saving.value = true;
  try {
    await memoryApi.remove(pendingDelete.value.id);
    pendingDelete.value = null;
    await load();
  } catch (e) {
    error.value = e.message || '删除失败';
  } finally {
    saving.value = false;
  }
}

onMounted(load);
</script>

<template>
  <div class="product-page--narrow" style="margin: 0 auto">
    <header class="product-header">
      <div>
        <h1 class="product-title">记忆</h1>
        <p class="product-subtitle">
          AI 在对话里记住的结论。全局的记忆跨空间有效；「本空间」只属于
          <b>{{ spaceName }}</b>；删掉之后不会再被用到。
        </p>
      </div>
      <button class="btn-ghost" :disabled="loading" @click="load">刷新</button>
    </header>

    <div class="mem-tabs">
      <button
        v-for="t in TABS"
        :key="t.key"
        class="mem-tab"
        :class="{ on: tab === t.key }"
        @click="tab = t.key"
      >
        {{ t.label }}<i>{{ counts[t.key] }}</i>
      </button>
    </div>

    <p v-if="error" class="mem-err">{{ error }}</p>

    <div v-if="loading" class="sk-list">
      <div v-for="i in 3" :key="'sk' + i" class="sk sk-row"></div>
    </div>

    <div v-else-if="!items.length" class="mem-empty">
      <b>还没有记忆</b>
      <span>
        在对话里说「记住……」或聊出明确结论，AI 会自动记下来。<br />
        记忆分两层作用域：跨空间的（全局）和只属于这个空间的。
      </span>
    </div>

    <template v-else>
      <!-- 全局 -->
      <section v-if="grouped.global.length" class="mem-group">
        <div class="mem-gh">全局 <i>跨空间有效</i></div>
        <div v-for="m in grouped.global" :key="m.id" class="mem-card">
          <div class="mc-top">
            <span class="mc-kind">{{ KIND_LABEL[m.kind] || m.kind }}</span>
            <span class="mc-time">{{ fmtTime(m.observed_at) }}</span>
          </div>
          <p class="mc-content">{{ m.content }}</p>
          <div class="mc-actions">
            <button class="mc-btn" @click="openEdit(m)"><Icon name="edit" :size="12" /> 改</button>
            <button class="mc-btn danger" @click="pendingDelete = m"><Icon name="trash" :size="12" /> 删</button>
            <span class="mc-imp">重要度 {{ m.importance }}/5</span>
          </div>
        </div>
      </section>

      <!-- 本空间 -->
      <section v-if="grouped.space.length" class="mem-group">
        <div class="mem-gh">本空间 <i>{{ spaceName }}</i></div>
        <div v-for="m in grouped.space" :key="m.id" class="mem-card">
          <div class="mc-top">
            <span class="mc-kind">{{ KIND_LABEL[m.kind] || m.kind }}</span>
            <span class="mc-time">{{ fmtTime(m.observed_at) }}</span>
          </div>
          <p class="mc-content">{{ m.content }}</p>
          <div class="mc-actions">
            <button class="mc-btn" @click="openEdit(m)"><Icon name="edit" :size="12" /> 改</button>
            <button class="mc-btn danger" @click="pendingDelete = m"><Icon name="trash" :size="12" /> 删</button>
            <span class="mc-imp">重要度 {{ m.importance }}/5</span>
          </div>
        </div>
      </section>
    </template>

    <!-- 编辑：一句话记忆，用带输入的弹窗（预填当前内容） -->
    <Modal
      :open="!!editing"
      title="改这条记忆"
      description="改完立即生效：下一轮对话就会用新的内容。作用域不能改（换层级请删了重记）。"
      confirm-text="保存"
      with-input
      :input-max="200"
      :input-value="editing ? editing.content : ''"
      input-placeholder="一句话结论"
      @confirm="saveEdit"
      @cancel="editing = null"
    />

    <Modal
      :open="!!pendingDelete"
      title="删掉这条记忆？"
      :description="pendingDelete ? `「${pendingDelete.content}」删掉后不会再被用到（保留在历史里可恢复）。` : ''"
      confirm-text="删除"
      danger
      @confirm="confirmDelete"
      @cancel="pendingDelete = null"
    />
  </div>
</template>

<style scoped>
.mem-tabs{display:flex;gap:.35rem;margin:0 0 .9rem}
.mem-tab{
  display:inline-flex;align-items:center;gap:.35rem;padding:.32rem .7rem;border-radius:.45rem;
  border:1px solid var(--surface-card-border);background:transparent;color:var(--text-heading-muted);
  font-size:.75rem;cursor:pointer;transition:.16s;
}
.mem-tab i{font-style:normal;font-size:.62rem;opacity:.7;font-variant-numeric:tabular-nums}
.mem-tab.on{background:color-mix(in srgb,var(--primary) 12%,transparent);border-color:color-mix(in srgb,var(--primary) 40%,transparent);color:var(--text-heading)}
.mem-group{margin-bottom:1.3rem}
.mem-gh{font-size:.72rem;color:var(--text-heading-muted);margin:0 0 .45rem;display:flex;gap:.5rem;align-items:baseline}
.mem-gh i{font-style:normal;font-size:.64rem;opacity:.7}
.mem-card{
  padding:.7rem .85rem;margin-bottom:.45rem;border-radius:.55rem;
  border:1px solid var(--surface-card-border);background:var(--surface-input-bg);
}
.mc-top{display:flex;justify-content:space-between;align-items:baseline;margin-bottom:.3rem}
.mc-kind{font-size:.62rem;padding:.05rem .35rem;border-radius:999px;background:rgba(255,255,255,.07);color:var(--text-heading-muted)}
.mc-time{font-size:.62rem;color:var(--text-heading-muted);font-variant-numeric:tabular-nums}
.mc-content{margin:0;font-size:.84rem;line-height:1.7;color:var(--text-heading)}
.mc-actions{display:flex;align-items:center;gap:.4rem;margin-top:.5rem}
.mc-btn{
  display:inline-flex;align-items:center;gap:.22rem;font-size:.66rem;padding:.16rem .45rem;border-radius:.35rem;
  border:1px solid var(--surface-card-border);background:transparent;color:var(--text-heading-muted);cursor:pointer;
}
.mc-btn:hover{color:var(--text-heading);border-color:var(--border)}
.mc-btn.danger:hover{color:#f08c8c;border-color:color-mix(in srgb,#f08c8c 40%,transparent)}
.mc-imp{margin-left:auto;font-size:.62rem;color:var(--text-heading-muted);opacity:.8}
.mem-empty{padding:2.4rem 1.2rem;text-align:center;border:1px dashed var(--surface-card-border);border-radius:.6rem}
.mem-empty b{display:block;font-size:.92rem;color:var(--text-heading);margin-bottom:.5rem}
.mem-empty span{font-size:.74rem;color:var(--text-heading-muted);line-height:1.9}
.mem-err{font-size:.76rem;color:#f08c8c;margin:0 0 .8rem}
.mem-textarea{
  width:100%;box-sizing:border-box;padding:.5rem .6rem;border-radius:.4rem;font-size:.82rem;
  border:1px solid var(--surface-card-border);background:var(--background);color:var(--text-heading);resize:vertical;
}
.mem-imp-row{display:flex;align-items:center;gap:.5rem;margin-top:.6rem;font-size:.72rem;color:var(--text-heading-muted)}
.mem-imp-row select{
  padding:.2rem .4rem;border-radius:.35rem;border:1px solid var(--surface-card-border);
  background:var(--background);color:var(--text-heading);font-size:.72rem;
}
</style>