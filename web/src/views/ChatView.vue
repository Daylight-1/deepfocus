<script setup>
import { computed, nextTick, ref } from 'vue';
import { app, convsOf, saveConvs, selectSpace } from '../store/app';

const input = ref('');
const scrollEl = ref(null);

const currentSpace = computed(() => app.openSpace);
const convList = computed(() => convsOf(app.openSpace));
const activeConv = computed(() =>
  app.activeConv ? convList.value.find((c) => c.id === app.activeConv) : null
);

const quickQuestions = [
  '子图和父图的检查点为什么是隔离的？',
  '帮我出 3 道 LangGraph 的练习题',
  '把今天的笔记整理成复习清单',
];

function toggleSpace(name) {
  app.expanded[name] = !app.expanded[name];
  selectSpace(name);
}

function newConversation(space) {
  const name = space || app.openSpace;
  const list = convsOf(name);
  const now = new Date();
  const conv = {
    id: 'c' + Date.now(),
    title: '新对话',
    when: `${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}`,
    msgs: [],
  };
  list.unshift(conv);
  app.expanded[name] = true;
  selectSpace(name);
  app.activeConv = conv.id;
  saveConvs();
}

function openConversation(space, id) {
  selectSpace(space);
  app.activeConv = id;
}

function send() {
  const text = input.value.trim();
  if (!text) return;
  if (!activeConv.value) newConversation();

  const conv = convsOf(app.openSpace).find((c) => c.id === app.activeConv);
  if (!conv) return;

  const hhmm = `${String(new Date().getHours()).padStart(2, '0')}:${String(new Date().getMinutes()).padStart(2, '0')}`;
  conv.msgs.push({ who: 'me', text, when: hhmm });
  if (conv.title === '新对话') conv.title = text.slice(0, 14);
  input.value = '';
  saveConvs();

  // 占位回答：下一步替换为 fetch + SSE 流式
  conv.msgs.push({
    who: 'ai',
    when: hhmm,
    text: '（这里即将接入真实模型 —— 现在还是本地占位回复。接上之后，这段文字会逐字流出来。）',
  });
  saveConvs();
  nextTick(() => {
    if (scrollEl.value) scrollEl.value.scrollTop = scrollEl.value.scrollHeight;
  });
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
      <button class="ss-newtask" @click="newConversation()">✦ 新对话</button>
      <div class="ss-hd">空间 ({{ app.spaces.length }})</div>
      <div class="ss-list">
        <div
          v-for="s in app.spaces"
          :key="s"
          class="sf"
          :class="{ cur: s === currentSpace, open: app.expanded[s] }"
        >
          <button class="sf-hd" @click="toggleSpace(s)">
            <span class="sf-ar">▶</span>
            <span class="sf-nm">{{ s }}</span>
            <span class="sf-cnt">{{ convsOf(s).length || '' }}</span>
            <span class="sf-add" @click.stop="newConversation(s)">＋</span>
          </button>
          <div v-if="app.expanded[s]" class="sf-convs">
            <button
              v-for="c in convsOf(s)"
              :key="c.id"
              class="sf-conv"
              :class="{ on: c.id === app.activeConv }"
              @click="openConversation(s, c.id)"
            >
              <span>{{ c.title }}</span><small>{{ c.when }}</small>
            </button>
            <div v-if="!convsOf(s).length" class="sf-none">还没有对话</div>
          </div>
        </div>
      </div>
      <div class="ss-new">
        <button class="chip chip-add">＋ 新建空间</button>
      </div>
    </aside>

    <!-- 主区 -->
    <div class="chat-main">
      <div class="chat-flex" :class="{ rail: !!activeConv }">
        <div class="chat-col">
          <!-- 对话标题条 -->
          <div v-if="activeConv" class="chat-hd">
            <div class="chat-hd-l">
              <div class="product-eyebrow">Chat · 学习空间</div>
              <div class="chat-hd-t">{{ currentSpace }}</div>
            </div>
            <button class="chip" @click="newConversation()">＋ 新对话</button>
          </div>

          <div class="chat-shell">
            <!-- 空状态首页 -->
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
                    <button class="send" :disabled="!input.trim()" @click="send">↑</button>
                  </div>
                </div>
                <div class="space-sel-row">
                  <button class="space-sel">
                    📁 学习空间：<b>{{ currentSpace }}</b><span class="ar">∨</span>
                  </button>
                </div>
              </div>
            </div>

            <!-- 消息列表 -->
            <template v-else>
              <div ref="scrollEl" class="chat-scroll" style="display: block">
                <div>
                  <div v-for="(m, i) in activeConv.msgs" :key="i" class="turn" :class="{ me: m.who === 'me' }">
                    <div class="turn-hd">
                      <span class="who" :class="{ me: m.who === 'me' }">{{ m.who === 'me' ? '你' : 'DeepFocus' }}</span>
                      <span class="when">{{ m.when || '' }}</span>
                    </div>
                    <div class="tbody">{{ m.text }}</div>
                  </div>
                </div>
              </div>
              <div class="inbox">
                <textarea
                  id="input"
                  v-model="input"
                  rows="1"
                  placeholder="继续问…"
                  @keydown="onKeydown"
                ></textarea>
                <button class="send" :disabled="!input.trim()" @click="send">↑</button>
              </div>
              <div class="space-sel-row">
                <button class="space-sel">
                  📁 学习空间：<b>{{ currentSpace }}</b><span class="ar">∨</span>
                </button>
              </div>
            </template>
          </div>
        </div>

        <!-- 右侧上下文栏（对话态才显示） -->
        <aside v-if="activeConv" class="ctx-rail">
          <div class="cx-card">
            <div class="cx-hd">空间资料</div>
            <button class="cx-file on"><span class="ic">📄</span>检查点与持久化.pdf</button>
            <button class="cx-file on"><span class="ic">📄</span>12.子图.md</button>
            <button class="cx-file"><span class="ic">📄</span>错题本.md</button>
            <div class="cx-note">勾选的资料会作为回答依据</div>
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
