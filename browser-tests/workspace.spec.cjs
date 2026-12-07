const {test, expect} = require('@playwright/test');
if (process.env.STAMP_CHROME_CHANNEL === 'chrome') test.use({channel:'chrome'});
const host = process.env.STAMP_TEST_HOST || 'http://127.0.0.1:10000';

test('one workspace keeps chart, research and tools on the selected market', async ({ page }) => {
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  const observed = '2026-11-03T14:00:00Z';
  const due = new Date(Date.now() + 3600000).toISOString();
  const bar = {t:Date.parse(observed),o:1,h:3,l:1,c:2};
  await page.route('**/api/**', async route => {
    const url = new URL(route.request().url());
    if (url.pathname === '/api/workspace') {
      const symbol = url.searchParams.get('symbol');
      const stamp = symbol === 'STAMPUSDT';
      return route.fulfill({json:{
        symbol, instrument: {venue:stamp?'PumpSwap':'MEXC', price_currency:stamp?'USD':'USDT'},
        market:{status:'snapshot',venue:url.searchParams.get('venue') || (stamp?'PumpSwap':'MEXC'),price:2,observed_utc:observed,candles:stamp?[bar, {...bar,t:bar.t + 3 * 3600000},
          ...Array.from({length:60}, (_,i)=>({...bar,t:bar.t + (i + 4) * 3600000}))]:
          [bar, {...bar,t:bar.t + 3 * 3600000}],currency:stamp?'USD':'USDT',research_forecasts:{'1h':{predicted_price:2.25,due_at_utc:due}}},
        research:stamp?{currency:'USD',forecasts:{'1h':{currency:'USD',predicted_price:3,due_at_utc:due}},
          comparison:[{horizon:'1h',predicted_price:3,actual_price:2,measurement_time_utc:observed}]}:null,
        evidence:stamp?{model_inputs:{horizon:'1h',reference_utc:observed,selected_groups:['regime'],
          groups:{regime:{available_features:6,total_features:7},
            trades:{available_features:0,total_features:3,reason:'stale'}}}}:null,
        project:{stages:[],laboratory:{decisions:[]}}
      }});
    }
    if (url.pathname === '/api/world-sessions') return route.fulfill({json:{
      generated_utc:observed,sessions:[{name:'New York',status:'open',next_change_utc:due}]
    }});
    if (url.pathname === '/api/coding-agents/capabilities') return route.fulfill({json:{agents:{qwen:true}}});
    if (url.pathname === '/api/coding-agents/automation') return route.fulfill({json:{
      id:'47823496945',updated_at:observed,stages:{plan:'success',validate:'skipped',publish:'skipped',verify_production:'skipped'}
    }});
    if (url.pathname === '/api/coding-agents/jobs') return route.fulfill({status:202,json:{id:"47638708215"}});
    if (url.pathname === '/api/coding-agents/jobs/47638708215') {
      return route.fulfill({json:{state:"completed",reply:"تم الرد من Qwen"}});
    }
    if (url.pathname === '/api/research/target') {
      return route.fulfill({json:{status:'research_gate_not_met',validation_samples:30,feature_count:8,
        multisource_brier:.23,candle_brier:.20,baseline_brier:.22}});
    }
    if (url.pathname === '/api/assets/universe') return route.fulfill({json:{pairs:['STAMPUSDT','BTCUSDT','ETHUSDT'],venues:{BTCUSDT:['MEXC','OKX'],ETHUSDT:['MEXC']}}});
    if (url.pathname === '/api/market-flow') return route.fulfill({json:{market_cap_usd:100,volume_24h_usd:200,stablecoin_supply_usd:300}});
    return route.fulfill({status:503,json:{}});
  });
  await page.goto(host+'/');
  await page.locator('#user').fill(process.env.STAMP_TEST_USER || 'test-user');
  await page.locator('#password').fill(process.env.STAMP_TEST_PASSWORD || 'long-test-password');
  await page.locator('form[action="/login"] button').click();
  await expect(page.locator('#chart canvas').first()).toBeVisible();
  await expect(page.locator('#comparison')).toContainText('3 USD');
  await expect(page.locator('#forecast-plot canvas').first()).toBeVisible();
  await expect(page.locator('#market-projections')).toContainText('2.25 USD');
  await expect(page.locator('#signal-body')).toContainText('موعد القياس');
  await expect(page.locator('#measured-result')).toContainText('+50.00%');
  await expect(page.locator('#candle-coverage')).toContainText('2 فترة بلا شمعة');
  await expect(page.locator('#market-analysis')).toContainText('إغلاق');
  await expect(page.locator('#market-analysis meter')).toBeVisible();
  await page.getByLabel('إيشيموكو').check();
  await expect(page.locator('#layer-status')).toContainText('السحابة مرسومة');
  await page.getByLabel('إيشيموكو').uncheck();
  await expect(page.locator('#layer-status')).toBeEmpty();
  await expect(page.locator('#world-sessions')).toContainText('New York');
  await expect(page.locator('#global-flow')).toContainText('القيمة السوقية');
  await expect(page.locator('#component-status')).toContainText('بيانات السوق');
  await expect(page.locator('#automation-stages li[data-state=success]')).toContainText('اقتراح Qwen');
  await expect(page.locator('#automation-stages li[data-state=skipped]')).toHaveCount(3);
  await expect(page.locator('#candle-table summary')).toContainText('فجوات مرصودة 1');
  await expect(page.locator('#evidence-cards')).toContainText('صفقات البيع والشراء');
  await expect(page.locator('#evidence-cards')).toContainText('قراءة قديمة');
  await expect(page.locator('.engine-board')).toHaveAttribute('data-active','true');
  await page.getByRole('link',{name:'التوقعات',exact:true}).click();
  await expect(page).toHaveURL(/#forecasts$/);
  await page.locator('#target-window').selectOption('1');
  for (const target of ['2.5','1.5']) {
    await page.locator('#target-price').fill(target);
    await page.getByRole('button',{name:'احسب البلوغ التاريخي'}).click();
    await expect(page.locator('#target-result')).toContainText('100.0% (60 من 60)');
    await expect(page.locator('#target-profile meter')).toBeVisible();
    await expect(page.locator('#target-result')).toContainText('Brier) 0.000');
    await expect(page.locator('#target-result')).toContainText('بسبب الفجوات 1');
    await expect(page.locator('#target-model')).toContainText('النموذج لم يتفوق');
    await expect(page.locator('#target-model')).toContainText('متغيرات مؤهلة 8');
  }
  await page.locator('#market-picker summary').click();
  await page.locator('#market-search').fill('BTC');
  await page.locator('#market-list').getByRole('button',{name:'BTC / USDT'}).click();
  await expect(page.locator('#metrics')).toContainText('2 USDT');
  await expect(page.locator('#comparison')).not.toContainText('3 USD');
  await expect(page.locator('#forecast-plot-panel')).toBeHidden();
  await page.locator('#target-price').fill('2.5');
  await page.getByRole('button',{name:'احسب البلوغ التاريخي'}).click();
  await expect(page.locator('#target-result')).toContainText('العينة أقل من 20');
  await expect(page.locator('#target-profile')).toBeHidden();
  await page.locator('#venue').selectOption('MEXC');
  await expect(page.locator('#target-price')).toHaveValue('');
  await page.getByRole('button',{name:'أضف إلى المفضلة'}).click();
  await expect(page.locator('#favorites')).toContainText('BTCUSDT');
  await page.locator('#venue').selectOption('OKX');
  await expect(page.locator('#chart-source')).toContainText('OKX');
  await page.locator('#frame').selectOption('4h');
  await page.locator('#study-settings summary').click();
  await page.getByRole('button',{name:'حفظ الدراسة لكل الأسواق'}).click();
  await page.locator('#frame').selectOption('15m');
  await page.getByRole('button',{name:'حفظ لهذا السوق'}).click();
  await page.locator('#symbol').fill('ETHUSDT');
  await page.getByRole('button',{name:'عرض السوق'}).click();
  await expect(page.locator('#frame')).toHaveValue('4h');
  await page.locator('#favorites button').click();
  await expect(page.locator('#frame')).toHaveValue('15m');
  await page.reload();
  await expect(page.locator('#favorites')).toContainText('BTCUSDT');
  await page.locator('#favorites button').click();
  await expect(page.locator('#frame')).toHaveValue('15m');
  await page.locator('#study-settings summary').click();
  await page.getByRole('button',{name:'استخدام الدراسة العامة'}).click();
  await expect(page.locator('#frame')).toHaveValue('4h');
  const liquidity = page.locator('.panel').filter({has:page.getByRole('heading',{name:'السيولة العالمية',exact:true})});
  await liquidity.getByRole('button',{name:'عرض',exact:true}).click();
  await expect(liquidity).toContainText('300');
  await page.setViewportSize({width:360,height:800});
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(361);
  await page.locator('#prompt').fill('حلل السوق');
  await page.locator('#agent-form button[type=submit]').click();
  await expect(page.locator('#agent-run')).toHaveAttribute('href', /47638708215$/);
  await expect(page.locator('#chat-thread [data-role=user]')).toContainText('حلل السوق');
  await expect(page.locator('#chat-thread [data-role=assistant]')).toContainText('تم الرد من Qwen', {timeout:15000});
  await page.locator('#logout').click();
  await expect(page.locator('#user')).toBeVisible();
  expect(errors).toEqual([]);
});
