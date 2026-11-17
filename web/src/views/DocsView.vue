<script setup>
import { onMounted, ref } from 'vue';
import Icon from '../components/Icon.vue';
import DocPreview from '../components/DocPreview.vue';
import { docsApi } from '../api';

const docs = ref([]);
const summary = ref({ documents: 0, chunks: 0, tokens: 0 });
const loading = ref(true);
const error = ref('');

const uploading = ref(false);
const uploadError = ref('');
const dragging = ref(false);
const fileInput = ref(null);

async function load() {
  loading.value = true;
  error.value = '';
  try {
    const data = await docsApi.list();
    docs.value = data.documents || [];
    summary.value = data.summary || { documents: 0, chunks: 0, tokens: 0 };
  } catch (e) {
    error.value = e.message || '资料加载失败';
  } finally {
    loading.value = false;
  }
}

async function upload(file) {
  if (!file || uploading.value) return;
  uploading.value = true;
  uploadError.value = '';
  try {
    await docsApi.upload(file);
    await load(); // 重新拉列表，顺带更新顶部统计
  } catch (e) {
    uploadError.value = e.message || '上传失败';
  } finally {
    uploading.value = false;
    if (fileInput.value) fileInput.value.value = ''; // 允许再传同一个文件
  }
}

function onPick(e) {
  upload(e.target.files && e.target.files[0]);
}

function onDrop(e) {
  dragging.value = false;
  upload(e.dataTransfer.files && e.dataTransfer.files[0]);
}

/* source_name 形如 "LangGraph/知识点章节/03_State.md"：标题取文件名，副标题取目录 */
function nameOf(d) {
  const n = d.origin_filename || d.source_name;
  const i = n.lastIndexOf('/');
  return i >= 0 ? n.slice(i + 1) : n;
}

function dirOf(d) {
  const i = d.source_name.lastIndexOf('/');
  return i >= 0 ? d.source_name.slice(0, i) : '';
}

function extOf(d) {
  const m = /\.([a-z0-9]+)$/i.exec(d.source_name);
  return m ? m[1].toLowerCase() : 'doc';
}

/* 原文按需加载：列表里没有 raw_text（模型上 deferred，不跟着列表查） */
const preview = ref({ open: false, title: '', meta: '', text: '', loading: false, error: '' });

async function openDoc(d) {
  preview.value = {
    open: true,
    title: nameOf(d),
    meta: `${d.chunk_count} 个分块 · ${(d.token_count || 0).toLocaleString()} token`,
    text: '',
    loading: true,
    error: '',
  };
  try {
    const detail = await docsApi.detail(d.id);
    preview.value.text = detail.raw_text || '（这篇没有存原文，可能是早期灌库的）';
  } catch (e) {
    preview.value.error = e.message || '读取原文失败';
  } finally {
    preview.value.loading = false;
  }
}

onMounted(load);
</script>

<template>
  <div class="product-page--narrow" style="margin: 0 auto">
    <header class="product-header">
      <div>
        <h1 class="product-title">资料库</h1>
        <p class="product-subtitle">
          <template v-if="loading">正在读取…</template>
          <template v-else-if="error">{{ error }}</template>
          <template v-else>
            {{ summary.documents }} 份文档，{{ summary.chunks.toLocaleString() }} 个分块，
            约 {{ summary.tokens.toLocaleString() }} token
          </template>
        </p>
      </div>
    </header>

    <div
      class="upload"
      :style="{
        cursor: uploading ? 'wait' : 'pointer',
        borderColor: dragging ? 'var(--primary)' : undefined,
        opacity: uploading ? 0.7 : 1,
      }"
      @click="!uploading && fileInput.click()"
      @dragover.prevent="dragging = true"
      @dragleave.prevent="dragging = false"
      @drop.prevent="onDrop"
    >
      <div class="ico"><Icon name="upload" :size="18" /></div>
      <div class="t">
        {{ uploading ? '正在解析并入库，大文件可能要等十几秒…' : '拖入资料，或点击上传' }}
      </div>
      <div class="s">Markdown · PDF · DOCX · PPTX，单文件 20 MB 以内，同名文件会覆盖</div>
      <input
        ref="fileInput"
        type="file"
        hidden
        accept=".md,.markdown,.pdf,.docx,.pptx"
        @change="onPick"
      />
    </div>

    <p v-if="uploadError" style="margin-top: 0.6rem; font-size: 0.8rem; color: #c0392b">
      {{ uploadError }}
    </p>

    <div v-if="loading" style="margin-top: 0.75rem">
      <div v-for="i in 3" :key="i" class="doc" style="opacity: 0.4">
        <span class="ext">…</span>
        <span class="info"><span class="nm">正在加载</span></span>
      </div>
    </div>

    <div v-else-if="!docs.length" style="margin-top: 0.75rem" class="doc">
      <span class="info">
        <span class="nm">资料库是空的</span>
        <span class="sub">拖一个文件到上面，或者跑 scripts/ingest_notes.py 批量灌库</span>
      </span>
    </div>

    <div v-else style="margin-top: 0.75rem">
      <div
        v-for="d in docs"
        :key="d.source_name"
        class="doc"
        style="cursor: pointer"
        title="点击查看原文"
        @click="openDoc(d)"
      >
        <span class="ext">{{ extOf(d) }}</span>
        <span class="info">
          <span class="nm">{{ nameOf(d) }}</span>
          <span class="sub">
            <template v-if="dirOf(d)">{{ dirOf(d) }} · </template>{{ d.chunk_count }} 个分块
          </span>
        </span>
        <span class="st">已索引</span>
      </div>
    </div>

    <DocPreview v-bind="preview" @close="preview.open = false" />
  </div>
</template>
