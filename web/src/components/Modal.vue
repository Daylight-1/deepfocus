<script setup>
/* 通用弹窗：替代 window.prompt / window.confirm
 * 支持：标题+说明+可选输入框、危险态确认、Esc/点遮罩关闭、自动聚焦
 */
import { nextTick, onBeforeUnmount, ref, watch } from 'vue';
import Icon from './Icon.vue';

const props = defineProps({
  open: { type: Boolean, default: false },
  title: { type: String, default: '' },
  description: { type: String, default: '' },
  confirmText: { type: String, default: '确定' },
  cancelText: { type: String, default: '取消' },
  danger: { type: Boolean, default: false },
  withInput: { type: Boolean, default: false },
  inputPlaceholder: { type: String, default: '' },
  inputMax: { type: Number, default: 30 },
  // 打开时预填的内容（编辑已有文本时用；不传就是空）
  inputValue: { type: String, default: '' },
  // 危险操作再加一层：勾选这句之前，确认按钮是禁用的（2026-11-29）
  withCheckbox: { type: Boolean, default: false },
  checkboxLabel: { type: String, default: '我已了解风险，并愿意继续' },
});

const emit = defineEmits(['confirm', 'cancel']);

const value = ref('');
const checked = ref(false);
const inputEl = ref(null);
const confirmEl = ref(null);

watch(
  () => props.open,
  async (v) => {
    if (!v) return;
    value.value = props.inputValue || '';
    checked.value = false;   // 每次打开都从头确认，不继承上次的勾选
    await nextTick();
    if (props.withInput) inputEl.value?.focus();
    else confirmEl.value?.focus();
  }
);

function submit() {
  if (props.withCheckbox && !checked.value) return;
  if (props.withInput) {
    const v = value.value.trim();
    if (!v) return;
    emit('confirm', v);
  } else {
    emit('confirm');
  }
}

function onKey(e) {
  if (e.key === 'Escape') emit('cancel');
}

/* Esc 用全局监听：焦点可能不在遮罩上，绑在元素上会漏 */
watch(
  () => props.open,
  (v) => {
    if (v) document.addEventListener('keydown', onKey);
    else document.removeEventListener('keydown', onKey);
  }
);
onBeforeUnmount(() => document.removeEventListener('keydown', onKey));
</script>

<template>
  <transition name="modal">
    <div v-if="open" class="df-mask" @click.self="emit('cancel')">
      <div class="df-modal" role="dialog" aria-modal="true" :aria-label="title">
        <div class="df-modal-hd">
          <h3>{{ title }}</h3>
          <button class="df-modal-x" title="关闭" @click="emit('cancel')"><Icon name="x" :size="14" /></button>
        </div>

        <p v-if="description" class="df-modal-desc">{{ description }}</p>

        <!-- 默认插槽：需要放富内容（比如计划条目的全文）时用 -->
        <div v-if="$slots.default" class="df-modal-body">
          <slot />
        </div>

        <input
          v-if="withInput"
          ref="inputEl"
          v-model="value"
          class="df-modal-input"
          :placeholder="inputPlaceholder"
          :maxlength="inputMax"
          @keydown.enter.prevent="submit"
          @keydown.esc.prevent="emit('cancel')"
        />

        <label v-if="withCheckbox" class="df-modal-check">
          <input v-model="checked" type="checkbox" />
          <span>{{ checkboxLabel }}</span>
        </label>

        <div class="df-modal-ft">
          <button class="df-btn-ghost" @click="emit('cancel')">{{ cancelText }}</button>
          <button
            ref="confirmEl"
            class="df-btn-primary"
            :class="{ danger }"
            :disabled="(withInput && !value.trim()) || (withCheckbox && !checked)"
            @click="submit"
            @keydown.esc.prevent="emit('cancel')"
          >
            {{ confirmText }}
          </button>
        </div>
      </div>
    </div>
  </transition>
</template>
