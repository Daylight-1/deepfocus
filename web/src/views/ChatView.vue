<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue';
import {
  app,
  activeConversation,
  conversationsOf,
  createConversation,
  createSpace,
  loadConversations,
  loadSpaces,
  removeSpace,
  openConversation,
  openSpace,
  spaceName,
} from '../store/app';
import { convApi, docsApi, modelsApi, settingsApi } from '../api';
import { renderChatMarkdown, renderMarkdown } from '../lib/markdown';
import Modal from '../components/Modal.vue';
import Icon from '../components/Icon.vue';

const input = ref('');
const scrollEl = ref(null);
const railOpen = ref(true);        // 右侧上下文栏（抽屉）
const spaceMenuOpen = ref(false);  // 输入框下方的空间下拉
const sideOpen = ref(false);       // 窄屏时侧栏抽屉
const spaceModal = ref(false);     // 新建空间弹窗
const pendingDelete = ref(null);   // 待确认删除的对话 { spaceId, conv }
const pendingSpaceDelete = ref(null); // 待确认删除的空间
const citePop = ref(null);         // 引用角标的浮层 { item, x, y }
let abortCtl = null;

const currentSpaceName = computed(() => spaceName(app.openSpaceId));
const convList = computed(() => conversationsOf(app.openSpaceId));
const activeConv = computed(() => activeConversation());

const quickQuestions = [
  '子图和父图的检查点为什么是隔离的？',
  '帮我出 3 道 LangGraph 的练习题',
  '把今天的笔记整理成复习清单',
];

function onDocClick(e) {
  if (!e.target.closest('.space-sel-row')) spaceMenuOpen.value = false;
  if (!e.target.closest('.cite-pop')) citePop.value = null;
}

/* —— 模型 / 思考强度（BYOK，改完下一轮生效） —— */
const spaceDocs = ref([]);
const THINK_LABEL = { off: 'off', low: 'low', medium: 'medium', high: 'high' };
const THINK_LONG = { off: 'off', low: 'low', medium: 'medium', high: 'high' };
const llmCfg = ref({
  configured: false,
  model: null,
  thinking_level: 'medium',
  thinking_enabled: true,
  source: 'server',
});
const modelOpen = ref(false);
const thinkOpen = ref(false);
const modelDraft = ref('');

const modelLabel = computed(() => llmCfg.value.model || '服务端默认');
const thinkFullLabel = computed(() => THINK_LONG[llmCfg.value.thinking_level] || 'Medium');


async function loadSpaceDocs() {
  if (!app.openSpaceId) {
    spaceDocs.value = [];
    return;
  }
  try {
    const data = await docsApi.list(app.openSpaceId);
    spaceDocs.value = data.documents || [];
  } catch (e) {
    spaceDocs.value = [];
  }
}

function fileLabel(name) {
  const n = name || '';
  return n.split('/').pop();
}

/* 输入框跟着内容长高（最多 140px） */
function autoGrow(e) {
  const el = e.target;
  el.style.height = 'auto';
  el.style.height = Math.min(el.scrollHeight, 140) + 'px';
}

function resetInputHeight() {
  document.querySelectorAll('.inbox textarea').forEach((el) => {
    el.style.height = 'auto';
  });
}

async function loadLlmCfg() {
  try {
    llmCfg.value = await settingsApi.getLlm();
  } catch (e) {}
}

async function saveModel(name) {
  const model = (name || '').trim();
  modelOpen.value = false;
  /* 空串 = 清空模型，回落服务端默认 */
  try {
    llmCfg.value = await settingsApi.saveLlm({ model });
  } catch (e) {
    alert(e.message || '模型设置保存失败');
  }
}

async function saveThinking(level) {
  thinkOpen.value = false;
  try {
    llmCfg.value = await settingsApi.saveLlm({ thinking_level: level });
  } catch (e) {
    alert(e.message || '思考强度保存失败');
  }
}

onMounted(async () => {
  await loadSpaces();
  await Promise.all([loadLlmCfg(), loadSpaceDocs()]);
  document.addEventListener('click', onDocClick);
  // 从别的页面切回聊天页时组件会重新挂载，滚动位置归零 —— 恢复到最后一条
  if (app.messages.length) await scrollToBottom();
});

onBeforeUnmount(() => document.removeEventListener('click', onDocClick));

function toggleSpace(space) {
  if (app.openSpaceId === space.id) {
    app.expanded[space.id] = !app.expanded[space.id];
    return;
  }
  openSpace(space.id);
}

async function onNewConversation(spaceId) {
  const target = spaceId || app.openSpaceId;
  // 不立即建记录：切到该空间的欢迎页，等发第一条消息时再创建
  if (target !== app.openSpaceId) {
    app.openSpaceId = target;
    app.expanded[target] = true;
    if (!app.convsBySpace[target]) await loadConversations(target);
  }
  app.activeConvId = null;
  app.messages = [];
  await nextTick();
  document.querySelector('#input')?.focus();
}

