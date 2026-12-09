<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import {
  app,
  activeConversation,
  conversationsOf,
  createConversation,
  createSpace,
  loadConversations,
  loadSpaces,
  removeSpace,
  openConversation,
  openSpace,
  spaceName,
} from '../store/app';
import { convApi, docsApi, modelsApi, settingsApi, skillsApi, subjectsApi } from '../api';
import { renderChatMarkdown, renderMarkdown } from '../lib/markdown';
import Modal from '../components/Modal.vue';
import Icon from '../components/Icon.vue';
import QuizCard from '../components/QuizCard.vue';
import SkillMenu from '../components/SkillMenu.vue';

const input = ref('');
const scrollEl = ref(null);
const atBottom = ref(true);        // 是否贴底（决定"回到底部"按钮是否出现）
const outlineHover = ref(false);   // 大纲浮层是否展开（hover 细条触发）
const outlineActive = ref(0);      // 当前**读到**的轮次（随滚动变化；初值在 turns 算出后指向最后一条）
const outlineHoverIdx = ref(-1);   // 鼠标悬停的轮次（只影响浮层高亮）
const compact = ref(false);        // 窄屏：大纲细条直接隐藏
let outlineTimer = null;

function showOutline() {
  clearTimeout(outlineTimer);
  outlineHover.value = true;
}

function scheduleOutlineHide() {
  clearTimeout(outlineTimer);
  outlineTimer = setTimeout(() => {
    outlineHover.value = false;
  }, 240);   // 240ms 宽限：鼠标从细条移到浮层不会闪断
}
const railOpen = ref(true);        // 右侧上下文栏（抽屉）：默认展开
const spaceMenuOpen = ref(false);  // 输入框下方的空间下拉
const sideOpen = ref(false);       // 窄屏时侧栏抽屉
const spaceModal = ref(false);     // 新建空间弹窗
const pendingDelete = ref(null);   // 待确认删除的对话 { spaceId, conv }
const pendingSpaceDelete = ref(null); // 待确认删除的空间
const citePop = ref(null);         // 引用角标的浮层 { item, x, y }
let abortCtl = null;

const currentSpaceName = computed(() => spaceName(app.openSpaceId));
// 2026-11-28：对话按「科目」分组显示（科目是主组织维度，空间退到后面）
const subjectOverview = ref([]);
const activeSubjectId = ref(null);   // 新建对话默认落在这个科目（点分组 + / 打开会话时更新）
const openGroups = ref({});        // 每个科目组的展开状态；默认展开

async function loadSubjectOverview() {
  if (!app.openSpaceId) return;
  try {
    subjectOverview.value = await subjectsApi.overview(app.openSpaceId);
  } catch (e) {
    subjectOverview.value = [];
  }
}

// 切空间后科目分组必须重取；否则新空间科目 id 用旧 overview 过滤，一条都显示不出来
watch(
  () => app.openSpaceId,
  async () => {
    activeSubjectId.value = null;
    await Promise.all([loadSubjectOverview(), loadSpaceDocs()]);
  },
);

/* 把一个空间的对话按科目分组：科目顺序跟 overview 一致，「未分类」(id=null) 在最后 */
const subjectGroups = computed(() => {
  const list = convList.value || [];
  const groups = subjectOverview.value.map((s) => ({
    id: s.id,
    name: s.name,
    items: list.filter((c) => (c.subject_id ?? null) === s.id),
  }));
  if (!groups.length) {
    return [{ id: null, name: '全部对话', items: list }];
  }
  return groups;
});

function toggleGroup(gid) {
  const k = String(gid);
  openGroups.value = { ...openGroups.value, [k]: openGroups.value[k] === false };
}
const convList = computed(() => conversationsOf(app.openSpaceId));
const activeConv = computed(() => activeConversation());

const quickQuestions = [
  '子图和父图的检查点为什么是隔离的？',
  '帮我出 3 道 LangGraph 的练习题',
  '把今天的笔记整理成复习清单',
];

/* —— 首页三个模式（2026-12-08）——
 * 之前它们是**纯装饰**：写死 `class="ce-mode on"`、没有任何 @click，点了没反应（用户报"根本点不了"）。
 * 现在做成"预填一句意图，让用户自己按回车"——比点一下就直接发消息安全（不会误触发起一轮模型调用）。 */
const mode = ref('ask');

function currentSubjectName() {
  // ⚠️ 2026-12-09：没选科目时**不要**用"未分类"那个虚拟桶的名字。
  // `subjectOverview` 里 id=null 的组显示名就是「未分类」，直接 find 会把
  // "帮我出 3 道未分类的练习题" 预填进输入框（真机点出来的）。
  if (activeSubjectId.value === null || activeSubjectId.value === undefined) return '';
  const hit = (subjectOverview.value || []).find((s) => s.id === activeSubjectId.value);
  return hit ? hit.name : '';
}

function pickMode(key) {
  mode.value = key;
  if (key === 'ask') {
    input.value = '';
  } else if (key === 'quiz') {
    const name = currentSubjectName();
    input.value = `帮我出 3 道${name ? name + '的' : ''}练习题`;
  } else if (key === 'review') {
    input.value = '/mistake-review 帮我看看错题里先练哪个知识点';
  }
  nextTick(() => {
    document.querySelector('#input')?.focus();
    resetInputHeight();
  });
}

function onDocClick(e) {
  if (!e.target.closest('.space-sel-row')) spaceMenuOpen.value = false;
  if (!e.target.closest('.cite-pop')) citePop.value = null;
}

/* —— 模型（BYOK，改完下一轮生效） —— */
const spaceDocs = ref([]);
const llmCfg = ref({
  configured: false,
  model: null,
  source: 'server',
});
const modelOpen = ref(false);
const modelDraft = ref('');

const modelLabel = computed(() => llmCfg.value.model || '服务端默认');
/* 模型菜单的过滤结果：可用列表 + 搜索框（原来模板直接用了 modelFiltered 却没定义，
   一点开菜单就 TypeError → 整页白屏。2026-11-27 补上） */
const modelFiltered = computed(() => {
  const all = llmCfg.value.enabled_models || [];
  const q = (modelDraft.value || '').trim().toLowerCase();
  return q ? all.filter((m) => String(m).toLowerCase().includes(q)) : all;
});


async function loadSpaceDocs() {
  if (!app.openSpaceId) {
    spaceDocs.value = [];
    return;
  }
  try {
    const data = await docsApi.list(app.openSpaceId);
    spaceDocs.value = data.documents || [];
  } catch (e) {
    spaceDocs.value = [];
  }
}

/* —— 技能（2026-12-08）：输入框打 `/` 弹出，选中把 `/技能名 ` 插进正文 ——
 * 为什么不另做「技能下拉 + 独立字段」：正文里的 `/名字` 就是唯一真相，
 * 刷新、回看、评测都能复现"这轮用了什么"；后端也是按这个前缀解析的。 */
const skills = ref([]);
const skillMenuManual = ref(false);   // 点「技能」按钮打开（不依赖 `/`）
const skillIdx = ref(0);

async function loadSkills() {
  try {
    const data = await skillsApi.list();
    skills.value = data.items || [];
  } catch (e) {
    skills.value = [];
  }
}

/* 正在输入 `/xxx`（还没打空格）时算"斜杠筛选中"；null = 没在筛 */
const slashQuery = computed(() => {
  const v = input.value || '';
  if (!v.startsWith('/')) return null;
  const rest = v.slice(1);
  return /\s/.test(rest) ? null : rest;
});

const skillFiltered = computed(() => {
  const q = (slashQuery.value ?? '').toLowerCase();
  if (!q) return skills.value;
  return skills.value.filter(
    (s) => s.name.includes(q) || (s.description || '').toLowerCase().includes(q),
  );
});

const showSkillMenu = computed(() => skillMenuManual.value || slashQuery.value !== null);

/* 只有一个技能时不显示按钮（2026-12-08，用户判断：一个下拉没有"选择"的意义，
   界面上多个空按钮反而像没做完）。`/` 快捷入口照旧可用，能力一点没少。 */
const showSkillButton = computed(() => skills.value.length > 1);

function pickSkill(skill) {
  if (!skill) return;
  input.value = `/${skill.name} `;
  skillMenuManual.value = false;
  skillIdx.value = 0;
  nextTick(() => {
    document.querySelector('#input')?.focus();
    resetInputHeight();
  });
}

function toggleSkillMenu() {
  if (showSkillMenu.value) {
    skillMenuManual.value = false;
    if (slashQuery.value !== null) input.value = '';
    return;
  }
  skillMenuManual.value = true;
  skillIdx.value = 0;
  nextTick(() => document.querySelector('#input')?.focus());
}

watch(skillFiltered, () => (skillIdx.value = 0));

function fileLabel(name) {
  const n = name || '';
  return n.split('/').pop();
}

/* 输入框跟着内容长高（最多 140px） */
function autoGrow(e) {
  const el = e.target;
  el.style.height = 'auto';
  el.style.height = Math.min(el.scrollHeight, 140) + 'px';
}

function resetInputHeight() {
  document.querySelectorAll('.inbox textarea').forEach((el) => {
    el.style.height = 'auto';
  });
}

