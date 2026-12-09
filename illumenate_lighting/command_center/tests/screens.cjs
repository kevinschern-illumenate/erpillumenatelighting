// Screenshots of the Command Center against the smoke test's mock data (no ERPNext needed).
//   node illumenate_lighting/command_center/tests/screens.cjs [out-dir] [shell=new|classic] [view ...]
// Needs Playwright with a Chromium. Builds the page from templates/pages/command_center.html exactly as the
// server does (tokens.css + cc.css + shell.css, then the joined JS), with the smoke test's fetch mock in front.
const fs = require('fs'), path = require('path'), http = require('http');
const { chromium } = require('playwright');
const APP = path.join(__dirname, '../..');
const out = path.resolve(process.argv[2] || '/tmp/cc-screens');
const shell = process.argv[3] || 'new';
const views = process.argv.slice(4).length ? process.argv.slice(4) : ['desk', 'pipeline', 'purch', 'mfg', 'inbox', 'exec', 'work', 'wb', 'tv/mfg'];
fs.mkdirSync(out, { recursive: true });

const smoke = fs.readFileSync(path.join(__dirname, 'smoke.js'), 'utf8').split('\n');
const from = smoke.findIndex(l => l.startsWith('const TODAY')), to = smoke.findIndex(l => l.startsWith('const sleep'));
const mock = `(function(){const w=window;document.cookie='user_id=kevins%40x.com';\n${smoke.slice(from, to).join('\n')}\n})();`;
const mockSafe = mock.replace(/<\/script/gi, "<\\/script");
const css = ['tokens.css', 'cc.css', 'shell.css', 'ux.css'].map(f => path.join(APP, 'command_center/page', f)).filter(fs.existsSync).map(f => fs.readFileSync(f, 'utf8')).join('\n');
const js = require('./source.cjs')();
const boot = { user: 'kevins@x.com', shell, roles: ['System Manager'], brief: true, tv_rotate: 20, tv_money: false };
const html = fs.readFileSync(path.join(APP, 'templates/pages/command_center.html'), 'utf8')
  .replace('{{ cc_css | safe }}', () => css)
  .replace('{{ boot | tojson }}', JSON.stringify(boot)).replace('{{ csrf_token | tojson }}', '"tok"')
  .replace('<script>{{ cc_js | safe }}</script>', () => `<script>${mockSafe}</script><script>${js}</script>`);
const font = path.join(APP, 'public/fonts/inter/InterVariable.woff2');
const srv = http.createServer((q, r) => {
  if (q.url.includes('InterVariable')) { r.setHeader('Content-Type', 'font/woff2'); return r.end(fs.readFileSync(font)); }
  r.setHeader('Content-Type', 'text/html'); r.end(html);
}).listen(0);
(async () => {
  const port = srv.address().port, b = await chromium.launch(), errs = [];
  for (const [w, tag] of [[1440, 'desktop'], [390, 'phone']]) {
    const p = await b.newPage({ viewport: { width: w, height: 900 } });
    p.on('pageerror', e => errs.push(`${tag}: ${e.message}`));
    if (process.env.CC_PREFS) await p.addInitScript(prefs => prefs.split(',').forEach(k => localStorage.setItem('cc.pref.' + k + '.kevins@x.com', '1')), process.env.CC_PREFS);
    for (const v of views) {
      await p.goto(`http://localhost:${port}/command-center#${v}`); await p.waitForTimeout(900);
      await p.screenshot({ path: path.join(out, `${tag}-${shell}-${v.replace(/\W/g, '_')}.png`) });
    }
    await p.close();
  }
  await b.close(); srv.close();
  console.log(errs.length ? 'PAGE ERRORS:\n' + errs.join('\n') : 'no page errors', '→', out);
  process.exitCode = errs.length ? 1 : 0;
})();
