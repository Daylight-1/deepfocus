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
}

onMounted(async () => {
  await loadSpaces();
  document.addEventListener('click', onDocClick);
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

  let full = '';
  abortCtl = new AbortController();

  try {
    await convApi.send(conv.id, text, {
      signal: abortCtl.signal,
      onEvent(ev) {
        if (ev.type === 'delta') {
          full += ev.text;
          app.messages[aiIndex].content = full;
          scrollToBottom(false);
        } else if (ev.type === 'title') {
          const c = convList.value.find((x) => x.id === ev.conversation_id);
          if (c) c.title = ev.title;
        } else if (ev.type === 'end') {
          app.messages[aiIndex].streaming = false;
        } else if (ev.type === 'error') {
          app.messages[aiIndex].content = `生成失败：${ev.message || ev.code}`;
          app.messages[aiIndex].streaming = false;
        }
      },
    });
  } catch (e) {
    app.messages[aiIndex].content = `请求失败：${e.message}`;
  } finally {
    app.messages[aiIndex].streaming = false;
    app.sending = false;
    abortCtl = null;
    // 标题可能变了，顺手刷新列表
    loadConversations(app.openSpaceId);
  }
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
              <div ref="scrollEl" class="chat-scroll" style="display: block">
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
                    <div class="tbody">
                      {{ m.content }}<span v-if="m.streaming" class="df-caret">▍</span>
                    </div>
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
      :open="!!pendingDelete"
      title="删除这个对话？"
      :description="pendingDelete ? `「${pendingDelete.conv.title}」里的消息会一起删掉，且不能恢复。` : ''"
      confirm-text="删除"
      danger
      @confirm="confirmDelete"
      @cancel="pendingDelete = null"
    />
  </div>
</template>

<style scoped>
.df-caret {
  display: inline-block;
  margin-left: 2px;
  animation: blink 1s step-end infinite;
  opacity: 0.6;
}
@keyframes blink {
  50% {
    opacity: 0;
  }
}
</style>
