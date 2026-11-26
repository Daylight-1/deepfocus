<script setup>
import { computed, onMounted, ref, watch } from 'vue';
import Icon from '../components/Icon.vue';
import DocReader from '../components/DocReader.vue';
import Modal from '../components/Modal.vue';
import { docsApi } from '../api';
import { app, spaceName } from '../store/app';

/* 资料库属于「当前空间」：空间切换后整页数据跟着换 */
const spaceLabel = computed(() => spaceName(app.openSpaceId));

/* —— 写笔记 —— */
const noteOpen = ref(false);
const noteTitle = ref('');
const noteBody = ref('');
const savingNote = ref(false);
function openNote() {
  noteOpen.value = true;
  noteTitle.value = '';
  noteBody.value = '';
  actionError.value = '';
}
async function submitNote() {
  if (!app.openSpaceId) {
    actionError.value = '先选一个学习空间';
    return;
  }
  if (!noteTitle.value.trim() || !noteBody.value.trim()) {
    actionError.value = '标题和正文都要写';
    return;
  }
  savingNote.value = true;
  actionError.value = '';
  try {
    await docsApi.createNote(app.openSpaceId, noteTitle.value.trim(), noteBody.value);
    noteOpen.value = false;
    await load();
  } catch (e) {
    actionError.value = e.message || '保存失败';
  } finally {
    savingNote.value = false;
  }
}

const docs = ref([]);
const summary = ref({ documents: 0, chunks: 0, tokens: 0 });
const loading = ref(true);
const error = ref('');
const actionError = ref('');

const uploading = ref(false);
const dragging = ref(false);
const fileInput = ref(null);

/* null = 列表视图；有值 = 正在读这篇 */
const activeId = ref(null);

const keyword = ref('');
const filtered = computed(() => {
  const k = keyword.value.trim().toLowerCase();
  if (!k) return docs.value;
  return docs.value.filter(
    (d) =>
      d.source_name.toLowerCase().includes(k) ||
      nameOf(d).toLowerCase().includes(k)
  );
});