async function loadLlmCfg() {
  try {
    llmCfg.value = await settingsApi.getLlm();
  } catch (e) {}
}

/* 跳「资料」页。
   ⚠️ 不能在模板里直接写 `location.hash = ...`：Vue 模板只把白名单里的全局对象
   （Math / Date / JSON / console …）解析成真全局，`location` 不在白名单，
   会被编译成 `_ctx.location`（undefined），一赋值就抛
   "Cannot set properties of undefined (setting 'hash')"。2026-11-27 踩过。 */
function goDocs() {
  app.page = 'docs';
  window.location.hash = 'docs';
}

async function saveModel(name) {
  const model = (name || '').trim();
  modelOpen.value = false;
  /* 空串 = 清空模型，回落服务端默认 */
  try {
    llmCfg.value = await settingsApi.saveLlm({ model });
  } catch (e) {
    alert(e.message || '模型设置保存失败');
  }
}

onMounted(async () => {
  await loadSpaces();
  await Promise.all([loadLlmCfg(), loadSpaceDocs(), loadSubjectOverview(), loadSkills()]);
  document.addEventListener('click', onDocClick);
  watchChatWidth();   // 窄屏时把大纲细条藏起来
  // 从别的页面切回聊天页时组件会重新挂载，滚动位置归零 —— 恢复到最后一条
  if (app.messages.length) await scrollToBottom();
  updateOutlineByScroll();
});

onBeforeUnmount(() => document.removeEventListener('click', onDocClick));

function toggleSpace(space) {
  if (app.openSpaceId === space.id) {
    app.expanded[space.id] = !app.expanded[space.id];
    return;
  }
  openSpace(space.id);
}

async function onNewConversation(spaceId, subjectId = undefined) {
  // 组头 + 明确指定科目；顶部「新对话」不传，沿用当前选中的科目
  if (subjectId !== undefined) activeSubjectId.value = subjectId;
  const target = spaceId || app.openSpaceId;
  // 不立即建记录：切到该空间的欢迎页，等发第一条消息时再创建
  if (target !== app.openSpaceId) {
    app.openSpaceId = target;
    app.expanded[target] = true;
    if (!app.convsBySpace[target]) await loadConversations(target);
  }
  app.activeConvId = null;
  app.messages = [];
  await nextTick();
  document.querySelector('#input')?.focus();
}

function askDeleteSpace(space) {
  pendingSpaceDelete.value = space;
}

async function confirmDeleteSpace() {
  const space = pendingSpaceDelete.value;
  pendingSpaceDelete.value = null;
  if (space) await removeSpace(space.id);
}

function deleteConversation(spaceId, conv) {
  pendingDelete.value = { spaceId, conv };
}

async function confirmDelete() {
  const target = pendingDelete.value;
  if (!target) return;
  const { spaceId, conv } = target;
  pendingDelete.value = null;
  const ok = await convApi.remove(conv.id).then(() => true).catch(() => false);
  if (!ok) return;
  const list = app.convsBySpace[spaceId] || [];
  app.convsBySpace[spaceId] = list.filter((c) => c.id !== conv.id);
  if (app.activeConvId === conv.id) {
    app.activeConvId = null;
    app.messages = [];
  }
}

async function onOpenConversation(spaceId, conv, subjectId = null) {
  railOpen.value = true;
  // 跨空间直接切换：先把当前空间切过去，再加载这条对话
  if (app.openSpaceId !== spaceId) {
    app.openSpaceId = spaceId;
    app.expanded[spaceId] = true;
    if (!app.convsBySpace[spaceId]) await loadConversations(spaceId);
  }
  await openConversation(spaceId, conv.id);
  // 放在切空间之后：watcher 会把 activeSubjectId 清空，这里再按会话恢复
  activeSubjectId.value = subjectId;
  sideOpen.value = false;
  // 打开对话默认停在最后一条 —— 否则每次点进来都从最顶上那条开始，
  // 看最新进展还得自己滚到底
  await scrollToBottom();
}

async function pickSpace(space) {
  spaceMenuOpen.value = false;
  activeSubjectId.value = null;
  await openSpace(space.id);
}

function onNewSpace() {
  spaceModal.value = true;
}

async function confirmNewSpace(name) {
  spaceModal.value = false;
  const space = await createSpace(name);
  if (space) await openSpace(space.id);
}

/* 大纲预览用：把 markdown 压成一行可读文字（去掉 ** ` # 代码块 链接语法） */
const previewCache = new WeakMap();   // message → { raw, text }

function plainTextOf(msg) {
  const raw = msg?.content || '';
  const hit = previewCache.get(msg);
  if (hit && hit.raw === raw) return hit.text;
  const text = plainText(raw);
  previewCache.set(msg, { raw, text });
  return text;
}

