// SPDX-License-Identifier: AGPL-3.0-only
// Run with Playwright available; optionally set CHROMIUM_EXECUTABLE.
const fs = require('fs'), http = require('http'), assert = require('assert');
const {chromium} = require('playwright');
const {trStub} = require('./acceptance/lib/tr-stub');
(async () => {
  // W0: /api/session answers only when the test releases it; every POST is recorded.
  const heldSessions = [], posts = [], fieldLog = '{"kind":"sample"}\n';
  let fieldLogRequests = 0;
  const releaseSessions = () => heldSessions.splice(0).forEach(res => res.end('{"csrf_token":"w0-token"}'));
  const server = http.createServer((req, res) => {
    if (req.url === '/') return res.end('<html></html>');
    if (req.url === '/api/session') { res.writeHead(200, {'Content-Type':'application/json'}); return heldSessions.push(res); }
    if (req.method === 'POST') { posts.push(req.url); req.resume(); if (req.url !== '/forbidden') return res.end('{"ok":true}'); }
    if (req.url === '/forbidden') {
      res.writeHead(403, {'Content-Type':'application/json'});
      return res.end('{"error":"csrf_rejected","message":"x"}');
    }
    if (req.url === '/api/field-diagnostics/export') {
      const length = Buffer.byteLength(fieldLog) + (fieldLogRequests++ === 0 ? 0 : 32);
      res.writeHead(200, {'Content-Type':'application/x-ndjson', 'Content-Length':length, 'Connection':'close'});
      return res.end(fieldLog);
    }
    if (req.url === '/body') {
      res.writeHead(200, {'Content-Type':'application/json'}); res.flushHeaders();
    }
    setTimeout(() => res.end('{}'), 250);
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const browser = await chromium.launch({headless:true,
    ...(process.env.CHROMIUM_EXECUTABLE ? {executablePath:process.env.CHROMIUM_EXECUTABLE} : {})});
  try {
    const page = await browser.newPage();
    await page.goto('http://127.0.0.1:' + server.address().port + '/');
    const source = fs.readFileSync('app.js', 'utf8');
    const diag = ['const DIAG_SUPPORT_TIMEOUT_MS=', 'async function diagDownload('].map(prefix => {
      const line = source.split('\n').find(line => line.startsWith(prefix));
      assert.ok(line, 'Missing download source: ' + prefix);
      return line;
    }).join('\n');
    await page.addScriptTag({content:trStub(process.cwd(), {text:false}) +
      source.slice(source.indexOf('const LIVE_WIRE_GATE_KEYS='),
      source.indexOf('\nconst MEASURE_ROUTE=')) + '\n' + diag + '\nglobalThis.probeAPI=api;globalThis.probeDiagDownload=diagDownload;'});
    const results = await page.evaluate(async () => {
      const outcomes = [];
      for (const [path, routeSignal] of [['/headers',false],['/headers',true],['/body',true]]) {
        const options = {timeout:50};
        if (routeSignal) options.signal = new AbortController().signal;
        try { await probeAPI.json(path,options); outcomes.push('completed'); }
        catch (error) { outcomes.push(error.name); }
      }
      const controller = new AbortController();
      const first = probeAPI.json('/api/ui/live', {signal:controller.signal,timeout:1000});
      const same = probeAPI.json('/api/ui/live', {signal:controller.signal,timeout:1000});
      const independent = probeAPI.json('/api/ui/live', {signal:new AbortController().signal,timeout:1000});
      outcomes.push(first === same, first !== independent);
      const cancelled = first.catch(error => error.name);
      setTimeout(() => controller.abort(),20);
      outcomes.push(await cancelled);
      outcomes.push(JSON.stringify(await independent));
      try { await probeAPI.json('/forbidden'); outcomes.push('completed'); }
      catch (error) { outcomes.push(error.name); }
      outcomes.push(location.pathname === '/');
      return outcomes;
    });
    assert.deepStrictEqual(results,['TimeoutError','TimeoutError','TimeoutError',true,true,'AbortError','{}',
      'ForbiddenError',true]);
    console.log('PASS: header/body deadlines, navigation cancellation, independent and shared requests');
    const fieldTransfers = await page.evaluate(async () => {
      const read = () => probeDiagDownload('field', new AbortController().signal);
      const complete = await read();
      const short = await read().then(file => file ? 'file' : 'null', error => error.name);
      return {name:complete.name, body:await complete.text(), short};
    });
    assert.deepStrictEqual(fieldTransfers, {name:'field-diagnostics.ndjson', body:fieldLog, short:'TypeError'},
      'a disconnected field log response does not produce a partial file');
    // W0, the two reviewer sequences in generic form: the token request is held, the owner ends (pagehide; an
    // operation that ends after a 403 dropped the token), the token arrives - no write reaches the device.
    // The controls without a signal and with a live one show that this harness sees a POST that goes out.
    const waitSessions = async count => { for (let i = 0; i < 200 && heldSessions.length < count; i++) await new Promise(r => setTimeout(r, 10)); assert.equal(heldSessions.length, count); };
    const settle = () => new Promise(r => setTimeout(r, 300));
    await page.evaluate(() => {
      globalThis.w0 = {};
      const track = (name, promise) => { w0[name] = promise.then(() => 'completed', error => error.name + (error.notEmitted === true ? ':notEmitted' : '')); };
      const restart = new AbortController();
      addEventListener('pagehide', () => restart.abort(), {once:true});
      track('restart', probeAPI.post('/api/reboot', {apply_id:'w0-a'}, {signal:restart.signal}));
    });
    await waitSessions(1);
    await page.evaluate(() => dispatchEvent(new PageTransitionEvent('pagehide', {persisted:false})));
    releaseSessions(); await settle();
    const restart = await page.evaluate(() => w0.restart);
    // The cached token is refused once (403 drops it), then the apply's owner ends while a new token is fetched.
    const forbidden = await page.evaluate(() => probeAPI.post('/forbidden', {}).then(() => 'completed', error => error.name));
    await page.evaluate(() => {
      const operation = new AbortController();
      w0.operation = operation;
      w0.apply = probeAPI.post('/api/config/apply', {apply_id:'w0-b'}, {signal:operation.signal}).then(() => 'completed', error => error.name + (error.notEmitted === true ? ':notEmitted' : ''));
    });
    await waitSessions(1);
    await page.evaluate(() => w0.operation.abort());
    releaseSessions(); await settle();
    const apply = await page.evaluate(() => w0.apply);
    const ended = posts.slice();
    const controls = [];
    for (const live of [false, true]) {
      await page.evaluate(() => probeAPI.post('/forbidden', {}).catch(() => null));
      await page.evaluate(live => {
        w0.control = probeAPI.post(live ? '/api/config/apply' : '/api/reboot', {apply_id:'w0-c'},
          live ? {signal:new AbortController().signal} : undefined).then(() => 'completed', error => error.name);
      }, live);
      await waitSessions(1);
      releaseSessions(); await settle();
      controls.push(await page.evaluate(() => w0.control));
    }
    assert.deepStrictEqual([restart, forbidden, apply], ['AbortError:notEmitted', 'ForbiddenError', 'AbortError:notEmitted']);
    assert.deepStrictEqual(ended, ['/forbidden'], 'no write after its owner ended');
    assert.deepStrictEqual(controls, ['completed', 'completed']);
    assert.deepStrictEqual(posts.slice(ended.length), ['/forbidden', '/api/reboot', '/forbidden', '/api/config/apply']);
    console.log('PASS: no write after its owner ended while the token was fetched');
  } finally { await browser.close(); await new Promise(resolve => server.close(resolve)); }
})().catch(error => {console.error(error);process.exitCode=1;});
