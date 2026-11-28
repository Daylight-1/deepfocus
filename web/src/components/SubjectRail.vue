<script setup>
/* 科目侧栏（2026-11-28）
 *
 * 为什么抽成组件：对话 / 资料 / 计划 / 题库 四处都要「科目 → 条目」的两级列表，
 * 各写一份必然样式漂移（第一版就是三份 150px 小字，用户反馈"太小"）。
 *
 * 用法：
 *   <SubjectRail v-model="activeKey" :items="railItems" title="资料" @create="onCreateSubject" />
 * items: [{ key, name, n }]；key 用字符串（'all' / 'none' / 数字 id 的字符串形式）。
 */
import { ref } from 'vue';

const props = defineProps({
  items: { type: Array, default: () => [] },
  modelValue: { type: String, default: 'all' },
  title: { type: String, default: '科目' },
  creatable: { type: Boolean, default: true },
  /* flat=true：贴在页面最左边、通栏（不画卡片边框），用于"第二侧边栏"布局 */
  flat: { type: Boolean, default: false },
});
const emit = defineEmits(['update:modelValue', 'create']);

const adding = ref(false);
const draft = ref('');

function pick(key) {
  emit('update:modelValue', key);
}

function startAdd() {
  adding.value = true;
  draft.value = '';
}

function cancelAdd() {
  adding.value = false;
  draft.value = '';
}

function submitAdd() {
  const name = draft.value.trim();
  if (!name) return cancelAdd();
  emit('create', name);
  adding.value = false;
  draft.value = '';
}
</script>

<template>
  <aside class="srail" :class="{ 'srail--flat': flat }">
    <div class="srail-hd">
      <span>{{ title }}</span>
      <button v-if="creatable" class="srail-add" title="新建科目" @click="startAdd">＋</button>
    </div>

    <div v-if="adding" class="srail-new">
      <input
        v-model="draft"
        class="srail-input"
        placeholder="科目名，回车确认"
        autofocus
        @keydown.enter.prevent="submitAdd"
        @keydown.esc="cancelAdd"
      />
    </div>

    <button
      v-for="s in items"
      :key="s.key"
      class="srail-item"
      :class="{ on: modelValue === s.key }"
      @click="pick(s.key)"
    >
      <span class="srail-name">{{ s.name }}</span>
      <span class="srail-n">{{ s.n }}</span>
    </button>
  </aside>
</template>

<style scoped>
.srail {
  flex: none;
  width: 188px;
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 10px 8px;
  border-radius: var(--r-lg);
  background: var(--surface-2);
  border: 1px solid var(--surface-card-border);
  position: sticky;
  top: 8px;
}

.srail-hd {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 2px 8px 8px;
  font-size: 12px;
  letter-spacing: .08em;
  color: var(--text-heading-muted);
  text-transform: uppercase;
}

.srail-add {
  width: 22px; height: 22px;
  border: 1px solid var(--surface-card-border);
  border-radius: 6px;
  background: transparent;
  color: var(--text-heading-muted);
  cursor: pointer;
  line-height: 1;
  font-size: 14px;
}
.srail-add:hover { color: var(--text-heading); background: var(--surface-card); }

.srail-new { padding: 0 4px 6px; }
.srail-input {
  width: 100%;
  padding: 6px 8px;
  font-size: 13px;
  border-radius: 6px;
  border: 1px solid var(--primary);
  background: var(--surface-card);
  color: var(--text-heading);
  outline: none;
}

.srail-item {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 8px 10px;
  border: none;
  border-radius: 8px;
  background: transparent;
  color: var(--text-heading-muted);
  font-size: 13.5px;
  line-height: 1.3;
  cursor: pointer;
  text-align: left;
}
.srail-item:hover { background: var(--surface-card); color: var(--text-heading); }
.srail-item.on {
  background: var(--surface-card);
  color: var(--text-heading);
  font-weight: 600;
  box-shadow: inset 2px 0 0 var(--primary);
}
.srail-name { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.srail-n {
  flex: none;
  min-width: 22px;
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--surface-3, rgba(0,0,0,.06));
  font-size: 11px;
  font-weight: 500;
  text-align: center;
  opacity: .8;
}

.srail--flat {
  width: 100%;
  border: none;
  border-radius: 0;
  background: transparent;
  padding: 0;
  position: static;
}
.srail--flat .srail-item { padding: 8px 10px; font-size: 13.5px; }
.srail--flat .srail-hd { padding: 4px 12px 10px; }

@media (max-width: 900px) {
  .srail { width: 100%; flex-direction: row; flex-wrap: wrap; position: static; }
  .srail-hd { width: 100%; }
}
</style>