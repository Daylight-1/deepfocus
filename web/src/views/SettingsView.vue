<script setup>
/* 设置页（2026-11-26）
 * 四块：账号 / 模型（自带 Key，BYOK） / 空间 / 外观。
 * 左下角入口从「退出登录」改成「设置」——退出登录收进这里，避免误点就掉线。
 */
import { computed, onMounted, ref } from 'vue';
import { app, createSpace, loadSpaces, loadConversations, setScene } from '../store/app';
import { modelsApi, settingsApi } from '../api';
import Icon from '../components/Icon.vue';
import Modal from '../components/Modal.vue';

const llm = ref({ configured: false, source: 'server', api_key_mask: null, base_url: '', model: '' });
const loading = ref(true);
const error = ref('');
const saving = ref(false);
const toast = ref('');
let toastTimer = null;

const form = ref({ api_key: '', base_url: '', model: '', model_group: '' });
const picked = ref([]);        // 勾选中的（未确认）
const modelSearch = ref('');   // 可用模型列表的搜索
const thinkEnabled = ref(true);
const clearing = ref(false);
const creatingSpace = ref(false);

/* Key 可用模型（只读预览） */
const available = ref([]);
const enabled = ref([]);
let saveTimer = null;
const fetchingAvail = ref(false);
const availError = ref('');

function flash(text) {
  toast.value = text;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (toast.value = ''), 2200);
}

const sourceLabel = computed(() =>
  llm.value.configured ? `你自己的 Key（${llm.value.api_key_mask}）` : '服务端默认 Key'
);

async function load() {
  loading.value = true;
  error.value = '';
  try {
    const cfg = await settingsApi.getLlm();
    llm.value = cfg;
    form.value.base_url = cfg.base_url || '';
    form.value.model = cfg.model || '';
    thinkEnabled.value = cfg.thinking_enabled !== false;
    enabled.value = cfg.enabled_models || [];
    picked.value = [...enabled.value];
    form.value.model_group = cfg.model_group || '';
  } catch (e) {
    error.value = e.message || '加载失败';
  } finally {
    loading.value = false;
  }
}

async function saveKey() {
  const key = form.value.api_key.trim();
  /* 允许只改 base_url / 分组标签；只有全空时才拦一下 */
  if (!key && !llm.value.configured && !form.value.base_url.trim() && !form.value.model_group.trim()) {
    error.value = '先填 API Key（第一次配置需要）';
    return;
  }
  const payload = {
    base_url: form.value.base_url.trim() || null,
    model: form.value.model.trim() || null,
    model_group: form.value.model_group.trim() || null,
  };
  if (key) payload.api_key = key;
  saving.value = true;
  error.value = '';
  try {
    llm.value = await settingsApi.saveLlm(payload);
    form.value.api_key = '';
    flash('已保存，下一轮对话起生效');
  } catch (e) {
    error.value = e.message || '保存失败';
  } finally {
    saving.value = false;
  }
}

async function fetchAvailable() {
  fetchingAvail.value = true;
  availError.value = '';
  try {
    const res = await modelsApi.available();
    available.value = res.models || [];
  } catch (e) {
    availError.value = e.message || '获取失败';
    available.value = [];
  } finally {
    fetchingAvail.value = false;
  }
}




const dirty = computed(() => {
  const a = [...picked.value].sort().join('\n');
  const b = [...enabled.value].sort().join('\n');
  return a !== b;
});

const filteredAvailable = computed(() => {
  const k = modelSearch.value.trim().toLowerCase();
  return k ? available.value.filter((m) => m.toLowerCase().includes(k)) : available.value;
});

function isEnabled(m) {
  return picked.value.includes(m);
}

function toggleModel(m) {
  const set = new Set(picked.value);
  if (set.has(m)) set.delete(m);
  else set.add(m);
  picked.value = [...set];
}

function selectAllModels() {
  const set = new Set(picked.value);
  filteredAvailable.value.forEach((m) => set.add(m));
  picked.value = [...set];
}

function clearAllModels() {
  picked.value = [];
}

/* 显式确认：勾选改的是草稿，点这里才写库 */
async function confirmModels() {
  try {
    llm.value = await settingsApi.saveLlm({ enabled_models: picked.value });
    enabled.value = [...picked.value];
    flash(`已保存 ${enabled.value.length} 个模型`);
  } catch (e) {
    error.value = e.message || '保存失败';
  }
}

