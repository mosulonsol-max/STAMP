'use strict';
(() => {
 const tau = Math.PI * 2;
 const colors = {
  news:'#f5a4cb',mood:'#dfbcfc',discovery:'#91eac9',tape:'#7ce6d6',sessions:'#90a7ff',ranking:'#90c9ff',trades:'#e7ba70', liquidity:'#72dad9', candles:'#91adff',
  collect:'#7dceda', compute:'#aebafe', forecast:'#ffca83', verify:'#82ddb0', learn:'#ccacf9'
 };
 const turns=Array.from({length:97},(_,i)=>i*tau/96);
 const major=124, minor=49;
 function draw(ctx,{w,h,angle,stage,available,evidence,matched,trace,reduceMotion,now,stageTone}){
  const scale=Math.min(w/590,h/470);
  const project=(x,y,z)=>{
   const yawDepth=z*Math.cos(angle)+x*Math.sin(angle);
   const depth=.92*yawDepth+.32*y;
   const k=720/(720-depth);
   return {x:w*.49+(x*Math.cos(angle)-z*Math.sin(angle))*scale*k,y:h*.48+(.95*y-.31*yawDepth)*scale*k,z:depth};
  };
  const torus=(u,v)=>{
   const radius=major+minor*Math.cos(v);
   return project(.83*radius*Math.cos(u)+.65*minor*Math.sin(v),radius*Math.sin(u),
    minor*Math.sin(v)-.56*radius*Math.cos(u));
  };
  const stroke=(points,color,width,dash=[])=>{
   if(points.length<2)return;
   ctx.beginPath();ctx.moveTo(points[0].x,points[0].y);
   for(let i=1;i<points.length;i++)ctx.lineTo(points[i].x,points[i].y);
   ctx.strokeStyle=color;ctx.lineWidth=width;ctx.setLineDash(dash);ctx.stroke();ctx.setLineDash([]);
  };
  const dot=(p,color,r)=>{ctx.fillStyle=color;ctx.beginPath();ctx.arc(p.x,p.y,r,0,tau);ctx.fill()};
  const label=(p,value,color,align='left')=>{
   ctx.font='600 '+Math.max(10,12*scale)+'px ui-monospace, monospace';
   ctx.textAlign=align;ctx.textBaseline='middle';ctx.fillStyle=color;
   ctx.fillText(value,p.x,p.y);
  };
  const middle=project(0,0,0);
  ctx.save();
  for(let x=middle.x%24;x<w;x+=24)stroke([{x,y:0},{x,y:h}],'#20304766',.65);
  for(let y=middle.y%24;y<h;y+=24)stroke([{x:0,y},{x:w,y}],'#20304766',.65);
  stroke([{x:0,y:middle.y},{x:w,y:middle.y}],'#4255737a',.8,[4,5]);
  stroke([{x:middle.x,y:0},{x:middle.x,y:h}],'#4255737a',.8,[4,5]);
  const glow=ctx.createRadialGradient(middle.x,middle.y,8,middle.x,middle.y,200*scale);
  glow.addColorStop(0,'#3678a216');glow.addColorStop(.7,'#3d64b01d');glow.addColorStop(1,'#05081600');
  ctx.fillStyle=glow;ctx.fillRect(0,0,w,h);
  for(let lane=0;lane<22;lane++){
   const v=lane*tau/22;
   stroke(turns.map(u=>torus(u,v)),'#8bb7ef52',.68);
   stroke(turns.map(u=>torus(u,v+u*(lane%2===0?2:-2))),
    lane%3===0?'#9deae44f':'#b7cafa40',.68);
  }
  for(let lane=0;lane<30;lane++){
   const u=lane*tau/30,v=lane*2.399963;
   stroke(turns.filter((_,i)=>i%4===0).map(t=>torus(u,t)),'#a3beff36',.6);
   const p=torus(u,v);
   dot(p,p.z>0?'#d8edffb5':'#a1c6e560',lane%8===0?1.8:1);
  }
  const gates={
   trades:project(-269,-124,0),liquidity:project(-273,-17,0),candles:project(-268,100,0),
   collect:torus(3.35,.3), compute:torus(4.72,1.25),
   forecast:project(245,-83,0),verify:torus(.71,.2),learn:torus(1.43,1.35),
   liquidityContext:torus(2.75,.4),quote:project(-269,-124,0),
   discovery:project(243,-150,0),tape:project(-255,153,0),sessions:project(200,81,0),ranking:project(241,137,0),news:project(104,-184,0),mood:project(25,188,0),newsContext:torus(5.3,1.25),moodContext:torus(1.04,.65)
  };
  const names={news:'NEWS',mood:'SENTIMENT',discovery:'DEX DISCOVERY',tape:'TRADE TAPE',sessions:'SESSIONS',ranking:'RANKINGS',trades:'TRADES',liquidity:'DEPTH',candles:'CANDLES',collect:'COLLECT',compute:'MODEL',
   forecast:'FORECAST',verify:'VERIFY',learn:'LEARN'};
  const segments=[
   ['trades','collect'],['quote','collect'],['liquidity','liquidityContext'],['candles','collect'],
   ['news','newsContext'],['mood','moodContext'],['candles','mood'],['discovery','tape'],['trades','tape'],['sessions','ranking'],['collect','compute'],['compute','forecast'],['forecast','verify'],['verify','learn'],['learn','compute']
  ];
  for(const [from,to] of segments){
   if(from==='quote')continue;
   const ready=available[from]??(to==='forecast'?matched:false);
   stroke([gates[from],gates[to]],ready?colors[from]:'#647da481',ready?1.3:.9,ready?[]:[3,5]);
  }
  const observed=(values,valueOf,start,length,color)=>{
   const peak=values.reduce((max,item)=>Math.max(max,Math.abs(valueOf(item))||0),0);
   if(!peak)return;
   values.forEach((item,i)=>{
    const magnitude=Math.abs(valueOf(item))/peak;
    if(!Number.isFinite(magnitude))return;
    const u=start+length*i/Math.max(1,values.length-1);
    const v=.64+magnitude*1.25;
    dot(torus(u,v),typeof color==='function'?color(item):color,1.15+magnitude*1.45);
   });
  };
  observed(evidence.trades,t=>Number(t.notional),2.85,1.45,t=>t.side==='sell'?'#ff826f':'#66ecc0');
  const size=level=>Number(Array.isArray(level)?level[1]:level?.quantity??level?.size);
  observed(evidence.bids.slice(0,14),size,1.6,.7,'#66e8b9');
  observed(evidence.asks.slice(0,14),size,2.28,.65,'#e98c8d');
  observed(evidence.candles,c=>Number(c.c)-Number(c.o),4.2,1.4,c=>c.c<c.o?'#ff826f':'#b3cfff');
  let activeNode=null;
  if(trace){
   const route=trace.path.map(id=>gates[id]);
   const progress=trace.progress??(reduceMotion?1:Math.min(1,Math.max(0,(now-trace.at)/trace.duration)));
   const step=progress*(route.length-1);
   const index=Math.min(route.length-2,Math.floor(step));
   const a=route[index],b=route[index+1],t=step-index;
   activeNode=trace.path[t>.83?index+1:index];
   stroke(route.slice(0,index+1),trace.color,1.6);
   stroke([a,b],trace.color,.9,[3,4]);
   const tail=Array.from({length:12},(_,i)=>{
    const s=Math.max(0,t-(11-i)*.022);
    const ripple=reduceMotion?0:Math.sin(i*1.8+now/65)*Math.sin(i*Math.PI/11)*3;
    return {x:a.x+(b.x-a.x)*s,y:a.y+(b.y-a.y)*s+ripple};
   });
   ctx.shadowColor=trace.color;ctx.shadowBlur=18;
   stroke(tail,trace.color,2.2);dot(tail.at(-1),trace.color,4.6);ctx.shadowBlur=0;
  }
  const hits=[];
  for(const [id,name] of Object.entries(names)){
   const p=gates[id],source=Object.hasOwn(available,id);
   const tone=id===activeNode?trace.color:id===stage&&stageTone?stageTone:source&&!available[id]?'#8e9eac':colors[id];
   dot(p,'#060b12',7);dot(p,tone,id===activeNode?6:id===stage?5:3.2);
   label({x:p.x,y:p.y-14},name,tone,source?'left':'center');
   hits.push({x:p.x,y:p.y-6,radius:22,kind:id==='ranking'||id==='tape'||id==='sessions'||id==='discovery'||id==='news'||id==='mood'?'table':source?'source':'stage',id});
  }
  ctx.restore();
  return {hits,gates};
 }
 const stages={
  monitor:['collect','جلب البيانات'],archive:['collect','أرشفة الشموع'],
  evidence:['collect','جمع الأدلة'],research:['compute','إعادة التدريب'],
  audit:['verify','قياس التوقعات'],governance:['learn','مراجعة اعتماد النموذج'],
  diagnosis:['learn','تشخيص النموذج'],multi_asset_governance:['forecast','توقعات الأصول'],
  forecast_health:['verify','فحص التوقعات'],production_smoke:['verify','فحص الموقع'],
  dashboard:['forecast','نشر نتائج اللوحة'],
 };
 const byId=id=>document.getElementById(id);
 const formatTime=new Intl.DateTimeFormat('ar-IQ',{dateStyle:'short',timeStyle:'medium',timeZone:'Asia/Baghdad'});
 const marketNumber=new Intl.NumberFormat('en-US',{maximumSignificantDigits:8});
 const integer=new Intl.NumberFormat('ar-IQ');
 const palette={success:'#8ef0c7',failure:'#ff9098',handoff:'#86dfff'};
 let timeline=[],cursor=null,playTimer=null,loading=false,cursorStarted=0;
 const notify=()=>document.dispatchEvent(new Event('stamp-observatory-frame'));
 const formatDate=value=>Number.isFinite(Date.parse(value))?formatTime.format(Date.parse(value)):'—';
 function buildTimeline(rows){
  const items=[];
  function add(row){
   if(Number.isFinite(Date.parse(row.when)))items.push(row);
  }
  for(const row of Array.isArray(rows)?rows:[]){
   const pair=Object.hasOwn(stages,row?.stage)?stages[row.stage]:null;
   if(!pair)continue;
   if(row.status==='success'||row.status==='failure'){
    const [node,title]=pair;
    add({node,title,when:row.finished_utc,status:row.status});
   }
   for(const edge of Array.isArray(row.handoffs)?row.handoffs:[]){
    const from=Object.hasOwn(stages,edge?.from)?stages[edge.from]:null;
    const to=Object.hasOwn(stages,edge?.to)?stages[edge.to]:null;
    if(!from||!to||typeof edge.artifact!=='string')continue;
    add({node:to[0],route:from[0]===to[0]?null:[from[0],to[0]],
     title:'من '+from[1]+' إلى '+to[1]+' · '+edge.artifact,when:edge.observed_utc,status:'handoff'});
   }
  }
  return items.sort((a,b)=>Date.parse(a.when)-Date.parse(b.when)).slice(-120);
 }
 function activeEvent(){return cursor===null?null:timeline[cursor]||null}
 function playback(now=performance.now(),reduceMotion=false){
  const event=activeEvent();
  if(!event)return null;
  const color=palette[event.status];
  const progress=reduceMotion?1:Math.min(1,Math.max(0,(now-cursorStarted)/850));
  return {stage:event.node,color,animating:!!event.route&&progress<1,
   trace:event.route?{path:event.route,color,progress}:null};
 }
 function refreshControls(){
  const range=byId('projectTime'),event=activeEvent();
  range.max=String(Math.max(0,timeline.length-1));
  range.value=String(cursor??Math.max(0,timeline.length-1));
  range.disabled=!timeline.length;
  range.setAttribute('aria-valuetext',event?event.title+' · '+formatDate(event.when):'الآن');
  byId('projectLive').setAttribute('aria-pressed',String(cursor===null));
  byId('projectPlay').disabled=!timeline.length;
  byId('projectPlay').textContent=playTimer===null?'إعادة التشغيل':'إيقاف الإعادة';
  byId('projectEvent').textContent=event?
   ({success:'اكتمل',failure:'تعثّر',handoff:'انتقال بيانات موثّق'}[event.status]+' · '+event.title+' · '+formatDate(event.when)+' بغداد'):
   (timeline.length?integer.format(timeline.length)+' حدثًا محفوظًا · حرّك المؤشر لاستعراضها':'لا توجد أحداث مسجّلة في الأرشيف.');
  notify();
 }
 function stopPlayback(){
  if(playTimer!==null)window.clearInterval(playTimer);
  playTimer=null;
 }
 function metric(id,value){
  byId(id).textContent=Number.isSafeInteger(value)&&value>=0?integer.format(value):'—';
 }
 const compare={rows:[],currency:'USD'};
 function paintComparison(){
  const select=byId('blueForecast'),row=compare.rows[Number(select.value)];
  const measured=Number.isFinite(row?.actual_price)&&['evaluated','evaluated_historical'].includes(row.status);
  const predicted=Number.isFinite(row?.predicted_price);
  const displayed=value=>marketNumber.format(value)+' '+compare.currency;
  byId('bluePredicted').textContent=predicted?displayed(row.predicted_price):'—';
  byId('blueMeasured').textContent=measured?displayed(row.actual_price):'—';
  const error=predicted&&measured&&row.actual_price>0?(row.predicted_price/row.actual_price-1)*100:null;
  byId('blueCompareStatus').textContent=!row?'لا توجد سجلات للمقارنة.':!measured?'لا يوجد قياس لهذا التوقع في الأرشيف.':'الفرق النسبي: '+(error===null?'—':error.toFixed(2)+'%')+' · '+formatDate(row.measurement_time_utc)+(row.status==='evaluated_historical'?' · شمعة مؤرشفة':'');
  const canvas=byId('blueBeams'),ctx=canvas.getContext('2d');
  if(!ctx)return;
  const {width,height}=canvas.getBoundingClientRect(),ratio=Math.min(devicePixelRatio||1,2);
  canvas.width=Math.round(width*ratio);canvas.height=Math.round(height*ratio);
  ctx.setTransform(ratio,0,0,ratio,0,0);
  if(!predicted||!Number.isFinite(row.reference_price)||!width||!height)return;
  const values=[row.reference_price,row.predicted_price];
  if(measured)values.push(row.actual_price);
  const lo=Math.min(...values),hi=Math.max(...values);
  const level=value=>hi===lo?height/2:height-13-(value-lo)/(hi-lo)*(height-26);
  function beam(value,color){
   ctx.beginPath();ctx.moveTo(14,level(row.reference_price));ctx.lineTo(width-14,level(value));
   ctx.strokeStyle=color;ctx.shadowColor=color;ctx.shadowBlur=8;ctx.lineWidth=2;ctx.stroke();
   ctx.fillStyle=color;ctx.beginPath();ctx.arc(width-14,level(value),3.4,0,Math.PI*2);ctx.fill();
  }
  beam(row.predicted_price,'#8cecff');
  if(measured)beam(row.actual_price,'#ffd56a');
 }
 function paintWorkspace(data){
  const lab=data.laboratory||{};
  byId('blueLabState').textContent=({healthy:'سليم',degraded:'يحتاج متابعة',unavailable:'غير متاح'})[lab.status]||'—';
  metric('blueLabProposals',lab.proposals);metric('blueLabEvaluated',lab.evaluated);
  byId('blueLabAudit').textContent=formatDate(lab.audited_at_utc);
  const select=byId('blueForecast'),current=compare.rows[Number(select.value)];
  compare.currency=data.currency||'USD';
  compare.rows=(Array.isArray(data.comparison)?data.comparison:[]).filter(row=>Number.isFinite(row?.predicted_price));
  select.replaceChildren();
  compare.rows.forEach((row,index)=>{
   const option=document.createElement('option');option.value=index;
   option.textContent=row.horizon+' · '+formatDate(row.due_utc)+(Number.isFinite(row.actual_price)?' · مقاس':'');
   select.append(option);
  });
  const previous=compare.rows.findIndex(row=>current&&row.horizon===current.horizon&&row.created_utc===current.created_utc&&row.due_utc===current.due_utc);
  const measured=compare.rows.findIndex(row=>Number.isFinite(row.actual_price));
  select.disabled=!compare.rows.length;
  select.value=String(previous>=0?previous:Math.max(measured,0));
  paintComparison();
 }
 function paintResults(data){
  const previous=activeEvent();
  timeline=buildTimeline(data.stages);
  if(previous){
   const matched=timeline.findIndex(event=>event.when===previous.when&&event.title===previous.title);
   if(matched<0)stopPlayback();
   cursor=matched<0?null:matched;
  }
  byId('projectStatus').textContent=Number.isFinite(Date.parse(data.recorded_at_utc))?
   'آخر أرشيف تشغيل · '+formatDate(data.recorded_at_utc)+' بغداد':'توقيت الأرشيف غير متاح';
  byId('projectCycle').textContent=data.passed===true?'ناجحة':data.passed===false?'تعثّرت':'غير متاحة';
  byId('projectCycle').dataset.result=data.passed===true?'success':data.passed===false?'failure':'unknown';
  metric('projectIssued',data.issued);metric('projectMeasured',data.measured);metric('projectApproved',data.approved);
  const run=byId('projectRun');
  run.hidden=!/^[0-9]+$/.test(String(data.run));
  if(!run.hidden)run.href='https://github.com/mosulonsol-max/STAMP/actions/runs/'+data.run;
  const outputs=byId('projectForecasts');outputs.replaceChildren();
  for(const key of ['1h','4h','24h','7d']){
   const item=data.forecasts?.[key];
   if(!item||typeof item.predicted_price!=='number'||!Number.isFinite(item.predicted_price))continue;
   const card=document.createElement('div'),name=document.createElement('span'),value=document.createElement('strong'),stamp=document.createElement('small');
   card.className='project-forecast';name.textContent=key;value.dir='ltr';
   value.textContent=marketNumber.format(item.predicted_price)+' '+(item.currency||'');
   stamp.textContent=(item.forecast_class==='approved_internal_model'?'بحثي معتمد':'تجريبي')+' · موعد القياس '+formatDate(item.due_at_utc);
   card.append(name,value,stamp);outputs.append(card);
  }
  const measurements=byId('projectMeasurements');
  measurements.replaceChildren();
  for(const item of Array.isArray(data.recent_measurements)?data.recent_measurements:[]){
   if(!Number.isFinite(item?.actual_price))continue;
   const line=document.createElement('li'),values=document.createElement('bdi'),time=document.createElement('small');
   const forecast=Number.isFinite(item.predicted_price)?marketNumber.format(item.predicted_price):'—';
   values.textContent=marketNumber.format(item.actual_price)+' '+(data.currency||'');
   time.textContent='توقّع '+forecast+' · '+formatDate(item.measurement_time_utc)+
    (item.status==='evaluated_historical'?' · قياس من شمعة مؤرشفة':'');
   line.append(document.createTextNode((item.horizon||'')+' · '),values,time);
   measurements.append(line);
  }
  byId('projectMeasurementSection').hidden=!measurements.childElementCount;
  paintWorkspace(data);
  refreshControls();
 }
 async function updateProject(){
  if(loading||document.hidden)return;
  loading=true;
  try{
   const response=await fetch('/api/observatory',{credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(9000)});
   if(!response.ok)throw new Error('unavailable');
   paintResults(await response.json());
  }catch{
   if(!timeline.length)byId('projectStatus').textContent='تعذّر تحميل سجل المشروع.';
  }finally{loading=false}
 }
 if(byId('projectTime')){
  byId('blueForecast').addEventListener('change',paintComparison);
  new ResizeObserver(paintComparison).observe(byId('blueBeams'));
  byId('projectTime').addEventListener('input',event=>{stopPlayback();cursor=Number(event.target.value);cursorStarted=performance.now();refreshControls()});
  byId('projectLive').addEventListener('click',()=>{stopPlayback();cursor=null;refreshControls()});
  byId('projectPlay').addEventListener('click',()=>{
   if(playTimer!==null){stopPlayback();refreshControls();return}
   cursor=0;cursorStarted=performance.now();
   playTimer=window.setInterval(()=>{
    if(cursor+1<timeline.length){cursor+=1;cursorStarted=performance.now()}else stopPlayback();
    refreshControls();
   },1050);
   refreshControls();
  });
  updateProject();
  window.setInterval(updateProject,30000);
 }
 window.StampSpine={draw,playback};
})();
