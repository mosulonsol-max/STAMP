"use strict";
(() => {
const $=id=>document.getElementById(id),fmt=new Intl.NumberFormat("en-US",{maximumFractionDigits:4});
const number=v=>v==null||!Number.isFinite(Number(v))?"—":fmt.format(Number(v));
const price=v=>v==null||!Number.isFinite(Number(v))?"—":Number(v).toLocaleString("en-US",{maximumFractionDigits:Number(v)<.01?10:4});
const utc=v=>{const n=Date.parse(v);return Number.isFinite(n)?new Date(n).toISOString().replace('T',' ').replace('.000Z',' UTC').replace(/\.\d+Z$/,' UTC'):"Unverified time"};
const age=v=>{const t=Date.parse(v);return Number.isFinite(t)?Math.max(0,(Date.now()-t)/1000):Infinity};
const set=(id,v)=>{$(id).textContent=v};
const element=(tag,text,cls)=>{const e=document.createElement(tag);e.textContent=text;if(cls)e.className=cls;return e};
let pair="BTCUSDT",frame="1h",engine=null,market=null,selected=null,stage="collect",epoch=0,engineFailed=false,rotate=!!window.StampSpine,angle=.1;
let chart,series,predicted,actualLine,catalog={pairs:['BTCUSDT','ETHUSDT','SOLUSDT','STAMPUSDT','ZECUSDT']},lastQuote=null,preferredVenue='';
const Model=window.StampObservatory;
const pending=new Map(),MS={"15m":900000,"1h":3600000,"4h":14400000,"1d":86400000};
const stages=[{id:"collect",name:"Collection",short:"Closed candles",color:"#64dce1"},{id:"compute",name:"Calculation",short:"Recorded returns",color:"#69bbc9"},{id:"forecast",name:"Forecast",short:"Issued output",color:"#e9b976"},{id:"verify",name:"Verification",short:"Measured outcome",color:"#a6d59a"},{id:"learn",name:"Learning",short:"Holdout selection",color:"#b9b2e5"}];
async function request(path,key,timeout=14000){
 pending.get(key)?.abort();const ctl=new AbortController();pending.set(key,ctl);const timer=setTimeout(()=>ctl.abort(),timeout);
 try{const r=await fetch(path,{credentials:"same-origin",cache:"no-store",signal:ctl.signal});if(r.status===401){location.href="/login";throw Error("Sign in required")}if(!r.ok)throw Object.assign(Error("Source returned "+r.status),{status:r.status});return await r.json()}
 finally{clearTimeout(timer);if(pending.get(key)===ctl)pending.delete(key)}
}
function activeRecord(){return selected?{...selected,recorded:true,venue:'MEXC'}:Model.active(engine,market,frame)}
function notify(text,state){set('notice',text);$('notice').dataset.state=state}
function facts(rows){$('stageFacts').replaceChildren();for(const [label,value] of rows){$('stageFacts').append(element('dt',label),element('dd',value))}}
const previewSpine=window.StampSpine;
let sourceDetail=null,bookEvidence=null,sceneEvidenceCache=null;
function marketFeedback(message,state){
 if(!previewSpine)return;
 set('marketFeedback',message);
 $('marketFeedback').dataset.state=state;
 $('marketRetry').hidden=state!=='error';
}
function openSpineInspector(){
 if(previewSpine)document.querySelector('#signalNetwork .inspector')?.classList.add('expanded');
}
function paintSpineTape(){
 if(!previewSpine)return;
 const target=$('spineRecentTrades');
 const rows=[...tapeRows.values()].filter(row=>row.type==='CEX'&&row.source===market?.venue+' Spot')
  .sort((a,b)=>b.time_ms-a.time_ms).slice(0,3);
 target.replaceChildren();
 if(!rows.length){
  const row=element('tr'),cell=element('td','No captured executions from the selected venue');cell.colSpan=5;row.append(cell);target.append(row);return;
 }
 for(const trade of rows){
  const row=element('tr');
  const side=trade.side==='buy'?'buy':trade.side==='sell'?'sell':'unknown';
  for(const [value,kind] of [[tapeClock.format(trade.time_ms),''],[side.toUpperCase(),side],[price(trade.price),''],[number(trade.quantity),''],[number(trade.notional),'']]){
   row.append(element('td',value,kind));
  }
  bindSceneRow(row,row.cells[0],String(trade.id),['tape','trades'],side==='sell'?'#ff826f':colors.green,
   trade.source+' · '+side.toUpperCase()+' · '+price(trade.price)+' USDT',
   new Date(trade.time_ms).toISOString(),['spineRecentTrades','tapeRows']);
  target.append(row);
 }
 highlightLinkedRow();
}
function paintSpineEvidence(){
 if(!previewSpine)return;
 const now=Date.now();
 if(sceneEvidenceCache?.market===market&&sceneEvidenceCache.bookEvidence===bookEvidence&&sceneEvidenceCache.frame===frame&&now-sceneEvidenceCache.at<400)
  return sceneEvidenceCache.result;
 const book=bookEvidence?.venue===market?.venue?bookEvidence?.result?.book?.data:null;
 const bookFresh=book&&age(bookEvidence.result.book.retrieved_at_utc)<90;
 const venueTrades=[...tapeRows.values()].filter(row=>row.type==='CEX'&&row.source===market?.venue+' Spot'&&row.time_ms>=Date.now()-3600000);
 const candles=market?.candles?.[frame]||[];
 set('spineTrades',venueTrades.length?number(venueTrades.length)+' captured':'—');
 set('spineLiquidity',bookFresh?number(book.bid_depth_usdt+book.ask_depth_usdt)+' USDT':'—');
 set('spineCandles',candles.length?number(candles.length)+' bars':'—');
 const result={book,bookFresh,venueTrades,candles};
 sceneEvidenceCache={market,bookEvidence,frame,at:now,result};
 return result;
}
async function loadSpineBook(){
 if(document.hidden||!market?.venue||pending.has('spine-book'))return;
 const version=epoch,venue=market.venue;
 try{
  const book=await request('/api/assets/microstructure?symbol='+encodeURIComponent(pair)+'&venue='+encodeURIComponent(venue),'spine-book',9500);
  if(version!==epoch||book.symbol!==pair||book.venue!==market?.venue)return;
  const previous=bookEvidence?.result?.book?.retrieved_at_utc;
  bookEvidence=book;
  const observed=book.result?.book;
  if(observed?.data&&Date.parse(observed.retrieved_at_utc)>Date.parse(previous||'1970-01-01')&&age(observed.retrieved_at_utc)<90)
   signal(['liquidity','liquidityContext'],colors.cyan,venue+' order book updated',observed.retrieved_at_utc);
 }catch{if(version!==epoch)return}
 if(sourceDetail)renderInspector();else draw();
}
function renderInspector(){
 const r=activeRecord(),e=engine,valid=!!e&&!engineFailed&&age(e.archive_updated_at_utc)<600;
 if(previewSpine&&sourceDetail){
  const {book,bookFresh,venueTrades,candles}=paintSpineEvidence();
  set('stageLabel','MARKET EVIDENCE');set('stageTitle',{trades:'Executed trades',liquidity:'Order book liquidity',candles:'Candles'}[sourceDetail]);
  set('stageExtra','');
  for(const button of $('stageControls').children)button.setAttribute('aria-pressed','false');
  if(sourceDetail==='liquidity'){
   set('stageSummary','Visible order book depth on the selected venue. This measurement provides market context.');
   facts(bookFresh?[['Venue',market.venue],['Bid depth',number(book.bid_depth_usdt)+' USDT'],['Ask depth',number(book.ask_depth_usdt)+' USDT'],['Sample levels per side',number(book.levels)],['Observed',utc(bookEvidence.result.book.retrieved_at_utc)]]:[['Depth','Waiting for a fresh order book']]);
  }else if(sourceDetail==='candles'){
   set('stageSummary','Closed candle returns are the price input of the forecast. The last bar on the chart can still be forming.');
   facts([['Venue',market?.venue||'—'],['Horizon',frame],['Chart bars',number(candles.length)],['Fetched',utc(market?.retrieved_at_utc)]]);
  }else{
   const latest=venueTrades.reduce((max,row)=>Math.max(max,row.time_ms),0);
   set('stageSummary','Sampled executions over the last hour on the selected venue. Trade flow is shown as market context.');
   facts([['Venue',market?.venue||'—'],['Sampled executions',number(venueTrades.length)],['Latest execution',latest?utc(new Date(latest).toISOString()):'—']]);
  }
  draw();return;
 }
 const config=stages.find(s=>s.id===stage);set('stageLabel',config.name.toUpperCase());set('stageTitle',config.short);set('stageExtra',"");
 for(const b of $('stageControls').children)b.setAttribute('aria-pressed',String(b.dataset.stage===stage));
 if(!e){
  if(r&&(stage==='compute'||stage==='forecast')){set('stageSummary','Current projection computed from the selected venue’s closed candles. It has not yet been saved or measured by the worker.');facts([['Source',r.inputs.source],['Model',r.model_version],['Reference',price(r.reference_price)],['Forecast',price(r.predicted_price)],['Target time',utc(r.due_at_utc)],['Recomputed',r.calculation.matches_recorded?'Matches calculation':'Unverified']])}
  else{set('stageSummary','Saved worker evidence is unavailable. Current venue projections remain in the forecast cards.');facts([])}draw();return}

 if(stage==='collect'){
  set('stageSummary',"The worker rotates through the discovered MEXC USDT universe. The selected record uses closed candle prices; the live chart has its own source and timestamp.");
  facts([["Universe",number(e.coverage.universe)+" pairs"],["Selected market",e.symbol],["Latest batch",e.collection.processed_in_last_batch?"Included in latest batch":"Not in latest batch"],["Batch completed",utc(e.collection.last_batch_at_utc)],["Collection error",e.collection.last_error||"None recorded for this batch"],["Record's input features",r?.inputs.available?number(r.inputs.recent_log_returns.length)+" recorded log returns":"Unavailable for this record"]]);
 }else if(stage==='compute'){
  set('stageSummary',r?.recorded===false?'Recompute the current projection from this venue’s closed candle returns. These inputs have not yet been saved as a worker record.':'Inspect the calculation behind the selected forecast. Its original returns are saved with the record and can be independently recomputed.');
  facts([["Record",r?.id||"No forecast"],["Model",r?.model_version||"Unavailable"],["Input source",r?.inputs.source||"Unavailable"],["Lookback",r?.inputs.lookback?number(r.inputs.lookback)+" returns":"Unavailable"],["Recomputed price",price(r?.calculation.recomputed_price)],[r?.recorded===false?"Matches computed projection":"Matches recorded output",r?.calculation.matches_recorded===true?"Yes":r?.calculation.matches_recorded===false?"No · investigate":"Cannot verify · original features missing"]]);
  set('stageExtra',r?.inputs.available?"Saved log returns: "+r.inputs.recent_log_returns.map(x=>Number(x).toFixed(6)).join(', '):"Historical records without saved features cannot be reconstructed reliably.");
 }else if(stage==='forecast'){
  set('stageSummary',r?.recorded===false?'Current projection from the selected venue. Its target and reference times are shown below; measurement has not occurred.':'This is an immutable issued forecast from the worker archive. Changing the chart interval selects the corresponding horizon.');
  facts([["Record",r?.id||"No record"],["Issued",utc(r?.reference_at_utc)],["Target time",utc(r?.due_at_utc)],["Reference",price(r?.reference_price)],["Predicted",price(r?.predicted_price)],["Status at issue",r?.validation_at_issue||"Unavailable"]]);
 }else if(stage==='verify'){
  set('stageSummary',"After the target time, the worker looks for the matching closed candle and compares squared log error with the unchanged-price baseline. Accepted means lower error, not a profitable trade.");
  facts([["Verified outcomes",number(e.coverage.settled)],["Selected record",r?.review.status||"Unavailable"],["Actual price",price(r?.outcome?.actual_price)],["Measurement saved",utc(r?.outcome?.measured_at_utc)],["Forecast squared error",r?.outcome?Number(r.outcome.squared_log_error).toExponential(5):"Awaiting measurement"],["Baseline squared error",r?.outcome?Number(r.outcome.baseline_squared_log_error).toExponential(5):"Awaiting measurement"]]);
 }else{
  const model=e.learning.selected_models[frame],report=e.learning.adaptation?.[frame];set('stageSummary',e.learning.policy);
  facts([["Selected model · this horizon",model?.version||"No replacement selected"],["Selected at",utc(model?.selected_at_utc)],["Holdout samples",number(model?.holdout_samples)],["Shared model",e.learning.peer_models?.[frame]?.version||"No eligible peer model"],["Peer pairs",number(e.learning.peer_models?.[frame]?.peer_count)],["Adaptation",report?.status?.replaceAll("_"," ")||"Collecting evidence"],["Directional misses",report?(report.direction_miss_rate*100).toFixed(1)+"%":"—"],["Signed log bias",report?(report.signed_log_bias*100).toFixed(3)+"%":"—"],["Forward outcomes",number(report?.forward_samples??report?.forward?.samples)],["Error hypothesis",(report?.error_hypothesis||"Unconfirmed").replaceAll("_"," ")],["Next automatic action",String(e.learning.next_action||"Unverified").replaceAll('_',' ')],["Trading approval",e.trading_approved?"Approved":"No live execution approved"]]);
  set('stageExtra',"Observed books, global sessions and public buy/sell samples currently provide context. They are excluded from this forecast formula.");
 }
 if(!valid)set('stageExtra',$('stageExtra').textContent+' · Worker evidence is delayed or unavailable. Last saved state: '+utc(e.archive_updated_at_utc));draw();
}
function targetRate(record){
 if(!record||record.venue!=='MEXC'||record.outcome)return 'Target hit rate: unavailable for this record.';
 const rate=engine?.target_rates?.[record.frame]?.[record.model_version];
 if(rate?.rate==null)return 'Target hit rate: insufficient evidence ('+(rate?.samples||0)+'/30 verified results).';
 return 'Historical target hit rate: '+(rate.rate*100).toFixed(1)+'% ('+rate.hits+'/'+rate.samples+
  ' within ±1% of target at expiry).'+(rate.flat_target_rate!=null?' Unchanged-price baseline: '+(rate.flat_target_rate*100).toFixed(1)+'%.':'');
}
function paintSpineSummary(record,change){
 if(!previewSpine)return;
 const low=Number(market?.ticker?.lowPrice),high=Number(market?.ticker?.highPrice);
 set('spineRange',Number.isFinite(low)&&Number.isFinite(high)&&low>0&&high>=low?price(low)+' – '+price(high):'—');
 set('spineTargetLabel',record?.outcome?'Measured forecast · '+record.frame:record?(record.recorded?'Forecast · ':'Projection · ')+record.frame:'Forecast · '+frame);
 set('spineTarget',price(record?.predicted_price));
 set('spineDelta',Number.isFinite(change)?' '+(change>=0?'+':'')+change.toFixed(2)+'%':'');
 set('spineCardTarget',record?price(record.predicted_price)+' USDT':'—');
 set('spineCardMethod',record?[record.frame,record.model_version].filter(Boolean).join(' · '):'Target unavailable');
}
function tradePlan(record,quote,validation,performance,now,executionCost){
 if(!record||record.outcome)return {state:'WAIT',reason:'No current forecast for this pair and horizon.'};
 const issued=Date.parse(record.reference_at_utc),due=Date.parse(record.due_at_utc);
 if(!(issued<=now&&due>now))return {state:'WAIT',reason:'Forecast is outside its valid time window.'};
 const target=Number(record.predicted_price),reference=Number(record.reference_price);
 if(!(target>0&&reference>0&&Number.isFinite(target)&&Number.isFinite(reference)))return {state:'WAIT',reason:'The forecast has no valid price levels.'};
 if(!record.recorded||record.calculation?.matches_recorded!==true||validation?.status!=='eligible_research'||
    !(validation.observed_skill>=.05)||!(performance?.samples>=30)||!(performance.skill_vs_flat>=.05)||!(performance.direction_accuracy>.5))
  return {state:'WAIT',reason:'This model needs at least 30 audited outcomes, direction accuracy above 50%, and at least 5% lower error than unchanged price.'};
 if(!quote||quote.venue!==record.venue||!(quote.fetchedMs<=now&&now-quote.fetchedMs<=20000)||
    !(quote.providerMs<=now&&now-quote.providerMs<=60000)||!(quote.value>0))
  return {state:'WAIT',reason:'Waiting for a fresh, timestamped price from the forecast venue.'};
 const error=performance.mean_price_error_pct/100;
 if(!(error>0&&error<1))return {state:'WAIT',reason:'There is insufficient measured price error to set an invalidation level.'};
 if(!executionCost)return {state:'WAIT',reason:'A current depth estimate and a venue taker fee are required for a cost-adjusted entry.'};
 const entry=executionCost.entry_vwap;
 if(!(target/Math.max(reference,entry)*(1-executionCost.round_trip_fraction)-1>error))
  return {state:'WAIT',reason:'The projected upside after estimated trading costs does not exceed historical price error.'};
 const invalidation=reference*(1-error);
 if(quote.value<=invalidation||quote.value>=target)
  return {state:'WAIT',reason:'The observed price already reached the target or breached the invalidation level.'};
 return {state:quote.value>reference||entry>reference?'WAIT FOR ENTRY':'ENTRY WINDOW OPEN',entry:reference,target,invalidation,now:quote.providerMs,due,
  reason:'Research estimate for '+number(executionCost.size_usdt)+' USDT · estimated round-trip friction '+(100*executionCost.round_trip_fraction).toFixed(3)+'% from current depth and '+(executionCost.fee_source==='venue_public_pair_rate'?'the public pair taker rate.':'the configured taker fee.')};
}
const planPanel=element('section','','panel trade-plan');
planPanel.setAttribute('aria-label','Trade plan');
const planTitle=element('h2','Trade plan');
const planState=element('p','Waiting for a current forecast.');
const planDetails=element('p','');
planPanel.append(planTitle,planState,planDetails);
($('marketFeedback')||$('forecastDirection')).after(planPanel);
function renderTradePlan(record=selected?null:activeRecord()){
 const validation=engine&&archiveFresh(engine)&&!engineFailed&&engine?.symbol===pair?engine.validation?.[record?.frame]:null;
 const performance=engine?.target_rates?.[record?.frame]?.[record?.model_version];
 const now=Date.now(),bookAt=Date.parse(bookEvidence?.result?.book?.retrieved_at_utc);
 const cost=bookEvidence?.symbol===pair&&bookEvidence.venue===record?.venue&&bookAt<=now&&now-bookAt<=30000
  ?bookEvidence.result.execution_cost:null;
 const p=tradePlan(record,lastQuote,validation,performance,now,cost);
 const title=pair.replace('USDT',' / USDT')+' · '+frame+' spot trade plan';
 const status=p.state+' · '+p.reason;
 const details=p.entry?'Entry: above '+price(p.invalidation)+' and at or below '+price(p.entry)+' USDT, from '+worldTime(new Date(p.now).toISOString())+' Baghdad until expiry. Exit: '+price(p.target)+' USDT on target, at or below '+price(p.invalidation)+' on invalidation, or at '+worldTime(new Date(p.due).toISOString())+' Baghdad if neither level is reached.':'';
 if(planTitle.textContent!==title)planTitle.textContent=title;
 if(planState.textContent!==status)planState.textContent=status;
 if(planDetails.textContent!==details)planDetails.textContent=details;
 planDetails.hidden=!details;
}
function renderOutput(){
 renderTradePlan();
 const r=activeRecord(),v=r?.venue==='MEXC'?(engine?.validation?.[r?.frame||frame]||{}):{};
 set('recordKind',selected?'HISTORICAL RESULT':r?.recorded===false?'CURRENT CANDLE PROJECTION':'SAVED UPCOMING FORECAST');
 const change=r?100*(r.predicted_price/r.reference_price-1):null;
 paintSpineSummary(r,change);
 set('forecastDirection',r?(change>=0?'Up ':'Down ')+(change>=0?'+':'')+change.toFixed(3)+'% · '+(r.venue||'MEXC')+' · '+r.frame:'No current forecast · checking source data');
 set('outputTitle',selected?'Measured forecast':'Forecast');set('recordId',r?.id||'No current forecast. Expired records remain in the history below.');
 set('outputState',String(r?.review.status||'NO RECORD').toUpperCase());$('outputState').dataset.state=r?.review.status||'unknown';
 for(const [id,value] of [['reference',r?.reference_price],['prediction',r?.predicted_price],['actual',r?.outcome?.actual_price]])set(id,price(value));
 set('issued','Issued '+utc(r?.reference_at_utc));set('due','Target '+utc(r?.due_at_utc));set('measured',r?.outcome?'Measured '+utc(r.outcome.measured_at_utc):r&&age(r.due_at_utc)<1?'Target not yet reached':'Awaiting matching target candle');
 const reasons={computed_with_pair_model:"Computed from this pair’s closed candles using its selected model. This projection is awaiting measurement.",computed_with_peer_model:"Computed from this venue’s closed candles using a model supported by other pairs. Local performance is still unverified.",computed_from_current_closed_candles:'Computed now from '+(r?.venue||'selected venue')+' closed candles. This projection has not yet been measured. Historical worker validation applies only to its saved MEXC models.',outperformed_no_change_baseline:'The forecast had lower squared price error than the unchanged-price baseline.',did_not_outperform_no_change_baseline:'The forecast did not beat the unchanged-price baseline.',integrity_or_chronology_failure:'The record failed integrity or chronology checks.',awaiting_verified_target_candle:'The worker is waiting for a verified target candle.'};
 set('targetRate',targetRate(r));
 const newsEffect=r?.news_effect;const reviewText=reasons[r?.review.reason]||'No saved automatic review for this record.';set('outputReason',reviewText+(newsEffect?.used_in_directional_forecast?' Validated news adjustment applied '+(Number(newsEffect.applied_log_return_adjustment)*100).toFixed(3)+'% in log return.':newsEffect?' News was recorded as an input. Its directional effect was not enabled at issue.':''));set('model',r?.model_version||'Unavailable');
 set('formula',r?.inputs.available?(r.calculation.formula||'Reference × exp(mean of the last '+r.inputs.lookback+' saved log returns)') :'Original calculation inputs are unavailable.');
 set('recompute',r?.calculation.matches_recorded===true?(r.recorded===false?'Recomputed from current source candles · matches projection':'Recomputed from saved inputs · matches recorded prediction'):r?.calculation.matches_recorded===false?'Calculation mismatch · investigate':'Cannot independently reproduce this historical record');
 const performance=r?.venue==='MEXC'?engine?.target_rates?.[r.frame]?.[r.model_version]:null;
 set('pairPerformance',performance?.direction_accuracy!=null?
  'Direction '+(100*performance.direction_accuracy).toFixed(1)+'% · mean price error '+performance.mean_price_error_pct.toFixed(2)+'% · '+performance.samples+' audited results for this model'+(performance.skill_vs_flat!=null?' · model skill vs. unchanged price '+(performance.skill_vs_flat*100).toFixed(1)+'%':''):'');
 const saved=engine?.latest?.[r?.frame||frame];
 const report=engine?.learning?.adaptation?.[r?.frame||frame];
 set('forecastDiagnosis',report?.error_hypothesis?
  'Model review: '+report.error_hypothesis.replaceAll('_',' ')+(report.status?' · '+report.status.replaceAll('_',' '):''):'');
 set('lastPairForecast',saved?'Latest archived reference '+worldTime(saved.reference_at_utc)+' Baghdad':'');
 const skill=v.observed_skill;set('skill',skill==null?'Insufficient evidence':(skill>=0?'+':'')+(skill*100).toFixed(2)+'%');
 set('quality',(v.observed_samples??0)+' verified samples · '+(v.status||'unverified').replaceAll('_',' ')+'. Positive skill means lower error than unchanged price. This is separate from the selected record’s review.');
 renderInspector();renderChart();
}
function savedAt(e){return e?.collection?.last_batch_at_utc||e?.archive_updated_at_utc}
function archiveFresh(e){return age(savedAt(e))<600}
function renderEngine(){
 const e=engine;if(!e)return;
 set('recordCount',number(e.coverage.pair_records));set('settledCount',number(e.coverage.settled));set('recordTime',number(e.coverage.archive_records)+' records across '+number(e.coverage.universe)+' discovered pairs');
 const c=e.coverage.decisions;set('decisions',number(c.accepted)+' accepted · '+number(c.rejected)+' rejected · '+number(c.pending)+' pending'+(c.unmeasurable?' · '+number(c.unmeasurable)+' unmeasurable':'')+(e.coverage.invalid_outcomes?' · '+number(e.coverage.invalid_outcomes)+' excluded by audit':''));
 const fresh=archiveFresh(e),starting=!e.worker.last_success_utc&&e.worker.running;
 set('workerState',engineFailed?'Connection interrupted':!fresh?'Evidence delayed':
  starting?'Processing after restart':e.worker.running?'Processing':'Between cycles');
 set('workerTime',(e.storage==='postgres'?'PostgreSQL':'Temporary storage')+' · last saved '+utc(savedAt(e)));
 notify(engineFailed?'Worker refresh failed. Saved evidence remains visible with its original timestamp.':fresh?'Archive available for '+pair+'.':'Worker evidence is delayed. Inspect the last saved record and its timestamps.',''+(fresh?'ok':'error'));
 set('historySummary',e.coverage.settled+' verified outcomes · latest 16 shown');$('history').replaceChildren();
 for(const r of [...e.recent_outcomes].reverse()){
  const tr=document.createElement('tr');tr.append(element('td',pair+' / '+r.frame),element('td',utc(r.reference_at_utc)),element('td',price(r.predicted_price)),element('td',price(r.outcome?.actual_price)));
  const decision=element('td',r.review.status);decision.dataset.state=r.review.status;tr.append(decision);
  const td=document.createElement('td'),button=element('button','Open record');button.type='button';button.addEventListener('click',()=>{selected=r;frame=r.frame;$('frame').value=frame;stage='compute';if(previewSpine)$('forecastPanel').open=true;if(market?.venue!=='MEXC'){pending.get('market')?.abort();pending.delete('market');pending.get('quote')?.abort();pending.delete('quote');market=null;lastQuote=null;$('venue').value='MEXC';preferredVenue='MEXC';set('quote','—');set('quoteTime','Loading MEXC candles for the saved record…');loadMarket()}renderOutput();$('marketWorkspace').scrollIntoView({block:'start'})});td.append(button);tr.append(td);
  bindSceneRow(tr,tr.cells[0],r.id,['forecast','verify'],colors.green,
   r.frame+' · forecast '+price(r.predicted_price)+' · actual '+price(r.outcome?.actual_price)+' USDT',
   r.outcome?.measured_at_utc||r.due_at_utc,['history'],button);
  $('history').append(tr);
 }
 if(!e.recent_outcomes.length){const tr=document.createElement('tr'),td=element('td','No verified outcomes for this market yet.');td.colSpan=6;tr.append(td);$('history').append(tr)}
 highlightLinkedRow();
 $('contract').replaceChildren();for(const [title,key] of [['Used in this model','used'],['Observed as context','observed_only'],['Not implemented in this engine','not_implemented']]){const ul=document.createElement('ul');for(const text of e.input_contract[key])ul.append(element('li',text));$('contract').append(element('h3',title),ul)}
 renderOutput();set('lastRefresh','Worker fetched '+utc(e.generated_utc));
}
async function loadEngine(){if(pending.has('engine')||document.hidden)return;const version=epoch;
 try{const d=await request('/api/engine-state?symbol='+encodeURIComponent(pair),'engine');if(version!==epoch)return;if(d.symbol!==pair||d.source!=='worker_recorded_computation')throw Error('Invalid worker evidence');const previous=engine;engine=d;engineFailed=false;observeArchive(previous,d);if(selected){selected=d.recent_outcomes.find(r=>r.id===selected.id)||selected}renderEngine()}
 catch(e){if(version!==epoch)return;engineFailed=true;if(engine)renderEngine();else{notify('Saved worker history unavailable · '+e.message+'. Current venue projections load independently.','loading');set('workerState','Unavailable');renderInspector()}}
}
let forecastArrowPoints=[],forecastInterval=null;
function attachForecastArrow(){
 const renderer={draw(target){
  if(forecastArrowPoints.length!==2)return;
  const [start,end]=forecastArrowPoints.map(point=>({
   x:chart.timeScale().timeToCoordinate(point.time),y:predicted.priceToCoordinate(point.value)
  }));
  if([start.x,start.y,end.x,end.y].some(value=>value===null))return;
  target.useMediaCoordinateSpace(({context:ctx,mediaSize})=>{
   const {width,height}=mediaSize;
   if(previewSpine&&!selected&&start.x>=0&&start.x<width&&end.x>start.x){
    ctx.save();
    const boundary=Math.min(end.x,width);
    ctx.fillStyle='rgba(255,190,111,.07)';ctx.fillRect(start.x,0,boundary-start.x,height);
    ctx.strokeStyle='#bb8a53';ctx.setLineDash([4,5]);ctx.beginPath();ctx.moveTo(start.x,0);ctx.lineTo(start.x,height);ctx.stroke();
    ctx.restore();
   }
   if(forecastInterval&&end.x>=0&&end.x<=width){
    const top=predicted.priceToCoordinate(forecastInterval.upper),bottom=predicted.priceToCoordinate(forecastInterval.lower);
    if(top!==null&&bottom!==null){
     ctx.save();ctx.fillStyle='rgba(108,188,231,.24)';ctx.fillRect(end.x-9,top,18,Math.max(2,bottom-top));
     ctx.strokeStyle='#80c9ef';ctx.lineWidth=1.5;ctx.beginPath();ctx.moveTo(end.x,top);ctx.lineTo(end.x,bottom);
     for(const y of [top,bottom]){ctx.moveTo(end.x-10,y);ctx.lineTo(end.x+10,y)}ctx.stroke();ctx.restore();
    }
   }
   if(end.x<0||end.x>width||end.y<0||end.y>height)return;
   const angle=Math.atan2(end.y-start.y,end.x-start.x),size=13;
   const direction=Math.sign(forecastArrowPoints[1].value-forecastArrowPoints[0].value);
   const caption=(direction>0?'↑ ':direction<0?'↓ ':'→ ')+'Target '+price(forecastArrowPoints[1].value);
   ctx.save();ctx.lineCap='round';
   ctx.strokeStyle=previewSpine?'#ffb873':'#ffd185';ctx.fillStyle=ctx.strokeStyle;ctx.lineWidth=3;
   ctx.beginPath();ctx.moveTo(start.x,start.y);ctx.lineTo(end.x,end.y);ctx.stroke();
   ctx.beginPath();ctx.moveTo(end.x,end.y);
   for(const offset of [-.48,.48])ctx.lineTo(end.x-size*Math.cos(angle+offset),end.y-size*Math.sin(angle+offset));
   ctx.closePath();ctx.fill();
   ctx.font='bold 13px system-ui';
   const w=ctx.measureText(caption).width+16;
   const x=Math.max(2,Math.min(width-w-2,end.x-w/2));
   const y=Math.max(2,Math.min(height-26,end.y+(end.y<31?10:-31)));
   ctx.fillStyle='#241c12';ctx.fillRect(x,y,w,24);
   ctx.strokeStyle='#ffd185';ctx.lineWidth=1;ctx.strokeRect(x,y,w,24);
   ctx.fillStyle='#fff0ce';ctx.textBaseline='middle';ctx.fillText(caption,x+8,y+12);
   ctx.restore();
  });
 }};
 predicted.attachPrimitive({
  paneViews:()=>[{zOrder:()=> 'top',renderer:()=>renderer}],
  autoscaleInfo:(first,last)=>{
   const time=forecastArrowPoints[1]?.time,index=time==null?null:chart.timeScale().timeToIndex(time);
   return forecastInterval&&index!=null&&index>=first&&index<=last?
    {priceRange:{minValue:forecastInterval.lower,maxValue:forecastInterval.upper}}:null;
  }
 });
}
function initChart(){if(chart||!window.LightweightCharts)return;const L=window.LightweightCharts;
 const palette=previewSpine?{background:'#15181e',text:'#bcc6d4',grid:'#252b34',border:'#394352',up:'#63d6b2',down:'#f08286'}:
  {background:'#101c26',text:'#9ab2c4',grid:'#20313d',border:'#34505f',up:'#67c9c7',down:'#d28294'};
 chart=L.createChart($('priceChart'),{autoSize:true,layout:{background:{type:'solid',color:palette.background},textColor:palette.text,attributionLogo:false},grid:{vertLines:{color:palette.grid},horzLines:{color:palette.grid}},timeScale:{timeVisible:true},rightPriceScale:{borderColor:palette.border},handleScale:{pinch:true,mouseWheel:true},handleScroll:{pressedMouseMove:true,horzTouchDrag:true}});
 series=chart.addSeries(L.CandlestickSeries,{upColor:palette.up,downColor:palette.down,wickUpColor:palette.up,wickDownColor:palette.down,borderVisible:false,priceFormat:{type:'price',precision:8,minMove:.00000001}});
 predicted=chart.addSeries(L.LineSeries,{color:'#edbb74',lineVisible:false,priceLineVisible:false,lastValueVisible:false,priceFormat:{type:'price',precision:8,minMove:.00000001}});attachForecastArrow();actualLine=chart.addSeries(L.LineSeries,{color:'#8addb0',lineWidth:2,pointMarkersVisible:true,priceLineVisible:false,lastValueVisible:false});
}
let chartView='';function renderChart(){initChart();const rows=market?.candles?.[frame]||[];const bars=rows.filter(c=>c.t<=Date.now()).map(c=>({time:Math.floor(c.t/1000),open:c.o,high:c.h,low:c.l,close:c.c}));
 if(!chart){set('chartStatus','Chart library unavailable. Recorded prices remain in the evidence panel.');return}
 series.setData(bars);const r=activeRecord(),ref=Date.parse(r?.reference_at_utc)/1000,due=Date.parse(r?.due_at_utc)/1000;
 const points=r&&Number.isFinite(ref)&&Number.isFinite(due)&&due>ref?[{time:ref,value:r.reference_price},{time:due,value:r.predicted_price}]:[];forecastArrowPoints=points;
 const interval=r?.historical_range;
 const coverage=r?.venue==='MEXC'?engine?.target_rates?.[r.frame]?.[r.model_version]?.interval_coverage:null;
 forecastInterval=points.length&&r.calculation?.matches_recorded===true&&interval?.samples>=30&&
  Number.isFinite(interval.lower)&&Number.isFinite(interval.upper)&&interval.lower>0&&interval.upper>=interval.lower?interval:null;
 predicted.setData(points);actualLine.setData(points.length&&r?.outcome?[{time:ref,value:r.reference_price},{time:due,value:r.outcome.actual_price}]:[]);
 const key=pair+'|'+frame+'|'+(r?.id||'none')+'|'+String(!!bars.length);if(chartView!==key){const range=Model.chartRange(bars,r,frame,!!selected);if(range){chart.timeScale().setVisibleRange(range);chartView=key}}
 set('chartTitle',pair.replace('USDT',' / USDT')+' · '+(market?.venue||r?.venue||'—')+' · '+frame);
 set('chartStatus',bars.length?'Candles: '+market.source+' · fetched '+utc(market.retrieved_at_utc)+'. Last candle may be forming; forecasts use closed candles only. '+(r?'Forecast '+(r.venue||'MEXC')+' · issued '+utc(r.reference_at_utc)+' · target '+utc(r.due_at_utc):'No upcoming forecast from fresh candles.')+(forecastInterval?' Blue range: '+price(forecastInterval.lower)+' – '+price(forecastInterval.upper)+' USDT · historical 10th–90th percentiles from '+forecastInterval.samples+' earlier outcomes. '+(coverage?.rate==null?'Coverage: insufficient later outcomes ('+(coverage?.samples||0)+'/30).':'Observed coverage: '+(100*coverage.rate).toFixed(1)+'% ('+coverage.hits+'/'+coverage.samples+' later outcomes).'):'')+(selected&&bars[0].time>due?' Historical result predates the candle window.':''):'Current candles unavailable. '+(r?'The saved reference and target are drawn.':'No forecast can be plotted until data arrives.'));
}
let quoteStream=null,streamSymbol=null;
function syncQuoteStream(){
 const symbol=!document.hidden&&market?.venue==='MEXC'&&typeof window.WebSocket==='function'&&window.StampMarket?.Stream?pair:null;
 if(symbol===streamSymbol)return;
 quoteStream?.stop();
 quoteStream=null;streamSymbol=symbol;
 if(!symbol)return;
 const stream=new window.StampMarket.Stream({symbol,onData(update){
  const q=update.quote;
  if(quoteStream!==stream||pair!==symbol||update.kind!=='trade'||q?.symbol!==symbol)return;
  applyQuote(q.price,'MEXC',q.retrieved_at_utc,q.provider_at_utc,'WebSocket');
 }});
 quoteStream=stream;stream.start();
}
function applyQuote(value,venue,fetched,provider,transport='REST'){
 if(!(Number(value)>0)||venue!==market?.venue)return;
 const providerMs=Date.parse(provider),fetchedMs=Date.parse(fetched);
 if(!Number.isFinite(fetchedMs)||fetchedMs>Date.now()+5000||providerMs>Date.now()+5000)return;
 if(transport==='REST'&&lastQuote?.transport==='WebSocket'&&Date.now()-lastQuote.fetchedMs<8000)return;
 if(lastQuote?.venue===venue&&Number.isFinite(providerMs)&&Number.isFinite(lastQuote.providerMs)&&providerMs<lastQuote.providerMs)return;
 if(lastQuote?.venue===venue&&fetchedMs<lastQuote.fetchedMs)return;
 const isNewExecution=Number.isFinite(providerMs)&&providerMs<=Date.now()+5000&&Date.now()-providerMs<60000&&lastQuote?.venue===venue&&providerMs>lastQuote.providerMs;
 lastQuote={value:Number(value),venue,providerMs,fetchedMs,transport};
 if(isNewExecution)signal(['quote','collect'],colors.cyan,venue+' reported a newer quote',new Date(providerMs).toISOString());set('quote',price(value));paintQuote();
 const tail=market.candles?.[frame]?.at(-1);if(tail&&providerMs>=tail.t&&providerMs<tail.t+MS[frame]&&tail.t+MS[frame]>Date.now()){tail.c=Number(value);tail.h=Math.max(tail.h,tail.c);tail.l=Math.min(tail.l,tail.c);series?.update({time:Math.floor(tail.t/1000),open:tail.o,high:tail.h,low:tail.l,close:tail.c})}
}
function paintQuote(){renderTradePlan();if(!lastQuote)return;const stale=Date.now()-lastQuote.fetchedMs>20000;const timed=Number.isFinite(lastQuote.providerMs);const oldProvider=timed&&Date.now()-lastQuote.providerMs>60000;
 const verifiedCurrent=timed&&!stale&&!oldProvider;
 $('quote').dataset.state=verifiedCurrent?'current':'stale';set('quoteTime',lastQuote.venue+' Spot · '+lastQuote.transport+' · '+(stale||oldProvider?'DELAYED · ':!timed?'UNVERIFIED · ':'')+(timed?'exchange '+utc(new Date(lastQuote.providerMs).toISOString()):'exchange time unavailable')+' · fetched '+utc(new Date(lastQuote.fetchedMs).toISOString()));$('quoteTime').dataset.state=verifiedCurrent?'ok':'error';}
async function loadMarket(){if(pending.has('market')||document.hidden)return;const version=epoch,venue=preferredVenue;
 const path='/api/assets/snapshot?symbol='+encodeURIComponent(pair);
 if(!market)marketFeedback('Loading '+pair+' price and candles…','loading');
 try{
 let d,fallbackRequested=false;
 try{d=await request(path+(venue?'&venue='+encodeURIComponent(venue):''),'market',30000)}
 catch(e){
  if(version!==epoch)return;
  // Only automatically switch markets with established cross-venue asset identity.
  if(!venue||selected||!['BTCUSDT','ETHUSDT','SOLUSDT'].includes(pair)||!(e.status>=500||e.status===429))throw e;
  marketFeedback(venue+' unavailable. Checking other venues for '+pair+'…','loading');
  fallbackRequested=true;
  d=await request(path,'market',30000);
 }
 if(version!==epoch)return;
 if(d.symbol!==pair||!d.venue||venue&&!fallbackRequested&&d.venue!==venue)throw Error('Mismatched market source');
 const previousMarket=market;
 if(previousMarket&&previousMarket.venue!==d.venue){
  pending.get('quote')?.abort();pending.delete('quote');
  pending.get('spine-book')?.abort();pending.delete('spine-book');
  lastQuote=null;bookEvidence=null;set('quote','—');
 }
 market=d;$('venue').value=venue;
 const bars=d.candles?.[frame]||[];
 if(previewSpine){
  const closed=rows=>rows?.findLast(bar=>bar.t+MS[frame]<=Date.now());
  const current=closed(bars),prior=closed(previousMarket?.candles?.[frame]);
  if(current&&(!prior||current.t>prior.t||previousMarket.venue!==d.venue))
   signal(['candles','collect'],colors.cyan,d.venue+' · '+frame+' closed candle received',new Date(current.t+MS[frame]).toISOString());
 }
 const fallback=venue&&venue!==d.venue?venue+' unavailable. Showing '+d.venue+' for '+pair+'. ':'';
 const selection=!venue&&d.venue_selection?'Auto-selected '+d.venue+' by candle freshness, quote freshness and volume. ':'';
 const identity=d.venue_identity==='symbol_match_only'?'Listing matched by ticker. ':'';
 marketFeedback(fallback+selection+identity+(bars.length?'':d.venue+' returned a price but no candles for '+frame+'.'),bars.length?'ready':'error');
 syncQuoteStream();drawPairMood();loadSpineBook();paintSpineTape();
 for(const horizon of Object.keys(MS)){
  const current=Model.active(engine,d,horizon);
  const prior=previousMarket?.research_forecasts?.[horizon];
  if(current?.recorded===false&&current.calculation?.matches_recorded===true&&Date.parse(current.reference_at_utc)>Date.parse(prior?.reference_at_utc||'1970-01-01'))
   signal(['candles','collect','compute','forecast',horizon],colors.amber,d.venue+' projection · '+horizon+' · '+price(current.predicted_price)+' USDT',current.reference_at_utc);
 }
 const currentQuote=lastQuote;if(currentQuote?.venue===d.venue&&currentQuote.transport==='WebSocket'&&Date.now()-currentQuote.fetchedMs<8000)applyQuote(currentQuote.value,d.venue,new Date(currentQuote.fetchedMs).toISOString(),new Date(currentQuote.providerMs).toISOString(),'WebSocket');
 const close=d.ticker?.closeTime;applyQuote(d.ticker?.lastPrice,d.venue,d.retrieved_at_utc,close?new Date(Number(close)).toISOString():null);renderOutput();
 }catch(e){
  if(version!==epoch)return;
  const source=venue||'Connected venues';
  const reason=e.name==='AbortError'?'request timed out':e.message;
  set('quoteTime',source+' · '+reason);$('quoteTime').dataset.state='error';
  if(!market){set('quote','—');renderOutput()}
  const recovery=market?'Showing the last received chart.':pair==='STAMPUSDT'?
   'The historical MEXC listing is verified. No current CEX feed is confirmed. Check the Solana contract in DEX Markets.':
   'Retry or choose Find available venue in Market settings.';
  marketFeedback(source+' could not refresh '+pair+'. '+recovery,'error');
 }
}
async function loadQuote(){if(!market||pending.has('quote')||document.hidden)return;const version=epoch,venue=market.venue;
 try{const d=await request('/api/assets/quote?symbol='+encodeURIComponent(pair)+'&venue='+encodeURIComponent(venue),'quote',13000);if(version!==epoch)return;if(d.symbol!==pair||d.venue!==venue||d.venue!==market?.venue)return;applyQuote(d.price,d.venue,d.retrieved_at_utc,d.provider_at_utc)}
 catch{paintQuote()}}
function renderCurrencyList(){
 const previous=$('pairSelect').value,rows=Model.currencyList(catalog,$('pair').value);
 const typed=$('pair').value.toUpperCase().replace(/\//g,'').trim();if(!rows.length&&/^[A-Z0-9]{1,22}USDT$/.test(typed))rows.push(typed);$('pairSelect').replaceChildren();
 if(!rows.length){const o=element('option','No matching currencies');o.value='';$('pairSelect').append(o);return}
 for(const symbol of rows){const venues=catalog.venues?.[symbol]||[];const label=symbol==='STAMPUSDT'?'STAMP / ZEC · PumpSwap':symbol.replace('USDT',' / USDT')+(venues.length?' · '+venues.join(', '):' · listing unverified');const o=element('option',label);o.value=symbol;$('pairSelect').append(o)}
 const exact=typed.endsWith('USDT')?typed:typed+'USDT';if(typed&&rows.includes(exact))$('pairSelect').value=exact;else if(rows.includes(previous))$('pairSelect').value=previous;else if(rows.includes(pair))$('pairSelect').value=pair;
 set('catalogStatus',rows.length+' matching markets · '+Model.currencyList(catalog).length+' exchange / watched USDT symbols'+(catalog.retrieved_at_utc?' · fetched '+utc(catalog.retrieved_at_utc):' · starter list; refreshing exchange catalogs'));
}
async function loadCatalog(){if(pending.has('universe'))return;set('catalogStatus','Loading connected exchange listings…');$('retryCatalog').hidden=true;
 try{const d=await request('/api/assets/universe','universe',25000);if(!Model.currencyList(d).length)throw Error('Empty exchange catalog');d.pairs=[...new Set([...d.pairs,...catalog.pairs.filter(p=>['BTCUSDT','ETHUSDT','SOLUSDT','STAMPUSDT','ZECUSDT',pair].includes(p))])];catalog=d;renderCurrencyList()}
 catch(e){set('catalogStatus','Exchange list unavailable · '+e.message+'. Starter markets remain selectable.');$('retryCatalog').hidden=false}}
let worldExchange, worldEpoch=0, worldSessions=[];
let worldCalendarAt=0, rankingRefreshAfter=0;
const FAVORITES_KEY='stamp_favorite_pairs';
let favorites=[];
function readFavorites(){
 try{
  const saved=JSON.parse(localStorage.getItem(FAVORITES_KEY)||'[]');
  favorites=Model.currencyList({pairs:Array.isArray(saved)?saved:[]});
 }catch{favorites=[]}
}
function renderFavorites(){
 const menu=$('favoriteSelect'),button=$('assetFavorite'),saved=favorites.includes(pair);
 const placeholder=element('option',favorites.length?'Choose a favorite':'No saved favorites');
 placeholder.value='';
 menu.replaceChildren(placeholder,...favorites.map(symbol=>{
  const option=element('option',symbol.replace(/USDT$/,' / USDT'));option.value=symbol;return option;
 }));
 menu.value=saved?pair:'';
 menu.disabled=!favorites.length;
 button.textContent=saved?'★ Saved':'☆ Save';
 button.setAttribute('aria-pressed',String(saved));
 button.setAttribute('aria-label',(saved?'Remove ':'Save ')+pair+(saved?' from favorites':' to favorites'));
}
$('favoriteSelect').addEventListener('change',event=>{
 const symbol=event.target.value;
 if(!symbol)return;
 if(!catalog.pairs.includes(symbol))catalog.pairs.push(symbol);
 $('pair').value='';renderCurrencyList();$('pairSelect').value=symbol;
 if(symbol!==pair)choosePair();
});
$('assetFavorite').addEventListener('click',()=>{
 const next=favorites.includes(pair)?favorites.filter(symbol=>symbol!==pair):[...favorites,pair];
 try{localStorage.setItem(FAVORITES_KEY,JSON.stringify(next));favorites=next;renderFavorites()}
 catch{notify('Favorites could not be saved on this device.','error')}
});
window.addEventListener('storage',event=>{
 if(event.key===FAVORITES_KEY||event.key===null){readFavorites();renderFavorites()}
});
const seenSessionWindows=new Map();
function selectWorld(code){
 if(worldExchange===code||!worldSessions.some(session=>session.exchange===code))return;
 worldExchange=code;worldEpoch++;rankingRefreshAfter=0;
 pending.get('world-ranking')?.abort();pending.delete('world-ranking');
 $('flow').replaceChildren();set('flowTime','Loading session rankings…');
 renderSessionButtons(worldSessions);loadSessionRanking();draw();
}
const worldClock=new Intl.DateTimeFormat('en-GB',{timeZone:'Asia/Baghdad',dateStyle:'medium',timeStyle:'short'});
function worldTime(value){const stamp=typeof value==='number'?value:Date.parse(value);return Number.isFinite(stamp)?worldClock.format(stamp):'—'}
function renderSessionButtons(sessions){
 const group=$('sessions');
 const buttons=new Map([...group.querySelectorAll('button')].map(button=>[button.dataset.exchange,button]));
 for(const session of sessions){
  let button=buttons.get(session.exchange);
  if(!button){
   if(!buttons.size)group.replaceChildren();
   button=element('button','');button.type='button';button.dataset.exchange=session.exchange;
   button.addEventListener('click',()=>selectWorld(session.exchange));
   group.append(button);buttons.set(session.exchange,button);
  }
  button.replaceChildren(element('strong',session.name),element('span',session.status.toUpperCase()));
  const timer=element('span','');
  timer.className='session-countdown';
  button.append(timer);
  button.dataset.state=session.status;
  button.setAttribute('aria-pressed',String(session.exchange===worldExchange));
 }
 updateSessionCountdowns();
}
let retryWorldAfter=0;
function updateSessionCountdowns(){
 if(document.hidden)return;
 const now=Date.now();
 const buttons=$('sessions').querySelectorAll('button');
 let boundaryReached=false;
 for(const [index,session] of worldSessions.entries()){
  const timer=buttons[index]?.querySelector('.session-countdown');
  if(!timer)continue;
  const boundary=Date.parse(session.next_change_utc);
  if(!Number.isFinite(boundary)){timer.textContent='Schedule unavailable';continue}
  if(now>=boundary){
   timer.textContent='Checking session…';
   boundaryReached=true;
   continue;
  }
  const closing=Date.parse(session.close_utc);
  const deadline=session.status==='open'&&Number.isFinite(closing)?closing:boundary;
  const seconds=Math.max(0,Math.ceil((deadline-now)/1000));
  const clock=[Math.floor(seconds/3600)%24,Math.floor(seconds/60)%60,seconds%60]
   .map(unit=>String(unit).padStart(2,'0')).join(':');
  const days=Math.floor(seconds/86400);
  const label={open:'Closes in',break:'Resumes in',closed:'Opens in'}[session.status];
  timer.textContent=label+' '+(days?days+'d ':'')+clock;
 }
 if(boundaryReached&&now>=retryWorldAfter){
  retryWorldAfter=now+5000;
  rankingRefreshAfter=0;
  loadWorld();
 }
}
async function loadSessionRanking(){
 if(!worldExchange||pending.has('world-ranking')||document.hidden||Date.now()<rankingRefreshAfter)return;
 const version=worldEpoch;
 try{
  const result=await request('/api/world-rankings?exchange='+encodeURIComponent(worldExchange),'world-ranking',24000);
  if(version!==worldEpoch)return;
  if(result.status==='ok'){
   const nextChange=Date.parse(result.next_change_utc);
   const nextMinute=Math.floor(Date.now()/60000)*60000+60000;
   rankingRefreshAfter=result.session_status==='open'?nextMinute:nextChange;
   if(!Number.isFinite(rankingRefreshAfter))rankingRefreshAfter=Date.now()+60000;
  }
  const previousWindow=seenSessionWindows.get(result.exchange);
  if(result.status==='ok'&&result.window_end_utc){
   seenSessionWindows.set(result.exchange,result.window_end_utc);
   if(!previousWindow||Date.parse(result.window_end_utc)>Date.parse(previousWindow))
    signal(previewSpine?['sessions','ranking']:[result.exchange,'source'],colors.cyan,
     result.name+' · '+result.pairs.length+' ranked pairs',result.window_end_utc);
  }
  const mode={open:'Last 5 completed minutes of the open session',break:'Session so far · recess',closed:'Last completed session'}[result.session_status]||'Session status unknown';
  const rows=result.pairs.map((pair,index)=>{
   const row=element('tr','');
   const values=[index+1,pair.symbol.replace(/USDT$/,' / USDT'),...['last_price','buy_quantity','buy_price','buy_usdt','sell_quantity','sell_price','sell_usdt','volume_usdt','trades','change_pct'].map(key=>{
    const value=pair[key];
    if(value==null||!Number.isFinite(value))return '—';
    if(key==='change_pct')return (value>0?'+':'')+value.toFixed(2)+'%';
    if(key.endsWith('price'))return value.toLocaleString('en-US',{maximumSignificantDigits:9});
    return value.toLocaleString('en-US',{maximumFractionDigits:key.endsWith('quantity')?6:2});
   })];
   row.append(...values.map((value,column)=>{const cell=element(column===1?'th':'td',String(value));if(column===1)cell.scope='row';return cell}));
   bindSceneRow(row,row.cells[1],result.exchange+':'+pair.symbol,['sessions','ranking'],colors.cyan,
    result.name+' · '+pair.symbol+' · rank '+(index+1),result.window_end_utc,['flow']);
   return row;
  });
  $('flow').replaceChildren(...rows);highlightLinkedRow();
  const coverage=result.covered_count==null?'': ' · '+result.covered_count+'/'+result.candidate_count+' pairs checked';
  const window=result.window_end_utc?' · '+worldTime(result.window_start_utc)+' → '+worldTime(result.window_end_utc)+' Baghdad':'';
  set('flowTime',result.name+' · '+mode+window+coverage+(result.status==='partial'?' · Partial data':'')+(rows.length?'':' · No ranking available yet'));
 }catch(error){
  if(version===worldEpoch)set('flowTime','Ranking update unavailable. '+($('flow').children.length?'Showing prior results.':'Waiting for source data.'));
 }
}
async function loadWorld(){
 if(pending.has('world')||document.hidden)return;
 const boundary=worldSessions.some(session=>Date.parse(session.next_change_utc)<=Date.now());
 if(worldSessions.length&&!boundary&&Date.now()-worldCalendarAt<60000){await loadSessionRanking();return}
 try{
  const data=await request('/api/world-rankings','world',8000);
  if(!worldExchange)worldExchange=(data.sessions.find(session=>session.status==='open')||data.sessions[0])?.exchange;
  worldCalendarAt=Date.now();worldSessions=data.sessions;sessionStates=new Map(worldSessions.map(session=>[session.exchange,session]));
  renderSessionButtons(worldSessions);draw();
 }catch(error){
  if(!worldExchange)set('flowTime','Session calendars unavailable.');
 }
 await loadSessionRanking();
}
function drawMood(id,value,label,tone){
 const meter=$(id+'Meter');
 set(id+'Score',value==null?'—':value+' / 100');
 set(id+'Label',label);
 $(id).dataset.tone=tone||'neutral';
 meter.hidden=value==null;
 if(value!=null)meter.value=value;
}
let marketMoodAt='',pairMoodAt='';
const moodTone=label=>label.includes('Fear')?'negative':label.includes('Greed')?'positive':'neutral';
async function loadMarketMood(){
 if(document.hidden||pending.has('market-mood'))return;
 try{
  const data=await request('/api/market/fear-greed','market-mood',8000);
  const stamp=Date.parse(data.observed_at_utc);
  if(!Number.isInteger(data.value)||data.value<0||data.value>100||!Number.isFinite(stamp))throw Error('Invalid index');
  const stale=Date.now()-stamp>36*3600000;
  drawMood('marketMood',data.value,data.classification+(stale?' · delayed':''),stale?'neutral':moodTone(data.classification));
  set('marketMoodTime',worldTime(data.observed_at_utc)+' Baghdad');
  if(previewSpine&&stamp>Number(marketMoodAt||0)&&!stale){
   marketMoodAt=stamp;
   signal(['mood','moodContext'],colors.violet,'Market sentiment received · '+data.value+'/100',data.observed_at_utc,false,{in:'marketMood'});
  }
 }catch{
  if($('marketMoodMeter').hidden)drawMood('marketMood',null,'Daily index unavailable');
  else set('marketMoodLabel','Last reading · refresh unavailable');
 }
}
function drawPairMood(){
 const mood=Model.pairMood(market?.candles?.['1d']);
 set('pairMoodTitle',pair.replace(/USDT$/,' / USDT')+' Fear & Greed');
 if(!mood){
  drawMood('pairMood',null,market?'Insufficient recent daily candles':'Waiting for daily candles…');
  set('pairMoodTime','Technical estimate · 14-day RSI and 7-day momentum');
  return;
 }
 const value=mood.value;
 const label=value<25?'Extreme Fear':value<45?'Fear':value<=55?'Neutral':value<=75?'Greed':'Extreme Greed';
 drawMood('pairMood',value,label,moodTone(label));
 set('pairMoodTime','Technical estimate · '+market.venue+' · daily close '+worldTime(mood.closedAt)+' Baghdad');
 if(previewSpine&&pairMoodAt!==pair+market.venue+mood.closedAt){
  pairMoodAt=pair+market.venue+mood.closedAt;
  signal(['candles','mood'],colors.violet,'Pair sentiment calculated · '+value+'/100',new Date(mood.closedAt).toISOString());
 }
}
let newsSnapshot=null;
const newsTime=new Intl.DateTimeFormat('en-GB',{timeZone:'Asia/Baghdad',dateStyle:'medium',timeStyle:'short'});
function drawNews(){
 const data=newsSnapshot;
 if(!data){set('newsModelStatus','News data are not available yet.');return}
 const model=data.models?.[frame]||{},signal=data.pair_signal||{};
 const improvement=model.holdout_improvement;
 const pct=value=>value==null?'—':(value>=0?'+':'')+(value*100).toFixed(1)+'%';
 set('newsStatus',(data.status||'unavailable').toUpperCase()+' · '+(data.checked_at_utc?newsTime.format(Date.parse(data.checked_at_utc))+' Baghdad':'timestamp unavailable')+' · '+(data.sources||[]).map(source=>source.name.replace('GDELT · ','')+' '+source.status).join(' / ')+' · '+(signal.corroborated_stories||0)+' matched reports');
 set('newsModelStatus',(signal.status==='news_source_stale'?'News source stale · no current news signal used · ':'Pair headline signal '+pct(signal.signal)+' · '+number(signal.corroborated_stories)+' independently reported stories · ')+(model.used_in_directional_forecast?'Directional news adjustment active for '+frame+' · '+model.walk_forward_samples+' walk-forward outcomes · holdout error change '+pct(improvement)+' · '+number(model.independent_pairs)+' pairs · '+number(model.independent_days)+' days':'News effect collecting prospective evidence for '+frame+' · '+number(model.training_samples)+' paired outcomes · '+number(model.walk_forward_samples)+' walk-forward outcomes · error change '+pct(improvement)));
 const list=$('newsStories'),stories=data.stories||[];
 const expanded=new Set([...list.querySelectorAll('details[open]')].map(story=>story.dataset.story));
 set('newsToggleLabel','Tracked headlines · '+stories.length);
 list.replaceChildren();
 for(const story of stories){
  const article=element('details','','news-story');
  article.dataset.story=story.id;
  article.open=expanded.has(story.id);
  const score=Number(story.sentiment);
  const tone=score>0?'positive':score<0?'negative':'neutral';
  const impact=element('span',score>0?'↑ Positive':score<0?'↓ Negative':'— Neutral','polarity');
  impact.dataset.tone=tone;
  const heading=element('summary','');
  heading.append(element('span',story.title),impact);
  const link=element('a','Read source','news-source');
  if(/^https?:\/\//i.test(story.url)){link.href=story.url;link.target='_blank';link.rel='noopener noreferrer'}
  const timeLabel=story.timestamp_type==='published_at_source'?'Published':'Seen by GDELT';
  const metadata=element('p',(story.domains||[]).join(' · ')+' · '+timeLabel+': '+(story.seen_at_utc?newsTime.format(Date.parse(story.seen_at_utc))+' Baghdad':'time unavailable'),'footnote');
  const verification=story.corroborated?'CORROBORATED · '+story.reports+' outlets':'SINGLE SOURCE · not corroborated';
  const tags=element('p',verification+' · '+(story.scope==='pair'?'Selected pair':story.scope==='market'?'Market event':'Other coverage')+' · '+(story.categories||[]).join(' · ')+' · headline polarity '+(Number(story.sentiment)>=0?'+':'')+Number(story.sentiment||0).toFixed(2),'news-tags');
  article.append(heading,metadata,tags);if(link.hasAttribute('href'))article.append(link);list.append(article);
 }
 if(!list.children.length)list.append(element('p',data.status==='unavailable'?'The news source has not returned headlines. Check the source status and timestamp.':'No recent economic, political or digital-asset headlines are available.','footnote'));
}
async function loadNews(){
 if(document.hidden||pending.has('news'))return;
 const version=epoch;
 try{const result=await request('/api/research/news?symbol='+encodeURIComponent(pair),'news',15000);if(version!==epoch)return;const earlier=new Set((newsSnapshot?.stories||[]).map(item=>item.id));
  newsSnapshot=result;drawNews();
  if(previewSpine&&(result.stories||[]).some(item=>!earlier.has(item.id)))
   signal(['news','newsContext'],colors.violet,'News context received',result.checked_at_utc,false,{in:'news'});
 }
 catch(error){if(version===epoch){set('newsStatus','News source unavailable · '+error.message);set('newsModelStatus','Stored headlines and news model status will appear after the worker publishes its next research cycle.')}}
}
const tapeRows=new Map();
const tapeClock=new Intl.DateTimeFormat('en-GB',{timeZone:'Asia/Baghdad',dateStyle:'short',timeStyle:'medium'});
let tapeRevision=0,tapeLimit=100,tapeIdentity=null;
function tapeKey(row){return row.type+' · '+row.source}
function resetTape(){
 tapeRevision++;tapeLimit=100;tapeRows.clear();
 pending.get('trade-tape')?.abort();pending.delete('trade-tape');
 $('tapeRows').replaceChildren();$('tapeCoverage').textContent='';
 $('tapeNetRows').replaceChildren(element('p','Waiting for captured trades…','footnote'));
 $('tapeVenue').replaceChildren(new Option('All sources',''));
 $('tapeMore').hidden=true;
}
const tapeValue=value=>Number(value).toLocaleString('en-US',{maximumSignificantDigits:9});
function drawTapeNet(rows){
 const totals=new Map();
 for(const row of rows){
  const {quote,side,notional}=row;
  if(!quote||(side!=='buy'&&side!=='sell')||!Number.isFinite(notional)||notional<=0)continue;
  if(!totals.has(quote))totals.set(quote,{buy:0,sell:0,start:Infinity,end:0});
  const bucket=totals.get(quote);
  bucket[side]+=notional;
  bucket.start=Math.min(bucket.start,row.time_ms);
  bucket.end=Math.max(bucket.end,row.time_ms);
 }
 const summary=$('tapeNetRows');
 summary.replaceChildren();
 for(const [quote,{buy,sell,start,end}] of [...totals].sort(([a],[b])=>a.localeCompare(b))){
  const net=buy-sell,balanced=Math.abs(net)<=Math.max(buy,sell)*1e-12;
  const line=element('article','','tape-net-item');
  const value=element('strong',balanced?'Balanced · 0 '+quote:
   (net>0?'Net buy · +':'Net sell · −')+tapeValue(Math.abs(net))+' '+quote);
  value.dataset.tone=balanced?'neutral':net>0?'positive':'negative';
  const buys=element('span','Buy '+tapeValue(buy)+' '+quote);
  const sells=element('span','Sell '+tapeValue(sell)+' '+quote);
  buys.dataset.tone='positive';
  sells.dataset.tone='negative';
  const breakdown=element('div','','tape-breakdown');
  breakdown.append(buys,sells);
  const balance=element('meter','');
  balance.min=0;balance.max=1;balance.value=buy/(buy+sell);
  balance.setAttribute('aria-label','Buy share of sampled value in '+quote);
  line.append(value,balance,breakdown,element('small',tapeClock.format(start)+' → '+tapeClock.format(end)+' Baghdad'));
  summary.append(line);
 }
 if(!totals.size)summary.append(element('p','No captured trades for this selection.','footnote'));
}
function drawTape(){
 const frameMs=Number($('tapeFrame').value),side=$('tapeSide').value,venue=$('tapeVenue').value;
 const now=Date.now(),cutoff=now-Number($('tapeWindow').value);
 const venueRows=[...tapeRows.values()].filter(row=>row.time_ms>=cutoff&&row.time_ms<=now+5000&&(!venue||venue===tapeKey(row)));
 drawTapeNet(venueRows);
 const filtered=venueRows.filter(row=>!side||row.side===side);
 let items=filtered.map(row=>({...row,count:1}));
 if(frameMs){
  const grouped=new Map();
  for(const row of filtered){
   const time=Math.floor((row.time_ms+10800000)/frameMs)*frameMs-10800000;
   const key=[time,tapeKey(row),row.side,row.quote].join('|');
   const item=grouped.get(key)||{...row,id:key,time_ms:time,quantity:0,notional:0,count:0};
   item.quantity+=row.quantity;item.notional+=row.notional;item.count++;grouped.set(key,item);
  }
  items=[...grouped.values()].map(row=>({...row,price:row.notional/row.quantity}));
 }
 items.sort((a,b)=>b.time_ms-a.time_ms);
 $('tapeRows').replaceChildren(...items.slice(0,tapeLimit).map(row=>{
  const tr=element('tr','');
  const platform=tapeKey(row);
  const venueCell=element('td',platform);
  if(!frameMs&&row.pool)venueCell.title='Pool '+row.pool+(row.tx?' · Tx '+row.tx:'');
  const sideCell=element('td',row.side.toUpperCase(),'tape-side');
  sideCell.dataset.tone=row.side==='buy'?'positive':'negative';
  tr.append(element('td',tapeClock.format(row.time_ms)),venueCell,sideCell,
   element('td',tapeValue(row.quantity)),element('td',tapeValue(row.price)+' '+row.quote),
   element('td',tapeValue(row.notional)+' '+row.quote),element('td',String(row.count)));
  bindSceneRow(tr,tr.cells[0],String(row.id),['trades','tape'],row.side==='sell'?'#ff826f':colors.green,
   platform+' · '+row.side.toUpperCase()+' · '+tapeValue(row.notional)+' '+row.quote+(frameMs?' · '+row.count+' executions':''),
   new Date(row.time_ms).toISOString(),frameMs?['tapeRows']:['tapeRows','spineRecentTrades']);
  return tr;
 }));
 highlightLinkedRow();
 $('tapeMore').hidden=items.length<=tapeLimit;
}
async function loadTape(){
 if(document.hidden||pending.has('trade-tape'))return;
 const revision=tapeRevision,query=new URLSearchParams({symbol:pair});
 if(tapeIdentity){query.set('network',tapeIdentity.network);query.set('contract',tapeIdentity.contract)}
 if(!tapeRows.size)set('tapeStatus','Loading '+pair+' executions…');
 try{
  const result=await request('/api/trade-tape?'+query,'trade-tape',24000);
  if(revision!==tapeRevision||result.symbol!==pair)return;
  sceneEvidenceCache=null;
  let newestTrade=0,newestTapeTrade=0;
  for(const row of result.trades){
   if(!tapeRows.has(row.id)){
    newestTapeTrade=Math.max(newestTapeTrade,row.time_ms||0);
    if(row.type==='CEX'&&row.source===market?.venue+' Spot')newestTrade=Math.max(newestTrade,row.time_ms||0);
   }
   tapeRows.set(row.id,row);
  }
  if(newestTapeTrade&&Math.abs(Date.now()-newestTapeTrade)<30000)
   signal(['trades','tape'],colors.cyan,'Trade tape updated',new Date(newestTapeTrade).toISOString());
  if(newestTrade&&Math.abs(Date.now()-newestTrade)<30000)
   signal(['trades','collect'],colors.amber,market.venue+' executed trades received',new Date(newestTrade).toISOString());
  if(tapeRows.size>5000){
   const oldest=[...tapeRows.values()].sort((a,b)=>a.time_ms-b.time_ms);
   for(const row of oldest.slice(0,tapeRows.size-5000))tapeRows.delete(row.id);
  }
  const venue=$('tapeVenue'),selection=venue.value;
  const names=[...new Set([...tapeRows.values()].map(tapeKey))].sort();
  venue.replaceChildren(new Option('All sources',''),...names.map(name=>new Option(name,name)));
  if(names.includes(selection))venue.value=selection;
  const latestTrade=Math.max(0,...[...tapeRows.values()].map(row=>row.time_ms).filter(Number.isFinite));
  set('tapeStatus',pair+' · '+tapeRows.size+' captured trades · checked '+tapeClock.format(Date.parse(result.observed_utc))+(latestTrade?' · last execution '+tapeClock.format(latestTrade)+' Baghdad':' · no execution captured')+
   (result.contract?' · '+result.network+': '+result.contract:' · Add a verified contract for DEX trades'));
  set('tapeCoverage',result.sources.map(source=>source.venue+' '+source.status+' ('+source.count+')').join(' · ')+
   (result.contract?' · Up to '+result.dex_pool_limit+' of '+result.dex_pools_discovered+' discovered pools queried':''));
  drawTape();
  if(previewSpine){paintSpineTape();if(sourceDetail==='trades')renderInspector();else draw()}
 }catch(error){
  if(revision===tapeRevision){set('tapeStatus','Trade refresh unavailable. '+(tapeRows.size?'Showing last captured trades inside the selected window.':'Check source or contract.'));drawTape()}
 }
}
$('tapeContractForm').addEventListener('submit',event=>{
 event.preventDefault();const contract=$('tapeContract').value.trim();
 tapeIdentity=contract?{network:$('tapeNetwork').value,contract}:null;resetTape();loadTape();
});
for(const id of ['tapeWindow','tapeFrame','tapeSide','tapeVenue'])$(id).addEventListener('change',()=>{tapeLimit=100;drawTape()});
$('tapeMore').addEventListener('click',()=>{tapeLimit+=100;drawTape()});
setInterval(loadTape,15000);
let priorityController;
async function prioritizePair(){
 if(document.hidden)return;
 priorityController?.abort();
 const controller=new AbortController(),version=epoch,symbol=pair;
 priorityController=controller;
 const timer=setTimeout(()=>controller.abort(),12000);
 try{
  const response=await fetch('/api/research/priority',{method:'POST',credentials:'same-origin',
   headers:{'Content-Type':'application/json'},body:JSON.stringify({symbol}),signal:controller.signal});
  if(version!==epoch)return;
  if(response.status===422){set('pairPriority','Outside the worker’s MEXC catalog. Venue projections available when supported.');return}
  if(response.status!==202)throw Error('Priority unavailable');
  const result=await response.json();
  if(version===epoch&&result.symbol===symbol&&result.status==='prioritized'){
   set('pairPriority','Priority requested · eligible for an upcoming worker cycle');
  }
 }catch{
  if(version===epoch&&priorityController===controller)set('pairPriority','Priority request unavailable · regular worker schedule');
 }finally{clearTimeout(timer)}
}
async function choosePair(){
 const value=$('pairSelect').value;if(!/^[A-Z0-9]{1,22}USDT$/.test(value)){notify('Select a currency from the list.','error');return}
 if(value==='STAMPUSDT'){location.assign('/legacy');return}
 epoch++;for(const key of ['engine','market','quote','news','spine-book']){pending.get(key)?.abort();pending.delete(key)}if(pair!==value){tapeIdentity=null;$('tapeContract').value='';resetTape();
  newsSnapshot=null;
  set('newsToggleLabel','Tracked headlines');
  set('newsStatus','Loading selected pair headlines…');
  set('newsModelStatus','Checking news impact for '+value+'…');
  $('newsStories').replaceChildren();
 }pair=value;renderFavorites();loadTape();loadNews();engine=null;market=null;bookEvidence=null;paintSpineTape();syncQuoteStream();drawPairMood();selected=null;lastQuote=null;chartView='';sceneEvents.length=0;traceEnd=0;linkedRow=null;
 if(previewSpine)$('signalTrace').replaceChildren();
 set('signalEvent','Waiting for a new observed event.');
 for(const o of $('venue').options)o.disabled=false;$('venue').value=preferredVenue;
 set('quotePair',pair.replace('USDT',' / USDT'));for(const id of ['quote','recordCount','settledCount'])set(id,'—');set('quoteTime','Loading selected venue quote…');set('workerState','Connecting');set('recordTime','Waiting for selected market');set('decisions','Waiting for selected market');set('workerTime','Status unverified');$('history').replaceChildren();set('historySummary','Loading selected market results…');$('contract').replaceChildren();if(series){series.setData([]);forecastArrowPoints=[];forecastInterval=null;predicted.setData([]);actualLine.setData([])}notify('Loading '+pair+' price and forecasts…','loading');set('pairPriority','');renderOutput();loadEngine();loadMarket();prioritizePair();try{localStorage.setItem('stamp_observatory_pair',pair)}catch{}}
$('pairForm').addEventListener('submit',e=>{e.preventDefault();choosePair()});$('pairSelect').addEventListener('change',choosePair);$('pair').addEventListener('input',renderCurrencyList);$('retryCatalog').addEventListener('click',loadCatalog);$('venue').addEventListener('change',()=>{preferredVenue=$('venue').value;choosePair()});
$('frame').addEventListener('change',()=>{frame=$('frame').value;selected=null;chartView='';renderOutput();drawNews()});$('latest').addEventListener('click',()=>{selected=null;chartView='';renderOutput()});$('focusForecast').addEventListener('click',()=>{chartView='';renderChart()});$('signout').addEventListener('click',async()=>{await fetch('/logout',{method:'POST',credentials:'same-origin'});location.href='/'});
for(const s of stages){const b=element('button',s.name);b.dataset.stage=s.id;b.type='button';b.setAttribute('aria-pressed',String(s.id===stage));b.addEventListener('click',()=>{sourceDetail=null;stage=s.id;openSpineInspector();renderInspector()});$('stageControls').append(b)}
$('rotate').addEventListener('click',()=>{rotate=!rotate;$('rotate').setAttribute('aria-pressed',String(rotate));$('rotate').textContent=rotate?'Pause rotation':'Rotate scene';draw()});
if(previewSpine){
 $('marketRetry').addEventListener('click',()=>{loadMarket();loadQuote();loadEngine();loadTape()});
 $('spineClose').addEventListener('click',()=>{
  document.querySelector('#signalNetwork .inspector')?.classList.remove('expanded');
  sourceDetail=null;renderInspector();
 });
 $('spineInspect').addEventListener('click',()=>{sourceDetail=null;stage='forecast';openSpineInspector();renderInspector()});
 const controls=[...document.querySelectorAll('[data-evidence]')];
 for(const button of controls)button.addEventListener('click',()=>{
  sourceDetail=sourceDetail===button.dataset.evidence?null:button.dataset.evidence;
  openSpineInspector();renderInspector();
 });
}
const canvas=$('engineScene'),ctx=canvas.getContext('2d');
const motionPreference=matchMedia('(prefers-reduced-motion: reduce)');
const cities=[
 {code:'XNYS',label:'New York',lat:40.7,lon:-74},
 {code:'XLON',label:'London',lat:51.5,lon:-0.1},
 {code:'XETR',label:'Frankfurt',lat:50.1,lon:8.7},
 {code:'XTKS',label:'Tokyo',lat:35.7,lon:139.7},
 {code:'XSHG',label:'Shanghai',lat:31.2,lon:121.5},
 {code:'XHKG',label:'Hong Kong',lat:22.3,lon:114.2},
 {code:'XASX',label:'Sydney',lat:-33.9,lon:151.2}
];
const sceneEvents=[],eventLifetime=2100;
let traceEnd=0,linkedRow=null,sceneGates={};
const graphPanels={
 quote:['quote','Price'],chart:['priceChart','Candles'],forecast:['forecastPanel','Forecast'],
 recent:['spineRecentTrades','Recent trades'],tape:['tapeRows','CEX / DEX tape'],
 dex:['dexMarkets','DEX pools'],swaps:['dexSwaps','Token swaps'],rank:['flow','Rankings'],
 history:['history','Forecast history'],news:['newsTitle','News'],
 mood:['pairMood','Pair sentiment'],marketMood:['marketMood','Market sentiment'],
 depth:['spineLiquidity','Depth'],sessions:['sessions','Sessions']
};
const panelByTable=Object.fromEntries(Object.entries(graphPanels).map(([key,[id]])=>[id,key]));
const graphEdges=[['quote','Price'],['chart','Candles'],['forecast','Forecast'],['recent','Recent trades'],['tape','Trade tape'],
 ['dex','DEX pools'],['swaps','Swaps'],['rank','Rankings'],['history','History'],['news','News'],['mood','Sentiment'],['marketMood','Market mood'],['sessions','Sessions'],['depth','Depth']];
const overlay=previewSpine?$('graphRoutes'):null;
const overlayCtx=overlay?.getContext('2d');
let highlightedPanel=null,activePort=null,cleared=true;
if(overlay){
 for(const [key,title] of graphEdges){
  const a=element('a',title);
  a.href='#'+graphPanels[key][0];a.dataset.routePort=key;
  $('graphPorts').append(a);
 }
}
function bridgeRoute(path){
 const first=path[0],last=path.at(-1);
 if(last==='verify')return {out:'history'};
 if(last==='learn')return {in:'history',out:'forecast'};
 if(last==='forecast')return {in:'chart',out:'forecast'};
 if(first==='quote')return {in:'quote'};
 if(first==='candles')return {in:'chart',out:last==='mood'?'mood':undefined};
 if(first==='liquidity')return {in:'depth'};
 if(first==='news')return {in:'news'};
 if(first==='mood')return {in:'marketMood'};
 if(first==='sessions')return {in:'sessions',out:'rank'};
 if(first==='discovery')return {in:'dex',out:'swaps'};
 if(first==='trades')return {in:'recent',out:last==='tape'?'tape':undefined};
 return {};
}
function viewportPoint(rect,width,height,node=false){
 const x=rect.left+rect.width/2,y=rect.top+rect.height/2;
 const actual=x>=10&&x<=width-10&&y>=68&&y<=height-12;
 return {x:Math.min(width-13,Math.max(13,x)),y:Math.min(height-15,Math.max(68,y)),edge:!actual,node};
}
function routeEndpoint(key,width,height,rowKey){
 const panel=$(graphPanels[key]?.[0]);
 if(!panel)return null;
 const targeted=rowKey&&[...panel.children].find(row=>row.dataset.sceneRow===rowKey);
 const target=targeted?.querySelector('button')||panel.closest('.execution-strip,.panel')?.querySelector('h2,h3,summary')||panel;
 const bounds=target.getBoundingClientRect();
 if(bounds.width&&bounds.height)return {...viewportPoint(bounds,width,height),title:graphPanels[key][1],target};
 const dock=$('graphPorts').querySelector('[data-route-port="'+key+'"]');
 if(!dock)return null;
 return {...viewportPoint(dock.getBoundingClientRect(),width,height),title:graphPanels[key][1],target:dock};
}
function paintBridge(now,trace){
 if(!overlayCtx)return;
 const key=trace?.bridge&&(trace.bridge.out||trace.bridge.in);
 const port=key&&$('graphPorts').querySelector('[data-route-port="'+key+'"]');
 if(activePort!==port){activePort?.removeAttribute('data-active');if(port)port.dataset.active='true';activePort=port||null;}
 if(!trace||!key){
  if(highlightedPanel){delete highlightedPanel.dataset.routeHot;highlightedPanel=null;}
  if(!cleared){overlayCtx.clearRect(0,0,overlay.width,overlay.height);cleared=true;}
  return;
 }
 const w=innerWidth,h=innerHeight,dpr=Math.min(devicePixelRatio||1,1.5);
 if(overlay.width!==Math.round(w*dpr)||overlay.height!==Math.round(h*dpr)){
  overlay.width=Math.round(w*dpr);overlay.height=Math.round(h*dpr);
 }
 const cx=overlayCtx;
 cx.setTransform(dpr,0,0,dpr,0,0);cx.clearRect(0,0,w,h);cleared=false;
 const elapsed=now-trace.at;
 const bridgeIn=trace.bridge.in&&elapsed<600;
 const bridgeOut=trace.bridge.out&&elapsed>=trace.duration-650;
 const panelKey=bridgeIn?trace.bridge.in:bridgeOut?trace.bridge.out:key;
 const panel=routeEndpoint(panelKey,w,h,trace.bridge.rowKey);
 const node=sceneGates[bridgeIn?trace.path[0]:trace.path.at(-1)];
 if(!panel||!node)return;
 const bounds=canvas.getBoundingClientRect(), central={...viewportPoint({left:bounds.left+node.x,top:bounds.top+node.y,width:0,height:0},w,h,true),title:'Signal network'};
 if(highlightedPanel!==panel.target){
  if(highlightedPanel)delete highlightedPanel.dataset.routeHot;
  highlightedPanel=panel.target;
 }
 highlightedPanel.dataset.routeHot='true';highlightedPanel.style.setProperty('--route-color',trace.color);
 if(!(bridgeIn||bridgeOut))return;
 const a=bridgeIn?panel:central,b=bridgeIn?central:panel;
 const p=motionPreference.matches?1:Math.max(0,Math.min(1,bridgeIn?elapsed/600:(elapsed-trace.duration+650)/650));
 const lift=Math.min(75,Math.max(12,Math.abs(b.x-a.x)*.13));
 const curve=t=>({x:a.x+(b.x-a.x)*t,y:a.y+(b.y-a.y)*t-Math.sin(t*Math.PI)*lift});
 const route=(from,to)=>{
  cx.beginPath();
  for(let i=0;i<=28;i++){const q=curve(from+(to-from)*i/28);if(i===0)cx.moveTo(q.x,q.y);else cx.lineTo(q.x,q.y);}
  cx.stroke();
 };
 cx.save();
 cx.lineWidth=1;cx.strokeStyle=trace.color;cx.globalAlpha=.48;cx.setLineDash([5,6]);route(0,1);
 cx.setLineDash([]);cx.globalAlpha=1;cx.lineWidth=2.4;cx.shadowColor=trace.color;cx.shadowBlur=12;route(Math.max(0,p-.18),p);
 const head=curve(p);cx.fillStyle=trace.color;cx.beginPath();cx.arc(head.x,head.y,4,0,Math.PI*2);cx.fill();cx.shadowBlur=0;
 cx.font='600 11px system-ui';cx.textBaseline='middle';
 for(const endpoint of [a,b]){
  if(!endpoint.edge)continue;
  const text=endpoint.title+' · off-screen';
  const tw=cx.measureText(text).width+14,x=Math.min(w-tw-5,Math.max(5,endpoint.x-tw/2));
  const y=Math.min(h-25,Math.max(61,endpoint.y-22));
  cx.fillStyle='#161b25';cx.fillRect(x,y,tw,19);cx.strokeStyle=trace.color;cx.lineWidth=.8;cx.strokeRect(x,y,tw,19);
  cx.fillStyle='#f0f4f9';cx.fillText(text,x+7,y+9.5);
 }
 cx.restore();
}

const sceneTables={
 trades:'spineRecentTrades',tape:'tapeRows',sessions:'flow',ranking:'flow',verify:'history',discovery:'dexSwaps'
};
function highlightLinkedRow(){
 if(!previewSpine||!linkedRow)return;
 for(const id of new Set(Object.values(sceneTables))){
  const body=$(id);
  for(const row of body?.children||[]){
   const active=row.dataset.sceneRow===linkedRow.key&&linkedRow.tables.includes(id);
   if(active)row.dataset.sceneSelected='true';else delete row.dataset.sceneSelected;
  }
 }
}
function bindSceneRow(row,cell,key,path,color,label,at,tables,openRecord){
 if(!previewSpine)return;
 row.dataset.sceneRow=key;
 const button=element('button',cell.textContent,'scene-row-button');
 button.type='button';
 button.setAttribute('aria-label','Trace '+label);
 cell.replaceChildren(button);
 button.addEventListener('click',()=>{
  linkedRow={key,tables};
  highlightLinkedRow();
  signal(path,color,'Selected row · '+label,at,true,{in:panelByTable[tables[0]],rowKey:key});
  if(openRecord)openRecord.click();
  else $('signalNetwork').scrollIntoView({block:'start'});
 });
}
function openSceneTable(node){
 if(node==='news'||node==='mood'){$(node==='news'?'newsTitle':'pairMood').scrollIntoView({block:'center'});return;}
 if(node==='discovery'){$('dexDiscovery').scrollIntoView({block:'start'});$('dexSearch').focus({preventScroll:true});return;}
 const id=sceneTables[node];
 const body=id&&$(id);
 if(!body)return;
 const row=[...body.children].find(item=>item.dataset.sceneSelected==='true');
 const target=row?.querySelector('button')||body.querySelector('.scene-row-button')||body.closest('table');
 target?.scrollIntoView({block:'center'});
 if(target?.matches('button'))target.focus({preventScroll:true});
}
const traceNames={quote:'Price',trades:'Trades',liquidity:'Depth',liquidityContext:'Depth context',
 news:'News',newsContext:'News context',mood:'Sentiment',moodContext:'Market context',discovery:'DEX discovery',tape:'CEX and DEX trade tape',sessions:'Market sessions',ranking:'Session ranking',candles:'Candles',collect:'Collection',compute:'Calculation',forecast:'Forecast',verify:'Verification',learn:'Learning'};
let sessionStates=new Map(),hitboxes=[],drag=null,lastDraw=0,continuous=false;
const colors={cyan:'#78e4ff',amber:'#ffc57f',green:'#82e6ad',violet:'#bba8ff',gray:'#6b8298'};
function signal(path,color,label,at,immediate=false,bridge=null){
 const eventTime=Date.parse(at);
 if(!Number.isFinite(eventTime)||eventTime>Date.now()+5000)return;
 const now=performance.now();
 if(previewSpine){
  path=path.map(id=>Object.hasOwn(MS,id)?'forecast':id)
   .filter((id,i,ids)=>Object.hasOwn(traceNames,id)&&id!==ids[i-1]);
  if(path.length<2)return;
  const description=label+' · '+path.map(id=>traceNames[id]).join(' → ')+' · '+utc(at);
  const traceList=$('signalTrace');
  const duplicate=[...traceList.children].find(row=>row.dataset.trace===description);
  if(duplicate){if(immediate)duplicate.querySelector('button').click();return;}
  const row=element('li','');
  row.dataset.trace=description;
  const button=element('button',description,'quiet');
  button.type='button';
  bridge=bridge||bridgeRoute(path);
  const duration=Math.max(2250,950*(path.length-1)+850);
  button.addEventListener('click',()=>{
   sceneEvents.length=0;
   traceEnd=performance.now()+duration;
   sceneEvents.push({path,color,description:'Replay · '+description,at:traceEnd-duration,duration,bridge});
   draw();
  });
  row.append(button);traceList.prepend(row);
  if(traceList.children.length>8)traceList.lastElementChild.remove();
  if(immediate){sceneEvents.length=0;traceEnd=now;}
  if(traceEnd-now>15000)return;
  const start=Math.max(now,traceEnd);
  traceEnd=start+duration+220;
  sceneEvents.push({path,color,description,at:start,duration,bridge});
 }else{
  sceneEvents.push({path,color,at:now});
  if(sceneEvents.length>12)sceneEvents.shift();
  set('signalEvent',label+' · '+utc(at));
 }
 draw();
}
function observeArchive(previous,next){
 if(previous&&previous.symbol!==next.symbol)return;
 const recent=at=>Date.now()-Date.parse(at)<=120000;
 for(const [h,record] of Object.entries(next.latest||{})){
  if(!record?.id||record.id===previous?.latest?.[h]?.id||
   (!previous&&!recent(record.reference_at_utc)&&(!previewSpine||h!==frame)))continue;
  if(record.calculation?.matches_recorded!==true)continue;
  signal(['candles','collect','compute','forecast',h],colors.amber,
   (!previous&&previewSpine?'Saved trace':'Worker forecast')+' · '+h+' · '+record.model_version+' · '+price(record.predicted_price)+' USDT',record.reference_at_utc);
 }
 const previousIds=new Set((previous?.scene_outcomes||[]).map(record=>record.id));
 const outcomes=(next.scene_outcomes||[]).filter(record=>!previousIds.has(record.id)&&
  (previous||recent(record.measured_at_utc)||(previewSpine&&record.frame===frame)));
 for(const record of outcomes.slice(previous?-4:-1)){
  const result=next.recent_outcomes?.find(r=>r.id===record.id);
  const actual=result?.outcome?.actual_price;
  signal([record.frame,'verify'],colors.green,(!previous&&previewSpine?'Saved verification':'Worker verified')+
   ' · '+record.frame+(actual?' · '+price(actual)+' USDT':''),record.measured_at_utc);
 }
 if(previous||previewSpine){
  for(const [h,evaluated] of Object.entries(next.learning?.adaptation||{})){
   const prior=previous?.learning?.adaptation?.[h];
   if((previous||h===frame)&&(evaluated.tested_model||evaluated.forward)&&
    (evaluated.status!==prior?.status||evaluated.forward_samples!==prior?.forward_samples||
     evaluated.last_tested_reference!==prior?.last_tested_reference||evaluated.tested_model!==prior?.tested_model))
    signal(['verify','learn'],colors.violet,(!previous?'Saved evaluation':'Worker evaluated')+
     ' · '+h+' · '+String(evaluated.status||'recorded').replaceAll('_',' '),next.review_updated_at_utc);
  }
  for(const [h,model] of Object.entries(next.learning?.selected_models||{})){
   if(model?.selected_at_utc&&(previous||h===frame)&&model.selected_at_utc!==previous?.learning?.selected_models?.[h]?.selected_at_utc)
    signal(['learn','compute'],colors.violet,(!previous?'Saved model selection':'Worker selected')+' · '+h+' · '+model.version,model.selected_at_utc);
  }
 }
}
function draw(now=performance.now()){
 if(!ctx)return;
 const {width:w,height:h}=canvas.getBoundingClientRect();
 if(w<1||h<1)return;
 const dpr=Math.min(devicePixelRatio||1,2);
 if(canvas.width!==Math.round(w*dpr)||canvas.height!==Math.round(h*dpr)){
  canvas.width=Math.round(w*dpr);canvas.height=Math.round(h*dpr);
 }
 ctx.setTransform(dpr,0,0,dpr,0,0);
 ctx.clearRect(0,0,w,h);
 if(previewSpine){
  while(sceneEvents.length&&now>=sceneEvents[0].at+sceneEvents[0].duration+220)sceneEvents.shift();
  const active=sceneEvents[0]?.at<=now?sceneEvents[0]:null;
  if(active&&$('signalEvent').textContent!==active.description)set('signalEvent',active.description);
  const {venueTrades,book,bookFresh,candles}=paintSpineEvidence();
  for(const button of document.querySelectorAll('[data-evidence]')){
   const pressed=String(button.dataset.evidence===sourceDetail);
   if(button.getAttribute('aria-pressed')!==pressed)button.setAttribute('aria-pressed',pressed);
  }
  const replay=previewSpine.playback?.(now,motionPreference.matches);
  const internal=active&&{...active,at:active.at+(active.bridge?.in?600:0),duration:active.duration-(active.bridge?.in?600:0)-(active.bridge?.out?650:0)};
  const rendered=previewSpine.draw(ctx,{w,h,angle,stage:replay?.stage||(sourceDetail?null:stage),stageTone:replay?.color,
   available:replay?{trades:false,liquidity:false,candles:false}:{trades:venueTrades.length>0,liquidity:bookFresh,candles:candles.length>0},
   evidence:replay?{trades:[],bids:[],asks:[],candles:[]}:{trades:venueTrades.slice(-24),bids:bookFresh?book.bids:[],asks:bookFresh?book.asks:[],candles:candles.slice(-15)},
   matched:!replay&&activeRecord()?.calculation?.matches_recorded===true,trace:replay?replay.trace:internal,reduceMotion:motionPreference.matches,now});
  hitboxes=rendered.hits;sceneGates=rendered.gates;paintBridge(now,replay?null:active);
  return;
 }
 const compact=w<580,scale=Math.min(w/(compact?550:800),h/(compact?540:435));
 const centerX=w*.51,centerY=h*(compact?.49:.51),yaw=angle||.13;
 const camera=(x,y,z)=>{
  const depth=z*Math.cos(yaw)+x*Math.sin(yaw);
  const perspective=860/(860-depth);
  return {x:centerX+(x*Math.cos(yaw)-z*Math.sin(yaw))*scale*perspective,
   y:centerY+(-y+depth*.28)*scale*perspective,depth,perspective};
 };
 const line=(points,color,width=1,dashed=false)=>{
  if(points.length<2)return;
  ctx.beginPath();ctx.moveTo(points[0].x,points[0].y);
  for(const point of points.slice(1))ctx.lineTo(point.x,point.y);
  ctx.strokeStyle=color;ctx.lineWidth=width;ctx.setLineDash(dashed?[4,6]:[]);ctx.stroke();ctx.setLineDash([]);
 };
 const dot=(p,r,color,glow=false)=>{
  ctx.beginPath();ctx.arc(p.x,p.y,r,0,Math.PI*2);ctx.fillStyle=color;
  if(glow){ctx.shadowColor=color;ctx.shadowBlur=14}
  ctx.fill();ctx.shadowBlur=0;
 };
 const label=(p,value,color='#d6e6ef',size=12)=>{
  ctx.textAlign='center';ctx.textBaseline='middle';ctx.font='600 '+size+'px system-ui';
  ctx.lineWidth=4;ctx.strokeStyle='#090f19';ctx.strokeText(value,p.x,p.y);
  ctx.fillStyle=color;ctx.fillText(value,p.x,p.y);
 };
 const globe=compact?[-125,131,0]:[-230,25,0],r=compact?93:107,core=compact?[44,-52,0]:[31,-7,0];
 const points={
  source:camera(...globe),heart:camera(...core),
  quote:camera(...(compact?[-153,-37,0]:[-193,-126,0]))
 };
 const sphere=(lat,lon)=>{
  const x=lat*Math.PI/180,y=lon*Math.PI/180;
  return camera(globe[0]+r*Math.cos(x)*Math.sin(y),globe[1]+r*Math.sin(x),globe[2]+r*Math.cos(x)*Math.cos(y));
 };
 const sphereR=r*scale*points.source.perspective;
 const g=ctx.createRadialGradient(points.source.x-sphereR*.34,points.source.y-sphereR*.31,1,points.source.x,points.source.y,sphereR*1.07);
 g.addColorStop(0,'#226f83');g.addColorStop(.65,'#143447');g.addColorStop(1,'#0a1725');
 dot(points.source,sphereR,g);
 ctx.beginPath();ctx.arc(points.source.x,points.source.y,sphereR,0,Math.PI*2);
 ctx.strokeStyle='#66ceeb8c';ctx.lineWidth=1.4;ctx.stroke();
 for(let lat=-60;lat<=60;lat+=30)line(Array.from({length:73},(_,i)=>sphere(lat,i*5)),'#58bed052');
 for(let lon=0;lon<360;lon+=30)line(Array.from({length:37},(_,i)=>sphere(i*5-90,lon)),'#58bed04d');
 const stagePositions=compact?[[ -66,17,0],[3,37,0],[100,24,0],[143,-104,0],[-33,-131,0]]:
  [[-83,-3,0],[4,67,0],[91,30,0],[78,-79,0],[-13,-91,0]];
 const stagesAreFresh=engine&&archiveFresh(engine);
 const record=activeRecord();
 const states=[!!record?.inputs?.available,!!record?.calculation?.matches_recorded,!!record,!!record?.outcome||engine?.recent_outcomes?.some(item=>item.frame===frame),!!engine?.learning?.adaptation?.[frame]||!!engine?.learning?.selected_models?.[frame]];
 stages.forEach((item,i)=>{points[item.id]=camera(...stagePositions[i])});
 const freshQuote=lastQuote&&Date.now()-lastQuote.fetchedMs<20000&&
  Number.isFinite(lastQuote.providerMs)&&Date.now()-lastQuote.providerMs<60000;
 line([points.quote,points.collect],freshQuote?'#4897b7':'#41566b',2,true);
 dot(points.quote,4,freshQuote?colors.cyan:colors.gray,!!freshQuote);
 label({x:points.quote.x,y:points.quote.y+16},lastQuote?lastQuote.venue+' quote':'Venue quote',
  freshQuote?colors.cyan:'#a1b4c4',compact?10:11);
 line([points.collect,points.compute,points.forecast],stagesAreFresh?'#55b4c0':'#3d596e',2);
 line([points.forecast,points.verify],states[3]&&stagesAreFresh?'#6fa785':'#536a8d',1,true);
 line([points.verify,points.learn,points.compute],states[4]&&stagesAreFresh?'#a493d4':'#536a8d',1,true);
 hitboxes=[];
 const addHit=(point,kind,id,radius=18)=>hitboxes.push({x:point.x,y:point.y,kind,id,radius});
 const horizons=Object.keys(MS);
 horizons.forEach((horizon,i)=>{
  const radius=(compact?96:113)+i*(compact?25:33),height=(compact?.69:.55);
  const orbit=theta=>camera(core[0]+radius*Math.cos(theta),core[1]+radius*height*Math.sin(theta),radius*.24*Math.sin(theta));
  const active=frame===horizon;
  const target=Model.active(engine,market,horizon);
  line(Array.from({length:73},(_,j)=>orbit(j*Math.PI/36)),active?'#bd8961':'#827ba055',active?1.5:1);
  const marker=orbit((compact?-.60:.36)-i*.30);
  points[horizon]=marker;
  if(target)line([points.forecast,marker],active?'#e2a55b88':'#8c775866',1,true);
  dot(marker,active?6:4,target?colors.amber:colors.gray,active&&!!target);
  label({x:marker.x,y:marker.y-14},horizon,active?colors.amber:'#c2b5cf',12);
  addHit(marker,'frame',horizon,21);
 });
 const heartR=(compact?39:45)*scale;
 const heart=ctx.createRadialGradient(points.heart.x-heartR*.24,points.heart.y-heartR*.35,1,points.heart.x,points.heart.y,heartR);
 heart.addColorStop(0,'#68e4f5');heart.addColorStop(.34,'#296884');heart.addColorStop(1,'#101a33');
 dot(points.heart,heartR,heart);
 label(points.heart,'ENGINE','#e4faff',compact?10:12);
 addHit(points.heart,'stage','compute',heartR);
 stages.forEach((item,i)=>{
  const point=points[item.id],active=item.id===stage;
  const tone=states[i]&&(stagesAreFresh||i<3&&record?.recorded===false)?item.color:colors.gray;
  dot(point,active?7:4.5,tone,active);
  label({x:point.x,y:point.y+(i===3||i===4?16:-16)},compact&&i===0?'Intake':item.name,tone,compact?10:12);
  addHit(point,'stage',item.id,18);
 });
 cities.forEach((city,i)=>{
  const point=sphere(city.lat,city.lon+32);
  points[city.code]=point;
  const current=sessionStates.get(city.code),tone=current?.status==='open'?colors.green:current?.status==='break'?colors.amber:colors.gray;
  if(city.code===worldExchange)dot(point,8,'#d4ecff55');
  dot(point,4,tone,current?.status==='open');
  if(!compact&&(current?.status==='open'||city.code===worldExchange)||compact&&city.code===worldExchange)label({x:point.x,y:point.y+(i%2?15:-12)},city.label,'#e5f4ff',10);
  addHit(point,'city',city.code,11);
 });
 label({x:points.source.x,y:points.source.y+sphereR+23},'GLOBAL SESSIONS',colors.cyan,compact?10:12);
 for(const event of sceneEvents){
  const elapsed=(now-event.at)/eventLifetime;
  if(elapsed<0||elapsed>=1||motionPreference.matches)continue;
  const path=event.path.map(id=>points[id]).filter(Boolean);
  if(path.length<2)continue;
  const position=elapsed*(path.length-1),index=Math.floor(position),a=path[index],b=path[index+1],t=position-index;
  const wave=[];
  for(let i=0;i<13;i++){
   const phase=Math.max(0,t-(12-i)*.015);
   wave.push({x:a.x+(b.x-a.x)*phase,y:a.y+(b.y-a.y)*phase+Math.sin(i*1.7+elapsed*34)*Math.sin(i*Math.PI/12)*5});
  }
  line(wave,event.color,2.4);dot(wave.at(-1),4,event.color,true);
 }
}
function findSceneHit(event){
 const rect=canvas.getBoundingClientRect(),x=event.clientX-rect.left,y=event.clientY-rect.top;
 return hitboxes.map(hit=>({hit,d:Math.hypot(x-hit.x,y-hit.y)}))
  .filter(({hit,d})=>d<=hit.radius).sort((a,b)=>a.d-b.d)[0]?.hit;
}
canvas.addEventListener('pointerdown',event=>{drag={id:event.pointerId,x:event.clientX,angle,moved:false}});
canvas.addEventListener('pointermove',event=>{
 if(drag?.id!==event.pointerId)return;
 const distance=event.clientX-drag.x;
 if(Math.abs(distance)>5||drag.moved){
  drag.moved=true;angle=Math.max(-.5,Math.min(.55,drag.angle+distance*.003));draw();
 }
});
canvas.addEventListener('pointerup',event=>{
 const shouldSelect=drag?.id===event.pointerId&&!drag.moved;drag=null;
 if(!shouldSelect)return;
 const hit=findSceneHit(event);
 if(hit?.kind==='table'){openSceneTable(hit.id);return}
 if(hit?.kind==='source'){sourceDetail=hit.id;openSpineInspector();renderInspector();if(hit.id==='trades')openSceneTable('trades')}
 if(hit?.kind==='stage'){sourceDetail=null;stage=hit.id;openSpineInspector();renderInspector();if(hit.id==='verify')openSceneTable('verify')}
 if(hit?.kind==='frame'){frame=hit.id;selected=null;$('frame').value=frame;stage='forecast';renderOutput()}
 if(hit?.kind==='city'){selectWorld(hit.id);$('worldTitle').scrollIntoView({block:'start',behavior:motionPreference.matches?'instant':'smooth'})}
});
canvas.addEventListener('pointercancel',()=>{drag=null});
canvas.addEventListener('pointerleave',()=>{drag=null});
new ResizeObserver(()=>draw()).observe(canvas);
document.addEventListener("stamp-observatory-frame",()=>draw());
let sceneVisible=true;
if(previewSpine&&'IntersectionObserver' in window){
 const observer=new IntersectionObserver(([entry])=>{
  sceneVisible=entry.isIntersecting;
  if(sceneVisible)draw();
 });
 observer.observe(canvas);
}
function animate(now){
 if(previewSpine&&!document.hidden){
  while(sceneEvents.length&&now>=sceneEvents[0].at+sceneEvents[0].duration+220)sceneEvents.shift();
  const active=sceneEvents[0]?.at<=now?sceneEvents[0]:null;
  if(!sceneVisible||motionPreference.matches||!active||previewSpine.playback?.())paintBridge(now,previewSpine.playback?.()?null:active);
 }
 if(!sceneVisible){requestAnimationFrame(animate);return;}
 if(!document.hidden&&!motionPreference.matches&&(rotate||previewSpine?.playback?.(now)?.animating||sceneEvents.some(event=>now-event.at<(event.duration||eventLifetime)))){
  if(now-lastDraw>(previewSpine?45:33)){
   if(rotate&&!drag){angle=(previewSpine ? .34 : .26)*Math.sin(now/(previewSpine ? 5100 : 4100));continuous=true}
   draw(now);lastDraw=now;
  }
 }else if(continuous||sceneEvents.length){
  sceneEvents.splice(0,sceneEvents.length,...sceneEvents.filter(event=>now-event.at<(event.duration||eventLifetime)));
  draw(now);continuous=false;
 }
 requestAnimationFrame(animate);
}
requestAnimationFrame(animate);
try{const saved=localStorage.getItem('stamp_observatory_pair');if(saved&&/^[A-Z0-9]{1,22}USDT$/.test(saved)){if(!catalog.pairs.includes(saved))catalog.pairs.push(saved);renderCurrencyList();$('pairSelect').value=saved}}catch{}
readFavorites();choosePair();loadWorld();loadCatalog();loadMarketMood();
setInterval(loadMarketMood,900000);
setInterval(prioritizePair,240000);
setInterval(loadEngine,15000);setInterval(loadNews,300000);setInterval(loadMarket,30000);setInterval(loadQuote,5000);setInterval(paintQuote,1000);setInterval(()=>{if(market&&!document.hidden&&!selected&&activeRecord()===null)renderOutput()},5000);setInterval(loadWorld,15000);setInterval(updateSessionCountdowns,1000);setInterval(()=>{if(!document.hidden&&engine&&$('workerState').textContent!=='Evidence delayed'&&!archiveFresh(engine)&&!engineFailed)renderEngine()},5000);
document.addEventListener('visibilitychange',()=>{syncQuoteStream();if(!document.hidden){loadEngine();loadMarket();loadQuote();loadWorld();loadTape();loadNews();loadMarketMood()}});
// Public DEX discovery is independent of the selected spot pair.
if(previewSpine&&$('dexDiscovery')){
 let discovery=null,chosen=null,feedRevision=0,tokenRevision=0,latestSwap=null;
 const network=$('dexNetwork'),feed=$('dexFeed'),search=$('dexSearch');
 const money=value=>value==null?'—':Number(value).toLocaleString('en-US',{maximumSignificantDigits:7});
 function external(label,href){
  const link=element('a',label);link.href=href;link.target='_blank';link.rel='noopener noreferrer';return link;
 }
 function showDexMarkets(){
  const query=search.value.trim().toLowerCase();
  const rows=(discovery?.markets||[]).filter(row=>
   [row.name,row.symbol,row.mint,row.venue].some(value=>String(value||'').toLowerCase().includes(query)));
  const maxLiquidity=rows.reduce((max,row)=>Math.max(max,Number(row.liquidity_usd)||0),0);
  const maxVolume=rows.reduce((max,row)=>Math.max(max,Number(row.volume_24h_usd)||0),0);
  const barCell=(value,max,label)=>{
   const cell=element('td',money(value));
   if(value!=null&&max>0){
    const meter=element('meter','');meter.min=0;meter.max=max;meter.value=value;
    meter.setAttribute('aria-label',label+' in USD');cell.append(meter);
   }
   return cell;
  };
  $('dexMarkets').replaceChildren(...rows.map(row=>{
   const tr=element('tr',''),cell=element('th','');
   cell.scope='row';
   const button=element('button',row.symbol?row.symbol+' · '+row.name:row.name,'scene-row-button');
   button.type='button';button.title=row.mint;
   button.setAttribute('aria-pressed',String(chosen?.mint===row.mint&&chosen?.pool===row.pool));
   button.addEventListener('click',()=>selectDex(row));
   cell.append(button);tr.append(cell,element('td',row.venue),element('td',money(row.price_usd)),
    barCell(row.liquidity_usd,maxLiquidity,'Pool liquidity'),barCell(row.volume_24h_usd,maxVolume,'24-hour pool volume'));
   return tr;
  }));
  if(!rows.length){const tr=element('tr',''),td=element('td',query?'No matching pools in this feed.':'No pools returned.');td.colSpan=5;tr.append(td);$('dexMarkets').append(tr)}
 }
 async function loadDexMarkets(){
  const rev=++feedRevision;
  if(!discovery)set('dexStatus','Loading public DEX pools…');
  try{
   const data=await request('/api/dex-markets?'+new URLSearchParams({network:network.value,feed:feed.value}),'dex-discovery',12000);
   if(rev!==feedRevision||data.network!==network.value||data.feed!==feed.value)return;
   const next=(data.markets||[]).map(row=>[row.pool,row.price_usd,row.volume_24h_usd].join(':')).join('|');
   const prev=(discovery?.markets||[]).map(row=>[row.pool,row.price_usd,row.volume_24h_usd].join(':')).join('|');
   discovery=data;showDexMarkets();
   set('dexStatus',data.source+' · '+data.markets.length+' pools · fetched '+utc(data.observed_utc));
   if(next&&next!==prev)signal(['discovery','tape'],colors.green,data.network+' · '+data.feed+' pool feed updated',data.observed_utc,false,{in:'dex'});
  }catch(e){if(rev===feedRevision)set('dexStatus','DEX source unavailable.'+(discovery?' Showing last received pools from '+utc(discovery.observed_utc)+'.':''));}
 }
 async function loadDexSwaps(){
  if(!chosen)return;
  const rev=++tokenRevision,id=chosen.mint,chain=chosen.network;
  try{
   const data=await request('/api/dex-token-trades?'+new URLSearchParams({network:chain,contract:id}),'dex-token',15000);
   if(rev!==tokenRevision||data.contract!==id||data.network!==chain)return;
   $('dexSwaps').replaceChildren(...data.trades.slice(0,20).map(item=>{
    const row=element('tr',''),side=element('td',item.side.toUpperCase(),'tape-side');
    side.dataset.tone=item.side==='buy'?'positive':'negative';
    row.append(element('td',tapeClock.format(item.time_ms)),element('td',item.source),side,element('td',money(item.price)));
    bindSceneRow(row,row.cells[0],item.id,['discovery','tape'],item.side==='buy'?colors.green:'#ff826f',
     chosen.symbol+' · '+item.source+' · '+item.side.toUpperCase()+' · '+money(item.price)+' USD',new Date(item.time_ms).toISOString(),['dexSwaps']);
    return row;
   }));
   $('dexSwapTable').hidden=!data.trades.length;
   const newest=data.trades[0];
   if(newest&&newest.id!==latestSwap){
    latestSwap=newest.id;
    signal(['discovery','tape'],colors.green,chosen.symbol+' · swaps received',new Date(newest.time_ms).toISOString(),false,{out:'swaps'});
   }
   const failures=(data.sources||[]).filter(source=>source.status==='unavailable').length;
   set('dexTradeStatus',data.trades.length+' recent swaps · '+data.sources.length+'/'+data.discovered_pools+' pools checked'+
    (failures?' · '+failures+' sources unavailable':'')+' · '+utc(data.observed_utc));
  }catch(e){if(rev===tokenRevision)set('dexTradeStatus','Swap source unavailable.');}
 }
 function selectDex(row){
  chosen={...row,network:network.value};latestSwap=null;
  set('dexSelected',row.symbol||row.name);set('dexMint',chosen.network+' · '+row.mint);
  const links=[];
  if(chosen.network==='solana'){
   links.push(external('View in Phantom','https://phantom.com/tokens/solana/'+encodeURIComponent(row.mint)));
   if(row.venue==='pump-fun')links.push(external('View on Pump.fun','https://pump.fun/coin/'+encodeURIComponent(row.mint)));
  }
  if(row.pool)links.push(external('View pool','https://www.geckoterminal.com/'+chosen.network+'/pools/'+encodeURIComponent(row.pool)));
  $('dexLinks').replaceChildren(...links);
  $('dexSwapTable').hidden=true;$('dexSwaps').replaceChildren();set('dexTradeStatus','Loading contract-matched swaps…');
  showDexMarkets();loadDexSwaps();
  if(discovery?.observed_utc)signal(['discovery','tape'],colors.green,'Selected DEX pool · '+(row.symbol||row.name)+' · '+row.venue,discovery.observed_utc,true,{in:'dex'});
 }
 function resetDexMarkets(){
  discovery=null;chosen=null;tokenRevision++;
  $('dexMarkets').replaceChildren();$('dexSwaps').replaceChildren();$('dexSwapTable').hidden=true;$('dexLinks').replaceChildren();
  set('dexSelected','Select a token');set('dexMint','The contract address and captured swaps appear here.');set('dexTradeStatus','');
  loadDexMarkets();
 }
 network.addEventListener('change',()=>{
  const sol=network.value==='solana';
  for(const option of feed.options)if(option.value.startsWith('pump'))option.disabled=!sol;
  feed.value=sol?'pump':'trending';
  resetDexMarkets();
 });
 feed.addEventListener('change',resetDexMarkets);
 search.addEventListener('input',showDexMarkets);
 $('dexRefresh').addEventListener('click',()=>{loadDexMarkets();loadDexSwaps()});
 loadDexMarkets();
 setInterval(()=>{if(!document.hidden){loadDexMarkets();loadDexSwaps()}},60000);
}
})();