async function toggleThinking() {
  thinkEnabled.value = !thinkEnabled.value;
  try {
    llm.value = await settingsApi.saveLlm({ thinking_enabled: thinkEnabled.value });
    flash(thinkEnabled.value ? '已开启推理（档位在聊天框里选）' : '已关闭推理');
  } catch (e) {
    thinkEnabled.value = !thinkEnabled.value;
    error.value = e.message || '保存失败';
  }
}

async function clearKey() {
  clearing.value = true;
  error.value = '';
  try {
    llm.value = await settingsApi.clearLlm();
    form.value.api_key = '';
    flash('已清除，回到服务端默认 Key');
  } catch (e) {
    error.value = e.message || '清除失败';
  } finally {
    clearing.value = false;
  }
}

async function addSpace(name) {
  creatingSpace.value = false;
  const s = await createSpace(name);
  if (s) {
    await loadSpaces();
    flash(`已新建空间「${s.name}」`);
  }
}

function go(page) {
  app.page = page;
  location.hash = page;
}

function pickScene(k) {
  setScene(k);
}

onMounted(load);
</script>

<template>
  <div class="product-page--narrow">
    <header class="product-header">
      <div>
        <h1 class="product-title">设置</h1>
        <p class="product-subtitle">账号、模型 Key、空间与外观都放这里。</p>
      </div>
      <div class="set-actions" style="margin:0">
        <button class="btn-ghost" @click="go('profile')">个人主页</button>
        <button class="btn-ghost" :disabled="loading" @click="load">刷新</button>
      </div>
    </header>

    <p v-if="error" class="set-err">{{ error }}</p>

    <!-- 模型（BYOK） -->
    <section class="product-panel set-card">
      <div class="panel-head"><h2>模型与 API Key</h2><span>当前：{{ sourceLabel }}</span></div>
      <p class="set-tip">
        不填就用服务端默认 Key。填自己的 Key 后，对话、排计划、检索精排都走你的额度；
        Key 加密存储，接口只回掩码。
      </p>

      <label class="set-field">
        <span>API Key</span>
        <input
          v-model="form.api_key"
          type="password"
          :placeholder="llm.configured ? `已配置 ${llm.api_key_mask}，留空表示不修改` : 'sk-…'"
          autocomplete="off"
        />
      </label>
      <div class="set-grid">
        <label class="set-field">
          <span>Base URL</span>
          <input v-model="form.base_url" placeholder="https://dashscope.aliyuncs.com/compatible-mode/v1" />
        </label>
        <label class="set-field">
          <span>推理（思考过程）</span>
          <button class="switch" :class="{ on: thinkEnabled }" @click="toggleThinking">
            <i></i>
          </button>
        </label>
      </div>
      <p class="set-tip">开启后，具体档位（off / low / medium / high）在聊天输入框里选。</p>

      <label class="set-field">
        <span>分组标签（可空，例如「阿里」）</span>
        <input v-model="form.model_group" placeholder="阿里" maxlength="40" />
      </label>

      <div class="set-actions">
        <button class="btn-ghost" :disabled="saving" @click="saveKey">
          {{ saving ? '保存中…' : '保存 Key' }}
        </button>
        <button v-if="llm.configured" class="btn-ghost danger" :disabled="clearing" @click="clearKey">
          清除我的 Key
        </button>
        <button class="btn-ghost" :disabled="fetchingAvail" @click="fetchAvailable">
          {{ fetchingAvail ? '获取中…' : '获取可用模型' }}
        </button>
      </div>
      <p v-if="availError" class="set-err">{{ availError }}</p>

      <div v-if="available.length" class="avail">
        <div class="avail-hd">
          <span>这个 Key 能用 {{ available.length }} 个模型，勾选后点「确认」才会生效</span>
          <span class="avail-acts">
            <button class="avail-mini" @click="selectAllModels">全选</button>
            <button class="avail-mini" @click="clearAllModels">清空</button>
            <button class="avail-mini primary" :class="{ dirty }" :disabled="!dirty" @click="confirmModels">
              {{ dirty ? '确认（已选 ' + picked.length + '）' : '已保存' }}
            </button>
          </span>
        </div>
        <input v-model="modelSearch" class="avail-search" placeholder="搜索模型…" />
        <div class="avail-list">
          <label v-for="m in filteredAvailable" :key="m" class="avail-row" :class="{ on: isEnabled(m) }">
            <input type="checkbox" :checked="isEnabled(m)" @change="toggleModel(m)" />
            <span class="avail-name">{{ m }}</span>
          </label>
        </div>
      </div>
    </section>

    <!-- 空间 -->
    <section class="product-panel set-card">
      <div class="panel-head"><h2>学习空间</h2><span>{{ app.spaces.length }} 个</span></div>
      <div v-for="s in app.spaces" :key="s.id" class="set-row">
        <span class="set-k">{{ s.name }}</span>
        <b class="set-v">{{ s.id === app.openSpaceId ? '当前' : '' }}</b>
      </div>
      <div class="set-actions">
        <button class="btn-ghost" @click="creatingSpace = true"><Icon name="plus" :size="12" /> 新建空间</button>
      </div>
      <p class="set-tip">删除空间会连同里面的资料/对话/计划一起处理 —— 删除策略还没定，先不在界面上开放。</p>
    </section>

    <!-- 外观 -->
    <section class="product-panel set-card">
      <div class="panel-head"><h2>外观</h2><span>立即生效</span></div>
      <div class="set-actions">
        <div class="seg">
          <button class="seg-item" :class="{ on: app.scene !== 'dark' }" @click="pickScene('white')">亮色</button>
          <button class="seg-item" :class="{ on: app.scene === 'dark' }" @click="pickScene('dark')">暗色</button>
        </div>
      </div>
    </section>

    <transition name="fade">
      <div v-if="toast" class="df-toast">{{ toast }}</div>
    </transition>

    <Modal
      :open="creatingSpace"
      title="新建学习空间"
      description="一个空间 = 一套独立的记忆：资料、对话、打卡、计划、记忆互不影响。"
      confirm-text="创建"
      with-input
      :input-max="30"
      input-placeholder="例如：考研 / 毕设 / 工作项目"
      @confirm="addSpace"
      @cancel="creatingSpace = false"
    />
  </div>
