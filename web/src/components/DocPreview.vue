<script setup>
/* 原文预览：全屏遮罩 + 可滚动正文
 * 和 Modal.vue 的区别：那个是确认框（带按钮/输入框），这个是只读长文。
 */
import { onBeforeUnmount, watch } from 'vue';
import Icon from './Icon.vue';

const props = defineProps({
  open: { type: Boolean, default: false },
  title: { type: String, default: '' },
  meta: { type: String, default: '' },
  text: { type: String, default: '' },
  loading: { type: Boolean, default: false },
  error: { type: String, default: '' },
});
const emit = defineEmits(['close']);

function onKey(e) {
  if (e.key === 'Escape') emit('close');
}

watch(
  () => props.open,
  (v) => {
    if (v) document.addEventListener('keydown', onKey);
    else document.removeEventListener('keydown', onKey);
  }
);
onBeforeUnmount(() => document.removeEventListener('keydown', onKey));
</script>

<template>
  <transition name="modal">
    <div v-if="open" class="df-mask" @click.self="emit('close')">
      <div class="df-doc" role="dialog" aria-modal="true" :aria-label="title">
        <div class="df-modal-hd">
          <h3>{{ title }}</h3>
          <button class="df-modal-x" title="关闭" @click="emit('close')">
            <Icon name="x" :size="14" />
          </button>
        </div>

        <p v-if="meta" class="df-modal-desc">{{ meta }}</p>

        <div class="df-doc-body">
          <p v-if="loading" class="df-doc-hint">正在读取原文…</p>
          <p v-else-if="error" class="df-doc-hint df-doc-err">{{ error }}</p>
          <pre v-else class="df-doc-text">{{ text }}</pre>
        </div>
      </div>
    </div>
  </transition>
</template>

<style scoped>
.df-doc {
  width: min(860px, 100%);
  max-height: 84vh;
  display: flex;
  flex-direction: column;
  padding: 1.1rem 1.15rem 1rem;
  border: 1px solid var(--surface-card-border);
  border-radius: 1rem;
  background: var(--background);
  box-shadow: 0 28px 70px rgba(0, 0, 0, 0.24), 0 2px 8px rgba(0, 0, 0, 0.08);
}

.df-doc-body {
  flex: 1;
  min-height: 0; /* 不写这句 flex 子项不会收缩，滚动条出不来 */
  margin-top: 0.75rem;
  overflow: auto;
}

.df-doc-text {
  margin: 0;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 0.82rem;
  line-height: 1.75;
  color: var(--text-heading);
  white-space: pre-wrap; /* 保留换行和缩进，同时按宽度自动折行 */
  word-break: break-word;
}

.df-doc-hint {
  margin: 0;
  font-size: 0.84rem;
  color: var(--text-heading-muted);
}

.df-doc-err {
  color: #c0392b;
}
</style>
