<script setup>
import { computed, ref } from 'vue';
import Icon from '../components/Icon.vue';

// 资料数据：接后端后来自 POST/GET /spaces/{id}/documents
const docs = ref([
  { n: '第12章 子图.md', t: 'md', c: 74, ok: true },
  { n: '第9章 中断.md', t: 'md', c: 96, ok: true },
  { n: '我的笔记 1102.md', t: 'md', c: 31, ok: true },
  { n: 'LangGraph 课件.pdf', t: 'pdf', c: 128, ok: true },
  { n: '官方文档 · 持久化.pdf', t: 'pdf', c: 212, ok: false },
  { n: '昨天的对话记录.txt', t: 'txt', c: 9, ok: true },
]);

const totalChunks = computed(() => docs.value.reduce((a, d) => a + d.c, 0));
const indexed = computed(() => docs.value.filter((d) => d.ok).length);

function remove(i) {
  docs.value.splice(i, 1);
}
</script>

<template>
  <div class="product-page--narrow" style="margin: 0 auto">
    <header class="product-header">
      <div>
        <h1 class="product-title">资料库</h1>
        <p class="product-subtitle">
          {{ docs.length }} 份文档，{{ totalChunks.toLocaleString() }} 个分块，{{ indexed }} 份参与当前问答。
        </p>
      </div>
    </header>

    <div class="upload">
      <div class="ico"><Icon name="upload" :size="18" /></div>
      <div class="t">拖入资料，或点击上传</div>
      <div class="s">PDF · Markdown · TXT · DOCX，上传后自动分块建索引</div>
    </div>

    <div style="margin-top: 0.75rem">
      <div v-for="(d, i) in docs" :key="d.n" class="doc">
        <span class="ext">{{ d.t }}</span>
        <span class="info">
          <span class="nm">{{ d.n }}</span>
          <span class="sub">{{ d.c }} 个分块</span>
        </span>
        <span class="st" :class="{ run: !d.ok }">{{ d.ok ? '已索引' : '索引中' }}</span>
        <button class="x" @click="remove(i)"><Icon name="x" :size="13" /></button>
      </div>
    </div>
  </div>
</template>
