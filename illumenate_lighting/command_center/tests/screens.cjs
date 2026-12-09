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
// My Desk, waiting, search, bell and Order 360 endpoints (the smoke mock only covers the gateway and boards)
const extra = `(function(){const base=window.fetch;const ok=x=>({ok:true,status:200,json:async()=>({message:x})});
window.fetch=async(url,opt)=>{url=String(url);const body=opt&&opt.body?JSON.parse(opt.body):{};
if(url.includes('my_desk.get'))return ok({user:'kevins@x.com',first_name:'Kevin',today:'2026-11-17',areas:['To-dos','Sales','Purchasing','Manufacturing'],built_at:'2026-11-17 09:00:00',
 items:[{id:'ToDo:TD-1',dt:'ToDo',name:'TD-1',title:'Call Wichita about the lobby run',date:'2026-11-14',flag:'late',area:'To-dos',url:'#',priority:'High',ref:{dt:'Sales Order',name:'ilL-SAL-ORD-67312',url:'#'}},
 {id:'ToDo:TD-2',dt:'ToDo',name:'TD-2',title:'Send rev B drawings',date:'2026-11-17',flag:'today',area:'To-dos',url:'#'},
 {id:'Quotation:Q-1',dt:'Quotation',name:'ilL-SAL-QTN-2041',title:'Follow up quote 2041',party:'Acme Lighting',amount:18400,date:'2026-11-12',area:'Sales',url:'#',why:'Sent 5 days ago'},
 {id:'Purchase Order:PO-1',dt:'Purchase Order',name:'PO-15059',title:'Send PO-15059 to the vendor',party:'Extrusion Co',amount:4200,area:'Purchasing',url:'#',why:'Not sent'},
 {id:'Work Order:WO-1',dt:'Work Order',name:'MFG-WO-251',title:'Start MFG-WO-251',party:'FIX-409',date:'2026-11-18',area:'Manufacturing',url:'#'}],
 waiting:[{id:'Quotation:Q-9',dt:'Quotation',name:'Q-9',title:'Dealer sign-off on Q-9',waiting_on:'Dealer',follow_up:'2026-11-20',url:'#'}],
 brief:{late:1,today:1,follow_up:0,open:5,tickets:0,shipped:{date:'2026-11-16',count:2,amount:20000}}});
if(url.includes('my_desk.waiting'))return ok({today:'2026-11-17',team:body.team===1,can_team:true,items:[
 {id:'Quotation:Q-9',user:'kevins@x.com',dt:'Quotation',name:'Q-9',title:'Dealer sign-off on Q-9',waiting_on:'Dealer',note:'sent rev B',follow_up:'2026-11-15',overdue:true,since:'2026-11-10',url:'#'},
 {id:'ToDo:TD-7',user:'kevins@x.com',dt:'ToDo',name:'TD-7',title:'Samples from Extrusion Co',waiting_on:'Vendor',note:'',follow_up:'2026-11-25',overdue:false,since:'2026-11-12',url:'#'}]});
if(url.includes('notifications.get'))return ok({unread:2,items:[{name:'N1',subject:'Jay mentioned you on ilL-SAL-ORD-67312',type:'Mention',from_user:'',href:'#so-ilL-SAL-ORD-67312',read:0,at:'2026-11-17 08:00:00'}]});
if(url.includes('search.search'))return ok({q:'acme',hits:[{dt:'Customer',name:'Acme Lighting',title:'Acme Lighting',sub:'Dealer',href:'#',inside:false},{dt:'Quotation',name:'ilL-SAL-QTN-2041',title:'Acme Lighting',sub:'Open',href:'#',inside:false}]});
if(url.includes('search.order_360'))return ok({order:{name:'ilL-SAL-ORD-1',customer:'A',status:'To Deliver',transaction_date:'2026-10-01',grand_total:5000,per_delivered:40,per_billed:50,po_no:'PO-77',ill_estimated_ship_date:'2026-11-20',ill_likely_ship_date:'',ill_hold_reason:'',ill_floor_notes:'Lobby runs first'},
 delivery_notes:[{name:'DN-1',docstatus:1,posting_date:'2026-10-20',status:'Completed',grand_total:2000,tracking_number:'1Z999'}],
 invoices:[{name:'ilL-ACC-SINV-1',docstatus:1,posting_date:'2026-10-21',due_date:'2026-11-20',status:'Unpaid',grand_total:2500,outstanding_amount:1000,custom_qbo_payment_link:'#'}],
 payments:[{name:'PE-1',docstatus:1,posting_date:'2026-10-25',paid_amount:1500,mode_of_payment:'ACH'}],purchase_orders:[],
 work_orders:[{name:'WO-1',docstatus:1,production_item:'FIX-1',qty:4,produced_qty:2,status:'In Process',planned_start_date:'2026-10-05'}],
 comments:[{name:'C1',content:'Customer asked to ship the lobby first',owner:'kevins@x.com',creation:'2026-10-26 10:00:00'}],money:{billed:2500,owed:1000,paid:1500}});
return base(url,opt);};})();`;

const css = ['tokens.css', 'cc.css', 'shell.css', 'ux.css'].map(f => path.join(APP, 'command_center/page', f)).filter(fs.existsSync).map(f => fs.readFileSync(f, 'utf8')).join('\n');
const js = require('./source.cjs')();
const boot = { user: 'kevins@x.com', shell, roles: ['System Manager'], brief: true, tv_rotate: 20, tv_money: !!process.env.CC_TV_MONEY };
const html = fs.readFileSync(path.join(APP, 'templates/pages/command_center.html'), 'utf8')
  .replace('{{ cc_css | safe }}', () => css)
  .replace('{{ boot | tojson }}', JSON.stringify(boot)).replace('{{ csrf_token | tojson }}', '"tok"')
  .replace('<script>{{ cc_js | safe }}</script>', () => `<script>${mockSafe}</script><script>${extra}</script><script>${js}</script>`);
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