function askDeleteSpace(space) {
  pendingSpaceDelete.value = space;
}

async function confirmDeleteSpace() {
  const space = pendingSpaceDelete.value;
  pendingSpaceDelete.value = null;
  if (space) await removeSpace(space.id);
}

function deleteConversation(spaceId, conv) {
  pendingDelete.value = { spaceId, conv };
}

async function confirmDelete() {
  const target = pendingDelete.value;
  if (!target) return;
  const { spaceId, conv } = target;
  pendingDelete.value = null;
  const ok = await convApi.remove(conv.id).then(() => true).catch(() => false);
  if (!ok) return;
  const list = app.convsBySpace[spaceId] || [];
  app.convsBySpace[spaceId] = list.filter((c) => c.id !== conv.id);
  if (app.activeConvId === conv.id) {
    app.activeConvId = null;
    app.messages = [];
  }
}

async function onOpenConversation(spaceId, conv) {
  railOpen.value = true;
  // 跨空间直接切换：先把当前空间切过去，再加载这条对话
  if (app.openSpaceId !== spaceId) {
    app.openSpaceId = spaceId;
    app.expanded[spaceId] = true;
    if (!app.convsBySpace[spaceId]) await loadConversations(spaceId);
  }
  await openConversation(spaceId, conv.id);
  sideOpen.value = false;
  // 打开对话默认停在最后一条 —— 否则每次点进来都从最顶上那条开始，
  // 看最新进展还得自己滚到底
  await scrollToBottom();
}

async function pickSpace(space) {
  spaceMenuOpen.value = false;
  await openSpace(space.id);
}

function onNewSpace() {
  spaceModal.value = true;
}

async function confirmNewSpace(name) {
  spaceModal.value = false;
  const space = await createSpace(name);
  if (space) await openSpace(space.id);
}

function nearBottom(threshold = 80) {
  const el = scrollEl.value;
  if (!el) return true;
  return el.scrollHeight - el.scrollTop - el.clientHeight < threshold;
}

/** auto=false 时只在用户本来就在底部附近才滚（防止读历史被拽回） */
async function scrollToBottom(auto = true) {
  await nextTick();
  const el = scrollEl.value;
  if (!el) return;
  if (!auto && !nearBottom()) return;
  el.scrollTop = el.scrollHeight;
}

function stopGenerating() {
  if (abortCtl) {
    abortCtl.abort();
    abortCtl = null;
  }
  app.sending = false;
}

function nowHHMM() {
  const d = new Date();
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
}

/* 正文渲染结果缓存：marked 解析 + DOM 遍历不便宜，每次重渲染都算一遍会变卡。
 * key 用消息对象本身（WeakMap），值里存 content 和引用数，变了才重算。 */
const htmlCache = new WeakMap();

/* 流式渲染节流：delta 每隔几十毫秒就来一个，每个都整篇重渲染 = O(n²)，
 * 内容一长就肉眼可见地卡。这里把 90ms 内的多次变化合并成一次渲染。 */
const renderTick = ref(0);
let tickTimer = null;

function scheduleRender() {
  if (tickTimer) return;
  tickTimer = setTimeout(() => {
    tickTimer = null;
    renderTick.value++;
  }, 90);
}

function bodyHtml(m) {
  renderTick.value; // 读一下，让模板依赖这个计时器；节流到点后靠它触发重算
  const sources = m.sources || [];
  const cached = htmlCache.get(m);
  // sources 也进缓存键：边流边到引用时，正文里的 [n] 要能重新解析成角标
  if (cached && cached.content === m.content && cached.srcRef === m.sources) return cached.html;
  const html = renderChatMarkdown(m.content || '', sources);
  htmlCache.set(m, { content: m.content, srcRef: m.sources, html });
  return html;
}

/* 按节回填进来的块是给模型看的上下文，不是检索命中：
 * 报数只数真正的命中，否则用户会以为多召回了 3 篇 */
function primaryCount(m) {
  return (m.sources || []).filter((s) => !s.backfilled).length;
}

/* 点角标 → 在它下方弹资料浮层。事件委托，不给每个角标单独绑事件。 */
function onCiteClick(e) {
  const btn = e.target.closest && e.target.closest('.cite');
  if (!btn) return;
  e.stopPropagation(); // 别让 document 上的关闭逻辑立刻把它关掉
  const holder = btn.closest('.tbody');
  const mi = Number(holder && holder.dataset.mi);
  const msg = app.messages[mi];
  if (!msg || !msg.sources) return;
  // 优先用渲染时算好的下标（cite 精确匹配）；老消息没有 idx 才退回"第 n 条"
  const idx = btn.dataset.idx != null ? Number(btn.dataset.idx) : Number(btn.dataset.cite) - 1;
  const item = msg.sources[idx];
  if (!item) return;
  openCitePop(item, btn);
}

