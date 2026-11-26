<script setup>
/* 侧边导航（2026-11-26 v3，按参考图重画）
 *
 * 参考图的结构：
 *   ┌ 圆角悬浮面板 ───────┐
 *   │ ▣ 标志   名称     ⇥ │  ← 圆形折叠按钮压在面板右边缘
 *   │ 主导航               │  ← 小号灰色分区标题
 *   │ ▢ 今天               │  ← 选中项是浅色 pill（不是黑色块）
 *   │ ▢ 对话               │
 *   │ 知识                 │
 *   │ ▢ 资料               │
 *   │ ▢ 记忆               │
 *   │                     │
 *   │ [亮] [暗]      ⏻     │  ← 底部：主题分段 + 退出
 *   └─────────────────────┘
 *   折叠后：64px 图标条，只留图标，悬停出 tooltip
 */
import { computed, onMounted, ref } from 'vue';
import { settingsApi } from '../api';
import Icon from './Icon.vue';

const props = defineProps({
  groups: { type: Array, default: () => [] },
  page: { type: String, default: '' },
  open: { type: Boolean, default: false },
  scene: { type: String, default: 'white' },
});
const emit = defineEmits(['go', 'toggle', 'scene', 'settings', 'profile', 'logout']);

const menu = ref(false);
const username = ref('');
onMounted(async () => {
  try {
    const acc = await settingsApi.account();
    username.value = acc.username || '';
  } catch (e) {}
});
const initial = computed(() => (username.value || '?').slice(0, 1).toUpperCase());

const items = computed(() => props.groups.flatMap((g) => g.items));
</script>

<template>
  <aside class="side" :class="{ open }">
    <!-- 头部：标志 + 名称 -->
    <div class="side-hd">
      <span class="side-logo">DF</span>
      <span v-if="open" class="side-name">Deep<b>Focus</b></span>
    </div>

    <!-- 折叠按钮：压在面板右边缘（参考图的圆形箭头） -->
    <button class="side-toggle" :title="open ? '收起侧栏' : '展开侧栏'" @click="emit('toggle')">
      <Icon :name="open ? 'chevronLeft' : 'chevronRight'" :size="12" />
    </button>

    <nav class="side-nav">
      <template v-for="g in groups" :key="g.label">
        <div v-if="open" class="side-label">{{ g.label }}</div>
        <button
          v-for="n in g.items"
          :key="n.key"
          class="side-item"
          :class="{ on: page === n.key }"
          @click="emit('go', n.key)"
        >
          <Icon :name="n.icon" :size="17" />
          <span v-if="open" class="side-txt">{{ n.label }}</span>
          <span v-else class="side-tip">{{ n.label }}</span>
        </button>
      </template>
    </nav>

    <div class="side-foot">
      <template v-if="open">
        <div class="side-seg">
          <button
            class="side-seg-item"
            :class="{ on: scene !== 'dark' }"
            title="亮色"
            @click="emit('scene', 'white')"
          >
            <Icon name="spark" :size="12" /> 亮
          </button>
          <button
            class="side-seg-item"
            :class="{ on: scene === 'dark' }"
            title="暗色"
            @click="emit('scene', 'dark')"
          >
            <Icon name="x" :size="12" /> 暗
          </button>
        </div>
      </template>
      <button class="side-avatar" :title="username || '账号'" @click="menu = !menu">
        {{ initial }}
      </button>
      <div v-if="menu" class="side-menu">
        <button class="sm-item" @click="menu = false; emit('profile')">个人主页</button>
        <button class="sm-item" @click="menu = false; emit('settings')">设置</button>
        <div class="sm-sep"></div>
        <button class="sm-item danger" @click="menu = false; emit('logout')">退出登录</button>
      </div>
    </div>
  </aside>
</template>

<style scoped>
.side {
  position: relative;
  /* ⚠️ backdrop-filter 会创建层叠上下文：不给 z-index 的话，
     里面的浮层（头像菜单）会被后面的主面板整块盖住 —— 点得到、看不见。 */
  z-index: 40;
  display: flex;
  flex-direction: column;
  gap: 4px;
  width: 64px;
  padding: 10px 8px 10px;
  border-radius: 26px;
  background: var(--panel);
  border: 1px solid var(--panel-border);
  box-shadow: var(--shadow-layer), var(--inner-hi);
  backdrop-filter: blur(38px) saturate(180%);
  -webkit-backdrop-filter: blur(38px) saturate(180%);
  overflow: visible;
  transition: width 240ms cubic-bezier(.22,.61,.36,1), padding 240ms cubic-bezier(.22,.61,.36,1);
}
.side.open { width: 216px; padding: 10px 10px 10px; }

/* 头部 */
.side-hd { display: flex; align-items: center; gap: 10px; padding: 2px 2px 8px; }
.side-logo {
  width: 36px; height: 36px; flex: none;
  border-radius: 12px;
  background: var(--accent-solid);
  color: var(--ink-invert);
  display: inline-flex; align-items: center; justify-content: center;
  font-size: 11px; font-weight: 700; letter-spacing: 0.02em;
  box-shadow: var(--shadow-soft);
}
.side-name { font-size: 13px; font-weight: 600; letter-spacing: -0.01em; white-space: nowrap; }
.side-name b { font-weight: 700; }

