<script setup>
/* 空间切换器：面包屑里的一枚 chip（2026-11-26 v2）
 * 空间是记忆边界 → 放在面包屑第一位，切它 = 换一整套资料/对话/计划/统计/记忆。
 */
import { computed, ref } from 'vue';
import { app, createSpace, loadSpaces, openSpace } from '../store/app';
import { spacesApi } from '../api';
import Icon from './Icon.vue';
import Modal from './Modal.vue';

const open = ref(false);
const creating = ref(false);
const pendingDelete = ref(null);   // 待确认删除的空间
const deleting = ref(false);
const protectedSpace = ref(null);   // 点了默认空间的删除 → 解释原因
const current = computed(() => (app.spaces || []).find((s) => s.id === app.openSpaceId) || null);

/* 默认空间：2026-11-30 起叫「默认空间」；旧库可能还叫「未分类」（迁移会改，前端兜底）。 */
function isDefaultSpace(s) {
  return !!s && (s.name === '默认空间' || s.name === '未分类');
}

/* 迁移前旧库还会返回「未分类」：展示成新名字，避免和科目桶再次撞名 */
function labelOf(s) {
  return isDefaultSpace(s) ? '默认空间' : (s?.name || '');
}

async function pick(id) {
  open.value = false;
  if (id === app.openSpaceId) return;
  await openSpace(id);
}

function askDelete(space) {
  // 默认空间不能删（后端也会拒）：不静默忽略，明确告诉用户原因
  if (isDefaultSpace(space)) {
    protectedSpace.value = space;
    return;
  }
  pendingDelete.value = space;
}

async function confirmDelete() {
  const space = pendingDelete.value;
  if (!space || deleting.value) return;
  deleting.value = true;
  try {
    await spacesApi.remove(space.id);
    pendingDelete.value = null;
    const wasCurrent = space.id === app.openSpaceId;
    await loadSpaces();
    if (wasCurrent) {
      const fallback = (app.spaces || []).find(isDefaultSpace) || app.spaces?.[0];
      if (fallback) await openSpace(fallback.id);
    }
  } finally {
    deleting.value = false;
  }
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
      <b>{{ current ? labelOf(current) : '选择空间' }}</b>
      <Icon name="chevronDown" :size="12" />
    </button>

    <div v-if="open" class="sb-pop">
      <div class="sb-hd">切换空间（记忆边界）· 每个空间一套独立记忆</div>
      <div v-for="s in app.spaces" :key="s.id" class="sb-row">
        <button class="sb-item" :class="{ on: s.id === app.openSpaceId }" @click="pick(s.id)">
          <span class="sb-nm">{{ labelOf(s) }}</span>
          <Icon v-if="s.id === app.openSpaceId" name="check" :size="12" />
        </button>
        <!-- 默认空间也能点，但弹的是"为什么不能删"的说明 -->
        <button
          class="sb-del"
          :class="{ ghost: isDefaultSpace(s) }"
          :title="
            isDefaultSpace(s)
              ? '默认空间：未归类内容都落在这里，系统不允许删除'
              : '删除这个空间（连同它的资料、对话、计划、打卡、记忆）'
          "
          @click.stop="askDelete(s)"
        >
          <Icon name="trash" :size="12" />
        </button>
      </div>
      <div class="sb-sep"></div>
      <button class="sb-item sb-new" @click.stop="open = false; creating = true">
        <Icon name="plus" :size="12" /> 新建空间
      </button>
    </div>

    <Modal
      :open="!!protectedSpace"
      title="「默认空间」不能删除"
      description="它是默认空间：所有没归类的资料、对话、计划、打卡都会落到这里。删掉它会连这些内容一起删，所以系统不允许。"
      confirm-text="知道了"
      cancel-text="关闭"
      @confirm="protectedSpace = null"
      @cancel="protectedSpace = null"
    />

    <Modal
      :open="!!pendingDelete"
      title="删除这个空间？"
      :description="
        pendingDelete
          ? `「${pendingDelete.name}」里的资料、对话、计划、打卡、记忆都会一起删除，无法恢复。`
          : ''
      "
      confirm-text="删除"
      cancel-text="取消"
      danger
      with-checkbox
      checkbox-label="我已了解风险，并愿意继续"
      @confirm="confirmDelete"
      @cancel="pendingDelete = null"
    />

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

.sb-row { display: flex; align-items: center; gap: 2px; }
.sb-row .sb-item { flex: 1; min-width: 0; }
.sb-del {
  flex: none; width: 26px; height: 26px; border-radius: 7px;
  display: grid; place-items: center; border: none; background: transparent;
  color: var(--ink-3); cursor: pointer;
}
.sb-del:hover { background: rgba(220, 38, 38, 0.1); color: #dc2626; }

.sb-del.ghost { opacity: 0.55; }
.sb-del.ghost:hover { opacity: 1; background: rgba(20, 22, 26, 0.06); color: var(--ink-3); }
</style>