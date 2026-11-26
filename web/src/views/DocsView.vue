<script setup>
/* 资料库（2026-11-26 v3）
 * 参考图的形态：左侧卡片网格 + 右侧 Info 属性栏 + 顶部带计数的分段控件。
 * 交互：点卡片 = 选中（右侧看属性）；点「阅读」才进全文。
 * 数据：GET /spaces/{id}/documents（只列当前空间）
 */
import { computed, onMounted, ref, watch } from 'vue';
import Icon from '../components/Icon.vue';
import DocReader from '../components/DocReader.vue';
import Modal from '../components/Modal.vue';
import { docsApi } from '../api';
import { app, spaceName } from '../store/app';

const spaceLabel = computed(() => spaceName(app.openSpaceId));

const docs = ref([]);
const summary = ref({ documents: 0, chunks: 0, tokens: 0 });
const loading = ref(true);
const error = ref('');
const actionError = ref('');

const uploading = ref(false);
const dragging = ref(false);
const fileInput = ref(null);
const activeId = ref(null);      // 阅读视图
const selected = ref(null);      // 右侧 Info 栏选中的文档

const keyword = ref('');
const seg = ref('all');          // all / md / other

const filtered = computed(() => {
  const k = keyword.value.trim().toLowerCase();
  let rows = docs.value;
  if (seg.value === 'md') rows = rows.filter((d) => badgeOf(d) === 'md');
  if (seg.value === 'other') rows = rows.filter((d) => badgeOf(d) !== 'md');
  if (!k) return rows;
  return rows.filter(
    (d) => d.source_name.toLowerCase().includes(k) || nameOf(d).toLowerCase().includes(k)
  );
});

const segs = computed(() => {
  const md = docs.value.filter((d) => badgeOf(d) === 'md').length;
  return [
    { key: 'all', label: '全部', n: docs.value.length },
    { key: 'md', label: 'Markdown', n: md },
    { key: 'other', label: '其他格式', n: docs.value.length - md },
  ];
});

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
  if (!app.openSpaceId) return (actionError.value = '先选一个学习空间');
  if (!noteTitle.value.trim() || !noteBody.value.trim()) return (actionError.value = '标题和正文都要写');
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

