<script setup>
/* 聊天里的作答卡片（2026-11-28）
 *
 * 数据来自 SSE `quiz` 事件（只有 id/stem/options，**没有答案**）。
 * 点选项 → 调 POST /questions/{id}/answer → 本地显示对错和解析 → emit('answered')，
 * 由父组件触发 agent 接话（讲解 + 换一道）。
 */
import { reactive } from 'vue';
import { questionsApi } from '../api';

const props = defineProps({
  items: { type: Array, default: () => [] },
  // 已作答记录（刷新后从消息 meta 恢复）
  answers: { type: Array, default: () => [] },
});
const emit = defineEmits(['completed']);   // 全部答完才发，父组件据此触发一次讲评

const state = reactive({});   // id → { picked, result, loading }

// 刷新/重进对话后回填"你答了哪个、对错、解析"
for (const a of props.answers || []) {
  state[a.question_id] = {
    picked: a.choice,
    result: {
      correct: a.correct,
      answer_index: a.answer_index,
      explanation: a.explanation || '',
    },
    loading: false,
  };
}

function st(id) {
  if (!state[id]) state[id] = { picked: null, result: null, loading: false };
  return state[id];
}

async function pick(q, index) {
  const s = st(q.id);
  if (s.result || s.loading) return;
  s.picked = index;
  s.loading = true;
  try {
    s.result = await questionsApi.answer(q.id, index);

    // 全部题目都答完了 → 通知父组件做**一次**讲评（而不是每题讲一次）
    // 判分失败（result.error）不算答完：否则选项被锁死、还会把无效 choice 送进讲评
    const done = (id) => {
      const r = st(id).result;
      return !!r && !r.error;
    };
    const all = props.items.every((it) => done(it.id));
    if (all) {
      emit('completed', {
        answers: props.items.map((it) => ({
          question_id: it.id,
          choice: st(it.id).picked,
          correct: st(it.id).result?.correct,
          answer_index: st(it.id).result?.answer_index,
          explanation: st(it.id).result?.explanation || '',
        })),
      });
    }
  } catch (e) {
    s.result = { error: e.message || '判分失败' };
  } finally {
    s.loading = false;
  }
}
</script>

<template>
  <div class="quiz-card">
    <div class="qc-hd">小测 · {{ items.length }} 题</div>
    <div v-for="(q, qi) in items" :key="q.id" class="qc-q">
      <div class="qc-stem">
        <span class="qc-no">{{ qi + 1 }}</span>{{ q.stem }}
      </div>
      <div class="qc-opts">
        <button
          v-for="(opt, oi) in q.options"
          :key="oi"
          class="qc-opt"
          :class="{
            picked: st(q.id).picked === oi,
            right: st(q.id).result && st(q.id).result.answer_index === oi,
            wrong: st(q.id).result && st(q.id).picked === oi && !st(q.id).result.correct,
          }"
          :disabled="!!st(q.id).result && !st(q.id).result.error"
          @click="pick(q, oi)"
        >
          <b>{{ 'ABCD'[oi] }}</b>{{ opt }}
        </button>
      </div>
      <div v-if="st(q.id).result && !st(q.id).result.error" class="qc-res">
        <b :class="{ ok: st(q.id).result.correct }">
          {{ st(q.id).result.correct ? '答对了' : '答错了' }}
        </b>
        <span v-if="st(q.id).result.explanation">{{ st(q.id).result.explanation }}</span>
      </div>
      <div v-else-if="st(q.id).result?.error" class="qc-res bad">{{ st(q.id).result.error }}</div>
    </div>
  </div>
</template>

<style scoped>
.quiz-card {
  margin-top: 10px;
  padding: 14px 16px;
  border-radius: 12px;
  border: 1px solid var(--surface-card-border);
  background: var(--surface-2);
}
.qc-hd {
  font-size: 11.5px;
  color: var(--text-heading-muted);
  margin-bottom: 10px;
  letter-spacing: .04em;
}
.qc-q + .qc-q { margin-top: 16px; padding-top: 14px; border-top: 1px dashed var(--surface-card-border); }
.qc-stem { font-size: 14px; line-height: 1.65; color: var(--text-heading); margin-bottom: 8px; }
.qc-no {
  display: inline-block; width: 18px; margin-right: 4px;
  font-size: 11.5px; color: var(--text-heading-muted); font-variant-numeric: tabular-nums;
}
.qc-opts { display: flex; flex-direction: column; gap: 6px; }
.qc-opt {
  display: flex; gap: 10px; align-items: flex-start;
  padding: 9px 12px; border-radius: 9px; cursor: pointer; text-align: left;
  border: 1px solid var(--surface-card-border); background: var(--surface-card);
  color: var(--text-heading); font-size: 13.5px; line-height: 1.5;
}
.qc-opt b { flex: none; width: 16px; color: var(--text-heading-muted); }
.qc-opt:hover:not(:disabled) { border-color: var(--primary); }
.qc-opt.picked { border-color: var(--primary); }
.qc-opt.right { border-color: #16a34a; background: rgba(22,163,74,.08); }
.qc-opt.wrong { border-color: #dc2626; background: rgba(220,38,38,.08); }
.qc-res { margin-top: 8px; font-size: 12.5px; line-height: 1.7; color: var(--text-heading-muted); }
.qc-res b { color: #dc2626; margin-right: 6px; }
.qc-res b.ok { color: #16a34a; }
.qc-res.bad { color: #dc2626; }
</style>