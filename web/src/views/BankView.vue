<script setup>
import { computed, ref } from 'vue';

// 题目数据：接后端后来自题库接口
const questions = ref([
  { t: '子图和父图共享 thread_id，但检查点为什么会隔离？', src: '子图与检查点', due: '明天', s: 'no' },
  { t: 'per-thread 与 per-invocation 的区别是什么？', src: '持久化策略', due: '3 天后', s: 'ok' },
  { t: '超步的三个阶段分别做什么？', src: '图运行过程', due: '今天', s: 'ok' },
  { t: '条件边的路由函数返回值有什么要求？', src: '控制流', due: '明天', s: 'new' },
  { t: 'Send 扇出适合什么场景？', src: '扇入扇出', due: '一周后', s: 'no' },
]);

const filters = [
  { key: 'all', label: '全部' },
  { key: 'wrong', label: '错题' },
  { key: 'todo', label: '未做' },
  { key: 'due', label: '待复习' },
];

const active = ref('all');
const expanded = ref({});

const list = computed(() => {
  const f = active.value;
  return questions.value.filter((q) =>
    f === 'all' ? true : f === 'wrong' ? q.s === 'no' : f === 'todo' ? q.s === 'new' : q.due === '明天'
  );
});

function markOf(q) {
  return q.s === 'ok' ? '✓' : q.s === 'no' ? '✕' : '·';
}
function clsOf(q) {
  return q.s === 'ok' ? 'ok' : q.s === 'no' ? 'no' : '';
}
function toggle(i) {
  expanded.value[i] = !expanded.value[i];
}
</script>

<template>
  <div class="product-page--narrow" style="margin: 0 auto">
    <header class="product-header">
      <div>
        <div class="product-eyebrow">Bank</div>
        <h1 class="product-title">{{ questions.length }} 道题</h1>
        <p class="product-subtitle">正确率 81%，9 道错题待订正，4 道今天该复习。</p>
      </div>
      <div style="display: flex; gap: 0.4rem">
        <button
          v-for="f in filters"
          :key="f.key"
          class="chip"
          :class="{ on: active === f.key }"
          @click="active = f.key"
        >
          {{ f.label }}
        </button>
      </div>
    </header>

    <div>
      <div v-for="(q, i) in list" :key="i" class="qitem">
        <div class="qhead" @click="toggle(i)">
          <span class="qst" :class="clsOf(q)">{{ markOf(q) }}</span>
          <span class="qmain">
            <span class="qtext">{{ q.t }}</span>
            <span class="qmeta"><span>{{ q.src }}</span><span>复习 {{ q.due }}</span></span>
          </span>
        </div>
        <div class="qd" :class="{ on: expanded[i] }">
          <b>答案要点</b> —— 父节点路径 + 任务 ID 组成命名空间；per-thread 去掉任务 ID 保持稳定。
        </div>
      </div>
    </div>
  </div>
</template>