function plainText(md) {
  return (md || '')
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/`([^`]*)`/g, '$1')
    .replace(/!\[[^\]]*\]\([^)]*\)/g, ' ')
    .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/<[^>]+>/g, ' ')
    .replace(/^\s{0,3}#{1,6}\s*/gm, '')          // 行首标题 #
    .replace(/^\s{0,3}[-*+]\s+/gm, '')           // 行首列表符号
    .replace(/^\s{0,3}>\s?/gm, '')               // 引用
    .replace(/#{1,6}\s+/g, '')                   // 行内残留的 ##
    .replace(/(\*\*|__)(.*?)\1/g, '$2')          // 粗体
    .replace(/(\*|_)(.+?)\1/g, '$2')              // 斜体
    .replace(/\s+/g, ' ')
    .trim();
}

/* 右侧"对话大纲"：一轮 = 一条用户消息（含它后面的助手回答）
   用户 2026-11-29 要求：侧边能看到"问过什么"，点一下能跳过去。 */
const turns = computed(() => {
  const list = [];
  (app.messages || []).forEach((m, i) => {
    if (m.role !== 'user') return;
    const answer = app.messages[i + 1];
    const answerText = answer && answer.role === 'assistant' ? plainTextOf(answer) : '';
    list.push({
      index: i,
      text: plainTextOf(m).slice(0, 80),
      answer: answerText.slice(0, 90),
      meta:
        (answerText ? `${answerText.length} 字` : '待回答') +
        (answer && answer.quiz ? ` · ${answer.quiz.length} 题` : ''),
    });
  });
  return list;
});

function jumpToBottom() {
  const el = scrollEl.value;
  if (!el) return;
  el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' });
}

/* 浮层纵向位置：直接量那根细条的屏幕坐标，换算成 .chat-shell 内的像素 */
const outlinePopTopPx = ref(null);

function onBarHover(k, ev) {
  outlineHoverIdx.value = k;
  showOutline();
  const bar = ev?.currentTarget || ev?.target;
  const shell = bar?.closest('.chat-shell');
  if (!bar || !shell) return;
  const br = bar.getBoundingClientRect();
  const sr = shell.getBoundingClientRect();
  outlinePopTopPx.value = Math.round(br.top - sr.top + br.height / 2);
}

const outlinePopTop = computed(() =>
  outlinePopTopPx.value != null
    ? `${outlinePopTopPx.value}px`
    : '50%',
);

function jumpToTurn(index) {
  const el = scrollEl.value?.querySelector(`[data-turn="${index}"]`);
  if (!el) return;
  el.scrollIntoView({ behavior: 'smooth', block: 'start' });
  el.classList.add('flash');
  setTimeout(() => el.classList.remove('flash'), 900);
  // 跳转后立即把"当前轮次"指过去（不等 scroll 事件）
  const k = turns.value.findIndex((x) => x.index === index);
  if (k >= 0) outlineActive.value = k;
}

function nearBottom(threshold = 80) {
  const el = scrollEl.value;
  if (!el) return true;
  return el.scrollHeight - el.scrollTop - el.clientHeight < threshold;
}

/** auto=false 时只在用户本来就在底部附近才滚（防止读历史被拽回） */
async function scrollToBottom(auto = true) {
  await nextTick();
  const el = scrollEl.value;
  if (!el) return;
  if (!auto && !nearBottom()) return;
  el.scrollTop = el.scrollHeight;
}

function stopGenerating() {
  if (abortCtl) {
    abortCtl.abort();
    abortCtl = null;
  }
  app.sending = false;
}

function nowHHMM() {
  const d = new Date();
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
}

/* 正文渲染结果缓存：marked 解析 + DOM 遍历不便宜，每次重渲染都算一遍会变卡。
 * key 用消息对象本身（WeakMap），值里存 content 和引用数，变了才重算。 */
const htmlCache = new WeakMap();

/* 流式渲染节流：delta 每隔几十毫秒就来一个，每个都整篇重渲染 = O(n²)，
 * 内容一长就肉眼可见地卡。这里把 90ms 内的多次变化合并成一次渲染。 */
const renderTick = ref(0);
let tickTimer = null;

function scheduleRender() {
  if (tickTimer) return;
  tickTimer = setTimeout(() => {
    tickTimer = null;
    renderTick.value++;
  }, 90);
}

function bodyHtml(m) {
  renderTick.value; // 读一下，让模板依赖这个计时器；节流到点后靠它触发重算
  const sources = m.sources || [];
  const cached = htmlCache.get(m);
  // sources 也进缓存键：边流边到引用时，正文里的 [n] 要能重新解析成角标
  if (cached && cached.content === m.content && cached.srcRef === m.sources) return cached.html;
  const html = renderChatMarkdown(m.content || '', sources);
  htmlCache.set(m, { content: m.content, srcRef: m.sources, html });
  return html;
}

/* 按节回填进来的块是给模型看的上下文，不是检索命中：
 * 报数只数真正的命中，否则用户会以为多召回了 3 篇 */
function primaryCount(m) {
  return (m.sources || []).filter((s) => !s.backfilled).length;
}

/* 点角标 → 在它下方弹资料浮层。事件委托，不给每个角标单独绑事件。 */
function onCiteClick(e) {
  const btn = e.target.closest && e.target.closest('.cite');
  if (!btn) return;
  e.stopPropagation(); // 别让 document 上的关闭逻辑立刻把它关掉
  const holder = btn.closest('.tbody');
  const mi = Number(holder && holder.dataset.mi);
  const msg = app.messages[mi];
  if (!msg || !msg.sources) return;
  // 优先用渲染时算好的下标（cite 精确匹配）；老消息没有 idx 才退回"第 n 条"
  const idx = btn.dataset.idx != null ? Number(btn.dataset.idx) : Number(btn.dataset.cite) - 1;
  const item = msg.sources[idx];
  if (!item) return;
  openCitePop(item, btn);
}

function openCitePop(item, el) {
  const r = el.getBoundingClientRect();
  const width = Math.min(380, window.innerWidth - 24);
  // 下方放不下就翻到角标上方 —— 否则点靠近屏幕底部的角标，浮层会被视口切掉一半
  const estHeight = 230;
  let top = r.bottom + 8;
  if (top + estHeight > window.innerHeight) top = Math.max(12, r.top - estHeight - 8);
  citePop.value = {
    item,
    x: Math.max(12, Math.min(r.left - 8, window.innerWidth - width - 12)),
    y: top,
  };
}

/* 资料名只留文件名主干：source_name 常常是
 * 「LangGraph/知识点章节/23_子图两种嵌入与持久化策略（114~121集）.md」
 * 这种完整路径，直接显示会把浮层撑满两行，还和下面的章节重复。 */
function shortName(name) {
  if (!name) return '资料';
  const base = String(name).split(/[\\/]/).pop();
  return base.replace(/\.(md|markdown|txt|pdf)$/i, '');
}

/* heading 是「一级 > 二级 > 三级」拼起来的，取最后一段最贴近具体内容 */
function lastSection(heading) {
  if (!heading) return '';
  const parts = String(heading).split('>').map(function (s) { return s.trim(); }).filter(Boolean);
  return parts.length > 1 ? parts[parts.length - 1] : '';
}

/* 后端的引用明细：新版给 content（完整正文），旧版只有 snippet（截断 120 字） */
function snippetOf(item) {
  return (item && (item.content || item.snippet)) || '';
}

/* chunk 正文开头往往就是它自己的标题，而且标题在原文里是**换行分开的**：
 *   「23 子图：两种嵌入方式与持久化策略\n（114~121 集） > 四、查看子图检查点\n（117 集）」
 * 按行比对删不干净，所以这里按字符逐个匹配、跳过空白，
 * 把 heading 的每一段从开头剥掉 —— 否则 120 字里 80 字都是标题，正文根本看不见。 */
function cleanSnippet(item) {
  const raw = snippetOf(item);
  if (!raw) return '';
  // 工具在正文开头插了引用编号（[3] xxx），浮层里不需要显示它
  let text = String(raw).trim().replace(/^\[\d+\]\s*/, '');
  const heads = String((item && item.heading) || '')
    .split('>')
    .map(function (s) { return s.trim(); })
    .filter(Boolean);

  for (const h of heads) {
    text = text.replace(/^[\s>·:：\-—]+/, '');
    let i = 0;
    let j = 0;
    while (i < text.length && j < h.length) {
      // 两边的空白都跳过 —— heading 里「23 子图」这种带空格的写法，
      // 一旦只跳一边就会在空格处错位，整段匹配失败
      if (/\s/.test(h[j])) { j++; continue; }
      if (/\s/.test(text[i])) { i++; continue; }
      if (text[i] !== h[j]) break;
      i++; j++;
    }
    if (j !== h.length) break; // 这一段对不上就停，别硬删
    text = text.slice(i);
  }
  const out = text.replace(/^[\s>·:：\-—]+/, '').trim();
  return out || String(raw).trim();
}

// 滚动时浮层会飘在错位置，直接收起
/* 窄屏（聊天列 < 760px）隐藏大纲细条：用户不会只有一个尺寸 */
function watchChatWidth() {
  // ⚠️ 用 `.chat-col` 的**边框盒**宽度（不是 contentRect）：
  // 右栏占位是 padding，contentRect 会把它扣掉 → 宽屏也被误判成"窄"。
  const el = document.querySelector('.chat-col');
  if (!el || typeof ResizeObserver === 'undefined') return;
  const read = () => {
    compact.value = el.getBoundingClientRect().width < 420;
  };
  const ro = new ResizeObserver(read);
  ro.observe(el);
  read();
  onBeforeUnmount(() => ro.disconnect());
}

/* scroll-spy：滚动时判断"现在读到第几轮"，右侧细条跟着高亮 */
let spyTimer = null;

function updateOutlineByScroll() {
  const el = scrollEl.value;
  if (!el || !turns.value.length) return;
  // 滚到底 = 正在读最后一轮（否则最后一轮永远高亮不到）
  if (nearBottom()) {
    outlineActive.value = turns.value.length - 1;
    return;
  }
  const top = el.getBoundingClientRect().top + 80;   // 视口上方 80px 作为判定线
  let current = 0;
  for (let k = 0; k < turns.value.length; k++) {
    const node = el.querySelector(`[data-turn="${turns.value[k].index}"]`);
    if (!node) continue;
    if (node.getBoundingClientRect().top <= top) current = k;
    else break;
  }
  if (current !== outlineActive.value) outlineActive.value = current;
}

function onChatScroll() {
  if (citePop.value) citePop.value = null;
  atBottom.value = nearBottom();
  if (spyTimer) return;
  spyTimer = setTimeout(() => {
    spyTimer = null;
    updateOutlineByScroll();
  }, 120);
}

/* 事件 → 消息对象的唯一入口：send 和 resume 共用（两条流式通道的契约完全一样） */
function applyEvent(ev, m) {
  if (!m) return;
  if (ev.type === 'delta') {
    m.content = (m.content || '') + (ev.text || '');
    scheduleRender(); // 90ms 内多次 delta 合并成一次渲染
    scrollToBottom(false);
  } else if (ev.type === 'thought') {
    // 过程区：决策层每步的"为什么"，累积显示（不进正文）
    m.thoughts = [...(m.thoughts || []), { step: ev.step, text: ev.text }];
    scheduleRender();
  } else if (ev.type === 'sources') {
    // 召回的资料：挂在当前这条助手消息上，正文里的 [n] 靠它变成角标
    m.sources = ev.items;
    scheduleRender();
  } else if (ev.type === 'task') {
    // 任务合同 / 执行步骤：渲染任务卡，不混进正文
    m.task = ev.task;
    m.steps = ev.steps || [];
    scheduleRender();
  } else if (ev.type === 'quiz') {
    // AI 出题：聊天里直接渲染作答卡片（事件里没有答案）
    m.quiz = ev.items;
    m.convId = app.activeConvId;   // #6：记住这条卡片属于哪个会话，防切走串台
    scheduleRender();
  } else if (ev.type === 'stage') {
    m.notice = ev.message;
  } else if (ev.type === 'skill') {
    // 这一轮加载了技能（2026-12-08）：比正文早到，标在消息上让用户知道工具被收窄了
    m.skill = ev.name;
  } else if (ev.type === 'pending_approval') {
    // 需要用户点头（存/删计划）：把卡片挂到这条消息上，等用户点
    m.approval = ev;
    m.streaming = false;
  } else if (ev.type === 'title') {
    const c = convList.value.find((x) => x.id === ev.conversation_id);
    if (c) c.title = ev.title;
  } else if (ev.type === 'end') {
    m.streaming = false;
    renderTick.value++; // 收尾补一次，保证终态完整（节流可能刚好压在边界）
  } else if (ev.type === 'error') {
    const note = ev.message || ev.code || '生成失败';
    // 有半截正文就保留，再追加失败标记；不要整段覆盖掉用户已经看到的内容
    m.content = m.content ? `${m.content}\n\n⚠️ ${note}` : `⚠️ ${note}`;
    m.streaming = false;
  }
}

/* 一轮卡片**全部答完** → 讲解一次，追加到卡片所在的那条消息。
   用户要的是"问完一轮、答完一轮、再讲一轮"，不是答一题讲一题。 */
async function onQuizCompleted(mi, ev) {
  const conv = activeConv.value;
  const m = app.messages[mi];
  if (!conv || !m || !ev?.answers?.length) return;

  // #6：卡片属于 A 会话、用户已经切到 B → 不能把讲评写到 B 上
  if (m.convId && m.convId !== conv.id) return;

  // #7：正在生成别的回答时不能直接丢事件 —— 排队等这轮结束再补发
  if (app.sending) {
    m.pendingExplain = ev;
    return;
  }

  app.sending = true;
  abortCtl = new AbortController();
  m.explaining = true;

  try {
    await convApi.quizFollowup(conv.id, ev.answers, {
      signal: abortCtl.signal,
      onEvent(evt) {
        if (evt.type === 'delta') {
          m.explain = (m.explain || '') + (evt.text || '');
        } else if (evt.type === 'sources') {
          m.sources = evt.items;
        } else if (evt.type === 'error') {
          // 讲评的 error 事件（2026-12-09 补）：服务端整轮兜底会推它，
          // 不接的话界面只会停在"正在讲解…"，用户以为是自己网卡了
          m.explain = `${m.explain || ''}\n\n⚠️ ${evt.message || '讲评失败，请重试。'}`;
        }
      },
    });
  } catch (e) {
    m.explain = `请求失败：${e.message}`;
  } finally {
    m.explaining = false;
    app.sending = false;
    abortCtl = null;
    // #7：排队中的讲评补发
    const queued = m.pendingExplain;
    if (queued) {
      m.pendingExplain = null;
      onQuizCompleted(mi, queued);
    }
  }
}

async function send() {
  const text = input.value.trim();
  if (!text || app.sending) return;
  input.value = '';
  resetInputHeight();
  await sendText(text);
}

async function sendText(text, opts = {}) {
  if (!text || app.sending) return;

  let conv = activeConv.value;
  if (!conv) {
    conv = await createConversation(app.openSpaceId, activeSubjectId.value);
    if (!conv) return;
  }

  app.sending = true;

  // 技能前缀（2026-12-08）：`/study-plan ...` 里的名字既传给后端，也标在这条用户消息上。
  // 不剥离前缀：用户回看时能看见"我当时点了技能"，后端也按它解析。
  const skillName = /^\s*\/([a-z0-9][a-z0-9-]{0,63})(?=\s|$)/.exec(text)?.[1];

  // 本地先显示用户消息（服务端也会存一份）；答题反馈这条标成 note，渲染成灰色小字
  app.messages.push({
    role: 'user', content: text, when: nowHHMM(), quizNote: !!opts.fromQuiz, skill: skillName,
  });
  // 占位的助手消息：逐段填充
  app.messages.push({ role: 'assistant', content: '', when: nowHHMM(), streaming: true });
  const aiIndex = app.messages.length - 1;
  await scrollToBottom();

  abortCtl = new AbortController();
  // ⭐ 2026-12-09：把"这条回答属于哪个会话 + 哪个消息对象"绑死。
  // 之前 onEvent 用 `app.messages[aiIndex]` 现取：用户回答到一半点开另一个会话，
  // `app.messages` 已被整组替换，下标会指到**别的会话**的消息上（A 的内容写进 B）。
  const targetConvId = conv.id;
  const targetMsg = app.messages[aiIndex];
  const sameConv = () => app.activeConvId === targetConvId;
  try {
    await convApi.send(conv.id, text, {
      skill: skillName,
      signal: abortCtl.signal,
      onEvent(ev) {
        if (!sameConv()) return;   // 切走了就不写（后台继续跑，回来看落库结果）
        applyEvent(ev, targetMsg);
      },
    });
  } catch (e) {
    if (sameConv()) targetMsg.content = `请求失败：${e.message}`;
  } finally {
    targetMsg.streaming = false;
    if (app.sending) app.sending = false;
    abortCtl = null;
    loadConversations(app.openSpaceId, { silent: true }); // 静默刷新标题，不闪骨架屏
  }
}

/* 确认卡：approve 直接存；edit 就地改条目（不再让模型重排）；reject 先问一句理由 */
async function approveCard(mi, decision, message, days = null) {
  const conv = activeConv.value;
  if (!conv || app.sending) return;
  const src = app.messages[mi];
  if (src) {
    src.approval = null;   // 卡片消失（后面的流式内容进新消息）
    src.editing = false;
    src.editDraft = null;
    src.approvalResolved =
      decision === 'approve' ? '已确认保存'
      : decision === 'edit' ? '已按你的修改保存'
      : '不要这版，正在按你的意见重排…';
  }

  // 追加一条新的助手消息承接"确认之后"的输出
  app.messages.push({ role: 'assistant', content: '', when: nowHHMM(), streaming: true });
  const aiIndex = app.messages.length - 1;
  app.sending = true;
  abortCtl = new AbortController();
  // 同 sendText：绑定会话与消息对象，切走会话后不再往新列表的旧下标上写
  const targetConvId = conv.id;
  const targetMsg = app.messages[aiIndex];
  const sameConv = () => app.activeConvId === targetConvId;

  try {
    await convApi.resume(conv.id, decision, message || '', {
      days,
      signal: abortCtl.signal,
      onEvent(ev) {
        if (!sameConv()) return;
        applyEvent(ev, targetMsg);
      },
    });
  } catch (e) {
    if (sameConv()) targetMsg.content = `恢复失败：${e.message}`;
  } finally {
    targetMsg.streaming = false;
    if (app.sending) app.sending = false;
    abortCtl = null;
    loadConversations(app.openSpaceId, { silent: true });
    loadPlanHint();
  }
}

const rejectTarget = ref(null);   // 正在填理由的那条消息下标

function openReject(mi) {
  rejectTarget.value = mi;
}

/* 某一天合计多少分钟（确认卡用） */
function dayMinutes(d) {
  return (d.items || []).reduce((sum, it) => sum + (Number(it.minutes) || 0), 0);
}

/* 确认卡的"改一下"：把草案复制一份到消息上，就地改分钟数再提交。
   为什么是复制：用户点了"取消"要能还原，不能改脏原始 draft。 */
function beginEdit(mi) {
  const m = app.messages[mi];
  const days = m?.approval?.draft?.days;
  if (!days) return;
  m.editDraft = JSON.parse(JSON.stringify(days));
  m.editing = true;
}

function cancelEdit(mi) {
  const m = app.messages[mi];
  if (!m) return;
  m.editing = false;
  m.editDraft = null;
}

function saveEdit(mi) {
  const m = app.messages[mi];
  if (!m?.editDraft) return;
  approveCard(mi, 'edit', '', m.editDraft);
}

function confirmReject(reason) {
  const mi = rejectTarget.value;
  rejectTarget.value = null;
  if (mi != null) approveCard(mi, 'reject', reason);
}

/* 计划保存后，提示计划页有数据了（这里只刷新一次列表，失败不影响对话） */
async function loadPlanHint() {
  // 计划页自己会拉 /plans/current；这里不需要做任何事，留个钩子方便以后加 toast
}


function onKeydown(e) {
  /* 技能菜单打开时先接管方向键 / Enter / Esc（2026-12-08）：
     否则按 Enter 会直接把 `/stu` 当消息发出去，看起来像"技能没生效"。 */
  if (showSkillMenu.value) {
    const list = skillFiltered.value;
    if (list.length) {
      if (e.key === 'ArrowDown') {
        e.preventDefault();
        skillIdx.value = (skillIdx.value + 1) % list.length;
        return;
      }
      if (e.key === 'ArrowUp') {
        e.preventDefault();
        skillIdx.value = (skillIdx.value - 1 + list.length) % list.length;
        return;
      }
      if (e.key === 'Enter' || e.key === 'Tab') {
        e.preventDefault();
        pickSkill(list[Math.min(skillIdx.value, list.length - 1)]);
        return;
      }
    }
    if (e.key === 'Escape') {
      e.preventDefault();
      skillMenuManual.value = false;
      if (slashQuery.value !== null) input.value = '';
      resetInputHeight();
      return;
    }
  }
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    send();
  }
}
</script>

<template>
  <div class="chat-grid" :class="{ 'side-open': sideOpen }" style="margin: 0 auto">
    <button class="side-toggle" title="会话列表" @click.stop="sideOpen = !sideOpen">
      <Icon name="folder" :size="16" />
    </button>
    <!-- 左侧：当前空间的对话列表（空间本身在左侧 rail 里选，不在这里重复） -->
    <aside class="space-rail">
      <aside class="space-side">
        <button class="ss-newtask" @click="onNewConversation()">
          <Icon name="plus" :size="14" />新对话
        </button>
        <div class="ss-hd">对话 ({{ convList.length }})</div>

        <div v-if="app.loadingConvs" class="sk-list">
          <div v-for="i in 3" :key="'kc' + i" class="sk sk-row"></div>
        </div>

        <div class="ss-list">
          <div v-for="g in subjectGroups" :key="String(g.id)" class="sb-group">
            <div class="sb-ghd">
              <button class="sb-gname" @click="toggleGroup(g.id)">
                <span class="sb-caret">{{ openGroups[String(g.id)] === false ? '▸' : '▾' }}</span>
                <span class="sb-gtext">{{ g.name }}</span>
                <span class="sb-gn">{{ g.items.length }}</span>
              </button>
              <button class="sb-gadd" title="在这个科目下新建对话" @click.stop="onNewConversation(app.openSpaceId, g.id)">+</button>
            </div>
            <template v-if="openGroups[String(g.id)] !== false">
              <div
                v-for="c in g.items"
                :key="c.id"
                class="cv-row"
                :class="{ on: c.id === app.activeConvId }"
              >
                <button class="cv-btn" :title="c.title" @click="onOpenConversation(app.openSpaceId, c, g.id)">
                  <span>{{ c.title }}</span>
                </button>
                <button class="cv-del" title="删除对话" @click.stop="deleteConversation(app.openSpaceId, c)">
                  <Icon name="trash" :size="12" />
                </button>
              </div>
              <div v-if="!g.items.length" class="sf-none sb-none">这个科目还没有对话</div>
            </template>
          </div>
        </div>
      </aside>
    </aside>

    <!-- 主区 -->
    <div class="chat-main">
      <div class="chat-flex" :class="{ rail: !!activeConv, 'rail-closed': activeConv && !railOpen }">
        <div class="chat-col">
          <!-- 会话标题（必须在输入区之前：之前放在 chat-shell 后面，会跑到输入框下面） -->
          <button
            v-if="activeConv"
            class="rail-toggle"
            :title="railOpen ? '收起右侧栏' : '展开右侧栏'"
            @click="railOpen = !railOpen"
          >{{ railOpen ? '›' : '‹' }}</button>
          <div v-if="activeConv" class="chat-hd">
            <div class="chat-hd-l">
              <div class="chat-hd-t">{{ activeConv ? activeConv.title : "新对话" }}</div>
            </div>
          </div>
          <div class="chat-shell">
            <!-- 首页状态 -->
            <div v-if="!activeConv" class="chat-home on">
              <div class="ch-inner">
                <h2 class="ce-greet">DeepFocus，今天要学习的任务是什么？</h2>
                <div class="ce-modes">
                  <button
                    v-for="m in [{ k: 'ask', t: '提问' }, { k: 'quiz', t: '出题' }, { k: 'review', t: '复盘' }]"
                    :key="m.k"
                    class="ce-mode"
                    :class="{ on: mode === m.k }"
                    :aria-pressed="mode === m.k"
                    @click="pickMode(m.k)"
                  >{{ m.t }}</button>
                </div>
                <div class="ce-quick">
                  <button v-for="q in quickQuestions" :key="q" class="chip" @click="input = q">{{ q }}</button>
                </div>
                <div class="home-slot">
                  <div class="inbox">
                    <textarea
                      id="input"
                      v-model="input"
                      rows="1"
                      placeholder="今天学点什么？问吧，或让它出题…"
                      @keydown="onKeydown" @input="autoGrow"
                    ></textarea>
                    <div class="composer-foot">
                        <span class="cf-hint">Enter 发送 · Shift+Enter 换行</span>
                        <div class="cf-right">
                          <!-- 技能：点开选，或在输入框直接打 `/`（两处输入区共用同一份菜单）
                               ⚠️ 菜单挂在 .cf-right 上，不是挂在按钮里：技能 ≥2 才渲染按钮，
                               只有 1 个技能时按钮不存在，菜单仍要能从 `/` 弹出来。 -->
                          <div v-if="showSkillButton" class="cf-pop-wrap">
                            <button
                              class="cf-chip"
                              :class="{ on: slashQuery !== null }"
                              :title="'技能：' + skills.map((s) => s.name).join('、')"
                              @click="toggleSkillMenu"
                            >
                              <Icon name="spark" :size="12" />技能
                            </button>
                          </div>
                          <SkillMenu
                            v-if="showSkillMenu"
                            :items="skillFiltered"
                            :active-index="skillIdx"
                            @select="pickSkill"
                          />
                          <div class="cf-pop-wrap">
                            <button class="cf-chip" :title="'模型：' + modelLabel" @click="modelOpen = !modelOpen">
                              {{ modelLabel }}<Icon name="chevronDown" :size="11" />
                            </button>
                            <div v-if="modelOpen" class="mpop">
                                                            <div v-if="llmCfg.model_group" class="mp-group">{{ llmCfg.model_group }}</div>
                              <button v-for="m in llmCfg.enabled_models || []" :key="m" class="mp-item" @click="saveModel(m)">
                                {{ m }}<span v-if="llmCfg.model === m">✓</span>
                              </button>
                              <div v-if="!(llmCfg.enabled_models || []).length" class="mp-item" style="opacity:.7">先到设置里勾选并确认模型</div>

                            </div>
                          </div>
                          <button v-if="!app.sending" class="send" :disabled="!input.trim()" @click="send">
                            <Icon name="send" :size="16" />
                          </button>
                          <button v-else class="send stop" title="停止生成" @click="stopGenerating">
                            <span class="stop-sq"></span>
                          </button>
                        </div>
                      </div>
                  </div>
                </div>
              </div>
            </div>

            <!-- 消息流 -->
            <template v-else>
              <div ref="scrollEl" class="chat-scroll" style="display: block" @scroll="onChatScroll">
                <div v-if="!app.messages.length" class="df-empty">
                  <b>这段对话还没有消息。</b><br />
                  直接输入问题开始，或者点上面的「新对话」换一段话题。
                </div>
                <div v-else>
                  <div
                    v-for="(m, i) in app.messages"
                    :key="i"
                    :data-turn="i"
                    class="turn"
                    :class="{ me: m.role === 'user' }"
                  >
                    <div class="turn-hd">
                      <span class="who" :class="{ me: m.role === 'user' }">
                        {{ m.role === 'user' ? '你' : 'DeepFocus' }}
                      </span>
                      <span class="when">{{ m.when || '' }}</span>
                      <span v-if="m.skill" class="skill-tag" :title="'这一轮加载了技能，只能用它的工具集'">
                        <Icon name="spark" :size="10" />{{ m.skill }}
                      </span>
                    </div>
                    <!-- 降级说明：检索不可用时告知"这次没参考你的资料"，放在正文前 -->
                    <!-- 任务合同 / 执行步骤：目标、约束、验收、进度 -->
                    <div v-if="m.task" class="task-card">
                      <div class="tc-hd">
                        <span>任务合同</span>
                        <span class="tc-status" :class="'is-' + (m.task.status || 'pending')">
                          {{ m.task.status || 'pending' }}
                        </span>
                      </div>
                      <div class="tc-obj">{{ m.task.objective }}</div>
                      <div v-if="m.task.constraints?.length" class="tc-line">
                        <b>约束</b>{{ m.task.constraints.join('；') }}
                      </div>
                      <div v-if="m.task.deliverables?.length" class="tc-line">
                        <b>交付</b>{{ m.task.deliverables.map((d) => d.type + (d.title ? `《${d.title}》` : '')).join('；') }}
                      </div>
                      <ul v-if="m.steps?.length" class="tc-steps">
                        <li v-for="s in m.steps" :key="s.id" :class="'step-' + s.status">
                          <span class="tc-step-icon">
                            {{ s.status === 'done' ? '✓' : s.status === 'failed' ? '✗' : '□' }}
                          </span>
                          <span>{{ s.title }}</span>
                        </li>
                      </ul>
                    </div>
                    <!-- 过程区：每步一句"为什么这么做"（后端 step.thought） -->
                    <div v-if="m.thoughts?.length" class="thoughts">
                      <div class="th-hd">思考 · {{ m.thoughts.length }} 步</div>
                      <div v-for="t in m.thoughts" :key="t.step" class="th-row">
                        <span class="th-n">{{ t.step }}</span>
                        <span>{{ t.text }}</span>
                      </div>
                    </div>
                    <div v-if="m.notice" class="turn-note">{{ m.notice }}</div>
                    <!-- 流式期间也走同一个 markdown 管线（节流 90ms），光标用 CSS 伪元素
                         挂在最后一个块元素末尾，不塞进 v-html 里破坏结构 -->
                    <div
                      class="tbody markdown-body"
                      :class="{ streaming: m.streaming }"
                      :data-mi="i"
                      @click="onCiteClick"
                    >
                      <!-- 首字之前的空窗期：检索要几百毫秒、模型想第一个 token 可能要十几秒，
                         这段时间正文是空的，不给反馈就像卡死了 -->
                    <div v-if="m.streaming && !m.content" class="think">
                      <span class="think-dots"><i></i><i></i><i></i></span>
                      <span>{{
                        primaryCount(m)
                          ? `已找到 ${primaryCount(m)} 篇资料，正在生成回答…`
                          : '正在检索资料并思考…'
                      }}</span>
                    </div>
                    <div v-else class="md-in" v-html="bodyHtml(m)"></div>
                    <!-- AI 出题：卡片只拿题干+选项，答案在作答后才回来 -->
                    <QuizCard v-if="m.quiz" :items="m.quiz" :answers="m.answers" @completed="onQuizCompleted(i, $event)" />
                    <div v-if="m.explain" class="md-in quiz-explain" v-html="renderMarkdown(m.explain)"></div>
                    <div v-else-if="m.explaining" class="quiz-explain loading">正在讲解…</div>
                    </div>
                    <!-- 确认卡：模型要写库（存/删计划）时停在这里，等用户点头 -->
                    <div v-if="m.approval" class="approve-card">
                      <div class="ac-q">{{ m.approval.question || '这轮操作需要你确认' }}</div>
                      <!-- 编辑态：就地改每项分钟数（科目名不让改，避免和真实章节脱节） -->
                      <div v-if="m.editing" class="ac-editbox">
                        <div v-for="(d, di) in m.editDraft" :key="di" class="ac-edit-day">
                          <div class="ac-edit-dow">{{ d.dow || d.date }}</div>
                          <div v-for="(it, ii) in d.items" :key="ii" class="ac-edit-item">
                            <span class="ac-edit-sub">{{ it.subject }}</span>
                            <input
                              class="ac-edit-min"
                              type="number"
                              min="0"
                              max="240"
                              step="15"
                              v-model.number="it.minutes"
                            />
                            <span class="ac-edit-unit">分钟</span>
                          </div>
                        </div>
                        <div class="ac-edit-tip">单项最多 240 分钟、单日合计最多 480 分钟</div>
                      </div>
                      <div v-else-if="m.approval.draft && (m.approval.draft.preview || m.approval.draft.title)" class="ac-note-block">
                        <div class="ac-dayhd">{{ m.approval.draft.title }}</div>
                        <div v-if="m.approval.draft.preview" class="ac-preview">{{ m.approval.draft.preview }}</div>
                        <div class="ac-edit-tip">
                          {{ m.approval.draft.exists ? '同名笔记会被整篇替换' : '新建笔记' }} · 目标科目：{{ m.approval.draft.subject || '当前对话科目' }} · {{ m.approval.draft.chars }} 字
                        </div>
                      </div>
                      <div v-else-if="m.approval.draft && m.approval.draft.days" class="ac-draft">
                        <div v-if="m.approval.draft.note" class="ac-note">{{ m.approval.draft.note }}</div>
                        <div v-for="(d, di) in m.approval.draft.days" :key="di" class="ac-dayblock">
                          <div class="ac-dayhd">
                            {{ d.dow || d.date }}
                            <span class="ac-daytotal">{{ dayMinutes(d) }} 分钟</span>
                          </div>
                          <div v-for="(it, ii) in d.items" :key="ii" class="ac-item-block">
                            <div class="ac-item">
                              <span class="ac-isub">{{ it.subject }}</span>
                              <span class="ac-imin">{{ it.minutes }}′</span>
                              <span class="ac-idetail">{{ it.detail || it.reason || '' }}</span>
                            </div>
                            <ul v-if="(it.steps || []).length" class="ac-steps">
                              <li v-for="(s, si) in it.steps" :key="si">{{ s }}</li>
                            </ul>
                            <div v-if="(it.refs || []).length" class="ac-refs">
                              <span v-for="(r, ri) in it.refs" :key="ri" class="ac-ref">📎 {{ r }}</span>
                            </div>
                          </div>
                        </div>
                      </div>
                      <div class="ac-actions">
                        <template v-if="m.editing">
                          <button class="ac-ok" @click="saveEdit(i)">保存修改</button>
                          <button class="ac-no" @click="cancelEdit(i)">取消</button>
                        </template>
                        <template v-else>
                          <button class="ac-ok" @click="approveCard(i, 'approve')">确认保存</button>
                          <button
                            v-if="m.approval.draft && m.approval.draft.days"
                            class="ac-edit"
                            @click="beginEdit(i)"
                          >改一下</button>
                          <button class="ac-no" @click="openReject(i)">不要这版</button>
                        </template>
                      </div>
                    </div>
                    <div v-else-if="m.approvalResolved" class="turn-note">{{ m.approvalResolved }}</div>
                    <div v-if="m.interrupted && !m.streaming" class="turn-cut">生成时连接中断</div>
                  </div>
                </div>
              </div>
              <div class="inbox">
                <textarea
                  id="input"
                  v-model="input"
                  rows="1"
                  placeholder="问点什么，或者让它整理这周的笔记…"
                  @keydown="onKeydown" @input="autoGrow"
                ></textarea>
                <div class="composer-foot">
                        <span class="cf-hint">Enter 发送 · Shift+Enter 换行</span>
                        <div class="cf-right">
                          <!-- 同上（对话内输入区）：菜单挂 .cf-right，按钮 ≥2 个技能才出现 -->
                          <div v-if="showSkillButton" class="cf-pop-wrap">
                            <button
                              class="cf-chip"
                              :class="{ on: slashQuery !== null }"
                              :title="'技能：' + skills.map((s) => s.name).join('、')"
                              @click="toggleSkillMenu"
                            >
                              <Icon name="spark" :size="12" />技能
                            </button>
                          </div>
                          <SkillMenu
                            v-if="showSkillMenu"
                            :items="skillFiltered"
                            :active-index="skillIdx"
                            @select="pickSkill"
                          />
                          <div class="cf-pop-wrap">
                            <button class="cf-chip" :title="'模型：' + modelLabel" @click="modelOpen = !modelOpen">
                              {{ modelLabel }}<Icon name="chevronDown" :size="11" />
                            </button>
                            <div v-if="modelOpen" class="mpop">
                              <input v-model="modelDraft" class="mp-input" placeholder="搜索模型…" />
                              <button v-for="m in modelFiltered.slice(0, 30)" :key="m" class="mp-item" @click="saveModel(m)">
                                {{ m }}<span v-if="llmCfg.model === m">✓</span>
                              </button>
                              <div v-if="!modelFiltered.length" class="mp-item" style="opacity:.7">先到设置里勾选模型</div>

                            </div>
                          </div>

                          <button v-if="!app.sending" class="send" :disabled="!input.trim()" @click="send">
                            <Icon name="send" :size="16" />
                          </button>
                          <button v-else class="send stop" title="停止生成" @click="stopGenerating">
                            <span class="stop-sq"></span>
                          </button>
                        </div>
                      </div>
              </div>

              <!-- 回到底部（往下滚读过历史时出现） -->
              <button v-if="!atBottom" class="to-bottom" title="回到最新" @click="jumpToBottom">
                <Icon name="chevronDown" :size="16" />
              </button>

              <!-- 对话大纲：右侧常驻细条 + 悬停预览（纯覆盖层，不动正文布局）
                   参考 dsh-conversation-outline / dsh-conversation-toc：一根横条 = 一轮 -->
              <div
                v-if="turns.length > 1 && !compact"
                class="ol-rail"
                @mouseenter="showOutline"
                @mouseleave="scheduleOutlineHide"
              >
                <button
                  v-for="(tn, k) in turns.slice(0, 60)"
                  :key="tn.index"
                  class="ol-bar"
                  :class="{ on: outlineActive === k, hover: outlineHoverIdx === k }"
                  :aria-label="`第 ${k + 1} 轮：${tn.text}`"
                  @click="jumpToTurn(tn.index)"
                  @focus="onBarHover(k, $event)"
                  @mouseenter="onBarHover(k, $event)"
                ></button>
                <span v-if="turns.length > 60" class="ol-more">+{{ turns.length - 60 }}</span>

              </div>

              <!-- 悬停浮层：只展示鼠标指向的那一轮（问题加粗 + 回答灰色摘要） -->
              <transition name="olfade">
                <div
                  v-if="outlineHover && turns[outlineHoverIdx >= 0 ? outlineHoverIdx : outlineActive]"
                  class="ol-pop"
                  :style="{ top: outlinePopTop }"
                  @mouseenter="showOutline"
                  @mouseleave="scheduleOutlineHide"
                >
                  <div class="ol-q">
                    {{ (turns[outlineHoverIdx >= 0 ? outlineHoverIdx : outlineActive] || {}).text || '（空提问）' }}
                  </div>
                  <div class="ol-a">
                    {{ (turns[outlineHoverIdx >= 0 ? outlineHoverIdx : outlineActive] || {}).answer || '尚未回答' }}
                  </div>
                </div>
              </transition>
            </template>
          </div>
        </div>

        <aside v-if="activeConv" class="ctx-rail">
          <div class="cx-card">
            <div class="cx-hd">{{ currentSpaceName }} · 空间资料</div>
            <button
              v-for="d in spaceDocs.slice(0, 4)"
              :key="d.id"
              class="cx-file"
              :title="d.source_name"
              @click="goDocs"
            >
              <Icon name="file" :size="14" />{{ fileLabel(d.origin_filename || d.source_name) }}
            </button>
            <div v-if="!spaceDocs.length" class="cx-note">这个空间还没有资料，去「资料」页上传或写笔记。</div>
          </div>
          <div class="cx-card">
            <div class="cx-hd">快捷操作</div>
            <button class="cx-act" @click="input = '帮我总结这段对话的要点'"><Icon name="file" :size="14" />生成对话摘要</button>
          </div>
          <div class="cx-card">
            <div class="cx-hd">本空间</div>
            <div class="cx-stat"><span>对话数</span><b>{{ convList.length }}</b></div>
            <div class="cx-stat"><span>资料数</span><b>{{ spaceDocs.length }}</b></div>
          </div>
        </aside>
      </div>
    </div>

    <Modal
      :open="spaceModal"
      title="新建学习空间"
      description="空间用来分组对话，名称在同一用户下不能重复。"
      confirm-text="创建"
      :with-input="true"
      input-placeholder="比如：LangGraph"
      :input-max="12"
      @confirm="confirmNewSpace"
      @cancel="spaceModal = false"
    />

    <Modal
      :open="!!pendingSpaceDelete"
      title="删除这个空间？"
      :description="pendingSpaceDelete ? `「${pendingSpaceDelete.name}」和它下面的所有对话、消息会一起删掉，且不能恢复。` : ''"
      confirm-text="删除空间"
      danger
      @confirm="confirmDeleteSpace"
      @cancel="pendingSpaceDelete = null"
    />

    <Modal
      :open="rejectTarget !== null"
      title="不要这版，说说哪里不合适"
      description="这句话会交给 AI，它按你的意见重排一版（留空也行，那就只是不要这版）。"
      confirm-text="重排"
      with-input
      input-placeholder="例如：周三别排，我那天最累"
      :input-max="120"
      @confirm="confirmReject"
      @cancel="rejectTarget = null"
    />

    <Modal
      :open="!!pendingDelete"
      title="删除这个对话？"
      :description="pendingDelete ? `「${pendingDelete.conv.title}」里的消息会一起删掉，且不能恢复。` : ''"
      confirm-text="删除"
      danger
      @confirm="confirmDelete"
      @cancel="pendingDelete = null"
    />

    <!-- 引用浮层：Teleport 到 body + fixed，避免被 .chat-grid 的 transform / overflow 裁掉 -->
    <Teleport to="body">
      <div
        v-if="citePop"
        class="cite-pop"
        :style="{ left: citePop.x + 'px', top: citePop.y + 'px' }"
      >
        <div class="cp-hd">
          <span class="cp-name">{{ shortName(citePop.item.source_name) }}</span>
          <span class="cp-score">{{ citePop.item.backfilled ? '同节补充' : Number(citePop.item.score).toFixed(2) }}</span>
        </div>
        <div v-if="lastSection(citePop.item.heading)" class="cp-sub">{{ lastSection(citePop.item.heading) }}</div>
        <!-- 片段也渲染 markdown：原文是笔记，带 ** 和 ` 标记，直接吐出来很脏。
             截断在中间会出现半个标记，marked 会当普通文本输出，最多是显示不全，不会烂版式 -->
        <div class="cp-snip markdown-body" v-html="renderMarkdown(cleanSnippet(citePop.item))"></div>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.mp-group {
  padding: 4px 9px 3px; font-size: 10.5px; font-weight: 600;
  color: var(--ink-3); letter-spacing: .04em;
}