async function load() {
  loading.value = true;
  error.value = '';
  try {
    const data = await docsApi.list(app.openSpaceId);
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
  actionError.value = '';
  try {
    await docsApi.upload(file, app.openSpaceId);
    keyword.value = '';
    await load();
  } catch (e) {
    actionError.value = e.message || '上传失败';
  } finally {
    uploading.value = false;
    if (fileInput.value) fileInput.value.value = '';
  }
}

function onPick(e) {
  upload(e.target.files && e.target.files[0]);
}

function onDrop(e) {
  dragging.value = false;
  upload(e.dataTransfer.files && e.dataTransfer.files[0]);
}

/* 左侧小标签：md / pd / pp，比原来的全写省地方 */
function badgeOf(d) {
  const m = /\.([a-z0-9]+)$/i.exec(d.source_name);
  const ext = m ? m[1].toLowerCase() : 'doc';
  return ext === 'markdown' ? 'md' : ext.slice(0, 2);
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

const confirmDel = ref({ open: false, doc: null, description: '' });

function askRemove(d) {
  confirmDel.value = {
    open: true,
    doc: d,
    description: `「${nameOf(d)}」的 ${d.chunk_count} 个分块和原文会一起删除，删除后无法恢复，也搜不到了。`,
  };
}

async function doRemove() {
  const d = confirmDel.value.doc;
  confirmDel.value.open = false;
  actionError.value = '';
  try {
    await docsApi.remove(d.id);
    if (activeId.value === d.id) activeId.value = null; // 删的正是正在看的，退回列表
    await load();
  } catch (e) {
    actionError.value = e.message || '删除失败';
  }
}

onMounted(load);
// 换空间 → 重新拉这个空间的资料
watch(() => app.openSpaceId, load);
</script>

<template>
  <div class="product-page--narrow" style="margin: 0 auto">
    <!-- 阅读视图 -->
    <DocReader
      v-if="activeId"
      :doc-id="activeId"
      @back="activeId = null"
      @remove="askRemove"
    />

    <!-- 列表视图 -->
    <template v-else>
      <header class="product-header">
        <div>
          <h1 class="product-title">资料库<span class="doc-space">· {{ spaceLabel }}</span></h1>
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

      <div class="doc-actions">
        <button class="btn-ghost" @click="openNote">写笔记</button>
        <span class="doc-hint">手写的笔记也会切块向量化，AI 一样能检索到</span>
      </div>

      <section v-if="noteOpen" class="note-editor">
        <div class="ne-hd">
          <b>写一篇笔记</b>
          <span>存进「{{ spaceLabel }}」；同标题再写一次会覆盖那一篇</span>
        </div>
        <input v-model="noteTitle" class="ne-title" maxlength="80" placeholder="标题，例如：LangGraph 中断三件事" />
        <textarea v-model="noteBody" class="ne-body" rows="8" placeholder="用 Markdown 写正文……"></textarea>
        <div class="ne-ft">
          <button class="btn-ghost" @click="noteOpen = false">取消</button>
          <button class="btn-ghost" :disabled="savingNote" @click="submitNote">
            {{ savingNote ? '保存中…' : '保存到资料库' }}
          </button>
        </div>
      </section>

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

      <p v-if="actionError" style="margin-top: 0.6rem; font-size: 0.8rem; color: #c0392b">
        {{ actionError }}
      </p>

      <div v-if="!loading && docs.length" class="search-row">
        <input
          v-model="keyword"
          class="search-box"
          type="search"
          placeholder="搜索文件名…"
        />
        <span class="search-count">
          <template v-if="keyword.trim()">{{ filtered.length }} / {{ docs.length }}</template>
        </span>
      </div>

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

      <p v-else-if="!filtered.length" class="empty-hint">
        没有匹配「{{ keyword }}」的文档
      </p>

      <div v-else style="margin-top: 0.75rem">
        <div
          v-for="d in filtered"
          :key="d.source_name"
          class="doc doc-row"
          title="点击阅读全文"
          @click="activeId = d.id"
        >
          <span class="ext">{{ badgeOf(d) }}</span>
          <span class="info">
            <span class="nm">{{ nameOf(d) }}</span>
            <span class="sub">
              <template v-if="dirOf(d)">{{ dirOf(d) }} · </template>{{ d.chunk_count }} 个分块
            </span>
          </span>
          <button class="row-del" title="删除" @click.stop="askRemove(d)">
            <Icon name="trash" :size="13" />
          </button>
        </div>
      </div>
    </template>

    <Modal
      :open="confirmDel.open"
      title="删除这份资料？"
      :description="confirmDel.description"
      confirm-text="删除"
      cancel-text="取消"
      danger
      @confirm="doRemove"
      @cancel="confirmDel.open = false"
    />
  </div>
</template>

<style scoped>
.search-row {
  display: flex;
  align-items: center;
  gap: 0.6rem;
  margin-top: 0.9rem;
}

.search-box {
  flex: 1;
  padding: 0.5rem 0.7rem;
  font-size: 0.85rem;
  color: var(--text-heading);
  background: var(--background);
  border: 1px solid var(--border);
  border-radius: 0.55rem;
  outline: none;
}

.search-box:focus {
  border-color: color-mix(in srgb, var(--primary) 40%, transparent);
}

.search-count {
  font-size: 0.75rem;
  color: var(--text-heading-muted);
  font-variant-numeric: tabular-nums;
}

.empty-hint {
  margin: 1.2rem 0;
  font-size: 0.85rem;
  color: var(--text-heading-muted);
}

.doc-row {
  cursor: pointer;
}

/* 删除按钮平时隐形，hover 整行才出现——避免满屏红图标 */
.row-del {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 1.7rem;
  height: 1.7rem;
  color: var(--text-heading-muted);
  background: none;
  border: none;
  border-radius: 0.4rem;
  cursor: pointer;
  opacity: 0;
  transition:
    opacity 0.15s ease,
    color 0.15s ease,
    background 0.15s ease;
}

.doc-row:hover .row-del {
  opacity: 1;
}

.row-del:hover {
  color: #c0392b;
  background: color-mix(in srgb, #c0392b 10%, transparent);
}

.row-del:focus-visible {
  opacity: 1;
}

/* 空间化：标题带空间名、写笔记入口与编辑器 */
.doc-space{font-size:.72rem;font-weight:400;color:var(--text-heading-muted);margin-left:.5rem}
.doc-actions{display:flex;align-items:center;gap:.6rem;margin:.2rem 0 .7rem}
.doc-hint{font-size:.68rem;color:var(--text-heading-muted);opacity:.85}
.note-editor{
  padding:.9rem;margin:0 0 .9rem;border-radius:.6rem;
  border:1px solid var(--surface-card-border);background:var(--surface-input-bg);
}
.ne-hd{display:flex;align-items:baseline;gap:.6rem;margin-bottom:.6rem;flex-wrap:wrap}
.ne-hd b{font-size:.82rem;color:var(--text-heading)}
.ne-hd span{font-size:.66rem;color:var(--text-heading-muted)}
.ne-title{
  width:100%;box-sizing:border-box;padding:.45rem .6rem;margin-bottom:.5rem;border-radius:.4rem;
  border:1px solid var(--surface-card-border);background:var(--background);color:var(--text-heading);font-size:.84rem;
}
.ne-body{
  width:100%;box-sizing:border-box;padding:.55rem .6rem;border-radius:.4rem;resize:vertical;
  border:1px solid var(--surface-card-border);background:var(--background);color:var(--text-heading);
  font-size:.8rem;line-height:1.7;font-family:var(--font-mono);
}
.ne-ft{display:flex;justify-content:flex-end;gap:.5rem;margin-top:.6rem}
</style>
