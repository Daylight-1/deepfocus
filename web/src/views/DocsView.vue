<script setup>
/* 资料库（2026-11-26 v3）
 * 参考图的形态：左侧卡片网格 + 右侧 Info 属性栏 + 顶部带计数的分段控件。
 * 交互：点卡片 = 选中（右侧看属性）；点「阅读」才进全文。
 * 数据：GET /spaces/{id}/documents（只列当前空间）
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import Icon from '../components/Icon.vue';
import SubjectRail from '../components/SubjectRail.vue';
import DocReader from '../components/DocReader.vue';
import Modal from '../components/Modal.vue';
import { docsApi, subjectsApi } from '../api';
import { renderMarkdown } from '../lib/markdown';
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
const preview = ref(null);       // 右侧面板加载的正文（点卡片时拉 /documents/{id}）
const previewLoading = ref(false);

/* 点卡片：右侧面板显示属性 + 正文（不再弹悬浮框，也不再整页跳转） */
async function selectDoc(d) {
  selected.value = d;
  // ⚠️ 不要先把 preview 清空：清空会让右侧面板高度塌一下，整页闪一下（实测踩到）。
  //    保留旧正文、只显示 loading 状态，新内容到了再替换。
  previewLoading.value = true;
  try {
    const detail = await docsApi.detail(d.id);
    preview.value = detail.raw_text || '';
  } catch (e) {
    preview.value = '';
  } finally {
    previewLoading.value = false;
  }
}

function previewHtml() {
  if (!preview.value) return '';
  // 不再截断：右侧面板内部滚动，能看完整笔记
  return renderMarkdown(preview.value);
}

/* 编辑正文（2026-11-28）：保存后后端重新切分+向量化，所以改完立刻能搜到 */
const editing = ref(false);
const draft = ref('');
const saving = ref(false);

function openEdit() {
  if (!selected.value) return;
  draft.value = preview.value || '';
  editing.value = true;
}

function cancelEdit() {
  editing.value = false;
  draft.value = '';
}

async function saveEdit() {
  if (!selected.value || saving.value) return;
  if (!draft.value.trim()) {
    actionError.value = '正文不能为空';
    return;
  }
  saving.value = true;
  try {
    await docsApi.update(selected.value.id, draft.value);
    editing.value = false;
    await load();
    await selectDoc(selected.value);
  } catch (e) {
    actionError.value = e.message || '保存失败';
  } finally {
    saving.value = false;
  }
}

const keyword = ref('');
const seg = ref('all');          // all / md / other

/* 2026-11-28：资料按科目分组（科目是主组织维度） */
const subjectOverview = ref([]);
const activeSubject = ref('all');   // 'all' | subject_id | 'none'(未分类)

/* 当前选中的科目 id（'all' / 'none' 都不指定科目 → 落未分类） */
const currentSubjectId = computed(() =>
  activeSubject.value === 'all' || activeSubject.value === 'none'
    ? null
    : Number(activeSubject.value),
);

async function onCreateSubject(name) {
  try {
    await subjectsApi.create(app.openSpaceId, name);
    await loadSubjectOverview();
  } catch (e) {
    actionError.value = e.message || '新建科目失败';
  }
}

async function loadSubjectOverview() {
  try {
    subjectOverview.value = await subjectsApi.overview(app.openSpaceId);
  } catch (e) {
    subjectOverview.value = [];
  }
}

/* 侧栏条目：全部 + 每个科目 + 未分类，都带本页真实条数 */
function subjectNameOf(key) {
  const row = subjectOverview.value.find((s) => String(s.id) === String(key));
  return row ? row.name : '';
}

const subjectRail = computed(() => {
  const rows = docs.value;
  const countOf = (sid) => rows.filter((d) => (d.subject_id ?? null) === sid).length;
  const list = subjectOverview.value
    .filter((s) => s.id !== null)
    .map((s) => ({ key: String(s.id), id: s.id, name: s.name, n: countOf(s.id) }));
  const unc = subjectOverview.value.find((s) => s.id === null);
  return [
    { key: 'all', id: 'all', name: '全部科目', n: rows.length },
    ...list,
    { key: 'none', id: 'none', name: '未分类', n: countOf(null) || (unc ? unc.documents : 0) },
  ];
});