async function load() {
  loading.value = true;
  error.value = '';
  try {
    const data = await docsApi.list(app.openSpaceId);
    docs.value = data.documents || [];
    summary.value = data.summary || { documents: 0, chunks: 0, tokens: 0 };
    if (selected.value) selected.value = docs.value.find((d) => d.id === selected.value.id) || null;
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

function badgeOf(d) {
  const m = /\.([a-z0-9]+)$/i.exec(d.source_name);
  const ext = m ? m[1].toLowerCase() : 'doc';
  return ext === 'markdown' ? 'md' : ext.slice(0, 2);
}
function extClass(d) {
  const b = badgeOf(d);
  return b === 'pd' ? 'pdf' : b === 'do' ? 'do' : b === 'pp' ? 'pp' : b === 'md' ? 'md' : 'other';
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
function fmtTime(s) {
  if (!s) return '—';
  const d = new Date(s);
  const pad = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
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
    if (activeId.value === d.id) activeId.value = null;
    if (selected.value && selected.value.id === d.id) selected.value = null;
    await load();
  } catch (e) {
    actionError.value = e.message || '删除失败';
  }
}

onMounted(load);
watch(() => app.openSpaceId, load);
</script>

<template>
  <div class="product-page--narrow">
    <DocReader v-if="activeId" :doc-id="activeId" @back="activeId = null" @remove="askRemove" />

    <template v-else>
      <header class="product-header">
        <div>
          <h1 class="product-title">资料库<span class="doc-space">{{ spaceLabel }}</span></h1>
          <p class="product-subtitle">
            <template v-if="loading">正在读取…</template>
            <template v-else-if="error">{{ error }}</template>
            <template v-else>
              {{ summary.documents }} 份文档 · {{ summary.chunks.toLocaleString() }} 个分块 · AI 只在这个空间里检索
            </template>
          </p>
        </div>
        <div class="doc-tools">
          <button class="btn-ghost" @click="openNote"><Icon name="edit" :size="13" />写笔记</button>
          <button class="btn-ghost" @click="!uploading && fileInput.click()">
            <Icon name="upload" :size="13" />上传
          </button>
        </div>
      </header>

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
        class="dropzone"
        :class="{ dragging, busy: uploading }"
        @click="!uploading && fileInput.click()"
        @dragover.prevent="dragging = true"
        @dragleave.prevent="dragging = false"
        @drop.prevent="onDrop"
      >
        <span class="dz-plus"><Icon name="plus" :size="14" /></span>
        <span class="dz-t">{{ uploading ? '正在解析并入库…' : '上传资料' }}</span>
        <span class="dz-s">拖入文件，或点击选择 · Markdown / PDF / DOCX / PPTX · 20 MB</span>
        <input ref="fileInput" type="file" hidden accept=".md,.markdown,.pdf,.docx,.pptx" @change="onPick" />
      </div>

      <p v-if="actionError" class="doc-err">{{ actionError }}</p>

      <!-- 分段控件（带计数）+ 搜索 -->
      <div class="doc-bar">
        <div class="seg">
          <button
            v-for="s in segs"
            :key="s.key"
            class="seg-item"
            :class="{ on: seg === s.key }"
            @click="seg = s.key"
          >
            {{ s.label }}<i>{{ s.n }}</i>
          </button>
        </div>
        <input v-model="keyword" class="search-box" type="search" placeholder="搜索文件名…" />
      </div>

      <div class="doc-layout">
        <div class="doc-grid-wrap">
          <div v-if="loading" class="doc-grid">
            <div v-for="i in 6" :key="i" class="sk" style="height: 132px; border-radius: var(--r-lg)"></div>
          </div>

          <div v-else-if="!docs.length" class="df-empty">
            <b>这个空间的资料库还是空的</b>
            <span>
              把 Markdown / PDF / DOCX / PPTX 拖到上面，或者点「写笔记」手写一篇。<br />
              资料入库后，AI 在对话里只检索当前空间的内容。
            </span>
          </div>

          <p v-else-if="!filtered.length" class="doc-err">没有匹配「{{ keyword }}」的文档</p>

          <div v-else class="doc-grid">
            <article
              v-for="d in filtered"
              :key="d.source_name"
              class="doc-card"
              :class="{ on: selected && selected.id === d.id }"
              @click="selected = d"
              @dblclick="activeId = d.id"
            >
              <div class="dc-top">
                <span class="dc-ext" :class="extClass(d)">{{ badgeOf(d) }}</span>
                <span class="dc-chunk">{{ d.chunk_count }} 块</span>
              </div>
              <h3 class="dc-nm">{{ nameOf(d) }}</h3>
              <p class="dc-meta">{{ dirOf(d) || '根目录' }}</p>
            </article>
          </div>
        </div>

        <!-- 右侧 Info 栏（参考图 5） -->
        <aside class="info">
          <div class="info-hd">信息</div>
          <template v-if="selected">
            <h4 class="info-nm">{{ nameOf(selected) }}</h4>
            <div class="info-row"><span>类型</span><b>{{ badgeOf(selected).toUpperCase() }}</b></div>
            <div class="info-row"><span>分块</span><b>{{ selected.chunk_count }}</b></div>
            <div class="info-row"><span>Token</span><b>{{ (selected.token_count || 0).toLocaleString() }}</b></div>
            <div class="info-row"><span>更新时间</span><b>{{ fmtTime(selected.updated_at) }}</b></div>
            <div class="info-row"><span>目录</span><b class="ellipsis" :title="dirOf(selected)">{{ dirOf(selected) || '根目录' }}</b></div>
            <div class="info-tags">
              <span class="itag">{{ spaceLabel }}</span>
              <span class="itag">{{ badgeOf(selected) }}</span>
            </div>
            <div class="info-act">
              <button class="btn-ghost" style="flex:1" @click="activeId = selected.id">阅读</button>
              <button class="btn-ghost danger" @click="askRemove(selected)">删除</button>
            </div>
          </template>
          <p v-else class="info-empty">点左边任意一份资料，这里会显示它的属性。</p>
        </aside>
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
.doc-tools { display: inline-flex; gap: 8px; align-items: center; }
.doc-space { font-size: 12px; font-weight: 500; color: var(--ink-3); margin-left: 8px; }
.doc-err { font-size: 12.5px; color: var(--danger); margin: 10px 0; }

/* 上传：蓝色圆 + 文案（对齐参考图 4 的 dropzone） */
.dropzone {
  display: flex; align-items: center; gap: 10px;
  padding: 12px 16px; margin-bottom: 14px;
  border-radius: var(--r-lg);
  border: 1.5px dashed rgba(20, 22, 26, 0.14);
  background: rgba(255, 255, 255, 0.42);
  cursor: pointer; transition: border-color 160ms, background 160ms;
}
.dropzone:hover { border-color: rgba(20, 22, 26, 0.28); background: rgba(255, 255, 255, 0.7); }
.dropzone.dragging { border-color: #4a90c8; background: rgba(217, 236, 251, 0.6); }
.dropzone.busy { opacity: 0.7; cursor: wait; }
.dz-plus {
  width: 30px; height: 30px; border-radius: 50%; flex: none;
  display: inline-flex; align-items: center; justify-content: center;
  background: #4a90c8; color: #fff;
}
.dz-t { font-size: 12.5px; font-weight: 550; }
.dz-s { font-size: 11.5px; color: var(--ink-3); margin-left: auto; }

/* 分段控件（带计数）+ 搜索 */
.doc-bar { display: flex; align-items: center; gap: 10px; margin-bottom: 12px; }
.seg { display: inline-flex; gap: 4px; padding: 3px; border-radius: var(--r-pill); background: rgba(20, 22, 26, 0.05); }
.seg-item {
  display: inline-flex; align-items: center; gap: 6px;
  height: 28px; padding: 0 12px; border-radius: 999px; border: none;
  background: transparent; color: var(--ink-2); font-size: 12px; cursor: pointer; transition: 140ms;
}
.seg-item:hover { color: var(--ink); }
.seg-item.on { background: #fff; color: var(--ink); font-weight: 550; box-shadow: 0 1px 3px rgba(20, 22, 26, 0.1); }
.seg-item i { font-style: normal; font-size: 10.5px; color: var(--ink-3); font-variant-numeric: tabular-nums; }
.search-box { flex: 1; max-width: 260px; height: 32px; padding: 0 14px; font-size: 12.5px; outline: none; }

/* 两栏：卡片网格 + Info 栏 */
.doc-layout { display: grid; grid-template-columns: minmax(0, 1fr) 236px; gap: 14px; align-items: start; }
.doc-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(196px, 1fr)); gap: 10px; }
.doc-card {
  display: flex; flex-direction: column; gap: 8px;
  padding: 14px; min-height: 132px;
  border-radius: var(--r-lg);
  background: rgba(255, 255, 255, 0.55);
  border: 1px solid var(--glass-border);
  cursor: pointer; transition: transform 160ms, box-shadow 160ms, border-color 160ms, background 160ms;
}
html[data-scene="dark"] .doc-card { background: rgba(255, 255, 255, 0.05); }
.doc-card:hover { transform: translateY(-2px); box-shadow: var(--shadow-float); background: rgba(255, 255, 255, 0.8); }
.doc-card.on { border-color: rgba(20, 22, 26, 0.32); background: #fff; }
.dc-top { display: flex; align-items: center; justify-content: space-between; }
.dc-ext { font-size: 10px; font-weight: 600; letter-spacing: 0.04em; text-transform: uppercase; padding: 3px 8px; border-radius: 999px; color: var(--ink); }
.dc-ext.md { background: var(--mint); }
.dc-ext.pdf { background: var(--rose); }
.dc-ext.do { background: var(--sky); }
.dc-ext.pp { background: var(--peach); }
.dc-ext.other { background: var(--lilac); }
.dc-chunk { font-size: 10.5px; color: var(--ink-3); font-variant-numeric: tabular-nums; }
.dc-nm {
  font-size: 12.5px; font-weight: 600; line-height: 1.45; letter-spacing: -0.01em;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
}
.dc-meta { font-size: 10.5px; color: var(--ink-3); margin-top: auto; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

.info {
  padding: 14px; border-radius: var(--r-lg);
  background: rgba(255, 255, 255, 0.55);
  border: 1px solid var(--glass-border);
  position: sticky; top: 8px;
}
html[data-scene="dark"] .info { background: rgba(255, 255, 255, 0.05); }
.info-hd { font-size: 10.5px; letter-spacing: 0.08em; text-transform: uppercase; color: var(--ink-3); margin-bottom: 10px; }
.info-nm { font-size: 12.5px; font-weight: 600; line-height: 1.5; margin-bottom: 10px; word-break: break-all; }
.info-row { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; padding: 5px 0; font-size: 11.5px; color: var(--ink-3); border-bottom: 1px solid var(--glass-line); }
.info-row b { font-weight: 550; color: var(--ink-2); font-variant-numeric: tabular-nums; }
.info-row .ellipsis { max-width: 130px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.info-tags { display: flex; gap: 6px; flex-wrap: wrap; margin: 10px 0; }
.itag { font-size: 10px; padding: 3px 8px; border-radius: 999px; background: rgba(20, 22, 26, 0.05); color: var(--ink-3); }
.info-act { display: flex; gap: 6px; margin-top: 6px; }
.btn-ghost.danger { color: var(--danger); }
.info-empty { font-size: 11.5px; color: var(--ink-3); line-height: 1.8; }

.note-editor { padding: 16px; margin-bottom: 14px; border-radius: var(--r-lg); background: rgba(255, 255, 255, 0.6); border: 1px solid var(--glass-border); }
.ne-hd { display: flex; align-items: baseline; gap: 10px; margin-bottom: 10px; flex-wrap: wrap; }
.ne-hd b { font-size: 13px; }
.ne-hd span { font-size: 11.5px; color: var(--ink-3); }
.ne-title { width: 100%; box-sizing: border-box; height: 36px; padding: 0 14px; margin-bottom: 8px; font-size: 13px; }
.ne-body { width: 100%; box-sizing: border-box; padding: 12px 14px; font-size: 12.5px; line-height: 1.75; font-family: var(--font-mono); resize: vertical; }
.ne-ft { display: flex; justify-content: flex-end; gap: 8px; margin-top: 10px; }

@media (max-width: 1100px) {
  .doc-layout { grid-template-columns: 1fr; }
  .info { position: static; }
}
</style>