/* 去掉输入框里的“小边框”：全局 textarea 样式会钻进来 */
.inbox textarea, .inbox #input {
  border: none !important;
  border-radius: 0 !important;
  background: transparent !important;
  box-shadow: none !important;
  outline: none !important;
  padding: 2px 0 !important;
}

/* 输入框跟着内容长高：父级是 column flex，必须把 #input 的 flex:1 关掉，
   否则高度被 flex 分配吃掉，JS 设 height 也不生效。 */
.inbox #input { flex: none; height: auto; }

/* 输入框两段式：上面写字，下面一行是模型/推理等级 + 发送 */
.inbox { flex-direction: column; align-items: stretch; gap: 6px; padding: 10px 12px 8px; }
.composer-foot {
  display: flex; align-items: center; justify-content: space-between;
  gap: 10px;
}
.cf-hint { font-size: 10.5px; color: var(--ink-3); opacity: 0.75; }
.cf-right { display: inline-flex; align-items: center; gap: 4px; position: relative; }
.cf-pop-wrap { position: relative; }
.cf-chip {
  display: inline-flex; align-items: center; gap: 4px;
  height: 26px; padding: 0 8px; border-radius: 8px;
  border: none; background: transparent;
  color: var(--ink-3); font-size: 11.5px; cursor: pointer;
  transition: background 140ms, color 140ms;
}
.cf-chip:hover { background: rgba(20, 22, 26, 0.05); color: var(--ink); }
html[data-scene="dark"] .cf-chip:hover { background: rgba(255, 255, 255, 0.07); }
/* 正在用 `/` 筛技能时高亮，让用户知道"下面那个菜单是给谁的" */
.cf-chip.on { color: var(--ink); background: rgba(20, 22, 26, 0.06); }

