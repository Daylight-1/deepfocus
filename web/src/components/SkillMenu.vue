<script setup>
/* 技能菜单（2026-12-08）：输入框打 `/` 或点「技能」按钮时弹出。
 *
 * 为什么做成"插入 /技能名 文本"而不是另开一个下拉字段：
 * 参考了 Claude Code / Codex 的做法（技能即 slash command，见
 * https://cdn.jsdelivr.net/gh/mateaix/mateclaw@2.0.0/mateclaw-ui/src/components/chat/SkillSlashMenu.vue
 * 与 https://github.com/assistant-ui/assistant-ui/pull/3834/files）——
 * 技能名写在正文里，刷新/回看/评测都天然一致，不靠额外的隐藏状态。
 * 后端已经把 `/技能名` 前缀解析成技能，所以这里只需要把文本插进输入框。
 */
const props = defineProps({
  items: { type: Array, default: () => [] },
  activeIndex: { type: Number, default: 0 },
});
const emit = defineEmits(['select']);

function pick(skill) {
  emit('select', skill);
}
</script>

<template>
  <div class="skill-pop" role="listbox" aria-label="技能">
    <div class="sp-hd">技能 · 只在这条消息里生效</div>
    <div v-if="!items.length" class="sp-empty">没有匹配的技能</div>
    <button
      v-for="(s, i) in items"
      :key="s.name"
      class="sp-item"
      :class="{ on: i === activeIndex }"
      role="option"
      :aria-selected="i === activeIndex"
      @mouseenter="() => {}"
      @click="pick(s)"
    >
      <div class="sp-name">/{{ s.name }}</div>
      <div class="sp-desc">{{ s.description }}</div>
    </button>
    <div class="sp-foot">↑↓ 选择 · Enter 插入 · Esc 取消</div>
  </div>
</template>

<style scoped>
.skill-pop {
  position: absolute; right: 0; bottom: calc(100% + 8px); z-index: 60;
  width: 320px; max-height: 320px; overflow: auto; padding: 5px;
  border-radius: 12px; border: 1px solid var(--glass-border);
  background: var(--surface); box-shadow: var(--shadow-2);
}
.sp-hd {
  padding: 5px 9px 4px; font-size: 10.5px; font-weight: 600;
  color: var(--ink-3); letter-spacing: .03em;
}
.sp-empty { padding: 8px 10px; font-size: 12px; color: var(--ink-3); }
.sp-item {
  width: 100%; display: block; text-align: left; padding: 7px 9px;
  border: none; border-radius: 8px; background: transparent; cursor: pointer;
}
.sp-item:hover, .sp-item.on { background: rgba(20, 22, 26, 0.06); }
html[data-scene="dark"] .sp-item:hover,
html[data-scene="dark"] .sp-item.on { background: rgba(255, 255, 255, 0.08); }
.sp-name { font-size: 12.5px; color: var(--ink); font-weight: 500; }
.sp-desc {
  margin-top: 2px; font-size: 11px; color: var(--ink-3); line-height: 1.5;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
}
.sp-foot {
  padding: 5px 9px 3px; font-size: 10.5px; color: var(--ink-3);
  border-top: 1px solid var(--glass-line); margin-top: 4px;
}
</style>