function openCitePop(item, el) {
  const r = el.getBoundingClientRect();
  const width = Math.min(380, window.innerWidth - 24);
  // 下方放不下就翻到角标上方 —— 否则点靠近屏幕底部的角标，浮层会被视口切掉一半
  const estHeight = 230;
  let top = r.bottom + 8;
  if (top + estHeight > window.innerHeight) top = Math.max(12, r.top - estHeight - 8);
  citePop.value = {
    item,
    x: Math.max(12, Math.min(r.left - 8, window.innerWidth - width - 12)),
    y: top,
  };
}

/* 资料名只留文件名主干：source_name 常常是
 * 「LangGraph/知识点章节/23_子图两种嵌入与持久化策略（114~121集）.md」
 * 这种完整路径，直接显示会把浮层撑满两行，还和下面的章节重复。 */
function shortName(name) {
  if (!name) return '资料';
  const base = String(name).split(/[\\/]/).pop();
  return base.replace(/\.(md|markdown|txt|pdf)$/i, '');
}

/* heading 是「一级 > 二级 > 三级」拼起来的，取最后一段最贴近具体内容 */
function lastSection(heading) {
  if (!heading) return '';
  const parts = String(heading).split('>').map(function (s) { return s.trim(); }).filter(Boolean);
  return parts.length > 1 ? parts[parts.length - 1] : '';
}

/* 后端的引用明细：新版给 content（完整正文），旧版只有 snippet（截断 120 字） */
function snippetOf(item) {
  return (item && (item.content || item.snippet)) || '';
}

/* chunk 正文开头往往就是它自己的标题，而且标题在原文里是**换行分开的**：
 *   「23 子图：两种嵌入方式与持久化策略\n（114~121 集） > 四、查看子图检查点\n（117 集）」
 * 按行比对删不干净，所以这里按字符逐个匹配、跳过空白，
 * 把 heading 的每一段从开头剥掉 —— 否则 120 字里 80 字都是标题，正文根本看不见。 */
function cleanSnippet(item) {
  const raw = snippetOf(item);
  if (!raw) return '';
  // 工具在正文开头插了引用编号（[3] xxx），浮层里不需要显示它
  let text = String(raw).trim().replace(/^\[\d+\]\s*/, '');
  const heads = String((item && item.heading) || '')
    .split('>')
    .map(function (s) { return s.trim(); })
    .filter(Boolean);

  for (const h of heads) {
    text = text.replace(/^[\s>·:：\-—]+/, '');
    let i = 0;
    let j = 0;
    while (i < text.length && j < h.length) {
      // 两边的空白都跳过 —— heading 里「23 子图」这种带空格的写法，
      // 一旦只跳一边就会在空格处错位，整段匹配失败
      if (/\s/.test(h[j])) { j++; continue; }
      if (/\s/.test(text[i])) { i++; continue; }
      if (text[i] !== h[j]) break;
      i++; j++;
    }
    if (j !== h.length) break; // 这一段对不上就停，别硬删
    text = text.slice(i);
  }
  const out = text.replace(/^[\s>·:：\-—]+/, '').trim();
  return out || String(raw).trim();
}

// 滚动时浮层会飘在错位置，直接收起
function onChatScroll() {
  if (citePop.value) citePop.value = null;
}

/* 事件 → 消息对象的唯一入口：send 和 resume 共用（两条流式通道的契约完全一样） */
function applyEvent(ev, m) {
  if (!m) return;
  if (ev.type === 'delta') {
    m.content = (m.content || '') + (ev.text || '');
    scheduleRender(); // 90ms 内多次 delta 合并成一次渲染
    scrollToBottom(false);
  } else if (ev.type === 'reasoning') {
    // 思考过程：单独累积，渲染成可折叠面板（默认展开，等正文开始写才收起）
    m.reasoning = (m.reasoning || '') + (ev.text || '');
    if (m.reasoningOpen === undefined) m.reasoningOpen = true;
    scheduleRender();
  } else if (ev.type === 'sources') {
    // 召回的资料：挂在当前这条助手消息上，正文里的 [n] 靠它变成角标
    m.sources = ev.items;
    scheduleRender();
  } else if (ev.type === 'stage') {
    m.notice = ev.message;
  } else if (ev.type === 'pending_approval') {
    // 需要用户点头（存/删计划）：把卡片挂到这条消息上，等用户点
    m.approval = ev;
    m.streaming = false;
  } else if (ev.type === 'title') {
    const c = convList.value.find((x) => x.id === ev.conversation_id);
    if (c) c.title = ev.title;
  } else if (ev.type === 'end') {
    m.streaming = false;
    renderTick.value++; // 收尾补一次，保证终态完整（节流可能刚好压在边界）
  } else if (ev.type === 'error') {
    m.content = `生成失败：${ev.message || ev.code}`;
    m.streaming = false;
  }
}

