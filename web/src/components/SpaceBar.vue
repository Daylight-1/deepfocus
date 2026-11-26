<script setup>
/* 空间上下文条（2026-11-26）
 *
 * 为什么放在所有页面之上：空间是**记忆边界**——资料、对话、计划、统计、记忆都只属于一个空间。
 * 所以它必须是常驻上下文，而不是"资料页里的一个下拉框"：用户任何时刻都要知道
 * "我现在在哪个空间里"，切换后所有页面的数据一起换。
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
  await openSpace(id);          // store 里会重载会话列表；各页面 watch openSpaceId 自行刷新
  app.page = app.page;          // 触发一次重渲染（视图内 watch 已覆盖主要数据）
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
  <div class="spacebar">
    <div class="sb-left">
      <button class="sb-cur" :title="'切换学习空间'" @click="open = !open">
        <span class="sb-dot"></span>
        <b>{{ current ? current.name : '未选择空间' }}</b>
        <Icon name="chevronDown" :size="13" />
      </button>

      <div v-if="open" class="sb-pop">
        <div class="sb-hd">切换空间</div>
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
    </div>

    <p class="sb-note">
      资料、对话、计划、统计、记忆都只属于这个空间 —— 换空间就是换一套记忆。
    </p>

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
.spacebar{
  position:sticky;top:0;z-index:30;display:flex;align-items:center;gap:.9rem;
  padding:.55rem 1.4rem;margin:0 0 .2rem;
  border-bottom:1px solid var(--surface-card-border);
  background:color-mix(in srgb,var(--background) 88%,transparent);
  backdrop-filter:blur(10px);
}
.sb-left{position:relative;flex:none}
.sb-cur{
  display:inline-flex;align-items:center;gap:.45rem;padding:.3rem .6rem;border-radius:.45rem;
  border:1px solid var(--surface-card-border);background:var(--surface-input-bg);
  color:var(--text-heading);font-size:.8rem;cursor:pointer;transition:.16s;
}
.sb-cur:hover{border-color:var(--border)}
.sb-dot{width:6px;height:6px;border-radius:50%;background:var(--primary);flex:none}
.sb-pop{
  position:absolute;top:calc(100% + .4rem);left:0;min-width:13rem;padding:.35rem;
  border-radius:.55rem;border:1px solid var(--surface-card-border);background:var(--glass);
  box-shadow:0 12px 30px rgba(0,0,0,.14);z-index:40;
}
.sb-hd{font-size:.66rem;color:var(--text-heading-muted);padding:.2rem .45rem .35rem}
.sb-item{
  width:100%;display:flex;align-items:center;justify-content:space-between;gap:.5rem;
  padding:.4rem .5rem;border-radius:.4rem;border:none;background:transparent;
  color:var(--text-heading-muted);font-size:.78rem;cursor:pointer;text-align:left;transition:.14s;
}
.sb-item:hover{background:color-mix(in srgb,var(--primary) 8%,transparent);color:var(--text-heading)}
.sb-item.on{color:var(--text-heading);background:color-mix(in srgb,var(--primary) 10%,transparent)}
.sb-nm{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.sb-sep{height:1px;margin:.3rem .2rem;background:var(--surface-card-border)}
.sb-new{color:var(--primary)}
.sb-note{margin:0;font-size:.68rem;color:var(--text-heading-muted);opacity:.8}
@media (max-width:768px){ .sb-note{display:none} .spacebar{padding:.5rem .9rem} }
</style>