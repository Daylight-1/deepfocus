import { test, expect } from '@playwright/test';
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';

function readEnv() {
  const file = path.resolve(process.cwd(), '../.env');
  if (!fs.existsSync(file)) return {};
  const out = {};
  for (const line of fs.readFileSync(file, 'utf8').split(/\r?\n/)) {
    const m = line.match(/^\s*([A-Z0-9_]+)\s*=\s*(.*)\s*$/);
    if (m) out[m[1]] = m[2].replace(/^["']|["']$/g, '');
  }
  return out;
}

function makeToken() {
  const secret = process.env.JWT_SECRET || readEnv().JWT_SECRET;
  if (!secret) return null;
  const now = Math.floor(Date.now() / 1000);
  const enc = (o) => Buffer.from(JSON.stringify(o)).toString('base64url');
  const head = enc({ alg: 'HS256', typ: 'JWT' });
  const body = enc({ sub: '1', name: 'demo_user', iat: now, exp: now + 3600 });
  const sig = crypto.createHmac('sha256', secret).update(`${head}.${body}`).digest('base64url');
  return `${head}.${body}.${sig}`;
}

const token = makeToken();

test.describe('DeepFocus 冒烟', () => {
  test('未登录显示登录页', async ({ page }) => {
    await page.goto('/');
    await expect(page.locator('.lg-card')).toBeVisible();
    await expect(page.getByText('欢迎回来')).toBeVisible();
  });

  test('真实长任务：任务卡 → 确认 → 验收 done', async ({ page, request }) => {
    test.skip(!token, '缺少 JWT_SECRET，跳过需要登录的 E2E');

    const auth = { Authorization: `Bearer ${token}` };
    const spaceName = `PW${Date.now().toString().slice(-6)}`;
    const convTitle = 'PW 冒烟任务';
    let spaceId = null;

    try {
      const spaceRes = await request.post('/api/v1/spaces', {
        headers: auth,
        data: { name: spaceName },
      });
      expect(spaceRes.ok()).toBeTruthy();
      spaceId = (await spaceRes.json()).id;

      const convRes = await request.post(`/api/v1/spaces/${spaceId}/conversations`, {
        headers: auth,
        data: { title: convTitle },
      });
      expect(convRes.ok()).toBeTruthy();
      const convId = (await convRes.json()).id;

      await page.addInitScript((t) => localStorage.setItem('df_token', t), token);
      await page.goto('/#chat');
      await expect(page.locator('#input:visible')).toBeVisible();

      // 选中临时空间：先打开空间下拉，再点下拉里的当前空间，最后点空白关闭
      await page.getByText(spaceName, { exact: true }).first().click();
      await page.getByRole('button', { name: spaceName }).last().click();
      await page.locator('body').click({ position: { x: 900, y: 500 } });
      await expect(page.getByText(convTitle, { exact: true }).first()).toBeVisible();
      await page.getByText(convTitle, { exact: true }).first().click();

      const input = page.locator('#input:visible');
      await input.fill('帮我写一篇标题为《PW冒烟笔记》的笔记，内容只写：浏览器冒烟测试。');
      await page.locator('button.send:visible').click();

      // 任务卡：合同/步骤出现
      const card = page.locator('.task-card').last();
      await expect(card).toBeVisible({ timeout: 60_000 });
      await expect(card.getByText('任务合同')).toBeVisible();

      // 写笔记确认卡（模型抽合同、检索、决定写笔记需要一段时间）
      const approve = page.locator('.approve-card').last();
      await expect(approve).toBeVisible({ timeout: 90_000 });
      await approve.locator('button.ac-ok').click();

      // 确认后，验收通过 → 任务卡状态 done
      await expect(card.locator('.tc-status.is-done')).toBeVisible({ timeout: 120_000 });

      // 笔记确实写入
      const docs = await request.get(`/api/v1/spaces/${spaceId}/documents`, { headers: auth });
      expect(docs.ok()).toBeTruthy();
      const body = await docs.json();
      const titles = (body.documents || []).map((d) => d.title || d.source_name || '');
      expect(titles.some((t) => t.includes('PW冒烟笔记'))).toBeTruthy();

      // 会话也确实挂在这条空间下
      const convs = await request.get(`/api/v1/spaces/${spaceId}/conversations`, { headers: auth });
      expect(convs.ok()).toBeTruthy();
      expect((await convs.json()).some((c) => c.id === convId)).toBeTruthy();
    } finally {
      if (spaceId) {
        await request.delete(`/api/v1/spaces/${spaceId}`, { headers: auth }).catch(() => {});
      }
    }
  });
});