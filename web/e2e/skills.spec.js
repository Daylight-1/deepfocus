/* 技能菜单的 UI 回归（2026-12-08）——**不依赖后端/数据库**。
 *
 * 做法：把 `/api/v1/**` 全部 route mock 掉，只验前端行为：
 *   1. 点「技能」按钮 / 在输入框打 `/` 都能弹出菜单；
 *   2. 选中后把 `/技能名 ` 插进输入框（不是另存一个隐藏字段）；
 *   3. 发出去的请求体带 skill，且正文前缀原样保留；
 *   4. 后端推 `skill` 事件后，助手消息上出现技能标记。
 *
 * 跑法（先起静态站点，再跑这条）：
 *   npm run build && npx vite preview --port 4173
 *   E2E_BASE_URL=http://127.0.0.1:4173 npx playwright test e2e/skills.spec.js
 */
import { test, expect } from '@playwright/test';

const SKILLS = {
  items: [
    { name: 'study-plan', description: '排学习计划（按天，1~31 天）。用户说「帮我排这周计划」时用。', version: '0.1.0' },
    { name: 'note-review', description: '把一周笔记整理成复习清单。用户说「整理一下这周的笔记」时用。', version: '0.1.0' },
  ],
  errors: {},
};

/* 只有一个技能的部署：用来验"按钮不显示、但 `/` 仍能弹菜单"（2026-12-08 降噪） */
const ONE_SKILL = { items: [SKILLS.items[0]], errors: {} };

const json = (data) => ({
  status: 200,
  contentType: 'application/json',
  body: JSON.stringify(data),
});

async function mockApi(page, captured, skills = SKILLS) {
  // 发消息后会静默刷新会话列表（ChatView 的 finally）：`activeConv` 靠它按 id 找到会话。
  // mock 里必须把"刚建的会话"还回去，否则视图退回首页、消息根本不渲染。
  const created = [];
  await page.route('**/api/v1/**', async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname;

    if (path.endsWith('/skills')) return route.fulfill(json(skills));
    if (path.endsWith('/settings/llm')) {
      return route.fulfill(json({ configured: false, model: null, source: 'server', enabled_models: [] }));
    }
    if (path.endsWith('/subjects/overview')) return route.fulfill(json([]));
    if (path.match(/\/spaces\/\d+\/documents$/)) return route.fulfill(json({ documents: [] }));
    if (path.match(/\/spaces\/\d+\/conversations$/) && req.method() === 'POST') {
      const conv = { id: 99, title: '新对话', subject_id: null };
      created.push(conv);
      return route.fulfill(json(conv));
    }
    if (path.match(/\/spaces\/\d+\/conversations$/)) return route.fulfill(json(created));
    if (path.endsWith('/spaces')) return route.fulfill(json([{ id: 1, name: '测试空间' }]));
    if (path.endsWith('/pending')) return route.fulfill(json({ pending: null }));
    if (path.match(/\/conversations\/\d+\/messages$/) && req.method() === 'POST') {
      captured.body = req.postDataJSON();
      const sse = [
        'data: ' + JSON.stringify({ type: 'skill', name: 'study-plan', description: SKILLS.items[0].description }),
        'data: ' + JSON.stringify({ type: 'delta', text: '先查一下你的科目和打卡。' }),
        'data: ' + JSON.stringify({ type: 'end' }),
        '',
      ].join('\n\n');
      return route.fulfill({ status: 200, contentType: 'text/event-stream', body: sse });
    }
    if (path.match(/\/conversations\/\d+\/messages$/)) return route.fulfill(json([]));
    return route.fulfill(json({}));
  });
}

async function openChat(page) {
  await page.addInitScript(() => localStorage.setItem('df_token', 'e2e-token'));
  await page.goto('/#chat');
  await expect(page.locator('#input:visible')).toBeVisible();
}

test.describe('技能菜单', () => {
  test('点按钮 → 选技能 → 插入前缀 → 发送带 skill', async ({ page }) => {
    const captured = {};
    await mockApi(page, captured);
    await openChat(page);

    // 首页输入区的「技能」chip（两处输入区共用同一份菜单）
    await page.locator('.cf-chip', { hasText: '技能' }).first().click();
    const menu = page.locator('.skill-pop');
    await expect(menu).toBeVisible();
    await expect(menu).toContainText('/study-plan');
    await expect(menu).toContainText('排学习计划');

    await menu.locator('.sp-item').first().click();
    await expect(menu).toBeHidden();
    await expect(page.locator('#input:visible')).toHaveValue('/study-plan ');

    await page.locator('#input:visible').fill('/study-plan 帮我排这周');
    await page.locator('button.send:visible').click();

    await expect.poll(() => captured.body).toBeTruthy();
    expect(captured.body.skill).toBe('study-plan');
    expect(captured.body.content).toContain('/study-plan 帮我排这周');

    // 助手消息上的技能标记来自 SSE `skill` 事件
    await expect(page.locator('.skill-tag').first()).toContainText('study-plan');
    await expect(page.getByText('先查一下你的科目和打卡。')).toBeVisible();
  });

  test('输入框打 `/` 直接弹菜单，↑↓ + Enter 选中', async ({ page }) => {
    const captured = {};
    await mockApi(page, captured);
    await openChat(page);

    const input = page.locator('#input:visible');
    await input.click();
    await input.type('/');

    const menu = page.locator('.skill-pop');
    await expect(menu).toBeVisible();
    await expect(menu).toContainText('/study-plan');

    await page.keyboard.press('Enter');
    await expect(page.locator('#input:visible')).toHaveValue('/study-plan ');

    // 打完前缀再补一句话，菜单应关闭（有空格 = 已经在写正文）
    await input.type('排这周');
    await expect(page.locator('.skill-pop')).toBeHidden();
  });

  test('只有 1 个技能时不显示「技能」按钮，但 `/` 仍能弹出菜单', async ({ page }) => {
    const captured = {};
    await mockApi(page, captured, ONE_SKILL);
    await openChat(page);

    // 降噪：单个技能不值得占一个按钮位（2026-12-08 用户判断）
    await expect(page.locator('.cf-chip', { hasText: '技能' })).toHaveCount(0);

    // 能力没丢：`/` 照样能弹、能插入
    const input = page.locator('#input:visible');
    await input.click();
    await input.type('/study');
    await expect(page.locator('.skill-pop')).toBeVisible();
    await page.keyboard.press('Enter');
    await expect(page.locator('#input:visible')).toHaveValue('/study-plan ');
  });
});