const filtered = computed(() => {
  const k = keyword.value.trim().toLowerCase();
  let rows = docs.value;
  if (activeSubject.value === 'none') rows = rows.filter((d) => (d.subject_id ?? null) === null);
  else if (activeSubject.value !== 'all') {
    const sid = Number(activeSubject.value);
    rows = rows.filter((d) => d.subject_id === sid);
  }
  if (seg.value === 'md') rows = rows.filter((d) => badgeOf(d) === 'md');
  if (seg.value === 'other') rows = rows.filter((d) => badgeOf(d) !== 'md');
  if (!k) return rows;
  return rows.filter(
    (d) => d.source_name.toLowerCase().includes(k) || nameOf(d).toLowerCase().includes(k)
  );
});

/* 切科目时把"全部/Markdown/其他格式"重置回全部 ——
   否则在"其他格式"下切到一个没有非 MD 的科目，会看到空列表（实测踩到）。 */
watch(activeSubject, () => {
  seg.value = 'all';
});

/* 切科目/搜索后，如果选中的文章已经不在列表里，就把右侧面板清掉 ——
   否则会出现"左侧是 LangGraph，右侧还挂着 Agent 的文章"（实测踩到）。 */
watch([activeSubject, keyword, seg], () => {
  if (!selected.value) return;
  const still = filtered.value.some((d) => d.id === selected.value.id);
  if (!still) {
    selected.value = null;
    preview.value = null;
    editing.value = false;
  }
});

