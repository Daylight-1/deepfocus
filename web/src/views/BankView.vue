<script setup>
/* 题库（2026-11-26）
 *
 * 现状：后端还没有题目 / 错题模型，也没有对应接口。
 * 之前这页塞了 5 道硬编码题和"正确率 81%"的假数字 —— 那是错的：用户会当成真的。
 * 现在只留一个诚实的占位：说清它将来是什么、缺什么、现在能做什么。
 */
import Icon from '../components/Icon.vue';

const PLANNED = [
  { t: '题目模型', d: '题干 / 选项 / 答案 / 解析 / 所属科目，落 df_question' },
  { t: '错题本', d: '答错的题自动进错题本，支持订正与重做' },
  { t: '间隔复习', d: '按 1 / 3 / 7 / 14 天排复习，和计划页联动' },
  { t: '与对话打通', d: '“帮我出 3 道 LangGraph 题” 走工具调用，结果直接进题库' },
];
</script>

<template>
  <div class="product-page--narrow">
    <header class="product-header">
      <div>
        <h1 class="product-title">题库</h1>
        <p class="product-subtitle">出题、错题本、间隔复习 —— 这一块还没做，先不放假数据。</p>
      </div>
      <span class="bank-status"><Icon name="clock" :size="12" /> 未上线</span>
    </header>

    <div class="df-empty" style="margin-bottom: 16px">
      <b>题库还没接上数据</b>
      <span>
        现在想练题，可以直接在「对话」里说「帮我出 3 道 LangGraph 的练习题」，<br />
        AI 会按你的资料出题；但答题记录和错题本要等题库接口上线。
      </span>
    </div>

    <section class="product-panel">
      <div class="panel-head"><h2>上线后会有</h2><span>四件事</span></div>
      <div class="bank-list">
        <div v-for="p in PLANNED" :key="p.t" class="bank-item">
          <span class="bk-dot"></span>
          <span class="bk-txt"><b>{{ p.t }}</b><i>{{ p.d }}</i></span>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.bank-status {
  display: inline-flex; align-items: center; gap: 6px;
  height: 28px; padding: 0 12px; border-radius: 999px;
  border: 1px solid var(--glass-line); background: rgba(255, 255, 255, 0.7);
  color: var(--ink-3); font-size: 12px;
}
.bank-list { display: flex; flex-direction: column; gap: 10px; }
.bank-item { display: flex; align-items: flex-start; gap: 10px; }
.bk-dot {
  width: 8px; height: 8px; border-radius: 50%; margin-top: 7px; flex: none;
  background: var(--peach);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--peach) 45%, transparent);
}
.bk-txt { display: flex; flex-direction: column; gap: 2px; }
.bk-txt b { font-size: 12.5px; font-weight: 600; }
.bk-txt i { font-style: normal; font-size: 11.5px; color: var(--ink-3); line-height: 1.6; }
</style>