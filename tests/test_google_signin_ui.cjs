const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function events() {
  const handlers = new Map();
  return {
    hidden: false,
    addEventListener(name, fn) { if (!handlers.has(name)) handlers.set(name, new Set()); handlers.get(name).add(fn); },
    removeEventListener(name, fn) { if (handlers.has(name)) handlers.get(name).delete(fn); },
    fire(name) { for (const fn of [...(handlers.get(name) || [])]) fn(); },
    count() { return [...handlers.values()].reduce((n, entries) => n + entries.size, 0); }
  };
}

function fixture(post) {
  const window = events(), document = events(), timers = new Map();
  const result = {connected:0, ended:[], messages:[], requests:0};
  let tick = 1000, serial = 0;
  const context = vm.createContext({
    ACT:{}, page(){}, window, document, Date:{now:() => tick},
    setTimeout(fn, delay) { const id = ++serial; timers.set(id, {fn, delay}); return id; },
    clearTimeout(id) { timers.delete(id); },
    POST: async (...args) => { result.requests++; return post(...args); }
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../web/music.js'),'utf8'), context);
  const stop = context.watchGoogleSignIn({flow_id:'test-flow',interval:5,expires:100000}, {
    connected() { result.connected++; }, ended(message) { result.ended.push(message); },
    status(message) { result.messages.push(message); }
  });
  return {window, document, timers, result, stop, setTime(value) { tick = value; }};
}
const settle = () => new Promise(resolve => setImmediate(resolve));

test('returning from Google checks immediately without a manual page refresh', async () => {
  const f = fixture(async () => ({state:'connected'}));
  assert.equal(f.result.requests,0);
  f.window.fire('focus'); await settle();
  assert.equal(f.result.connected,1);
  assert.equal(f.result.requests,1);
  assert.equal(f.timers.size,0);
  assert.equal(f.window.count() + f.document.count(),0);
});

test('visibility restoration checks status, but hidden tabs do not force extra requests', async () => {
  const f = fixture(async () => ({state:'pending',interval:5}));
  f.document.hidden = true; f.document.fire('visibilitychange'); await settle();
  assert.equal(f.result.requests,0);
  f.document.hidden = false; f.document.fire('visibilitychange'); await settle();
  assert.equal(f.result.requests,1);
  f.stop();
});

test('simultaneous focus events serialize requests and complete only once', async () => {
  let resolve;
  const f = fixture(() => new Promise(r => {resolve=r;}));
  f.window.fire('focus'); f.document.fire('visibilitychange'); f.window.fire('pageshow');
  assert.equal(f.result.requests,1);
  resolve({state:'connected'}); await settle();
  f.window.fire('focus'); await settle();
  assert.equal(f.result.connected,1);
  assert.equal(f.result.requests,1);
});

test('cancelling a dialog ignores an outstanding sign-in response and removes timers', async () => {
  let resolve;
  const f = fixture(() => new Promise(r => {resolve=r;}));
  f.window.fire('focus'); f.stop();
  resolve({state:'connected'}); await settle();
  assert.equal(f.result.connected,0);
  assert.equal(f.timers.size,0);
  assert.equal(f.window.count() + f.document.count(),0);
});

test('an ended server session stops retrying and shows the actual error', async () => {
  const f = fixture(async () => { const e = new Error('Start sign-in again'); e.status=400; throw e; });
  f.window.fire('focus'); await settle();
  assert.deepEqual(f.result.ended,['Start sign-in again']);
  assert.equal(f.timers.size,0);
});

test('network interruptions retry and recover when the app receives focus', async () => {
  let attempts=0;
  const f = fixture(async () => { if (!attempts++) throw new Error('network'); return {state:'connected'}; });
  f.window.fire('focus'); await settle();
  assert.equal(f.timers.size,1);
  f.window.fire('focus'); await settle();
  assert.equal(f.result.connected,1);
  assert.equal(f.timers.size,0);
});

test('expired sign-in codes finish without contacting Google again', async () => {
  const f = fixture(async () => { throw new Error('should not be called'); });
  f.setTime(100001); f.window.fire('focus'); await settle();
  assert.equal(f.result.requests,0);
  assert.equal(f.result.ended.length,1);
  assert.match(f.result.ended[0],/expired/);
});
