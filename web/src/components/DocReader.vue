<script setup>
/* 资料阅读视图：全宽 markdown 正文，取代原来的弹窗
 * 原文动辄上万字，弹窗里滚着看太局促；这里给 46rem 行宽，接近正常阅读。
 */
import { onMounted, ref, watch } from 'vue';
import Icon from './Icon.vue';
import { docsApi } from '../api';
import { renderMarkdown } from '../lib/markdown';

const props = defineProps({ docId: { type: Number, required: true } });
const emit = defineEmits(['back', 'remove']);

const doc = ref(null);
const html = ref('');
const loading = ref(true);
const error = ref('');

async function load() {
  loading.value = true;
  error.value = '';
  try {
    doc.value = await docsApi.detail(props.docId);
    html.value = renderMarkdown(doc.value.raw_text || '');
  } catch (e) {
    error.value = e.message || '读取原文失败';
  } finally {
    loading.value = false;
  }
}

function nameOf(d) {
  const n = d.origin_filename || d.source_name;
  const i = n.lastIndexOf('/');
  return i >= 0 ? n.slice(i + 1) : n;
}

function dirOf(d) {
  const i = d.source_name.lastIndexOf('/');
  return i >= 0 ? d.source_name.slice(0, i) : '';
}

function when(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  const diff = Date.now() - d.getTime();
  const min = Math.floor(diff / 60000);
  if (min < 1) return '刚刚';
  if (min < 60) return `${min} 分钟前`;
  const hour = Math.floor(min / 60);
  if (hour < 24) return `${hour} 小时前`;
  const day = Math.floor(hour / 24);
  if (day < 30) return `${day} 天前`;
  return d.toLocaleDateString('zh-CN');
}

onMounted(load);
watch(() => props.docId, load);
</script>

<template>
  <div class="doc-reader">
    <button class="reader-back" @click="emit('back')">← 资料库</button>

    <p v-if="loading" class="reader-hint">正在读取原文…</p>
    <p v-else-if="error" class="reader-hint reader-err">{{ error }}</p>

    <template v-else>
      <h1 class="reader-title">{{ nameOf(doc) }}</h1>
      <p class="reader-meta">
        <template v-if="dirOf(doc)">{{ dirOf(doc) }} · </template>
        {{ doc.chunk_count }} 个分块 · {{ doc.token_count.toLocaleString() }} token ·
        {{ when(doc.updated_at) }}更新
      </p>

      <div v-if="html" class="markdown-body" v-html="html"></div>
      <p v-else class="reader-hint">这篇没有存原文（早期灌库的文档）。</p>

      <div class="reader-ft">
        <button class="reader-del" @click="emit('remove', doc)">
          <Icon name="trash" :size="13" />
          删除这篇
        </button>
      </div>
    </template>
  </div>
</template>

<style scoped>
.doc-reader {
  max-width: 46rem;
  margin: 0 auto;
  padding-bottom: 3rem;
}

.reader-back {
  margin-bottom: 1.4rem;
  padding: 0.3rem 0.1rem;
  font-size: 0.82rem;
  color: var(--text-heading-muted);
  background: none;
  border: none;
  cursor: pointer;
}

.reader-back:hover {
  color: var(--text-heading);
}

.reader-title {
  margin: 0;
  font-size: 1.5rem;
  line-height: 1.35;
  font-weight: 650;
  letter-spacing: -0.015em;
  color: var(--text-title);
  word-break: break-word;
}

.reader-meta {
  margin: 0.5rem 0 1.8rem;
  padding-bottom: 1.2rem;
  font-size: 0.78rem;
  color: var(--text-heading-muted);
  border-bottom: 1px solid var(--border);
}

.reader-hint {
  margin: 1rem 0;
  font-size: 0.85rem;
  color: var(--text-heading-muted);
}

.reader-err {
  color: #c0392b;
}

.reader-ft {
  margin-top: 2.5rem;
  padding-top: 1.2rem;
  border-top: 1px solid var(--border);
}

.reader-del {
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
  padding: 0.4rem 0.75rem;
  font-size: 0.8rem;
  color: #c0392b;
  background: transparent;
  border: 1px solid color-mix(in srgb, #c0392b 32%, transparent);
  border-radius: 0.5rem;
  cursor: pointer;
  transition: background 0.15s ease;
}

.reader-del:hover {
  background: color-mix(in srgb, #c0392b 8%, transparent);
}
</style>
