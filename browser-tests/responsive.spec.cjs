const { test, expect } = require('@playwright/test');
if (process.env.STAMP_CHROME_CHANNEL === 'chrome') test.use({channel:'chrome'});
const host = process.env.STAMP_TEST_HOST || 'http://localhost:10000';

test('STAMP adapts its chart and Qwen chat to desktop, tablet and phone widths', async ({page}) => {
  await page.setViewportSize({width:1440,height:900});
  await page.goto(host);
  await page.locator('#user').fill('test-user');
  await page.locator('#password').fill('long-test-password');
  await page.locator('form[action="/login"] button').click();
  const chart = page.locator('#priceChart');
  const chat = page.locator('#codingAgents');
  const trigger = page.locator('#openCodingAgents');
  await expect(chart.locator('canvas').first()).toBeVisible();
  await expect(chat).toBeVisible();
  expect((await page.locator('main').boundingBox()).width).toBeLessThan((await chat.boundingBox()).x);

  for (const [width,height] of [[1024,768],[768,1024],[390,844],[320,640]]) {
    await page.setViewportSize({width,height});
    await expect(chat).toBeHidden();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    const bounds = await chart.boundingBox();
    expect(bounds.x + bounds.width).toBeLessThanOrEqual(width);
    await trigger.click();
    await expect(chat).toBeVisible();
    await expect(trigger).toHaveAttribute('aria-expanded','true');
    await expect(page.locator('#codingPrompt')).toHaveCSS('font-size','16px');
    const sheet = await chat.boundingBox();
    expect(sheet.x).toBeGreaterThanOrEqual(0);
    expect(sheet.y).toBeGreaterThanOrEqual(0);
    expect(sheet.x+sheet.width).toBeLessThanOrEqual(width);
    expect(sheet.y+sheet.height).toBeLessThanOrEqual(height);
    await page.locator('#closeCodingAgents').click();
    await expect(chat).toBeHidden();
    await expect(trigger).toBeFocused();
  }
});
