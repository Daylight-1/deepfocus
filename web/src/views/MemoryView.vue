<script setup>
/* 记忆页（2026-11-26 v3）
 * 参考图 3 的形态：左侧分组列表 + 右侧详情面板 + 带计数的分段控件。
 * 语义：记忆是用户资产 —— AI 自动写（active），这里负责看见 / 改 / 删。
 * 三层作用域：全局（跨空间）/ 本空间 / 本会话。
 */
import { computed, onMounted, ref, watch } from 'vue';
import { memoryApi } from '../api';
import { app, spaceName } from '../store/app';
import Icon from '../components/Icon.vue';
import Modal from '../components/Modal.vue';

const SEGS = [
  { key: 'all', label: '全部' },
  { key: 'global', label: '全局' },
  { key: 'space', label: '本空间' },
];

const tab = ref('all');
const loading = ref(false);
const error = ref('');
const items = ref([]);
const selected = ref(null);

const editing = ref(null);
const pendingDelete = ref(null);
const saving = ref(false);

const KIND_LABEL = { fact: '事实', preference: '偏好', decision: '决定', episode: '经过' };
const SCOPE_LABEL = { global: '全局', space: '本空间', session: '本会话' };

const spaceLabel = computed(() => spaceName(app.openSpaceId) || '未选择空间');

const counts = computed(() => ({
  all: items.value.length,
  global: items.value.filter((m) => m.scope === 'global').length,
  space: items.value.filter((m) => m.scope === 'space').length,
}));

const grouped = computed(() => {
  const map = { global: [], space: [], session: [] };
  for (const m of items.value) (map[m.scope] || (map[m.scope] = [])).push(m);
  return map;
});

const visible = computed(() => {
  if (tab.value === 'global') return grouped.value.global;
  if (tab.value === 'space') return grouped.value.space;
  return items.value;
});

function scopeLabel(s) {
  return SCOPE_LABEL[s] || s;
}

function fmtTime(s) {
  if (!s) return '—';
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
    if (selected.value) {
      selected.value = items.value.find((m) => m.id === selected.value.id) || null;
    }
    if (!selected.value && items.value.length) selected.value = items.value[0];
  } catch (e) {
    error.value = e.message || '加载失败';
  } finally {
    loading.value = false;
  }
}

watch(tab, load);
watch(() => app.openSpaceId, load);

