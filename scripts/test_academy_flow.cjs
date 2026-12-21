'use strict';
const assert = require('node:assert/strict');
global.window = global;
let visible=false, uid=9, complete=false, signup=0, tour=0, send, writes=[];
const root={classList:{add(){visible=true},remove(){visible=false}},replaceChildren(){}};
let stage='welcome', skipped=false, started=false, fail=false;
const sequence=['welcome','goals','swipe','match','signup','tour_modes','tour_card','tour_actions','tour_filters','tour_nav','done'];
window.academyIntro={render(el,s,cb){assert.equal(el,root);send=cb}};
window.academyTour={render(s,cb){tour++;send=cb},close(){}};
require('../web/static/webapp/academy-flow.js');
assert.equal(typeof academyFlow,'function');
const controller=academyFlow({root,user:()=>({id:uid,is_complete:complete}),blocked:()=>false,
 signup:()=>signup++,explore:()=>{},toast:()=>{},balance:()=>{},goal:()=>{},
 api:async(url,o)=>{
 assert.equal(url,'/api/webapp/academy');
 if(o?.body){const p=JSON.parse(o.body);writes.push(p.action);if(fail)return {_httpOk:false};
 assert.equal(p.expected_step,stage);started=true;
 if(p.action==='skip')skipped=true;else if(p.action==='resume')skipped=false;
 else stage=sequence[sequence.indexOf(stage)+1];}
 return {_httpOk:true,step:stage,skipped,started,goals:['projects'],completed:[],earned:0,awarded:0};
 }});
(async()=>{
 complete=true;await controller.open(false);assert(!visible);
 complete=false;await controller.open(false);assert(visible);
 fail=true;await send('next');assert.equal(stage,'welcome');assert(visible);fail=false;
 await Promise.all([send('next'),send('next')]);assert.equal(stage,'goals');
 await send('goals',['projects']);await send('skip');assert(!visible);
 await controller.open(false);assert(!visible);await controller.open(true);assert(visible);
 await send('swipe');await send('next');await send('signup');assert.equal(signup,1);assert(!visible);
 complete=true;await controller.registered();assert.equal(tour,1);
 for(let i=0;i<5;i++)await send('next');assert.equal(stage,'done');assert.equal(tour,5);
 const count=writes.length;await controller.open(true);assert(visible);await send('next');assert.equal(writes.length,count);
 const stale=send;uid=11;await stale('goals',['career']);assert.equal(writes.length,count);
 console.log('PASS academy lifecycle');
})().catch(e=>{console.error(e);process.exitCode=1});
