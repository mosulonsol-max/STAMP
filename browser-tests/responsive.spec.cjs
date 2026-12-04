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

test('the 4D observatory shows recorded results and replays handoffs in time order', async ({page}) => {
  await page.setViewportSize({width:390,height:844});
  await page.emulateMedia({reducedMotion:'reduce'});
  await page.route('**/api/observatory', route => route.fulfill({json:{
    run:'1234',passed:true,recorded_at_utc:'2026-11-01T12:00:00Z',issued:1,measured:1,approved:0,currency:'USD',
    recent_measurements:[{horizon:'1h',actual_price:0.00004,predicted_price:0.000041,status:'evaluated_historical',measurement_time_utc:'2026-11-01T12:00:00Z'}],
    comparison:[{horizon:'1h',reference_price:0.000039,predicted_price:0.000041,actual_price:0.00004,status:'evaluated_historical',due_utc:'2026-11-01T12:00:00Z'}],
    laboratory:{status:'healthy',proposals:2,evaluated:1,audited_at_utc:'2026-11-01T12:00:00Z'},
    forecasts:{'1h':{currency:'USD',predicted_price:0.000041,due_at_utc:'2026-11-01T13:00:00Z'}},
    stages:[
      {stage:'monitor',status:'success',finished_utc:'2026-11-01T11:59:00Z'},
      {stage:'research',status:'success',finished_utc:'2026-11-01T12:00:00Z',
       handoffs:[{from:'monitor',to:'research',observed_utc:'2026-11-01T11:59:30Z',artifact:'data/latest.json'}]},
    ]
  }}));
  await page.goto(host);
  await expect(page.locator('.login-shell')).toBeVisible();
  await expect(page.locator('button[type="submit"]')).toBeInViewport();
  await page.locator('#user').fill('test-user');
  await page.locator('#password').fill('long-test-password');
  await page.locator('form[action="/login"] button').click();
  await expect(page.locator('#engineScene')).toBeVisible();
  await expect(page.locator('#projectForecasts')).toContainText('0.000041 USD');
  await expect(page.locator('#projectMeasurements')).toContainText('0.00004 USD');
  await expect(page.locator('#blueMeasured')).toContainText('0.00004 USD');
  await expect(page.locator('#blueLabState')).toHaveText('سليم');
  for(const id of ['marketWorkspace','dexDiscovery','tradeTape','newsIntelligence','worldTitle','forecastHistory','codingAgents'])
    await expect(page.locator('#'+id)).toHaveCount(1);
  await expect(page.locator('#projectRun')).toHaveAttribute('href','https://github.com/mosulonsol-max/STAMP/actions/runs/1234');
  await page.locator('#projectPlay').click();
  await expect(page.locator('#projectEvent')).toContainText('جلب البيانات');
  await expect(page.locator('#projectEvent')).toContainText('data/latest.json');
  await page.locator('#projectLive').click();
  await expect(page.locator('#projectLive')).toHaveAttribute('aria-pressed','true');
});