</template>

<style scoped>
.set-err { font-size: 12.5px; color: var(--danger); margin: 0 0 10px; }
.set-card { margin-bottom: 12px; }
.set-row {
  display: flex; align-items: baseline; justify-content: space-between;
  gap: 12px; padding: 8px 0; border-bottom: 1px solid var(--glass-line); font-size: 12.5px;
}
.set-row:last-of-type { border-bottom: none; }
.set-k { color: var(--ink-3); }
.set-v { color: var(--ink); font-weight: 550; }
.set-tip { font-size: 11.5px; color: var(--ink-3); line-height: 1.8; margin: 0 0 12px; }
.set-field { display: flex; flex-direction: column; gap: 5px; margin-bottom: 10px; }
.set-field span { font-size: 11px; color: var(--ink-3); }
.set-field input {
  height: 36px; padding: 0 12px; border-radius: 10px; font-size: 12.5px;
}
.set-grid { display: grid; grid-template-columns: 1.4fr 1fr; gap: 10px; }
.set-actions { display: flex; gap: 8px; align-items: center; margin-top: 10px; flex-wrap: wrap; }
.btn-ghost.danger { color: var(--danger); }
.seg { display: inline-flex; gap: 3px; padding: 3px; border-radius: 999px; background: rgba(20, 22, 26, 0.05); }
.seg-item {
  height: 26px; padding: 0 14px; border-radius: 999px; border: none;
  background: transparent; color: var(--ink-3); font-size: 12px; cursor: pointer;
}
.seg-item.on { background: #fff; color: var(--ink); font-weight: 550; box-shadow: 0 1px 2px rgba(20,22,26,.12); }
.df-toast {
  position: fixed; left: 50%; bottom: 88px; transform: translateX(-50%);
  padding: 0.55rem 1.1rem; border-radius: 999px;
  background: rgba(20, 22, 26, 0.86); color: #fff; font-size: 0.85rem;
  z-index: 90; pointer-events: none;
}
.fade-enter-active, .fade-leave-active { transition: opacity .2s ease; }
.fade-enter-from, .fade-leave-to { opacity: 0; }
@media (max-width: 900px) { .set-grid { grid-template-columns: 1fr; } }

.avail { margin-top: 12px; }
.avail-hd { font-size: 11.5px; color: var(--ink-3); margin-bottom: 8px; }
.avail-list { display: flex; flex-wrap: wrap; gap: 6px; max-height: 180px; overflow-y: auto; }
.avail-item {
  display: inline-flex; align-items: center; gap: 4px;
  height: 26px; padding: 0 10px; border-radius: 999px;
  border: 1px solid var(--glass-line); background: rgba(255, 255, 255, 0.7);
  color: var(--ink-2); font-size: 11.5px; cursor: pointer;
}
.avail-item:hover { background: #fff; color: var(--ink); }
.model-row {
  display: flex; align-items: center; gap: 10px;
  padding: 8px 0; border-bottom: 1px solid var(--glass-line); font-size: 12.5px;
}
.model-row:last-of-type { border-bottom: none; }
.mr-name { color: var(--ink); font-weight: 550; }
.mr-meta { margin-left: auto; font-size: 11px; color: var(--ink-3); }
.mr-del { width: 24px; height: 24px; border-radius: 7px; border: none; background: transparent; color: var(--ink-3); cursor: pointer; }
.mr-del:hover { background: var(--rose); color: var(--danger); }

/* 开关 */
.switch {
  width: 44px; height: 24px; padding: 2px; flex: none;
  border-radius: 999px; border: 1px solid var(--glass-line);
  background: rgba(20, 22, 26, 0.12); cursor: pointer;
  display: inline-flex; align-items: center;
  transition: background 160ms;
}
.switch i {
  width: 18px; height: 18px; border-radius: 50%;
  background: #fff; box-shadow: 0 1px 2px rgba(0,0,0,.2);
  transform: translateX(0); transition: transform 180ms cubic-bezier(.22,.61,.36,1);
}
.switch.on { background: var(--accent-solid); }
.switch.on i { transform: translateX(20px); }
html[data-scene="dark"] .switch { background: rgba(255, 255, 255, 0.16); }
html[data-scene="dark"] .switch.on { background: var(--accent-solid); }

.avail { margin-top: 12px; }
.avail-hd {
  display: flex; align-items: center; justify-content: space-between; gap: 10px;
  font-size: 11.5px; color: var(--ink-3); margin-bottom: 8px;
}
.avail-acts { display: inline-flex; gap: 6px; flex: none; }
.avail-mini {
  height: 22px; padding: 0 9px; border-radius: 999px;
  border: 1px solid var(--glass-line); background: rgba(255,255,255,.7);
  color: var(--ink-2); font-size: 11px; cursor: pointer;
}
.avail-mini:hover { background: #fff; color: var(--ink); }
/* 列表固定高度、内部滚动，不再铺一大片 */
.avail-list {
  display: flex; flex-direction: column; gap: 2px;
  flex-wrap: nowrap;      /* 旧样式有 wrap：column+wrap 会横向排成列，永远不纵向滚动 */
  max-height: 300px; overflow-y: auto; overflow-x: hidden;
  padding: 4px; border-radius: 10px;
  border: 1px solid var(--glass-line); background: rgba(255,255,255,.45);
}
.avail-row {
  flex: none;   /* 关键：column flex 里不加会把 191 行压扁，永远滚不起来 */
  display: flex; align-items: center; gap: 9px;
  padding: 6px 9px; border-radius: 8px; cursor: pointer;
  font-size: 12px; color: var(--ink-2);
}
.avail-row:hover { background: rgba(20, 22, 26, 0.05); color: var(--ink); }
.avail-row.on { background: rgba(20, 22, 26, 0.07); color: var(--ink); font-weight: 550; }
.avail-row input { accent-color: var(--accent-solid); width: 14px; height: 14px; }
.avail-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

.avail-search {
  width: 100%; box-sizing: border-box; height: 32px; padding: 0 11px; margin-bottom: 8px;
  border-radius: 9px; border: 1px solid var(--glass-line); background: var(--surface-2);
  color: var(--ink); font-size: 12px;
}
.avail-mini.primary { border-color: var(--accent-solid); color: var(--accent-solid); font-weight: 600; }
.avail-mini.primary:disabled { opacity: .55; cursor: default; }
</style>