async function saveEdit(text) {
  if (!editing.value || !(text || '').trim()) return;
  saving.value = true;
  try {
    await memoryApi.update(editing.value.id, { content: text.trim() });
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
    if (selected.value && selected.value.id === pendingDelete.value.id) selected.value = null;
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
  <div class="product-page--narrow">
    <header class="product-header">
      <div>
        <h1 class="product-title">记忆</h1>
        <p class="product-subtitle">
          AI 在对话里记住的结论。全局的跨空间有效；「本空间」只属于 {{ spaceLabel }}。删掉之后不会再被用到。
        </p>
      </div>
      <button class="btn-ghost" :disabled="loading" @click="load">刷新</button>
    </header>

    <p v-if="error" class="mem-err">{{ error }}</p>

    <div class="mem-bar">
      <div class="seg">
        <button
          v-for="s in SEGS"
          :key="s.key"
          class="seg-item"
          :class="{ on: tab === s.key }"
          @click="tab = s.key"
        >
          {{ s.label }}<i>{{ counts[s.key] }}</i>
        </button>
      </div>
      <span class="mem-hint">记忆由 AI 自动写入；这里只负责看、改、删</span>
    </div>

    <div v-if="loading" class="mem-layout">
      <div class="sk" style="height: 320px; border-radius: var(--r-lg)"></div>
      <div class="sk" style="height: 220px; border-radius: var(--r-lg)"></div>
    </div>

    <div v-else-if="!items.length" class="df-empty">
      <b>还没有记忆</b>
      <span>
        在对话里说「记住……」或聊出明确结论，AI 会自动记下来。<br />
        记忆分两层作用域：跨空间的（全局）和只属于这个空间的。
      </span>
    </div>

    <div v-else class="mem-layout">
      <div class="mem-list">
        <template v-if="tab === 'all'">
          <template v-for="scope in ['global', 'space', 'session']" :key="scope">
            <template v-if="grouped[scope].length">
              <div class="mem-gh">
                {{ scopeLabel(scope) }}<i>{{ scope === 'global' ? '跨空间有效' : scope === 'space' ? spaceLabel : '' }}</i>
              </div>
              <button
                v-for="m in grouped[scope]"
                :key="m.id"
                class="mem-row"
                :class="{ on: selected && selected.id === m.id }"
                @click="selected = m"
              >
                <span class="mr-dot" :class="m.scope"></span>
                <span class="mr-txt">
                  <b>{{ m.content }}</b>
                  <i>{{ KIND_LABEL[m.kind] || m.kind }} · {{ fmtTime(m.observed_at) }}</i>
                </span>
              </button>
            </template>
          </template>
        </template>

        <template v-else>
          <button
            v-for="m in visible"
            :key="m.id"
            class="mem-row"
            :class="{ on: selected && selected.id === m.id }"
            @click="selected = m"
          >
            <span class="mr-dot" :class="m.scope"></span>
            <span class="mr-txt">
              <b>{{ m.content }}</b>
              <i>{{ KIND_LABEL[m.kind] || m.kind }} · {{ fmtTime(m.observed_at) }}</i>
            </span>
          </button>
        </template>
      </div>

      <!-- 右侧详情（参考图 3 的 Info 栏） -->
      <aside class="mem-info">
        <template v-if="selected">
          <div class="mi-hd">{{ scopeLabel(selected.scope) }}记忆</div>
          <p class="mi-content">{{ selected.content }}</p>
          <div class="mi-row"><span>作用域</span><b>{{ scopeLabel(selected.scope) }}</b></div>
          <div class="mi-row"><span>类型</span><b>{{ KIND_LABEL[selected.kind] || selected.kind }}</b></div>
          <div class="mi-row"><span>重要度</span><b>{{ selected.importance }}/5</b></div>
          <div class="mi-row"><span>记录于</span><b>{{ fmtTime(selected.observed_at) }}</b></div>
          <div class="mi-tags">
            <span class="mtag">{{ selected.scope === 'space' ? spaceLabel : '全局' }}</span>
            <span class="mtag">{{ KIND_LABEL[selected.kind] || selected.kind }}</span>
          </div>
          <div class="mi-act">
            <button class="btn-ghost" style="flex: 1" @click="editing = selected">
              <Icon name="edit" :size="12" /> 改
            </button>
            <button class="btn-ghost danger" @click="pendingDelete = selected">
              <Icon name="trash" :size="12" /> 删
            </button>
          </div>
        </template>
        <p v-else class="mi-empty">点左边任意一条，这里会显示它的详情。</p>
      </aside>
    </div>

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
      :description="pendingDelete ? `「${pendingDelete.content}」删掉后不会再被用到。` : ''"
      confirm-text="删除"
      danger
      @confirm="confirmDelete"
      @cancel="pendingDelete = null"
    />
  </div>
</template>

<style scoped>
.mem-err { font-size: 12.5px; color: var(--danger); margin: 0 0 10px; }

.mem-bar { display: flex; align-items: center; gap: 12px; margin-bottom: 12px; }
.seg { display: inline-flex; gap: 4px; padding: 3px; border-radius: var(--r-pill); background: rgba(20, 22, 26, 0.05); }
.seg-item {
  display: inline-flex; align-items: center; gap: 6px;
  height: 28px; padding: 0 12px; border-radius: 999px; border: none;
  background: transparent; color: var(--ink-2); font-size: 12px; cursor: pointer; transition: 140ms;
}
.seg-item:hover { color: var(--ink); }
.seg-item.on { background: #fff; color: var(--ink); font-weight: 550; box-shadow: 0 1px 3px rgba(20, 22, 26, 0.1); }
.seg-item i { font-style: normal; font-size: 10.5px; color: var(--ink-3); font-variant-numeric: tabular-nums; }
.mem-hint { font-size: 11.5px; color: var(--ink-3); }

.mem-layout { display: grid; grid-template-columns: minmax(0, 1fr) 268px; gap: 14px; align-items: start; }
.mem-list {
  display: flex; flex-direction: column; gap: 4px;
  padding: 8px; border-radius: var(--r-lg);
  background: rgba(255, 255, 255, 0.5);
  border: 1px solid var(--glass-border);
  max-height: 520px; overflow-y: auto;
}
html[data-scene="dark"] .mem-list { background: rgba(255, 255, 255, 0.05); }
.mem-gh {
  display: flex; align-items: baseline; gap: 8px;
  font-size: 10.5px; letter-spacing: 0.08em; text-transform: uppercase;
  color: var(--ink-3); padding: 10px 10px 6px;
}
.mem-gh i { font-style: normal; letter-spacing: 0; text-transform: none; font-size: 10.5px; opacity: 0.8; }
.mem-row {
  display: flex; align-items: flex-start; gap: 10px;
  padding: 10px 12px; border-radius: 12px;
  border: 1px solid transparent; background: transparent;
  text-align: left; cursor: pointer; transition: background 140ms, border-color 140ms;
}
.mem-row:hover { background: rgba(255, 255, 255, 0.7); }
.mem-row.on { background: #fff; border-color: rgba(20, 22, 26, 0.12); box-shadow: 0 1px 3px rgba(20, 22, 26, 0.06); }
html[data-scene="dark"] .mem-row.on { background: rgba(255, 255, 255, 0.08); }
.mr-dot { width: 7px; height: 7px; border-radius: 50%; margin-top: 7px; flex: none; }
.mr-dot.global { background: #7b6fd1; }
.mr-dot.space { background: #4fa87c; }
.mr-dot.session { background: #e08a5b; }
.mr-txt { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
.mr-txt b {
  font-size: 12.5px; font-weight: 500; color: var(--ink); line-height: 1.55;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
}
.mr-txt i { font-style: normal; font-size: 10.5px; color: var(--ink-3); }

.mem-info {
  padding: 16px; border-radius: var(--r-lg);
  background: rgba(255, 255, 255, 0.55);
  border: 1px solid var(--glass-border);
  position: sticky; top: 8px;
}
html[data-scene="dark"] .mem-info { background: rgba(255, 255, 255, 0.05); }
.mi-hd { font-size: 10.5px; letter-spacing: 0.08em; text-transform: uppercase; color: var(--ink-3); margin-bottom: 10px; }
.mi-content { font-size: 13px; line-height: 1.75; color: var(--ink); margin-bottom: 12px; }
.mi-row { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; padding: 6px 0; font-size: 11.5px; color: var(--ink-3); border-bottom: 1px solid var(--glass-line); }
.mi-row b { font-weight: 550; color: var(--ink-2); }
.mi-tags { display: flex; gap: 6px; flex-wrap: wrap; margin: 10px 0; }
.mtag { font-size: 10px; padding: 3px 8px; border-radius: 999px; background: rgba(20, 22, 26, 0.05); color: var(--ink-3); }
.mi-act { display: flex; gap: 6px; margin-top: 8px; }
.btn-ghost.danger { color: var(--danger); }
.mi-empty { font-size: 11.5px; color: var(--ink-3); line-height: 1.8; }

@media (max-width: 1000px) {
  .mem-layout { grid-template-columns: 1fr; }
  .mem-info { position: static; }
  .mem-list { max-height: none; }
}
</style>