const segs = computed(() => {
  // 计数必须是**当前科目**下的（否则切到 Agent 还显示"其他格式 1"，点进去却是空的）
  const scope = docs.value.filter((d) => {
    if (activeSubject.value === 'none') return (d.subject_id ?? null) === null;
    if (activeSubject.value === 'all') return true;
    return String(d.subject_id) === activeSubject.value;
  });
  const md = scope.filter((d) => badgeOf(d) === 'md').length;
  return [
    { key: 'all', label: '全部', n: scope.length },
    { key: 'md', label: 'Markdown', n: md },
    { key: 'other', label: '其他格式', n: scope.length - md },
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
    await docsApi.createNote(
      app.openSpaceId,
      noteTitle.value.trim(),
      noteBody.value,
      currentSubjectId.value,
    );
    noteOpen.value = false;
    await load();
  } catch (e) {
    actionError.value = e.message || '保存失败';
  } finally {
    savingNote.value = false;
  }
}

async function load({ silent = false } = {}) {
  if (!silent) {
    loading.value = true;
    error.value = '';
  }
  try {
    await loadSubjectOverview();
  const data = await docsApi.list(app.openSpaceId);
    docs.value = data.documents || [];
    summary.value = data.summary || { documents: 0, chunks: 0, tokens: 0 };
    if (selected.value) selected.value = docs.value.find((d) => d.id === selected.value.id) || null;
  } catch (e) {
    if (!silent) error.value = e.message || '资料加载失败';
  } finally {
    if (!silent) loading.value = false;
    ensurePolling();
  }
}

/* —— 异步入库（2026-12-08）——
 * 上传接口只"收下"，解析/向量化在后台跑；这里靠 2 秒轮询看状态。
 * 只在这一批文档里还有 pending/processing 时才轮询，全部就绪就自动停 —— 别让页面一直空转。 */
const POLL_MS = 2000;
let pollTimer = null;

function hasOpenDocs() {
  return (docs.value || []).some((d) => d.status === 'pending' || d.status === 'processing');
}

function ensurePolling() {
  if (hasOpenDocs()) {
    if (!pollTimer) pollTimer = setInterval(() => load({ silent: true }), POLL_MS);
  } else if (pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
}

function stopPolling() {
  if (pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
}

/* 状态徽标文案：处理中要能看到"卡在哪一步" */
function stateOf(d) {
  const s = d.status || 'done';
  if (s === 'pending') return { cls: 'is-pending', text: '排队中' };
  if (s === 'processing') {
    const p = d.progress || {};
    if (p.stage === 'embedding' && p.chunks) {
      return { cls: 'is-processing', text: `向量化 ${p.done || 0}/${p.chunks}` };
    }
    return { cls: 'is-processing', text: p.stage === 'parsing' ? '解析中…' : '处理中…' };
  }
  if (s === 'failed') return { cls: 'is-failed', text: '处理失败' };
  return null;
}

async function retryDoc(d, evt) {
  evt && evt.stopPropagation();
  actionError.value = '';
  try {
    await docsApi.retry(d.id);
    await load({ silent: true });
    ensurePolling();
  } catch (e) {
    actionError.value = e.message || '重试失败';
  }
}

async function upload(file) {
  if (!file || uploading.value) return;
  uploading.value = true;
  actionError.value = '';
  try {
    // 接口现在立刻返回 pending（后台处理），所以这里只是"收下"
    const res = await docsApi.upload(file, app.openSpaceId, currentSubjectId.value);
    // 上传回执（2026-12-09）：同名文件正在处理时，本次内容其实没生效 —— 必须让用户看到，
    // 否则他会以为"重传替换成功了"，入库的还是第一次那份。
    if (res && res.notice) {
      actionError.value = res.notice;
    } else {
      actionError.value = '';
    }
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
onBeforeUnmount(stopPolling);   // 定时器一定要清，否则切走页面还在后台轮询
watch(() => app.openSpaceId, load);
</script>

<template>
  <div class="split-page">
    <aside class="split-rail">
      <SubjectRail
        flat
        v-model="activeSubject"
        :items="subjectRail"
        title="科目"
        @create="onCreateSubject"
      />
    </aside>

    <div class="split-body">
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
              <template v-if="activeSubject !== 'all'">
                {{ activeSubject === 'none' ? '未分类' : subjectNameOf(activeSubject) }} ·
                {{ filtered.length }} 份文档（空间共 {{ summary.documents }} 份）
              </template>
              <template v-else>
                {{ summary.documents }} 份文档 · {{ summary.chunks.toLocaleString() }} 个分块 · AI 只在这个空间里检索
              </template>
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
        <span class="dz-t">{{ uploading ? '正在上传…' : '上传资料' }}</span>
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

          <p v-else-if="!filtered.length" class="doc-err">
            <template v-if="keyword.trim()">没有匹配「{{ keyword }}」的文档</template>
            <template v-else-if="seg !== 'all'">
              这个科目下没有{{ seg === 'md' ? ' Markdown ' : '其他格式' }}的文档
            </template>
            <template v-else>这个科目下还没有资料</template>
          </p>

          <div v-else class="doc-grid">
            <article
              v-for="d in filtered"
              :key="d.source_name"
              class="doc-card"
              :class="{ on: selected && selected.id === d.id }"
              @click="selectDoc(d)"
              @dblclick="activeId = d.id"
            >
              <div class="dc-top">
                <span class="dc-ext" :class="extClass(d)">{{ badgeOf(d) }}</span>
                <!-- 入库状态（2026-12-08）：排队 / 处理中（带向量化进度）/ 失败 -->
                <span v-if="stateOf(d)" class="dc-state" :class="stateOf(d).cls">
                  {{ stateOf(d).text }}
                </span>
                <span v-else class="dc-chunk">{{ d.chunk_count }} 块</span>
              </div>
              <h3 class="dc-nm">{{ nameOf(d) }}</h3>
              <p class="dc-meta">{{ dirOf(d) || '根目录' }}</p>
              <div v-if="d.status === 'failed'" class="dc-fail" @click.stop>
                <span class="dc-fail-msg" :title="d.error_message">{{ d.error_message || '处理失败' }}</span>
                <button class="dc-retry" @click="retryDoc(d, $event)">重试</button>
              </div>
              <!-- 悬浮提示：不点也能看到关键信息 -->
              <div class="dc-tip">
                <b>{{ nameOf(d) }}</b>
                <span>{{ d.chunk_count }} 块 · {{ (d.token_count || 0).toLocaleString() }} token</span>
                <span>更新：{{ fmtTime(d.updated_at) }}</span>
                <span>目录：{{ dirOf(d) || '根目录' }}</span>
              </div>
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
              <button class="btn-ghost" @click="openEdit">编辑</button>
              <button class="btn-ghost" style="flex:1" @click="activeId = selected.id">全屏阅读</button>
              <button class="btn-ghost danger" @click="askRemove(selected)">删除</button>
            </div>
            <div class="info-body">
              <template v-if="editing">
                <textarea v-model="draft" class="info-editor" spellcheck="false" />
                <div class="info-editor-act">
                  <button class="btn-primary" :disabled="saving" @click="saveEdit">
                    {{ saving ? '保存中…' : '保存' }}
                  </button>
                  <button class="btn-ghost" @click="cancelEdit">取消</button>
                  <span class="info-editor-tip">保存后会重新切分并重建索引</span>
                </div>
              </template>
              <template v-else>
                <!-- 保留旧正文、只淡出：加载时换成"正在读取"会让面板塌一下（就是用户看到的闪） -->
                <div
                  v-if="preview"
                  class="info-md"
                  :class="{ reading: previewLoading }"
                  v-html="previewHtml()"
                ></div>
                <div v-else-if="previewLoading" class="info-body-empty">正在读取正文…</div>
                <div v-else class="info-body-empty">这篇还没有可读正文（可能是扫描件）。</div>
              </template>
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
    </div>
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
.doc-layout { display: flex; gap: 16px; align-items: flex-start; }
/* 关键：两个子项的 flex-basis 必须固定（0 或 660），否则"内容多宽就多宽" ——
   实测点开一篇长文，右侧从 320 涨到 421、把网格挤成 1 列。 */
.doc-grid-wrap { flex: 0 1 660px; min-width: 300px; }
.doc-layout > .info { flex: 1 1 0; min-width: 320px; max-width: 52%; overflow-x: hidden; }
.doc-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(196px, 1fr)); gap: 10px; grid-auto-rows: 1fr; }
.doc-card {
  display: flex; flex-direction: column; gap: 8px;
  min-width: 0; overflow: hidden;
  padding: 14px; min-height: 132px; height: 100%;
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

/* 入库状态徽标（2026-12-08 异步入库）：排队 / 处理中 / 失败 */
.dc-state {
  font-size: 10.5px; padding: 2px 7px; border-radius: 999px;
  font-variant-numeric: tabular-nums;
}
.dc-state.is-pending { color: var(--ink-3); background: rgba(20, 22, 26, 0.06); }
.dc-state.is-processing { color: #1c5fa8; background: #e3eefc; }
.dc-state.is-failed { color: #a7352b; background: #fdebe8; }
html[data-scene="dark"] .dc-state.is-pending { background: rgba(255, 255, 255, 0.08); }

/* 失败那一行：原因（截断）+ 重试，不展开成一大块 */
.dc-fail {
  display: flex; align-items: center; gap: 6px;
  margin-top: 4px; font-size: 10.5px;
}
.dc-fail-msg {
  flex: 1; min-width: 0; color: #a7352b;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.dc-retry {
  flex: none; padding: 2px 8px; border-radius: 6px; cursor: pointer;
  border: 1px solid #f0c9c3; background: #fff; color: #a7352b; font-size: 10.5px;
}
.dc-retry:hover { background: #fdebe8; }
.dc-nm {
  font-size: 12.5px; font-weight: 600; line-height: 1.45; letter-spacing: -0.01em;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
}
.dc-meta { font-size: 10.5px; color: var(--ink-3); margin-top: auto; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

.info {
  padding: 16px; border-radius: var(--r-lg);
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

/* 科目侧栏（2026-11-28） */
.doc-layout{display:flex;gap:1rem;align-items:flex-start}
.doc-rail{
  flex:none;width:150px;display:flex;flex-direction:column;gap:.15rem;
  padding:.4rem;border-radius:var(--r-lg);background:var(--surface-2);
  border:1px solid var(--surface-card-border);position:sticky;top:.5rem;
}
.dr-item{
  display:flex;align-items:center;justify-content:space-between;gap:.3rem;
  padding:.35rem .45rem;border:none;border-radius:.35rem;background:transparent;
  color:var(--text-heading-muted);font-size:.74rem;cursor:pointer;text-align:left;
}
.dr-item:hover{background:var(--surface-card)}
.dr-item.on{background:var(--surface-card);color:var(--text-heading);font-weight:600}
.dr-name{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.dr-n{font-size:.68rem;opacity:.65}
@media (max-width: 900px){.doc-layout{flex-direction:column}.doc-rail{width:100%;flex-direction:row;flex-wrap:wrap;position:static}}

/* 第二侧边栏布局（2026-11-28）：科目栏贴页面最左、通栏高度 */
.split-page{display:flex;align-items:stretch;min-height:100%}
.split-rail{
  flex:none;width:188px;
  position:sticky;top:0;align-self:flex-start;
  max-height:calc(100vh - 56px);overflow-y:auto;
  padding:18px 12px;
  border-right:1px solid var(--glass-line);
  background:linear-gradient(180deg, rgba(255,255,255,.35), rgba(255,255,255,0));
}
.split-body{flex:1;min-width:0}
.split-body .product-page--narrow{max-width:none;margin:0;padding:22px 28px 56px}
@media (max-width: 980px){
  .split-page{flex-direction:column}
  .split-rail{width:100%;max-height:none;position:static;border-right:none;border-bottom:1px solid var(--glass-line);padding:10px 12px}
}

/* 悬浮提示（2026-11-28）：卡片右上角弹出关键信息 */
.doc-card { position: relative; }
.dc-tip {
  display: none;
  position: absolute; inset: 0; padding: 14px; border-radius: var(--r-lg);
  background: #fff;
  border: 1px solid var(--glass-border);
  z-index: 5;
  font-size: 11.5px; line-height: 1.75; color: var(--ink-3);
  flex-direction: column; gap: 2px; overflow: hidden;
  pointer-events: none;
}
.dc-tip b { color: var(--ink-1); font-size: 12px; margin-bottom: 4px; word-break: break-all; }
.doc-card:hover .dc-tip { display: flex; }
html[data-scene="dark"] .dc-tip { background: #1b1e24; }
.doc-card:hover .dc-top, .doc-card:hover .dc-nm, .doc-card:hover .dc-meta { opacity: 0; }

/* 右侧面板：属性 + 正文 */
.info { max-height: calc(100vh - 140px); overflow-y: auto; }
.info-body { margin-top: 12px; padding-top: 12px; border-top: 1px solid var(--glass-line); min-height: 280px; max-height: calc(100vh - 380px); overflow-y: auto; }
.info-md.reading { opacity: .4; transition: opacity .15s ease; }
.info-body-empty { font-size: 11.5px; color: var(--ink-3); }
.info-md { font-size: 12px; line-height: 1.75; color: var(--ink-2); overflow-wrap: anywhere; }
.info-md table { display: block; width: 100%; overflow-x: auto; border-collapse: collapse; }
.info-md img { max-width: 100%; height: auto; }
.info-md h1,.info-md h2,.info-md h3 { font-size: 13px; margin: 10px 0 6px; }
.info-md p { margin: 0 0 8px; }
.info-md ul,.info-md ol { margin: 0 0 8px 1.1em; padding: 0; }
.info-md code { font-size: 11px; }
.info-md pre { overflow-x: auto; padding: 8px; border-radius: 6px; background: rgba(0,0,0,.04); }

.info-editor{
  width:100%;min-height:320px;resize:vertical;padding:10px 12px;border-radius:8px;
  border:1px solid var(--surface-card-border);background:var(--surface-2);color:var(--text-heading);
  font-size:12px;line-height:1.7;font-family:ui-monospace,Consolas,monospace;
}
.info-editor-act{display:flex;align-items:center;gap:8px;margin-top:8px}
.info-editor-act .btn-primary,.info-editor-act .btn-ghost{padding:5px 12px;font-size:12.5px}
.info-editor-tip{font-size:11px;color:var(--text-heading-muted)}
</style>