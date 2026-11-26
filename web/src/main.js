import { createApp } from 'vue';
import App from './App.vue';
import './styles/app.css';
import './styles/design.css'; // 新设计系统：覆盖旧视觉层（必须排在 app.css 之后）
import './styles/markdown.css';

createApp(App).mount('#app');
