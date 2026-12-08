<script setup>
/* 命令面板（⌘K / Ctrl+K）—— 对齐参考图里那个「白色玻璃 + 快捷键」的浮层
 *
 * 为什么加它：页面多了以后（8 个）全靠 rail 点太慢；而且参考图里这个元件是视觉主角之一。
 * 只做"跳转 + 一个动作"，不做花活。
 */
import { computed, nextTick, onMounted, onBeforeUnmount, ref, watch } from 'vue';
import { app, loadSpaces, setScene } from '../store/app';
import Icon from './Icon.vue';

const props = defineProps({
  items: { type: Array, default: () => [] },   // [{key,label,hint,icon,kbd}]
});
const emit = defineEmits(['pick']);

const open = ref(false);
const q = ref('');
const cursor = ref(0);
const inputEl = ref(null);

const filtered = computed(() => {
  const k = q.value.trim().toLowerCase();
  if (!k) return props.items;
  return props.items.filter(
    (it) =>
      it.label.toLowerCase().includes(k) ||
      (it.hint || '').toLowerCase().includes(k) ||
      String(it.key).toLowerCase().includes(k)
  );
});

watch(filtered, () => (cursor.value = 0));

async function show() {
  open.value = true;
  q.value = '';
  cursor.value = 0;
  await nextTick();
  inputEl.value?.focus();
}

function hide() {
  open.value = false;
}

/* ⚠️ 必须显式暴露：`<script setup>` 组件默认是封闭的，父组件通过 ref 拿到的是空代理。
   少了这行，`$refs.palette.show()` 会抛 "show is not a function"，
   被全局错误处理器接住 → 页面左下角弹"界面出错了"（2026-12-08 用户实际踩到）。 */
defineExpose({ show, hide });

function run(it) {
  if (!it) return;
  hide();
  emit('pick', it);
}

function onKey(e) {
  // ⌘K / Ctrl+K 打开；打开时 ↑↓ 选择、Enter 执行、Esc 关闭
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
    e.preventDefault();
    open.value ? hide() : show();
    return;
  }
  if (!open.value) return;
  if (e.key === 'Escape') return hide();
  if (e.key === 'ArrowDown') {
    e.preventDefault();
    cursor.value = Math.min(cursor.value + 1, filtered.value.length - 1);
  } else if (e.key === 'ArrowUp') {
    e.preventDefault();
    cursor.value = Math.max(cursor.value - 1, 0);
  } else if (e.key === 'Enter') {
    e.preventDefault();
    run(filtered.value[cursor.value]);
  }
}

onMounted(() => window.addEventListener('keydown', onKey));
onBeforeUnmount(() => window.removeEventListener('keydown', onKey));
</script>

<template>
  <Teleport to="body">
    <div v-if="open" class="cp-mask" @click.self="hide">
      <div class="cp" role="dialog" aria-label="命令面板">
        <div class="cp-input">
          <Icon name="search" :size="15" />
          <input
            ref="inputEl"
            v-model="q"
            placeholder="搜页面 / 对话 / 资料…"
            @keydown.esc.prevent="hide"
          />
          <span class="cp-esc">esc</span>
        </div>

        <div class="cp-list">
          <button
            v-for="(it, i) in filtered"
            :key="it.key"
            class="cp-item"
            :class="{ on: i === cursor }"
            @mouseenter="cursor = i"
            @click="run(it)"
          >
            <span class="cp-ico"><Icon :name="it.icon || 'chevronRight'" :size="14" /></span>
            <span class="cp-txt">
              <b>{{ it.label }}</b>
              <i v-if="it.hint">{{ it.hint }}</i>
            </span>
            <span v-if="it.kbd" class="cp-kbd">{{ it.kbd }}</span>
          </button>
          <p v-if="!filtered.length" class="cp-none">没有匹配的页面、对话或资料</p>
        </div>

        <div class="cp-foot">
          <span><b>↑↓</b> 选择</span>
          <span><b>↵</b> 打开</span>
          <span><b>esc</b> 关闭</span>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.cp-mask {
  position: fixed; inset: 0; z-index: 200;
  display: flex; align-items: flex-start; justify-content: center;
  padding-top: 14vh;
  background: rgba(18, 20, 28, 0.16);
  backdrop-filter: blur(6px);
  animation: cp-fade 140ms ease-out;
}
@keyframes cp-fade { from { opacity: 0 } to { opacity: 1 } }

.cp {
  width: min(560px, calc(100vw - 32px));
  border-radius: 22px;
  background: rgba(255, 255, 255, 0.94);
  border: 1px solid rgba(255, 255, 255, 0.95);
  box-shadow: 0 40px 90px -30px rgba(18, 22, 36, 0.42);
  backdrop-filter: blur(30px) saturate(150%);
  overflow: hidden;
  animation: cp-in 180ms cubic-bezier(0.22, 0.61, 0.36, 1);
}
@keyframes cp-in { from { opacity: 0; transform: translateY(-8px) scale(0.985) } to { opacity: 1; transform: none } }
html[data-scene="dark"] .cp { background: rgba(30, 33, 40, 0.96); }

.cp-input { display: flex; align-items: center; gap: 10px; padding: 14px 16px; border-bottom: 1px solid var(--glass-line); color: var(--ink-3); }
.cp-input input {
  flex: 1; border: none; outline: none; background: transparent;
  font-size: 14px; color: var(--ink);
}
.cp-esc {
  font-size: 10.5px; padding: 2px 7px; border-radius: 6px;
  border: 1px solid var(--glass-line); color: var(--ink-3);
}

.cp-list { max-height: 340px; overflow-y: auto; padding: 6px; }
.cp-item {
  width: 100%; display: flex; align-items: center; gap: 10px;
  padding: 9px 10px; border-radius: 12px; border: none; background: transparent;
  cursor: pointer; text-align: left; transition: background 120ms;
}
.cp-item.on { background: rgba(20, 22, 26, 0.06); }
html[data-scene="dark"] .cp-item.on { background: rgba(255, 255, 255, 0.08); }
.cp-ico {
  width: 26px; height: 26px; border-radius: 8px; flex: none;
  display: inline-flex; align-items: center; justify-content: center;
  background: rgba(20, 22, 26, 0.05); color: var(--ink-2);
}
.cp-txt { display: flex; flex-direction: column; min-width: 0; }
.cp-txt b { font-size: 13px; font-weight: 550; color: var(--ink); }
.cp-txt i { font-style: normal; font-size: 11px; color: var(--ink-3); }
.cp-kbd {
  margin-left: auto; font-size: 10.5px; color: var(--ink-3);
  padding: 2px 7px; border-radius: 6px; border: 1px solid var(--glass-line);
}
.cp-none { font-size: 12.5px; color: var(--ink-3); padding: 14px 12px; }

.cp-foot {
  display: flex; gap: 14px; padding: 9px 16px;
  border-top: 1px solid var(--glass-line);
  font-size: 10.5px; color: var(--ink-3);
}
.cp-foot b { font-weight: 600; color: var(--ink-2); }
</style>