async function send() {
  const text = input.value.trim();
  if (!text || app.sending) return;

  let conv = activeConv.value;
  if (!conv) {
    conv = await createConversation(app.openSpaceId);
    if (!conv) return;
  }

  input.value = '';
  resetInputHeight();
  app.sending = true;

  // 本地先显示用户消息（服务端也会存一份）
  app.messages.push({ role: 'user', content: text, when: nowHHMM() });
  // 占位的助手消息：逐段填充
  app.messages.push({ role: 'assistant', content: '', when: nowHHMM(), streaming: true });
  const aiIndex = app.messages.length - 1;
  await scrollToBottom();

  abortCtl = new AbortController();
  try {
    await convApi.send(conv.id, text, {
      signal: abortCtl.signal,
      onEvent(ev) {
        applyEvent(ev, app.messages[aiIndex]);
      },
    });
  } catch (e) {
    app.messages[aiIndex].content = `请求失败：${e.message}`;
  } finally {
    app.messages[aiIndex].streaming = false;
    app.sending = false;
    abortCtl = null;
    loadConversations(app.openSpaceId); // 标题可能变了
  }
}

/* 确认卡：approve 直接存；reject 先问一句理由（理由会回灌给模型重排） */
async function approveCard(mi, decision, message) {
  const conv = activeConv.value;
  if (!conv || app.sending) return;
  const src = app.messages[mi];
  if (src) {
    src.approval = null;   // 卡片消失（后面的流式内容进新消息）
    src.approvalResolved = decision === 'approve' ? '已确认保存' : '不要这版，正在按你的意见重排…';
  }

  // 追加一条新的助手消息承接"确认之后"的输出
  app.messages.push({ role: 'assistant', content: '', when: nowHHMM(), streaming: true });
  const aiIndex = app.messages.length - 1;
  app.sending = true;
  abortCtl = new AbortController();

  try {
    await convApi.resume(conv.id, decision, message || '', {
      signal: abortCtl.signal,
      onEvent(ev) {
        applyEvent(ev, app.messages[aiIndex]);
      },
    });
  } catch (e) {
    app.messages[aiIndex].content = `恢复失败：${e.message}`;
  } finally {
    app.messages[aiIndex].streaming = false;
    app.sending = false;
    abortCtl = null;
    loadConversations(app.openSpaceId);
    loadPlanHint();
  }
}

const rejectTarget = ref(null);   // 正在填理由的那条消息下标

function openReject(mi) {
  rejectTarget.value = mi;
}

function confirmReject(reason) {
  const mi = rejectTarget.value;
  rejectTarget.value = null;
  if (mi != null) approveCard(mi, 'reject', reason);
}

/* 计划保存后，提示计划页有数据了（这里只刷新一次列表，失败不影响对话） */
async function loadPlanHint() {
  // 计划页自己会拉 /plans/current；这里不需要做任何事，留个钩子方便以后加 toast
}


function onKeydown(e) {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    send();
  }
}
</script>