/* 消息头上的技能标记（2026-12-08）：这一轮工具被收窄了，得让用户看得见 */
.skill-tag {
  display: inline-flex; align-items: center; gap: 3px;
  margin-left: 6px; padding: 1px 7px; border-radius: 999px;
  font-size: 10.5px; color: var(--ink-3);
  background: rgba(20, 22, 26, 0.05);
}
html[data-scene="dark"] .skill-tag { background: rgba(255, 255, 255, 0.07); }
.composer-foot .mpop { bottom: calc(100% + 8px); top: auto; right: 0; }

/* 顶部工具条：模型 + 思考强度（常驻） */
.chat-tools {
  display: flex; justify-content: flex-end; gap: 6px;
  padding: 2px 0 6px; flex: none;
}
.chat-tools-inner { display: inline-flex; align-items: center; gap: 6px; }

/* 模型 / 思考强度 chips */
.chat-hd { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.chat-hd-r { display: inline-flex; align-items: center; gap: 6px; }
.mch { position: relative; }
.mchip {
  display: inline-flex; align-items: center; gap: 6px;
  height: 28px; padding: 0 10px;
  border-radius: 999px; border: 1px solid var(--glass-line);
  background: rgba(255, 255, 255, 0.7);
  color: var(--ink-2); font-size: 11.5px; cursor: pointer;
  transition: background 140ms;
}
.mchip:hover { background: #fff; color: var(--ink); }
.mchip-k { color: var(--ink-3); font-size: 10.5px; }
.mpop {
  position: absolute; right: 0; top: calc(100% + 6px); z-index: 50;
  min-width: 168px; padding: 5px;
  border-radius: 12px; border: 1px solid var(--glass-border);
  background: var(--surface); box-shadow: var(--shadow-2);
}
.mp-item {
  width: 100%; display: flex; align-items: center; justify-content: space-between;
  padding: 7px 10px; border: none; border-radius: 8px; background: transparent;
  color: var(--ink-2); font-size: 12px; cursor: pointer; text-align: left;
}
.mp-item:hover { background: rgba(20, 22, 26, 0.06); color: var(--ink); }
.mp-sep { height: 1px; margin: 4px 6px; background: var(--glass-line); }
.mp-input {
  width: 100%; box-sizing: border-box; height: 30px; padding: 0 10px;
  border-radius: 8px; border: 1px solid var(--glass-line);
  background: var(--surface-2); color: var(--ink); font-size: 12px;
}

/* 流式光标已挪到全局 app.css（v-html 生成的内容不带 scope 属性，
   scoped 样式够不着里面的 ::after） */

/* 任务卡：合同 / 约束 / 步骤（后端推 task 事件） */
.task-card {
  margin: 2px 0 14px;
  padding: 12px 14px;
  border: 1px solid var(--line);
  border-radius: 12px;
  background: var(--surface-2);
}
.tc-hd {
  display: flex; justify-content: space-between; align-items: center;
  font-size: 12px; font-weight: 600; color: var(--ink-2);
  margin-bottom: 6px;
}
.tc-status {
  font-size: 10.5px; font-weight: 500; padding: 1px 7px; border-radius: 999px;
  color: var(--ink-3); background: var(--bg);
}
.tc-status.is-done { color: #137a4b; background: #e5f5ec; }
.tc-status.is-failed { color: #a7352b; background: #fdebe8; }
.tc-obj { font-size: 13px; color: var(--ink); line-height: 1.55; margin-bottom: 6px; }
.tc-line { font-size: 12px; color: var(--ink-3); line-height: 1.65; }
.tc-line b { color: var(--ink-2); font-weight: 500; margin-right: 6px; }
.tc-steps { list-style: none; padding: 0; margin: 8px 0 0; display: grid; gap: 3px; }
.tc-steps li { display: flex; gap: 7px; font-size: 12px; color: var(--ink-3); line-height: 1.6; }
.tc-step-icon { width: 14px; flex: none; text-align: center; color: var(--ink-3); }
.tc-steps .step-done { color: var(--ink-2); }
.tc-steps .step-done .tc-step-icon { color: #137a4b; }
.tc-steps .step-failed .tc-step-icon { color: #a7352b; }

/* 过程区：决策层每步的"为什么"（后端推 thought 事件） */
.thoughts {
  margin: 2px 0 10px;
  padding: 10px 12px;
  border-radius: 10px;
  background: rgba(20, 22, 26, 0.03);
  border: 1px dashed rgba(20, 22, 26, 0.12);
}
html[data-scene="dark"] .thoughts {
  background: rgba(255, 255, 255, 0.04);
  border-color: rgba(255, 255, 255, 0.12);
}
.th-hd { font-size: 11.5px; color: var(--ink-3); margin-bottom: 6px; }
.th-row {
  display: flex; gap: 8px; align-items: flex-start;
  font-size: 12px; line-height: 1.7; color: var(--ink-2);
}
.th-n {
  flex: none; width: 16px; height: 16px; margin-top: 1px;
  border-radius: 50%; background: rgba(143, 127, 208, 0.18);
  color: #6b5bb0; font-size: 10px;
  display: flex; align-items: center; justify-content: center;
}

/* 确认卡：模型要写库时停在这里，等用户点头 */
.approve-card{
  margin:.6rem 0 0;padding:.75rem .9rem;border-radius:.6rem;
  border:1px solid color-mix(in srgb,var(--primary) 32%,var(--surface-card-border));
  background:color-mix(in srgb,var(--primary) 7%,var(--surface-input-bg));
}
.ac-q{font-size:.82rem;color:var(--text-heading);line-height:1.6}
.ac-draft{display:flex;flex-direction:column;gap:.2rem;margin:.5rem 0 0;font-size:.72rem;color:var(--text-heading-muted)}
.ac-day{line-height:1.7}
.ac-actions{display:flex;gap:.5rem;margin-top:.7rem}
.ac-ok,.ac-no{
  padding:.35rem .8rem;border-radius:.4rem;font-size:.74rem;cursor:pointer;border:1px solid transparent;
  transition:.16s;
}
.ac-ok{background:var(--primary);color:var(--primary-fg);border-color:var(--primary)}
.ac-ok:hover{filter:brightness(1.08)}
.ac-no{background:transparent;color:var(--text-heading-muted);border-color:var(--surface-card-border)}
.ac-no:hover{color:var(--text-heading);border-color:var(--border)}

/* 确认卡的计划明细：一天一块，条目带 subject / 分钟 / detail */
.ac-note{font-size:.74rem;color:var(--text-heading);margin:.35rem 0 .2rem;line-height:1.6}
.ac-dayblock{margin-top:.45rem;padding-top:.4rem;border-top:1px dashed var(--surface-card-border)}
.ac-dayblock:first-of-type{border-top:none;padding-top:0}
.ac-dayhd{font-size:.74rem;color:var(--text-heading);font-weight:600;margin-bottom:.2rem}
.ac-daytotal{font-weight:400;color:var(--text-heading-muted);margin-left:.4rem;font-size:.7rem}
.ac-item{display:flex;gap:.4rem;font-size:.72rem;line-height:1.7;color:var(--text-heading-muted)}
.ac-isub{color:var(--text-heading);flex:none}
.ac-imin{flex:none;color:var(--primary)}
.ac-idetail{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ac-item-block{margin-bottom:.35rem}
.ac-steps{margin:.15rem 0 0 1.1rem;padding:0;list-style:disc;font-size:.7rem;color:var(--text-heading-muted);line-height:1.65}
.ac-refs{display:flex;flex-wrap:wrap;gap:.35rem;margin:.15rem 0 0 1.1rem}
.ac-ref{font-size:.68rem;color:var(--primary);opacity:.85}
/* 笔记类确认（write_note）：标题 + 正文预览 */
.ac-note-block{margin:.5rem 0 0}
.ac-preview{
  margin-top:.3rem;padding:.5rem .6rem;border-radius:.4rem;max-height:180px;overflow:auto;
  background:var(--surface-2);border:1px solid var(--surface-card-border);
  font-size:.72rem;line-height:1.6;white-space:pre-wrap;color:var(--text-heading-muted);
}

/* 确认卡的"改一下"：就地编辑分钟数 */
.ac-editbox{display:flex;flex-direction:column;gap:.45rem;margin:.6rem 0 0}
.ac-edit-day{border-top:1px dashed var(--surface-card-border);padding-top:.4rem}
.ac-edit-dow{font-size:.72rem;color:var(--text-heading-muted);margin-bottom:.25rem}
.ac-edit-item{display:flex;align-items:center;gap:.45rem;font-size:.74rem;color:var(--text-heading)}
.ac-edit-sub{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ac-edit-min{
  width:64px;padding:.2rem .35rem;border-radius:.3rem;text-align:right;
  border:1px solid var(--surface-card-border);background:var(--surface-2);color:var(--text-heading);
}
.ac-edit-unit{font-size:.7rem;color:var(--text-heading-muted)}
.ac-edit-tip{font-size:.68rem;color:var(--text-heading-muted);margin-top:.2rem}
.ac-edit{padding:.35rem .8rem;border-radius:.4rem;font-size:.74rem;cursor:pointer;
  border:1px solid var(--surface-card-border);background:transparent;color:var(--text-heading-muted)}
.ac-edit:hover{color:var(--text-heading);border-color:var(--border)}

/* 科目分组（2026-11-28）：侧栏按科目折叠
   ⚠️ 2026-12-08 调层级：外层目录（科目）必须比内层条目（对话）**大一号、亮一档**。
   之前的写法是组名 .86rem + `--text-heading-muted`（灰），而对话项选中时是粗体亮字，
   视觉上"内层压过外层"，看着别扭。现在：组名 .92rem / 650 / `--text-heading`。 */
.sb-group{margin:.5rem 0 .22rem}
.sb-ghd{display:flex;align-items:center;gap:.25rem}
.sb-gname{
  flex:1;min-width:0;display:flex;align-items:center;gap:.4rem;padding:.42rem .5rem;
  border:none;background:transparent;color:var(--text-heading);font-size:.92rem;
  font-weight:650;letter-spacing:-.01em;cursor:pointer;border-radius:.5rem;text-align:left;
}
.sb-gname:hover{background:var(--surface-2);color:var(--text-heading)}
.sb-caret{width:.7rem;flex:none;opacity:.7}
.sb-gtext{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.sb-gn{
  font-weight:500;opacity:.75;font-size:.7rem;min-width:22px;padding:1px 7px;
  border-radius:999px;background:var(--surface-3,rgba(0,0,0,.06));text-align:center;
}
.sb-gadd{
  flex:none;width:22px;height:22px;border-radius:.35rem;border:1px solid var(--surface-card-border);
  background:transparent;color:var(--text-heading-muted);cursor:pointer;line-height:1;font-size:.9rem;
}
.sb-gadd:hover{border-color:var(--surface-card-border);color:var(--text-heading)}
.sb-none{padding:.15rem .4rem .3rem 1.4rem;font-size:.7rem}

/* 答题反馈：不占用户气泡，渲染成一条灰色小字 */
.turn.turn-note .bubble,
.turn.turn-note .turn-hd { display: none; }
.turn.turn-note::after {
  content: '已提交答案，正在讲解…';
  display: block;
  font-size: 11.5px;
  color: var(--ink-3);
  padding: 2px 0 6px 2px;
}

/* 同一条消息里的"讲解正文"：和卡片留一点间距 */
.quiz-explain { margin-top: 12px; }
.quiz-explain.loading { font-size: 12px; color: var(--ink-3); }

/* 回到底部：贴在聊天区右下角，避开输入框 */
.to-bottom {
  position: absolute; right: 18px; bottom: 96px; z-index: 6;
  width: 34px; height: 34px; border-radius: 50%;
  display: grid; place-items: center; cursor: pointer;
  border: 1px solid var(--surface-card-border); background: var(--surface-card);
  color: var(--ink-2); box-shadow: 0 6px 18px rgba(20, 22, 26, 0.12);
  transition: transform 0.12s ease, background 0.12s ease;
}
.to-bottom:hover { transform: translateY(-1px); background: var(--surface-2); }

/* 对话大纲：右侧细条（minimap）+ 悬停浮层
   参考 dsh-conversation-outline：细条常驻、浮层是纯覆盖层，正文布局不动 */
.ol-rail {
  position: absolute; right: 6px; top: 50%; transform: translateY(-50%); z-index: 8;
  display: flex; flex-direction: column; align-items: flex-end; gap: 3px;
  padding: 6px 0; max-height: 62vh; overflow: hidden;
}
.ol-bar {
  width: 12px; height: 3px; padding: 0; border: none; border-radius: 2px;
  background: rgba(20, 22, 26, 0.18); cursor: pointer;
  transition: width .12s ease, background .12s ease;
}
.ol-bar.on { width: 22px; background: var(--primary); }        /* 当前读到的那一轮 */
.ol-bar.hover { width: 22px; background: var(--primary); }      /* 鼠标扫到的那一轮：和当前一样长、一样亮 */
.ol-bar:hover { background: var(--primary); }
.ol-more { font-size: 10px; color: var(--ink-3); }

/* 单轮浮层：问题加粗 + 回答灰色摘要（对齐用户给的参考图） */
.ol-pop {
  position: absolute; right: 34px; z-index: 9;
  transform: translateY(-50%);
  width: 360px; max-width: calc(100% - 56px);
  padding: 12px 14px;
  background: var(--surface-card);
  border: 1px solid var(--surface-card-border);
  border-radius: 14px;
  box-shadow: 0 10px 30px rgba(20, 22, 26, 0.12);
}
.ol-pop .ol-q {
  font-size: 13px; line-height: 1.45; font-weight: 600;
  color: var(--text-heading);
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.ol-pop .ol-a {
  margin-top: 6px;
  font-size: 12px; line-height: 1.5;
  color: var(--ink-3);
  display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical;
  overflow: hidden;
}
.olfade-enter-active, .olfade-leave-active { transition: opacity .14s ease; }
.olfade-enter-from, .olfade-leave-to { opacity: 0; }
@media (prefers-reduced-motion: reduce) {
  .ol-bar, .ol-pop, .olfade-enter-active, .olfade-leave-active { transition: none; }
}

/* 跳转后闪一下，告诉用户"到这儿了" */
.turn.flash { animation: turnFlash 0.9s ease; }
@keyframes turnFlash {
  0% { background: rgba(124, 108, 240, 0.12); }
  100% { background: transparent; }
}
</style>
