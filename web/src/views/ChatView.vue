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
import { convApi } from '../api';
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

onMounted(async () => {
  await loadSpaces();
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
    <!-- 左侧：空间文件夹 + 用户条 -->
    <aside class="space-rail">
    <aside class="space-side">
      <button class="ss-newtask" @click="onNewConversation()"><Icon name="plus" :size="14" />新对话</button>
      <div class="ss-hd">空间 ({{ app.spaces.length }})</div>

      <!-- 加载骨架：避免"空白一片"的等待 -->
      <div v-if="app.loadingSpaces" class="sk-list">
        <div class="sk sk-row" v-for="i in 4" :key="'ks'+i"></div>
      </div>

      <div class="ss-list">
        <div
          v-for="s in app.spaces"
          :key="s.id"
          class="sf"
          :class="{ cur: s.id === app.openSpaceId, open: app.expanded[s.id] }"
        >
          <button class="sf-hd" @click="toggleSpace(s)">
            <span
              class="sf-ic"
              :class="{ open: app.expanded[s.id], visited: app.visitedSpaces.includes(s.id) }"
            >
              <Icon :name="app.expanded[s.id] ? 'folderOpen' : 'folder'" :size="16" :stroke="1.8" />
            </span>
            <span class="sf-nm">{{ s.name }}</span>
            <span class="sf-cnt">{{ s.id === app.openSpaceId ? convList.length || '' : '' }}</span>
            <span class="sf-ops">
              <button class="sf-op" title="删除空间" @click.stop="askDeleteSpace(s)"><Icon name="trash" :size="12" /></button>
              <button class="sf-op" title="在这个空间新建对话" @click.stop="onNewConversation(s.id)"><Icon name="plus" :size="12" /></button>
            </span>
          </button>
          <div class="sf-convs" :class="{ collapsed: !app.expanded[s.id] }">
            <div class="sf-convs-inner">
              <template v-if="app.loadingConvs && s.id === app.openSpaceId && !conversationsOf(s.id).length">
                <div class="sk sk-conv" v-for="i in 3" :key="'kc'+i"></div>
              </template>
              <div v-for="c in conversationsOf(s.id)" :key="c.id" class="sf-conv-row">
                <button
                  class="sf-conv"
                  :class="{ on: c.id === app.activeConvId }"
                  @click="onOpenConversation(s.id, c)"
                >
                  <span>{{ c.title }}</span>
                </button>
                <button class="sf-del" title="删除对话" @click.stop="deleteConversation(s.id, c)">
                  <Icon name="trash" :size="12" />
                </button>
              </div>
              <div v-if="!conversationsOf(s.id).length" class="sf-none">还没有对话</div>
            </div>
          </div>
        </div>
      </div>
      <div class="ss-new">
        <button class="chip chip-add" @click="onNewSpace"><Icon name="plus" :size="13" />新建空间</button>
      </div>

    </aside>

    <!-- 用户条：侧框外面，透明 -->
    <div class="user-bar">
      <span class="ub-av">鑫</span>
      <span class="ub-nm">小鑫</span>
      <div class="ub-acts">
        <button class="ub-btn" title="通知"><Icon name="bell" :size="15" /></button>
        <div class="ub-set">
          <button class="ub-btn" title="设置"><Icon name="gear" :size="15" /></button>
          <div class="ss-set-menu">
            <button class="ss-set-item" @click="app.page = 'today'"><Icon name="home" :size="14" />主页</button>
            <button class="ss-set-item" @click="app.page = 'stats'"><Icon name="gear" :size="14" />设置</button>
            <div class="ss-set-item mini"><Icon name="clock" :size="13" />版本 v0.1.0</div>
          </div>
        </div>
      </div>
    </div>
    </aside>

    <!-- 主区 -->
    <div class="chat-main">
      <div class="chat-flex" :class="{ rail: !!activeConv, 'rail-closed': activeConv && !railOpen }">
        <div class="chat-col">
          <button
            v-if="activeConv"
            class="rail-toggle"
            :title="railOpen ? '收起右侧栏' : '展开右侧栏'"
            @click="railOpen = !railOpen"
          >{{ railOpen ? '›' : '‹' }}</button>
          <div v-if="activeConv" class="chat-hd">
            <div class="chat-hd-l">
                  <div class="chat-hd-t">{{ currentSpaceName }}</div>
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
                      @keydown="onKeydown"
                    ></textarea>
                    <button v-if="!app.sending" class="send" :disabled="!input.trim()" @click="send">
                      <Icon name="send" :size="16" />
                    </button>
                    <button v-else class="send stop" title="停止生成" @click="stopGenerating">
                      <span class="stop-sq"></span>
                    </button>
                  </div>
                </div>
                <div class="space-sel-row">
                  <button class="space-sel" @click.stop="spaceMenuOpen = !spaceMenuOpen">
                    <Icon name="folder" :size="14" />学习空间：<b>{{ currentSpaceName }}</b><Icon name="chevronDown" :size="12" />
                  </button>
                  <div v-if="spaceMenuOpen" class="space-menu on">
                    <button
                      v-for="s in app.spaces"
                      :key="s.id"
                      class="sm-item"
                      :class="{ on: s.id === app.openSpaceId }"
                      @click.stop="pickSpace(s)"
                    >
                      <span>{{ s.name }}</span><span>{{ s.id === app.openSpaceId ? '✓' : '' }}</span>
                    </button>
                    <div class="sm-div"></div>
                    <button class="sm-item sm-add" @click.stop="spaceMenuOpen = false; onNewSpace()"><Icon name="plus" :size="13" />新建学习空间</button>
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
                  :disabled="app.sending"
                  placeholder="继续问…"
                  @keydown="onKeydown"
                ></textarea>
                <button v-if="!app.sending" class="send" :disabled="!input.trim()" @click="send">
                  <Icon name="send" :size="16" />
                </button>
                <button v-else class="send stop" title="停止生成" @click="stopGenerating">
                  <span class="stop-sq"></span>
                </button>
              </div>
              <div class="space-sel-row">
                <button class="space-sel" @click.stop="spaceMenuOpen = !spaceMenuOpen">
                  <Icon name="folder" :size="14" />学习空间：<b>{{ currentSpaceName }}</b><Icon name="chevronDown" :size="12" />
                </button>
                <div v-if="spaceMenuOpen" class="space-menu on">
                  <button
                    v-for="s in app.spaces"
                    :key="s.id"
                    class="sm-item"
                    :class="{ on: s.id === app.openSpaceId }"
                    @click.stop="pickSpace(s)"
                  >
                    <span>{{ s.name }}</span><span>{{ s.id === app.openSpaceId ? '✓' : '' }}</span>
                  </button>
                  <div class="sm-div"></div>
                  <button class="sm-item sm-add" @click.stop="spaceMenuOpen = false; onNewSpace()"><Icon name="plus" :size="13" />新建学习空间</button>
                </div>
              </div>
            </template>
          </div>
        </div>

        <aside v-if="activeConv" class="ctx-rail">
          <div class="cx-card">
            <div class="cx-hd">空间资料</div>
            <button class="cx-file on"><Icon name="file" :size="14" />检查点与持久化.pdf</button>
            <button class="cx-file on"><Icon name="file" :size="14" />12.子图.md</button>
            <button class="cx-file"><Icon name="file" :size="14" />错题本.md</button>
            <div class="cx-note">勾选的资料会作为回答依据（RAG 待接入）</div>
          </div>
          <div class="cx-card">
            <div class="cx-hd">快捷操作</div>
            <button class="cx-act" @click="input = '基于本空间的资料，给我出 3 道练习题'"><Icon name="spark" :size="14" />出 3 道练习题</button>
            <button class="cx-act" @click="input = '帮我总结这段对话的要点'"><Icon name="file" :size="14" />生成对话摘要</button>
          </div>
          <div class="cx-card">
            <div class="cx-hd">本空间</div>
            <div class="cx-stat"><span>对话数</span><b>{{ convList.length }}</b></div>
            <div class="cx-stat"><span>累计专注</span><b>—</b></div>
            <div class="cx-stat"><span>连续打卡</span><b>—</b></div>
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
