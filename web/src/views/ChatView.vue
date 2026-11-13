<script setup>
import { computed, nextTick, onMounted, ref } from 'vue';
import {
  app,
  activeConversation,
  conversationsOf,
  createConversation,
  createSpace,
  loadConversations,
  loadSpaces,
  openConversation,
  openSpace,
  spaceName,
} from '../store/app';
import { convApi } from '../api';

const input = ref('');
const scrollEl = ref(null);
let abortCtl = null;

const currentSpaceName = computed(() => spaceName(app.openSpaceId));
const convList = computed(() => conversationsOf(app.openSpaceId));
const activeConv = computed(() => activeConversation());

const quickQuestions = [
  '子图和父图的检查点为什么是隔离的？',
  '帮我出 3 道 LangGraph 的练习题',
  '把今天的笔记整理成复习清单',
];

onMounted(async () => {
  await loadSpaces();
});

function toggleSpace(space) {
  if (app.openSpaceId === space.id) {
    app.expanded[space.id] = !app.expanded[space.id];
    return;
  }
  openSpace(space.id);
}

async function onNewConversation(spaceId) {
  await createConversation(spaceId || app.openSpaceId);
}

function onOpenConversation(conv) {
  openConversation(conv.id);
}

async function onNewSpace() {
  const name = window.prompt('新空间的名字（1~12 字）');
  if (!name) return;
  const space = await createSpace(name.trim());
  if (space) await openSpace(space.id);
}

async function scrollToBottom() {
  await nextTick();
  if (scrollEl.value) scrollEl.value.scrollTop = scrollEl.value.scrollHeight;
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
          scrollToBottom();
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
  <div class="chat-grid" style="margin: 0 auto">
    <!-- 左侧：空间文件夹 -->
    <aside class="space-side">
      <button class="ss-newtask" @click="onNewConversation()">✦ 新对话</button>
      <div class="ss-hd">空间 ({{ app.spaces.length }})</div>
      <div class="ss-list">
        <div
          v-for="s in app.spaces"
          :key="s.id"
          class="sf"
          :class="{ cur: s.id === app.openSpaceId, open: app.expanded[s.id] }"
        >
          <button class="sf-hd" @click="toggleSpace(s)">
            <span class="sf-ar">▶</span>
            <span class="sf-nm">{{ s.name }}</span>
            <span class="sf-cnt">{{ s.id === app.openSpaceId ? convList.length || '' : '' }}</span>
            <span class="sf-add" @click.stop="onNewConversation(s.id)">＋</span>
          </button>
          <div v-if="app.expanded[s.id]" class="sf-convs">
            <button
              v-for="c in conversationsOf(s.id)"
              :key="c.id"
              class="sf-conv"
              :class="{ on: c.id === app.activeConvId }"
              @click="onOpenConversation(c)"
            >
              <span>{{ c.title }}</span>
            </button>
            <div v-if="!conversationsOf(s.id).length" class="sf-none">还没有对话</div>
          </div>
        </div>
      </div>
      <div class="ss-new">
        <button class="chip chip-add" @click="onNewSpace">＋ 新建空间</button>
      </div>
    </aside>

    <!-- 主区 -->
    <div class="chat-main">
      <div class="chat-flex" :class="{ rail: !!activeConv }">
        <div class="chat-col">
          <div v-if="activeConv" class="chat-hd">
            <div class="chat-hd-l">
              <div class="product-eyebrow">Chat · 学习空间</div>
              <div class="chat-hd-t">{{ currentSpaceName }}</div>
            </div>
            <button class="chip" @click="onNewConversation()">＋ 新对话</button>
          </div>

          <div class="chat-shell">
            <!-- 首页状态 -->
            <div v-if="!activeConv" class="chat-home on">
              <div class="ch-inner">
                <h2 class="ce-greet">DeepFocus，今天要学习的任务是什么？</h2>
                <div class="ce-modes">
                  <button class="ce-mode on">💬 提问</button>
                  <button class="ce-mode">📝 出题</button>
                  <button class="ce-mode">🔁 复盘</button>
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
                    <button class="send" :disabled="!input.trim() || app.sending" @click="send">↑</button>
                  </div>
                </div>
                <div class="space-sel-row">
                  <button class="space-sel">
                    📁 学习空间：<b>{{ currentSpaceName }}</b><span class="ar">∨</span>
                  </button>
                </div>
              </div>
            </div>

            <!-- 消息流 -->
            <template v-else>
              <div ref="scrollEl" class="chat-scroll" style="display: block">
                <div>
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
                <button class="send" :disabled="!input.trim() || app.sending" @click="send">↑</button>
              </div>
              <div class="space-sel-row">
                <button class="space-sel">
                  📁 学习空间：<b>{{ currentSpaceName }}</b><span class="ar">∨</span>
                </button>
              </div>
            </template>
          </div>
        </div>

        <aside v-if="activeConv" class="ctx-rail">
          <div class="cx-card">
            <div class="cx-hd">空间资料</div>
            <button class="cx-file on"><span class="ic">📄</span>检查点与持久化.pdf</button>
            <button class="cx-file on"><span class="ic">📄</span>12.子图.md</button>
            <button class="cx-file"><span class="ic">📄</span>错题本.md</button>
            <div class="cx-note">勾选的资料会作为回答依据（RAG 待接入）</div>
          </div>
          <div class="cx-card">
            <div class="cx-hd">快捷操作</div>
            <button class="cx-act" @click="input = '基于本空间的资料，给我出 3 道练习题'">📝 出 3 道练习题</button>
            <button class="cx-act" @click="input = '帮我总结这段对话的要点'">📄 生成对话摘要</button>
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
