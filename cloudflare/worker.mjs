const CODEX = 'https://codex-reset.com/';
const AG = 'https://antigravityreset.com/';
const TIBO = /^https:\/\/x\.com\/thsottiaux\/status\/(\d+)$/i;
const VARUN = /^https:\/\/(?:www\.)?(?:x|twitter)\.com\/_mohansolo\/status\/(\d+)(?:[/?#].*)?$/i;
const DAY = 86400000, HALF_HOUR = 1800000;
const titles = { forecast: '重置预告', confirmed: '重置已确认', notice: '新重置公告' };
const date = value => value ? Date.parse(value) : NaN;
const iso = value => new Date(value).toISOString();
const postTime = id => /^\d{17,21}$/.test(id) ? Number((BigInt(id) >> 22n) + 1288834974657n) : NaN;
const bj = epoch => new Date(epoch + 8 * 3600000).toISOString().slice(0, 16).replace('T', ' ') + ' 北京时间';
const clean = input => String(input || '').replace(/https?:\/\/[^\s]+/g,'').replace(/\s+/g,' ').trim().slice(0, 450);
const explicitDone = s => /\b(?:reset (?:has )?landed|reset (?:is |was |has been )?(?:complete(?:d)?|done)|(?:finished|completed) (?:the |this )?reset)\b/i.test(s)
  && !/\b(?:not|hasn't|has not|once|when|if|might|could|hope)\b.{0,35}\b(?:landed|done|complet\w*|reset)\b/i.test(s);
function event(product, kind, id, at, source, post, summary, target) {
  return { product, kind, key: product + ':' + kind + ':' + id, at, source, post, summary: clean(summary), target };
}
export function timelineEvents(rows) {
  const events = [];
  for (const row of rows) {
    if (row.group !== 'reset' || row.scope !== 'global' || !row.id) continue;
    const post = TIBO.test(row.url ?? '') ? row.url : null;
    const seen = date(row.observed_at), at = date(row.announced_at) || date(row.effective_at);
    const saysDone = post && explicitDone(clean(row.summary));
    if (saysDone || (row.confirmed === true && Number.isFinite(seen))) {
      events.push(event('Codex','confirmed',row.id,Number.isFinite(seen) ? seen : at,CODEX,post,saysDone ? row.summary : '追踪站记录了公开重置。'));
    }
    if (post && row.announcement_state === 'announced' && !saysDone) {
      const posted = postTime(post.match(TIBO)[1]) || at;
      const w = row.official_window;
      const target = date(w?.target_at);
      events.push(event('Codex',w?.target_at || /\b(?:tomorrow|lands by|reset at|reset by)\b/i.test(clean(row.summary)) ? 'forecast' : 'notice',row.id,posted,CODEX,post,row.summary,Number.isFinite(target) ? target : null));
    }
  }
  return events;
}
export function forecastEvents(d, now) {
  if (!Object.hasOwn(d, 'official_signal')) throw Error('forecast-schema');
  const e = [], s = d.official_signal;
  const post = s?.url;
  const end = date(s?.window?.end_at);
  if (s && TIBO.test(post ?? '') && !(end <= now)) {
    const id = post.match(TIBO)[1];
    const target = date(s.window?.target_at);
    e.push(event('Codex','forecast',id,postTime(id),CODEX,post,s.summary,Number.isFinite(target) ? target : null));
  }
  const p = d.context?.primary_post;
  if (p?.id && TIBO.test(p.url ?? '') && explicitDone(clean(p.quote)))
    e.push(event('Codex','confirmed',p.id,date(p.at),CODEX,p.url,p.quote));
  return e;
}
const sortEvents = (a,b) => a.at-b.at || a.key.localeCompare(b.key);
export function mergeEvents(state, incoming, cutoff, now) {
  const old = state.events.filter(x => x.at >= now - 7*DAY);
  const entries = new Map(old.map(x => [x.key,x]));
  for (const e of incoming.filter(x => x.at > cutoff && x.at <= now + 60000 && x.at >= now-7*DAY).sort(sortEvents)) {
    if (entries.has(e.key)) continue;
    if (e.product === 'Codex' && e.post && [...entries.values()].some(x => x.product === e.product && x.post === e.post && x.kind !== 'confirmed' && e.kind !== 'confirmed')) continue;
    if (e.kind === 'confirmed' && [...entries.values()].some(x => x.kind === e.kind && x.product === e.product && Math.abs(x.at-e.at) <= HALF_HOUR)) continue;
    entries.set(e.key,e);
  }
  return [...entries.values()].sort(sortEvents).slice(-100);
}
async function fetchSource(url, accept) {
  const res = await fetch(url,{signal:AbortSignal.timeout(12000),headers:{accept},redirect:'follow'});
  if (!res.ok) throw Error('HTTP_' + res.status);
  return res;
}
async function antiEvents() {
  const res = await fetchSource(AG,'text/html'), ids = new Set();
  const out = new HTMLRewriter().on('a[href]',{element(a) {
    const m = VARUN.exec(a.getAttribute('href') ?? '');
    if(m) ids.add(m[1]);
  }}).transform(res);
  const reader = out.body.getReader();
  for (let n=0;;) {
    const part = await reader.read();
    if(part.done) break;
    if((n+=part.value.byteLength)>400000) {await reader.cancel();throw Error('antigravity-too-large');}
  }
  if(!ids.size) throw Error('antigravity-schema');
  return {count:ids.size,events:[...ids].map(id=>event('Antigravity','notice',id,postTime(id),AG,'https://x.com/_mohansolo/status/'+id,'发现新的公开公告，具体时间以原帖为准。'))};
}
async function readSources(now) {
  const sources = {
    timeline: async()=>{const d=await (await fetchSource(CODEX+'api/timeline?group=reset&limit=50','application/json')).json();if(!Array.isArray(d.events)||!d.events.length || d.events.length>250) throw Error('timeline-schema');return {count:d.events.length,events:timelineEvents(d.events)}},
    forecast: async()=>{const d=await (await fetchSource(CODEX+'api/forecast','application/json')).json();const events=forecastEvents(d,now);return {count:events.length,events}},
    antigravity: antiEvents
  };
  const result = await Promise.all(Object.entries(sources).map(async ([name,fn])=> {
    try{return {name,...await fn()}}catch(e){return {name,error:/^HTTP_\d+$/.test(e.message) ? e.message : 'unreadable',events:[]}}
  }));
  return { sources:Object.fromEntries(result.map(x=>[x.name,x.error ?? x.count])), events:result.flatMap(x=>x.events) };
}
function message(e) {
  const subject=e.product+' · '+titles[e.kind];
  return {subject,text:[subject,e.target ? '预告时间：'+bj(e.target) : null,
    '消息时间：'+bj(e.at),e.summary,e.post ? '原帖：'+e.post : null,
    '追踪站：'+e.source,'公开重置不代表个人账户额度已刷新。'].filter(Boolean).join('\n\n')};
}
async function deliver(env, mail) {
  return env.EMAIL.send({to:env.EMAIL_TO,from:{email:env.EMAIL_FROM,name:'Reset Monitor'},subject:mail.subject,text:mail.text});
}
export async function telegram(env, mail, request = fetch) {
  const token = env.TELEGRAM_BOT_TOKEN, chat = env.TELEGRAM_CHAT_ID;
  if (!/^\d+:[A-Za-z0-9_-]{20,}$/.test(token ?? '') || !/^-?\d{4,20}$/.test(chat ?? '')) throw new Error('telegram-not-configured');
  try {
    const response = await request('https://api.telegram.org/bot' + token + '/sendMessage', {
      method:'POST', redirect:'manual', signal:AbortSignal.timeout(10000),
      headers:{'content-type':'application/json'},
      body:JSON.stringify({chat_id:chat,text:mail.text,link_preview_options:{is_disabled:true}})
    });
    const data=await response.json();
    if (!response.ok || data.ok !== true || !Number.isInteger(data.result?.message_id)) return {ok:false,status:response.status};
    return {ok:true,id:data.result.message_id};
  } catch { return {ok:false,status:null}; }
}
export async function deliverQueued(events, channels, now, dispatch) {
  let failed = false;
  for (const e of events.filter(x=>channels.some(c=>!x.delivered?.[c])).slice(0,4)) {
    e.delivered ??= {};
    for (const channel of channels) {
      if(e.delivered[channel]) continue;
      try { await dispatch(channel,e); e.delivered[channel]=iso(now); }
      catch { failed=true; console.error('reset-delivery-error:' + channel); }
    }
  }
  return failed;
}
async function tick(env, now) {
  const data=await readSources(now);
  console.log(JSON.stringify({mode:env.LIVE==='yes'?'live':'dry-run',sources:data.sources,at:iso(now)}));
  await env.STATE.put('last_probe',JSON.stringify({at:iso(now),sources:data.sources,mode:env.LIVE==='yes'?'live':'dry-run'}));
  if (env.LIVE === 'yes') {
    const cutoff=date(env.CUTOVER_AT);
    if(!Number.isFinite(cutoff)) throw Error('cutover-not-configured');
    const prev=await env.STATE.get('outbox',{type:'json'}) ?? {events:[]};
    const merged=mergeEvents(prev,data.events,cutoff,now);
    const previousJSON=JSON.stringify(prev.events);
    const channels=env.TELEGRAM_LIVE==='yes' ? ['email','telegram'] : ['email'];
    const failed=await deliverQueued(merged,channels,now,async(channel,e)=>{
      if(channel==='email') await deliver(env,message(e));
      else if(!(await telegram(env,message(e))).ok) throw Error('telegram-rejected');
    });
    if(JSON.stringify(merged)!==previousJSON) await env.STATE.put('outbox',JSON.stringify({events:merged}));
    if(failed) throw Error('notification-awaiting-retry');
  }
  if(Object.values(data.sources).some(x=>typeof x!=='number')) throw Error('reset-source-incomplete');
}
export default {
  async scheduled(controller,env) { await tick(env,Date.now()) },
  async fetch(req,env){
    if(!env.PROBE_KEY || req.headers.get('authorization')!=='Bearer '+env.PROBE_KEY) return new Response(null,{status:404});
    const path=new URL(req.url).pathname;
    if(req.method==='GET' && path==='/diagnose'){
      const data=await readSources(Date.now());
      return Response.json({sources:data.sources,classified:data.events.reduce((a,e)=>(a[e.kind]=(a[e.kind]||0)+1,a),{}),cron:await env.STATE.get('last_probe',{type:'json'})},{headers:{'cache-control':'no-store'}});
    }
    if(req.method==='POST' && path==='/test-telegram' && env.TELEGRAM_LIVE!=='yes'){
      try{
        const v=await telegram(env,{text:'重置提醒迁移测试：这是一条 Cloudflare Worker 测试消息，不代表 Codex 或 Antigravity 已重置。'});
        return Response.json({accepted:v.ok,providerStatus:v.status ?? null,messageId:v.id ?? null},{status:v.ok?200:502,headers:{'cache-control':'no-store'}});
      }catch{return Response.json({accepted:false,reason:'telegram-not-configured'},{status:503});}
    }
    if(req.method==='POST' && path==='/test-email' && env.LIVE!=='yes'){
      try{
        const v=await deliver(env,{subject:'重置提醒迁移测试',text:'这是一封 Cloudflare Worker 测试邮件，不代表 Codex 或 Antigravity 已重置。收到后请在小 sy 对话里告诉我。'});
        return Response.json({accepted:true,messageId:v?.messageId ?? null},{headers:{'cache-control':'no-store'}});
      }catch(e){return Response.json({accepted:false,code:typeof e.code==='string' ? e.code.slice(0,70) : null},{status:502});}
    }
    return new Response(null,{status:404});
  }
};
