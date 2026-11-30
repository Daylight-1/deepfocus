<script setup>
/* 聊天里的作答卡片（2026-11-28；2026-11-30 扩多选/判断/填空）
 *
 * 数据来自 SSE `quiz` 事件（只有 id/stem/options/question_type，**没有答案**）。
 * 作答 → 调 POST /questions/{id}/answer → 本地显示对错和解析 → emit('completed')，
 * 由父组件触发一次讲评。
 */
import { reactive } from 'vue';
import { questionsApi } from '../api';

const props = defineProps({
  items: { type: Array, default: () => [] },
  // 已作答记录（刷新后从消息 meta 恢复；新结构带 user_answer/answer）
  answers: { type: Array, default: () => [] },
});
const emit = defineEmits(['completed']);   // 全部答完才发，父组件据此触发一次讲评

const state = reactive({});   // id → { picked, pickedSet, pickedValue, result, loading }

function st(id) {
  if (!state[id]) {
    state[id] = {
      picked: null, pickedSet: [], pickedValue: null, fillValues: [], shortText: '',
      calcWork: '', calcFinal: '',
      result: null, loading: false,
    };
  }
  return state[id];
}

// 刷新/重进对话后回填"你答了什么、对错、解析"
for (const a of props.answers || []) {
  const s = st(a.question_id);
  const ua = a.user_answer || {};
  const t = a.question_type || 'single';
  if (t === 'multiple') s.pickedSet = [...(ua.choices || [])];
  else if (t === 'true_false') s.pickedValue = ua.value;
  else if (t === 'fill') s.fillValues = [...(ua.blanks || (ua.text ? [ua.text] : []))];
  else if (t === 'short') s.shortText = ua.text || '';
  else if (t === 'calc') { s.calcWork = ua.text || ''; s.calcFinal = ua.final || ''; }
  else s.picked = ua.choice ?? a.choice ?? null;

  s.result = {
    correct: a.correct,
    answer: a.answer || (a.answer_index != null ? { index: a.answer_index } : null),
    answer_index: a.answer_index,
    explanation: a.explanation || '',
    question_type: t,
  };
}

function typeOf(q) {
  return q.question_type || 'single';
}

function isRight(q, oi) {
  const s = st(q.id);
  const res = s.result;
  if (!res) return false;
  const t = typeOf(q);
  if (t === 'multiple') return (res.answer?.indices || []).includes(oi);
  if (t === 'true_false') return res.answer?.value === (oi === 0);
  return res.answer_index === oi;
}

function emitIfAllDone() {
  const done = (id) => {
    const r = st(id).result;
    return !!r && !r.error;
  };
  if (!props.items.every((it) => done(it.id))) return;

  emit('completed', {
    answers: props.items.map((it) => {
      const s = st(it.id);
      const t = typeOf(it);
      const payload =
        t === 'multiple'
          ? { choices: s.pickedSet }
          : t === 'true_false'
            ? { value: s.pickedValue }
            : t === 'fill'
              ? { blanks: s.fillValues }
              : t === 'short'
                ? { text: s.shortText }
                : t === 'calc'
                  ? { text: s.calcWork, final: s.calcFinal }
                  : { choice: s.picked };
      return {
        question_id: it.id,
        ...payload,
        attempt_id: s.result?.attempt_id,
        correct: s.result?.correct,
        answer: s.result?.answer,
        answer_index: s.result?.answer_index,
        explanation: s.result?.explanation || '',
      };
    }),
  });
}

async function submit(q, payload) {
  const s = st(q.id);
  if (s.result || s.loading) return;
  s.loading = true;
  try {
    s.result = await questionsApi.answer(q.id, payload);
    emitIfAllDone();
  } catch (e) {
    s.result = { error: e.message || '判分失败' };
  } finally {
    s.loading = false;
  }
}

function pickSingle(q, index) {
  const s = st(q.id);
  if (s.result || s.loading) return;
  s.picked = index;
  submit(q, { choice: index });
}

function toggleMulti(q, index) {
  const s = st(q.id);
  if (s.result || s.loading) return;
  const i = s.pickedSet.indexOf(index);
  if (i >= 0) s.pickedSet.splice(i, 1);
  else s.pickedSet.push(index);
}

function submitMulti(q) {
  const s = st(q.id);
  if (!s.pickedSet.length || s.result || s.loading) return;
  submit(q, { choices: [...s.pickedSet] });
}

function pickTrue(q, value) {
  const s = st(q.id);
  if (s.result || s.loading) return;
  s.pickedValue = value;
  submit(q, { value });
}

function blankCount(q) {
  return q.blank_count || (st(q.id).result?.answer?.blanks?.length) || 1;
}

