/* JWT 的存取只在这一个文件里 —— 以后想换成 httpOnly cookie，只改这里。
 *
 * 为什么放 localStorage：
 *   刷新页面不丢、关浏览器还在；代价是 XSS 能读到它，
 *   所以 markdown 渲染必须过 DOMPurify（见 docs/ARCH.md ADR-010）。
 *
 * 为什么到处 try/catch：
 *   隐私模式或用户禁用了存储时 localStorage 会直接抛异常，
 *   不接住的话整个应用白屏 —— 而它只是个便利设施，不该有这种杀伤力。
 */

const KEY = 'df_token';

export function getToken() {
  try {
    return localStorage.getItem(KEY) || '';
  } catch (e) {
    return '';
  }
}

export function setToken(token) {
  try {
    localStorage.setItem(KEY, token);
  } catch (e) {}
}

export function clearToken() {
  try {
    localStorage.removeItem(KEY);
  } catch (e) {}
}