<template>
  <div class="chat-grid" :class="{ 'side-open': sideOpen }" style="margin: 0 auto">
    <button class="side-toggle" title="会话列表" @click.stop="sideOpen = !sideOpen">
      <Icon name="folder" :size="16" />
    </button>
    <!-- 左侧：当前空间的对话列表（空间本身在左侧 rail 里选，不在这里重复） -->
    <aside class="space-rail">
      <aside class="space-side">
        <button class="ss-newtask" @click="onNewConversation()">
          <Icon name="plus" :size="14" />新对话
        </button>
        <div class="ss-hd">对话 ({{ convList.length }})</div>

        <div v-if="app.loadingConvs" class="sk-list">
          <div v-for="i in 3" :key="'kc' + i" class="sk sk-row"></div>
        </div>

        <div class="ss-list">
          <div
            v-for="c in convList"
            :key="c.id"
            class="cv-row"
            :class="{ on: c.id === app.activeConvId }"
          >
            <button class="cv-btn" :title="c.title" @click="onOpenConversation(app.openSpaceId, c)">
              <span>{{ c.title }}</span>
            </button>
            <button class="cv-del" title="删除对话" @click.stop="deleteConversation(app.openSpaceId, c)">
              <Icon name="trash" :size="12" />
            </button>
          </div>
          <div v-if="!convList.length" class="sf-none">这个空间还没有对话，点上面「新对话」开始。</div>
        </div>
      </aside>
    </aside>

    <!-- 主区 -->
    <div class="chat-main">
      <div class="chat-flex" :class="{ rail: !!activeConv, 'rail-closed': activeConv && !railOpen }">
        <div class="chat-col">
          <!-- 会话标题（必须在输入区之前：之前放在 chat-shell 后面，会跑到输入框下面） -->
          <button
            v-if="activeConv"
            class="rail-toggle"
            :title="railOpen ? '收起右侧栏' : '展开右侧栏'"
            @click="railOpen = !railOpen"
          >{{ railOpen ? '›' : '‹' }}</button>
          <div v-if="activeConv" class="chat-hd">
            <div class="chat-hd-l">
              <div class="chat-hd-t">{{ activeConv ? activeConv.title : "新对话" }}</div>
            </div>
          </div>
          <div class="chat-shell">
            <!-- 首页状态 -->
            <div v-if="!activeConv" class="chat-home on">
              <div class="ch-inner">
                <h2 class="ce-greet">DeepFocus，今天要学习的任务是什么？</h2>
                <div class="ce-modes">
                  <button class="ce-mode on">提问</button>
                  <button class="ce-mode">出题</button>
                  <button class="ce-mode">复盘</button>
                </div>
                <div class="ce-quick">
                  <button v-for="q in quickQuestions" :key="q" class="chip" @click="input = q">{{ q }}</button>
                </div>
                <div class="home-slot">
                  <div class="inbox">
                    <textarea
                      id="input"
                      v-model="input"
                      rows="1"
                      placeholder="今天学点什么？问吧，或让它出题…"
                      @keydown="onKeydown" @input="autoGrow"
                    ></textarea>
                    <div class="composer-foot">
                        <span class="cf-hint">Enter 发送 · Shift+Enter 换行</span>
                        <div class="cf-right">
                          <div class="cf-pop-wrap">
                            <button class="cf-chip" :title="'模型：' + modelLabel" @click="modelOpen = !modelOpen; thinkOpen = false">
                              {{ modelLabel }}<Icon name="chevronDown" :size="11" />
                            </button>
                            <div v-if="modelOpen" class="mpop">
                                                            <div v-if="llmCfg.model_group" class="mp-group">{{ llmCfg.model_group }}</div>
                              <button v-for="m in llmCfg.enabled_models || []" :key="m" class="mp-item" @click="saveModel(m)">
                                {{ m }}<span v-if="llmCfg.model === m">✓</span>
                              </button>
                              <div v-if="!(llmCfg.enabled_models || []).length" class="mp-item" style="opacity:.7">先到设置里勾选并确认模型</div>

                            </div>
                          </div>

                          <div v-if="llmCfg.thinking_enabled !== false" class="cf-pop-wrap">
                            <button class="cf-chip" title="推理等级（下一轮生效）" @click="thinkOpen = !thinkOpen; modelOpen = false">
                              {{ thinkFullLabel }}<Icon name="chevronDown" :size="11" />
                            </button>
                            <div v-if="thinkOpen" class="mpop">
                              <button v-for="lv in ['off','low','medium','high']" :key="lv" class="mp-item" @click="saveThinking(lv)">
                                {{ THINK_LONG[lv] }}<span v-if="llmCfg.thinking_level === lv">✓</span>
                              </button>
                            </div>
                          </div>
                          <button v-if="!app.sending" class="send" :disabled="!input.trim()" @click="send">
                            <Icon name="send" :size="16" />
                          </button>
                          <button v-else class="send stop" title="停止生成" @click="stopGenerating">
                            <span class="stop-sq"></span>
                          </button>
                        </div>
                      </div>
                  </div>
                </div>
              </div>
            </div>

            <!-- 消息流 -->
            <template v-else>
              <div ref="scrollEl" class="chat-scroll" style="display: block" @scroll="onChatScroll">
                <div v-if="!app.messages.length" class="df-empty">
                  <b>这段对话还没有消息。</b><br />
                  直接输入问题开始，或者点上面的「新对话」换一段话题。
                </div>
                <div v-else>
                  <div
                    v-for="(m, i) in app.messages"
                    :key="i"
                    class="turn"
                    :class="{ me: m.role === 'user' }"
                  >
                    <div class="turn-hd">
                      <span class="who" :class="{ me: m.role === 'user' }">
                        {{ m.role === 'user' ? '你' : 'DeepFocus' }}
                      </span>
                      <span class="when">{{ m.when || '' }}</span>
                    </div>
                    <!-- 降级说明：检索不可用时告知"这次没参考你的资料"，放在正文前 -->
                    <!-- 思考过程（qwen 的 reasoning_content）：默认展开，可收起 -->
                    <div v-if="m.reasoning" class="reason" :class="{ open: m.reasoningOpen }">
                      <button class="reason-hd" @click="m.reasoningOpen = !m.reasoningOpen">
                        <span class="reason-dot"></span>
                        <span>思考过程</span>
                        <span class="reason-toggle">{{ m.reasoningOpen ? '收起' : '展开' }}</span>
                      </button>
                      <div v-if="m.reasoningOpen" class="reason-body">{{ m.reasoning }}</div>
                    </div>
                    <div v-if="m.notice" class="turn-note">{{ m.notice }}</div>
                    <!-- 流式期间也走同一个 markdown 管线（节流 90ms），光标用 CSS 伪元素
                         挂在最后一个块元素末尾，不塞进 v-html 里破坏结构 -->
                    <div
                      class="tbody markdown-body"
                      :class="{ streaming: m.streaming }"
                      :data-mi="i"
                      @click="onCiteClick"
                    >
                      <!-- 首字之前的空窗期：检索要几百毫秒、模型想第一个 token 可能要十几秒，
                         这段时间正文是空的，不给反馈就像卡死了 -->
                    <div v-if="m.streaming && !m.content" class="think">
                      <span class="think-dots"><i></i><i></i><i></i></span>
                      <span>{{
                        primaryCount(m)
                          ? `已找到 ${primaryCount(m)} 篇资料，正在生成回答…`
                          : '正在检索资料并思考…'
                      }}</span>
                    </div>
                    <div v-else class="md-in" v-html="bodyHtml(m)"></div>
                    </div>
                    <!-- 确认卡：模型要写库（存/删计划）时停在这里，等用户点头 -->
                    <div v-if="m.approval" class="approve-card">
                      <div class="ac-q">{{ m.approval.question || '这轮操作需要你确认' }}</div>
                      <div v-if="m.approval.draft && m.approval.draft.days" class="ac-draft">
                        <span v-for="(d, di) in m.approval.draft.days" :key="di" class="ac-day">
                          {{ d.dow || d.date }}：{{ (d.items || []).map((i) => i.subject + ' ' + i.minutes + '′').join('、') }}
                        </span>
                      </div>
                      <div class="ac-actions">
                        <button class="ac-ok" @click="approveCard(i, 'approve')">确认保存</button>
                        <button class="ac-no" @click="openReject(i)">不要这版</button>
                      </div>
                    </div>
                    <div v-else-if="m.approvalResolved" class="turn-note">{{ m.approvalResolved }}</div>
                    <div v-if="m.interrupted && !m.streaming" class="turn-cut">生成时连接中断</div>
                  </div>
                </div>
              </div>
              <div class="inbox">
                <textarea
                  id="input"
                  v-model="input"
                  rows="1"
                  placeholder="问点什么，或者让它整理这周的笔记…"
                  @keydown="onKeydown" @input="autoGrow"
                ></textarea>
                <div class="composer-foot">
                        <span class="cf-hint">Enter 发送 · Shift+Enter 换行</span>
                        <div class="cf-right">
                          <div class="cf-pop-wrap">
                            <button class="cf-chip" :title="'模型：' + modelLabel" @click="modelOpen = !modelOpen; thinkOpen = false">
                              {{ modelLabel }}<Icon name="chevronDown" :size="11" />
                            </button>
                            <div v-if="modelOpen" class="mpop">
                                                            <button v-for="m in modelFiltered.slice(0, 30)" :key="m" class="mp-item" @click="saveModel(m)">
                                {{ m }}<span v-if="llmCfg.model === m">✓</span>
                              </button>
                              <div v-if="!modelFiltered.length" class="mp-item" style="opacity:.7">先到设置里勾选模型</div>

                            </div>
                          </div>

                          <div v-if="llmCfg.thinking_enabled !== false" class="cf-pop-wrap">
                            <button class="cf-chip" title="推理等级（下一轮生效）" @click="thinkOpen = !thinkOpen; modelOpen = false">
                              {{ thinkFullLabel }}<Icon name="chevronDown" :size="11" />
                            </button>
                            <div v-if="thinkOpen" class="mpop">
                              <button v-for="lv in ['off','low','medium','high']" :key="lv" class="mp-item" @click="saveThinking(lv)">
                                {{ THINK_LONG[lv] }}<span v-if="llmCfg.thinking_level === lv">✓</span>
                              </button>
                            </div>
                          </div>
                          <button v-if="!app.sending" class="send" :disabled="!input.trim()" @click="send">
                            <Icon name="send" :size="16" />
                          </button>
                          <button v-else class="send stop" title="停止生成" @click="stopGenerating">
                            <span class="stop-sq"></span>
                          </button>
                        </div>
                      </div>
              </div>
            </template>
          </div>
        </div>

        <aside v-if="activeConv" class="ctx-rail">
          <div class="cx-card">
            <div class="cx-hd">{{ currentSpaceName }} · 空间资料</div>
            <button
              v-for="d in spaceDocs.slice(0, 4)"
              :key="d.id"
              class="cx-file"
              :title="d.source_name"
              @click="app.page = 'docs'; location.hash = 'docs'"
            >
              <Icon name="file" :size="14" />{{ fileLabel(d.origin_filename || d.source_name) }}
            </button>
            <div v-if="!spaceDocs.length" class="cx-note">这个空间还没有资料，去「资料」页上传或写笔记。</div>
          </div>
          <div class="cx-card">
            <div class="cx-hd">快捷操作</div>
            <button class="cx-act" @click="input = '帮我总结这段对话的要点'"><Icon name="file" :size="14" />生成对话摘要</button>
          </div>
          <div class="cx-card">
            <div class="cx-hd">本空间</div>
            <div class="cx-stat"><span>对话数</span><b>{{ convList.length }}</b></div>
            <div class="cx-stat"><span>资料数</span><b>{{ spaceDocs.length }}</b></div>
          </div>
        </aside>
      </div>
    </div>

    <Modal
      :open="spaceModal"
      title="新建学习空间"
      description="空间用来分组对话，名称在同一用户下不能重复。"
      confirm-text="创建"
      :with-input="true"
      input-placeholder="比如：LangGraph"
      :input-max="12"
      @confirm="confirmNewSpace"
      @cancel="spaceModal = false"
    />

    <Modal
      :open="!!pendingSpaceDelete"
      title="删除这个空间？"
      :description="pendingSpaceDelete ? `「${pendingSpaceDelete.name}」和它下面的所有对话、消息会一起删掉，且不能恢复。` : ''"
      confirm-text="删除空间"
      danger
      @confirm="confirmDeleteSpace"
      @cancel="pendingSpaceDelete = null"
    />

    <Modal
      :open="rejectTarget !== null"
      title="不要这版，说说哪里不合适"
      description="这句话会交给 AI，它按你的意见重排一版（留空也行，那就只是不要这版）。"
      confirm-text="重排"
      with-input
      input-placeholder="例如：周三别排，我那天最累"
      :input-max="120"
      @confirm="confirmReject"
      @cancel="rejectTarget = null"
    />

    <Modal
      :open="!!pendingDelete"
      title="删除这个对话？"
      :description="pendingDelete ? `「${pendingDelete.conv.title}」里的消息会一起删掉，且不能恢复。` : ''"
      confirm-text="删除"
      danger
      @confirm="confirmDelete"
      @cancel="pendingDelete = null"
    />

    <!-- 引用浮层：Teleport 到 body + fixed，避免被 .chat-grid 的 transform / overflow 裁掉 -->
    <Teleport to="body">
      <div
        v-if="citePop"
        class="cite-pop"
        :style="{ left: citePop.x + 'px', top: citePop.y + 'px' }"
      >
        <div class="cp-hd">
          <span class="cp-name">{{ shortName(citePop.item.source_name) }}</span>
          <span class="cp-score">{{ citePop.item.backfilled ? '同节补充' : Number(citePop.item.score).toFixed(2) }}</span>
        </div>
        <div v-if="lastSection(citePop.item.heading)" class="cp-sub">{{ lastSection(citePop.item.heading) }}</div>
        <!-- 片段也渲染 markdown：原文是笔记，带 ** 和 ` 标记，直接吐出来很脏。
             截断在中间会出现半个标记，marked 会当普通文本输出，最多是显示不全，不会烂版式 -->
        <div class="cp-snip markdown-body" v-html="renderMarkdown(cleanSnippet(citePop.item))"></div>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.mp-group {
  padding: 4px 9px 3px; font-size: 10.5px; font-weight: 600;
  color: var(--ink-3); letter-spacing: .04em;
}

/* 去掉输入框里的“小边框”：全局 textarea 样式会钻进来 */
.inbox textarea, .inbox #input {
  border: none !important;
  border-radius: 0 !important;
  background: transparent !important;
  box-shadow: none !important;
  outline: none !important;
  padding: 2px 0 !important;
}

/* 输入框跟着内容长高：父级是 column flex，必须把 #input 的 flex:1 关掉，
   否则高度被 flex 分配吃掉，JS 设 height 也不生效。 */
.inbox #input { flex: none; height: auto; }

/* 输入框两段式：上面写字，下面一行是模型/推理等级 + 发送 */
.inbox { flex-direction: column; align-items: stretch; gap: 6px; padding: 10px 12px 8px; }
.composer-foot {
  display: flex; align-items: center; justify-content: space-between;
  gap: 10px;
}
.cf-hint { font-size: 10.5px; color: var(--ink-3); opacity: 0.75; }
.cf-right { display: inline-flex; align-items: center; gap: 4px; }
.cf-pop-wrap { position: relative; }
.cf-chip {
  display: inline-flex; align-items: center; gap: 4px;
  height: 26px; padding: 0 8px; border-radius: 8px;
  border: none; background: transparent;
  color: var(--ink-3); font-size: 11.5px; cursor: pointer;
  transition: background 140ms, color 140ms;
}
.cf-chip:hover { background: rgba(20, 22, 26, 0.05); color: var(--ink); }
html[data-scene="dark"] .cf-chip:hover { background: rgba(255, 255, 255, 0.07); }
.composer-foot .mpop { bottom: calc(100% + 8px); top: auto; right: 0; }

/* 顶部工具条：模型 + 思考强度（常驻） */
.chat-tools {
  display: flex; justify-content: flex-end; gap: 6px;
  padding: 2px 0 6px; flex: none;
}
.chat-tools-inner { display: inline-flex; align-items: center; gap: 6px; }

/* 模型 / 思考强度 chips */
.chat-hd { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.chat-hd-r { display: inline-flex; align-items: center; gap: 6px; }
.mch { position: relative; }
.mchip {
  display: inline-flex; align-items: center; gap: 6px;
  height: 28px; padding: 0 10px;
  border-radius: 999px; border: 1px solid var(--glass-line);
  background: rgba(255, 255, 255, 0.7);
  color: var(--ink-2); font-size: 11.5px; cursor: pointer;
  transition: background 140ms;
}
.mchip:hover { background: #fff; color: var(--ink); }
.mchip-k { color: var(--ink-3); font-size: 10.5px; }
.mpop {
  position: absolute; right: 0; top: calc(100% + 6px); z-index: 50;
  min-width: 168px; padding: 5px;
  border-radius: 12px; border: 1px solid var(--glass-border);
  background: var(--surface); box-shadow: var(--shadow-2);
}
.mp-item {
  width: 100%; display: flex; align-items: center; justify-content: space-between;
  padding: 7px 10px; border: none; border-radius: 8px; background: transparent;
  color: var(--ink-2); font-size: 12px; cursor: pointer; text-align: left;
}
.mp-item:hover { background: rgba(20, 22, 26, 0.06); color: var(--ink); }
.mp-sep { height: 1px; margin: 4px 6px; background: var(--glass-line); }
.mp-input {
  width: 100%; box-sizing: border-box; height: 30px; padding: 0 10px;
  border-radius: 8px; border: 1px solid var(--glass-line);
  background: var(--surface-2); color: var(--ink); font-size: 12px;
}

/* 思考过程：和正文分开，可折叠 */
.reason {
  margin: 2px 0 10px;
  padding: 10px 12px;
  border-radius: 12px;
  background: rgba(20, 22, 26, 0.03);
  border: 1px dashed rgba(20, 22, 26, 0.12);
}
html[data-scene="dark"] .reason { background: rgba(255, 255, 255, 0.04); border-color: rgba(255, 255, 255, 0.12); }
.reason-hd {
  display: flex; align-items: center; gap: 8px;
  width: 100%; padding: 0; border: none; background: transparent;
  color: var(--ink-3); font-size: 11.5px; cursor: pointer; text-align: left;
}
.reason-dot {
  width: 6px; height: 6px; border-radius: 50%;
  background: #8f7fd0;
  box-shadow: 0 0 0 3px rgba(143, 127, 208, 0.18);
}
.reason-toggle { margin-left: auto; opacity: 0.8; }
.reason-body {
  margin-top: 8px;
  font-size: 12px; line-height: 1.75;
  color: var(--ink-3);
  white-space: pre-wrap;
  max-height: 260px; overflow-y: auto;
}

/* 流式光标已挪到全局 app.css（v-html 生成的内容不带 scope 属性，
   scoped 样式够不着里面的 ::after） */
/* 确认卡：模型要写库时停在这里，等用户点头 */
.approve-card{
  margin:.6rem 0 0;padding:.75rem .9rem;border-radius:.6rem;
  border:1px solid color-mix(in srgb,var(--primary) 32%,var(--surface-card-border));
  background:color-mix(in srgb,var(--primary) 7%,var(--surface-input-bg));
}
.ac-q{font-size:.82rem;color:var(--text-heading);line-height:1.6}
.ac-draft{display:flex;flex-direction:column;gap:.2rem;margin:.5rem 0 0;font-size:.72rem;color:var(--text-heading-muted)}
.ac-day{line-height:1.7}
.ac-actions{display:flex;gap:.5rem;margin-top:.7rem}
.ac-ok,.ac-no{
  padding:.35rem .8rem;border-radius:.4rem;font-size:.74rem;cursor:pointer;border:1px solid transparent;
  transition:.16s;
}
.ac-ok{background:var(--primary);color:var(--primary-fg);border-color:var(--primary)}
.ac-ok:hover{filter:brightness(1.08)}
.ac-no{background:transparent;color:var(--text-heading-muted);border-color:var(--surface-card-border)}
.ac-no:hover{color:var(--text-heading);border-color:var(--border)}
</style>