function submitFill(q) {
  const s = st(q.id);
  if (s.result || s.loading) return;
  const n = blankCount(q);
  const vals = Array.from({ length: n }, (_, i) => String(s.fillValues[i] ?? '').trim());
  if (vals.some((v) => !v)) return;
  s.fillValues = vals;
  submit(q, { blanks: vals });
}

function submitShort(q) {
  const s = st(q.id);
  if (s.result || s.loading) return;
  const text = String(s.shortText || '').trim();
  if (!text) return;
  s.shortText = text;
  submit(q, { text });
}

function submitCalc(q) {
  const s = st(q.id);
  if (s.result || s.loading) return;
  const work = String(s.calcWork || '').trim();
  const final = String(s.calcFinal || '').trim();
  if (!work || !final) return;
  s.calcWork = work;
  s.calcFinal = final;
  submit(q, { text: work, final });
}
</script>

<template>
  <div class="quiz-card">
    <div class="qc-hd">小测 · {{ items.length }} 题</div>
    <div v-for="(q, qi) in items" :key="q.id" class="qc-q">
      <div class="qc-stem">
        <span class="qc-no">{{ qi + 1 }}</span>{{ q.stem }}
      </div>
      <div v-if="q.tags?.length" class="qc-tags">
        <span v-for="t in q.tags" :key="t">{{ t }}</span>
      </div>

      <!-- 计算 -->
      <div v-if="typeOf(q) === 'calc'" class="qc-opts qc-short">
        <textarea
          v-model="st(q.id).calcWork"
          :disabled="!!st(q.id).result && !st(q.id).result.error"
          rows="5"
          placeholder="写关键步骤/公式；高数写推导，物理写单位和方向"
        ></textarea>
        <input
          v-model="st(q.id).calcFinal"
          class="qc-final"
          :disabled="!!st(q.id).result && !st(q.id).result.error"
          placeholder="最终答案（只填数值/表达式，如 2 或 x**2）"
        />
        <button
          v-if="!st(q.id).result"
          class="btn-primary qc-submit"
          :disabled="st(q.id).loading || !String(st(q.id).calcWork || '').trim() || !String(st(q.id).calcFinal || '').trim()"
          @click="submitCalc(q)"
        >提交答案</button>
      </div>

      <!-- 简答 -->
      <div v-else-if="typeOf(q) === 'short'" class="qc-opts qc-short">
        <textarea
          v-model="st(q.id).shortText"
          :disabled="!!st(q.id).result && !st(q.id).result.error"
          rows="4"
          placeholder="写清关键步骤/结论；高数写公式，物理写单位和方向"
        ></textarea>
        <button
          v-if="!st(q.id).result"
          class="btn-primary qc-submit"
          :disabled="st(q.id).loading || !String(st(q.id).shortText || '').trim()"
          @click="submitShort(q)"
        >提交答案</button>
      </div>

      <!-- 填空 -->
      <div v-else-if="typeOf(q) === 'fill'" class="qc-opts qc-fill">
        <label v-for="bi in blankCount(q)" :key="bi" class="qc-fill-row">
          <span>第 {{ bi }} 空</span>
          <input
            v-model="st(q.id).fillValues[bi - 1]"
            :disabled="!!st(q.id).result && !st(q.id).result.error"
            placeholder="填答案（数学式用 x^2 / 1/2，物理带单位）"
          />
        </label>
        <button
          v-if="!st(q.id).result"
          class="btn-primary qc-submit"
          :disabled="st(q.id).loading"
          @click="submitFill(q)"
        >提交答案</button>
      </div>

      <!-- 多选 -->
      <div v-else-if="typeOf(q) === 'multiple'" class="qc-opts">
        <button
          v-for="(opt, oi) in q.options"
          :key="oi"
          class="qc-opt"
          :class="{
            picked: st(q.id).pickedSet.includes(oi),
            right: isRight(q, oi),
          }"
          :disabled="!!st(q.id).result && !st(q.id).result.error"
          @click="toggleMulti(q, oi)"
        >
          <b>{{ 'ABCDEF'[oi] }}</b>{{ opt }}
        </button>
        <button
          v-if="!st(q.id).result"
          class="btn-primary qc-submit"
          :disabled="!st(q.id).pickedSet.length || st(q.id).loading"
          @click="submitMulti(q)"
        >提交答案（全对才算对）</button>
      </div>

      <!-- 判断 -->
      <div v-else-if="typeOf(q) === 'true_false'" class="qc-opts qc-tf">
        <button
          v-for="(opt, oi) in (q.options?.length ? q.options : ['正确', '错误'])"
          :key="oi"
          class="qc-opt"
          :class="{
            picked: st(q.id).pickedValue === (oi === 0),
            right: isRight(q, oi),
            wrong: st(q.id).result && st(q.id).pickedValue === (oi === 0) && !st(q.id).result.correct,
          }"
          :disabled="!!st(q.id).result && !st(q.id).result.error"
          @click="pickTrue(q, oi === 0)"
        >
          <b>{{ oi === 0 ? '✓' : '✗' }}</b>{{ opt }}
        </button>
      </div>

      <!-- 单选 -->
      <div v-else class="qc-opts">
        <button
          v-for="(opt, oi) in q.options"
          :key="oi"
          class="qc-opt"
          :class="{
            picked: st(q.id).picked === oi,
            right: isRight(q, oi),
            wrong: st(q.id).result && st(q.id).picked === oi && !st(q.id).result.correct,
          }"
          :disabled="!!st(q.id).result && !st(q.id).result.error"
          @click="pickSingle(q, oi)"
        >
          <b>{{ 'ABCD'[oi] }}</b>{{ opt }}
        </button>
      </div>

      <div v-if="st(q.id).result && !st(q.id).result.error" class="qc-res">
        <b :class="{ ok: st(q.id).result.correct }">
          {{ st(q.id).result.correct ? '答对了' : '答错了' }}
        </b>
        <span v-if="st(q.id).result.explanation">{{ st(q.id).result.explanation }}</span>
        <div v-if="typeOf(q) === 'short' || typeOf(q) === 'calc'" class="qc-short-res">
          <b>得分：{{ st(q.id).result.score }} / {{ st(q.id).result.max_score }}</b>
          <div v-if="typeOf(q) === 'calc'">
            最终答案：
            {{ st(q.id).result.final_ok === true ? '等价 ✓' : st(q.id).result.final_ok === false ? '不等价 ✗' : '无法解析（按 rubric 判）' }}
          </div>
          <div v-if="st(q.id).result.feedback">阅卷反馈：{{ st(q.id).result.feedback }}</div>
          <div v-if="st(q.id).result.answer?.reference">参考答案：{{ st(q.id).result.answer.reference }}</div>
          <ul v-if="st(q.id).result.points?.length">
            <li v-for="(p, pi) in st(q.id).result.points" :key="pi" :class="{ met: p.met }">
              {{ p.met ? '✓' : '✗' }} {{ p.point }}
            </li>
          </ul>
        </div>
        <div v-if="typeOf(q) === 'fill' && st(q.id).result.answer?.blanks" class="qc-ref">
          参考答案：{{ st(q.id).result.answer.blanks.map((g) => g[0]).join(' / ') }}
        </div>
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
.qc-tags { display: flex; gap: 6px; flex-wrap: wrap; margin: -2px 0 8px 22px; }
.qc-tags span {
  font-size: 10px; padding: 2px 7px; border-radius: 999px;
  color: var(--text-heading-muted); background: var(--surface-card);
  border: 1px solid var(--surface-card-border);
}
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
.qc-submit { align-self: flex-start; margin-top: 4px; padding: 6px 14px; font-size: 12.5px; }
.qc-fill-row { display: flex; align-items: center; gap: 8px; font-size: 12.5px; color: var(--text-heading-muted); }
.qc-fill-row span { flex: none; width: 52px; }
.qc-fill-row input {
  flex: 1; height: 34px; padding: 0 10px; border-radius: 8px; font-size: 13px;
  border: 1px solid var(--surface-card-border); background: var(--surface-card); color: var(--text-heading);
}
.qc-ref { margin-top: 4px; color: var(--text-heading-muted); }
.qc-short textarea {
  width: 100%; padding: 8px 10px; border-radius: 8px; font-size: 13px; line-height: 1.7;
  border: 1px solid var(--surface-card-border); background: var(--surface-card); color: var(--text-heading);
  resize: vertical;
}
.qc-short-res { margin-top: 5px; }
.qc-final {
  height: 34px; padding: 0 10px; border-radius: 8px; font-size: 13px;
  border: 1px solid var(--surface-card-border); background: var(--surface-card); color: var(--text-heading);
}
.qc-short-res ul { margin: 4px 0; padding-left: 18px; }
.qc-short-res li.met { color: #16a34a; }
.qc-tf .qc-opt { justify-content: center; }
.qc-tf .qc-opt b { width: auto; }
.qc-res { margin-top: 8px; font-size: 12.5px; line-height: 1.7; color: var(--text-heading-muted); }
.qc-res b { color: #dc2626; margin-right: 6px; }
.qc-res b.ok { color: #16a34a; }
.qc-res.bad { color: #dc2626; }
</style>