/* 折叠按钮：圆形，骑在右边缘上 */
.side-toggle {
  position: absolute;
  top: 54px; right: -10px;
  width: 22px; height: 22px;
  border-radius: 50%;
  border: 1px solid var(--glass-line);
  background: var(--surface);
  color: var(--ink-3);
  display: inline-flex; align-items: center; justify-content: center;
  cursor: pointer; z-index: 5;
  box-shadow: 0 2px 6px rgba(20, 22, 26, 0.12);
  transition: color 160ms, transform 160ms;
}
.side-toggle:hover { color: var(--ink); transform: scale(1.06); }

/* 导航 */
.side-nav { display: flex; flex-direction: column; gap: 2px; min-height: 0; overflow-y: auto; margin-top: 6px; }
.side-label {
  font-size: 10px; letter-spacing: 0.09em; text-transform: uppercase;
  color: var(--ink-3); font-weight: 600;
  padding: 10px 10px 4px;
}
.side-item {
  position: relative;
  display: flex; align-items: center; justify-content: center;
  width: 46px; height: 40px; margin: 0 auto;
  border-radius: 12px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--ink-2);
  cursor: pointer;
  transition: background 160ms, color 160ms, box-shadow 160ms, transform 120ms;
}
.side.open .side-item { width: 100%; height: 36px; justify-content: flex-start; gap: 10px; padding: 0 10px; }
.side-item:hover { background: rgba(20, 22, 26, 0.05); color: var(--ink); }
html[data-scene="dark"] .side-item:hover { background: rgba(255, 255, 255, 0.07); }
.side-item:active { transform: scale(0.97); }
/* 选中：浅色 pill（参考图 2/4），不是黑色块；深色主题下才用白底 */
.side-item.on {
  background: var(--surface);
  color: var(--ink);
  border-color: var(--glass-line);
  box-shadow: 0 1px 3px rgba(20, 22, 26, 0.1);
  font-weight: 600;
}
html[data-scene="dark"] .side-item.on {
  background: rgba(255, 255, 255, 0.14);
  color: #fff;
  border-color: rgba(255, 255, 255, 0.16);
}
.side-txt { font-size: 13px; letter-spacing: -0.005em; white-space: nowrap; }

/* 折叠态 tooltip */
.side-tip {
  position: absolute;
  left: calc(100% + 12px);
  top: 50%;
  transform: translateY(-50%) translateX(-4px);
  padding: 4px 9px;
  border-radius: 8px;
  background: var(--accent-solid);
  color: var(--ink-invert);
  font-size: 11.5px;
  white-space: nowrap;
  opacity: 0;
  pointer-events: none;
  transition: opacity 140ms, transform 140ms;
  z-index: 40;
  box-shadow: var(--shadow-soft);
}
.side-item:hover .side-tip,
.side-item:focus-visible .side-tip { opacity: 1; transform: translateY(-50%) translateX(0); }

/* 底部：主题分段 + 退出 */
.side-foot {
  margin-top: auto;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding-top: 8px;
  border-top: 1px solid var(--glass-line);
  flex-wrap: wrap;
}
.side-seg {
  display: flex; gap: 2px; padding: 2px;
  border-radius: 999px;
  background: rgba(20, 22, 26, 0.05);
}
html[data-scene="dark"] .side-seg { background: rgba(255, 255, 255, 0.08); }
.side-seg-item {
  display: inline-flex; align-items: center; gap: 4px;
  height: 24px; padding: 0 9px;
  border-radius: 999px; border: none;
  background: transparent; color: var(--ink-3);
  font-size: 11px; cursor: pointer; transition: 140ms;
}
.side-seg-item.on { background: var(--surface); color: var(--ink); font-weight: 550; box-shadow: 0 1px 2px rgba(20, 22, 26, 0.1); }
.side-icon {
  width: 32px; height: 32px;
  display: inline-flex; align-items: center; justify-content: center;
  border-radius: 10px; border: 1px solid transparent;
  background: transparent; color: var(--ink-3);
  cursor: pointer; transition: background 140ms, color 140ms;
}
.side-icon:hover { background: rgba(20, 22, 26, 0.05); color: var(--ink); }
html[data-scene="dark"] .side-icon:hover { background: rgba(255, 255, 255, 0.07); }

.side-avatar {
  width: 30px; height: 30px; flex: none;
  border-radius: 10px; border: 1px solid var(--glass-line);
  background: var(--accent-solid); color: var(--ink-invert);
  display: inline-flex; align-items: center; justify-content: center;
  font-size: 12px; font-weight: 700; cursor: pointer;
  transition: transform 140ms;
}
.side-avatar:hover { transform: scale(1.05); }
.side-menu {
  position: absolute; left: calc(100% + 10px); bottom: 10px; z-index: 60;
  min-width: 132px; padding: 5px;
  border-radius: 12px; border: 1px solid var(--glass-border);
  background: var(--surface); box-shadow: var(--shadow-2);
}
.sm-item {
  width: 100%; text-align: left; padding: 7px 10px;
  border: none; border-radius: 8px; background: transparent;
  color: var(--ink-2); font-size: 12.5px; cursor: pointer;
}
.sm-item:hover { background: rgba(20, 22, 26, 0.06); color: var(--ink); }
.sm-item.danger { color: var(--danger); }
.sm-sep { height: 1px; margin: 4px 6px; background: var(--glass-line); }
</style>