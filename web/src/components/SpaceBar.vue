<script setup>
/* 空间切换器：面包屑里的一枚 chip（2026-11-26 v2）
 * 空间是记忆边界 → 放在面包屑第一位，切它 = 换一整套资料/对话/计划/统计/记忆。
 */
import { computed, ref } from 'vue';
import { app, createSpace, loadSpaces, openSpace } from '../store/app';
import Icon from './Icon.vue';
import Modal from './Modal.vue';

const open = ref(false);
const creating = ref(false);
const current = computed(() => (app.spaces || []).find((s) => s.id === app.openSpaceId) || null);

async function pick(id) {
  open.value = false;
  if (id === app.openSpaceId) return;
  await openSpace(id);
}

async function submitCreate(name) {
  const space = await createSpace(name);
  creating.value = false;
  if (space && space.id) {
    await loadSpaces();
    await pick(space.id);
  }
}
</script>

<template>
  <div class="sb">
    <button class="sb-chip" title="切换学习空间（换空间 = 换一套记忆）" @click="open = !open">
      <span class="sb-dot"></span>
      <b>{{ current ? current.name : '选择空间' }}</b>
      <Icon name="chevronDown" :size="12" />
    </button>

    <div v-if="open" class="sb-pop">
      <div class="sb-hd">切换空间 · 每个空间一套独立记忆</div>
      <button
        v-for="s in app.spaces"
        :key="s.id"
        class="sb-item"
        :class="{ on: s.id === app.openSpaceId }"
        @click="pick(s.id)"
      >
        <span class="sb-nm">{{ s.name }}</span>
        <Icon v-if="s.id === app.openSpaceId" name="check" :size="12" />
      </button>
      <div class="sb-sep"></div>
      <button class="sb-item sb-new" @click.stop="open = false; creating = true">
        <Icon name="plus" :size="12" /> 新建空间
      </button>
    </div>

    <Modal
      :open="creating"
      title="新建学习空间"
      description="一个空间 = 一套独立的记忆：资料、对话、打卡、计划、记忆互不影响。"
      confirm-text="创建"
      with-input
      :input-max="30"
      input-placeholder="例如：考研 / 毕设 / 工作项目"
      @confirm="submitCreate"
      @cancel="creating = false"
    />
  </div>
</template>

<style scoped>
.sb { position: relative; }
.sb-chip {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  height: 28px;
  padding: 0 10px;
  border-radius: 999px;
  border: 1px solid var(--glass-line);
  background: rgba(255, 255, 255, 0.72);
  color: var(--ink);
  font-size: 12.5px;
  font-weight: 550;
  cursor: pointer;
  transition: background 160ms, box-shadow 160ms;
}
.sb-chip:hover { background: #fff; box-shadow: var(--shadow-soft); }
html[data-scene="dark"] .sb-chip { background: rgba(255, 255, 255, 0.08); }
.sb-dot { width: 7px; height: 7px; border-radius: 50%; background: var(--accent-solid); flex: none; }
html[data-scene="dark"] .sb-dot { background: var(--ink); }

.sb-pop {
  position: absolute;
  top: calc(100% + 8px);
  left: 0;
  min-width: 232px;
  z-index: 70;
  padding: 6px;
  border-radius: 18px;
  border: 1px solid var(--glass-border);
  background: rgba(255, 255, 255, 0.92);
  box-shadow: 0 28px 60px -24px rgba(30, 36, 66, 0.4);
  backdrop-filter: blur(24px);
}
html[data-scene="dark"] .sb-pop { background: rgba(32, 35, 43, 0.95); }
.sb-hd { font-size: 10.5px; color: var(--ink-3); padding: 8px 10px; }
.sb-item {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  height: 34px;
  padding: 0 10px;
  border: 1px solid transparent;
  border-radius: 10px;
  background: transparent;
  color: var(--ink-2);
  font-size: 12.5px;
  cursor: pointer;
  text-align: left;
  transition: background 140ms, color 140ms;
}
.sb-item:hover { background: rgba(20, 22, 26, 0.05); color: var(--ink); }
.sb-item.on { background: var(--accent-solid); color: var(--ink-invert); font-weight: 550; }
.sb-nm { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sb-sep { height: 1px; margin: 5px 8px; background: var(--glass-line); }
.sb-new { color: var(--ink-2); font-weight: 550; }
</style>