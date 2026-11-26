import { createApp } from 'vue';

import App from './App.vue';
import './styles/app.css';
import './styles/design.css'; // 新设计系统：覆盖旧视觉层（必须排在 app.css 之后）
import './styles/markdown.css';

const app = createApp(App);

/* 兜底：组件渲染抛错时不要把整页打成白屏。
   2026-11-27 的教训 —— 模板引用了未定义的 computed（`modelFiltered`），
   一点开模型菜单就 TypeError，整个 #app 直接被 Vue 卸掉，用户只看到白屏，
   也看不到任何原因。这里至少把错误留在控制台并弹一条可读提示。 */
app.config.errorHandler = (err, _instance, info) => {
  console.error('[DeepFocus] 渲染出错：', err, info);
  const box = document.createElement('div');
  box.style.cssText =
    'position:fixed;left:16px;bottom:16px;z-index:9999;max-width:520px;padding:10px 12px;' +
    'border-radius:10px;background:#fff1f0;border:1px solid #ffa39e;color:#a8071a;' +
    'font:12px/1.6 system-ui,-apple-system,"Microsoft YaHei",sans-serif;white-space:pre-wrap';
  box.textContent = `界面出错了：${err && err.message ? err.message : err}\n（详情见控制台，刷新后其它页面可用）`;
  document.body.appendChild(box);
  setTimeout(() => box.remove(), 8000);
};

app.mount('#app');