import test from 'node:test';
import assert from 'node:assert/strict';
import {timelineEvents,forecastEvents,mergeEvents,telegram,deliverQueued} from './worker.mjs';
const at='2026-12-12T04:09:55Z', url='https://x.com/thsottiaux/status/2131602423676641488';
const row={group:'reset',scope:'global',id:'2131602423676641488',url,announced_at:at,summary:'Reset landed.',announcement_state:'none',confirmed:false};
test('confirmation is independent of the announcement flag',()=>{
  assert.equal(timelineEvents([row])[0].kind,'confirmed');
  assert.equal(timelineEvents([{...row,summary:'Reset has not landed yet.'}]).length,0);
  assert.equal(timelineEvents([{...row,scope:'banked'}]).length,0);
});
test('forecast validates provenance and ignores expired promises',()=>{
  const primary_post={id:row.id,url,at,quote:'Reset landed.'};
  assert.equal(forecastEvents({official_signal:null,context:{primary_post}},Date.parse(at)).length,1);
  assert.equal(forecastEvents({official_signal:null,context:{primary_post:{...primary_post,url:'https://invalid.test/'}}},Date.parse(at)).length,0);
  assert.equal(forecastEvents({official_signal:{url,window:{end_at:at}}},Date.parse(at)+1).length,0);
});
test('deduplicates two reports of the same confirmation and does not replay old events',()=>{
  const e=timelineEvents([row])[0], now=Date.parse(at)+2000;
  assert.equal(mergeEvents({events:[]},[e,e],e.at-100,now).length,1);
  assert.equal(mergeEvents({events:[]},[e,{...e,key:'different',at:e.at+1000}],e.at-100,now).length,1);
  assert.equal(mergeEvents({events:[]},[e],e.at,now).length,0);
  const prior={...e,sent:at};
  assert.deepEqual(mergeEvents({events:[prior]},[e],e.at-100,now),[prior]);
});

test('a failed Telegram send does not replay accepted email',async()=>{
  const events=[{key:'one'}], log=[], channels=['email','telegram'];
  assert.equal(await deliverQueued(events,channels,100,async channel=>{log.push(channel);if(channel==='telegram')throw Error('temporary');}),true);
  assert.equal(await deliverQueued(events,channels,200,async channel=>{log.push(channel);}),false);
  assert.deepEqual(log,['email','telegram','telegram']);
});
test('Telegram requires provider acceptance and never follows redirects',async()=>{
  const env={TELEGRAM_BOT_TOKEN:'123456:abcdefghijklmnopqrstuv', TELEGRAM_CHAT_ID:'123456'};
  const r=await telegram(env,{text:'test'},async (u,o)=>{
    assert.equal(new URL(u).hostname,'api.telegram.org');
    assert.equal(o.redirect,'manual');
    assert.deepEqual(JSON.parse(o.body),{chat_id:'123456',text:'test',link_preview_options:{is_disabled:true}});
    return new Response(JSON.stringify({ok:true,result:{message_id:7}}));
  });
  assert.deepEqual(r,{ok:true,id:7});
  assert.deepEqual(await telegram(env,{text:'test'},async()=>new Response('{"ok":false}',{status:429})),{ok:false,status:429});
});
