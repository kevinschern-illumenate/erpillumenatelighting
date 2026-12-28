const {test}=require('node:test'),assert=require('node:assert/strict'),{setup}=require('./family_helpers.cjs');
// Pre-Assembled fixtures (docs/PRE_ASSEMBLED_LINEAR_FIXTURES_PDR_2026_12.md, WP5): the power supply
// layout and code, on the stock fixture endpoints and save.
const INIT={success:true,template:{code:'VND-LN01',name:'Vendor Linear',series_code:'LIN-LN01',power_mode:'Remote (Low Voltage)',warranty:'5 years',spec_sheet:'/files/vnd.pdf'},steps:[{name:'length_code',label:'Length'},{name:'cct',label:'CCT'}],options:{length_code:[{value:'2',label:'2 ft'},{value:'4',label:'4 ft',is_default:true}],cct:[{value:'3000K',label:'3000K'}]}};
const VALID={success:true,template_code:'VND-LN01',template_name:'Vendor Linear',part_number:'LIN-LN01-4-30-BK',variant:{item:'ITM-V2',item_name:'Vendor 4ft',variant_name:'row-2',variant_code:'4-30-BK',length_code:'4'},specs:[{label:'Length',value:'4 ft'},{label:'Wattage',value:'18 W'}],pricing:{total_msrp:100},stock:{in_stock:false}};

test('a Pre-Assembled fixture uses the stock fixture endpoints and shows our part number',()=>{
 const {dom,requests,instance}=setup('Pre-Assembled Linear',{initial_request:null});
 assert.equal(instance.$('#driverTemplatePicker .ill-template-card').length,1,'one card per Pre-Assembled template');
 assert.match(instance.$('#driverTemplatePicker').text()+instance.$('#driverTemplatePicker input').attr('placeholder'),/fixture/i);
 const init=requests.at(-1);assert.match(init.method,/stock_fixture_configurator\.get_stock_fixture_configurator_init$/);assert.deepEqual(JSON.parse(JSON.stringify(init.args)),{template:'VND-LN01'});
 init.callback({message:INIT});
 assert.equal(instance.selections.length_code,'4','the default variant\'s length is chosen');assert.equal(instance.selections.cct,'3000K');
 const info=instance.$('#driverTemplateInfo').text();assert.match(info,/LN01/);assert.match(info,/Remote/);assert.doesNotMatch(info,/Starting at/);
 const validate=requests.at(-1);assert.match(validate.method,/validate_stock_fixture_configuration$/);assert.equal(validate.args.template,'VND-LN01');
 validate.callback({message:VALID});
 assert.equal(instance.$('.ill-driver-part code').text(),'LIN-LN01-4-30-BK');assert.match(instance.$('.ill-driver-part small').text(),/Part Number/);
 const summary=instance.$('#familySummary').text();
 for(const text of ['Vendor Linear','$100.00','4 ft','18 W','Not in stock'])assert.ok(summary.includes(text),text);
 assert.ok(!summary.includes('ITM-V2'),'the vendor Item is not shown');
 assert.equal(instance.$('#driverValidationStatus').text(),'Valid');
 dom.window.close();
});

test('a Pre-Assembled fixture cascades and saves to the stock fixture save',()=>{
 const {dom,requests,instance}=setup('Pre-Assembled Linear',{initial_request:null});
 requests.at(-1).callback({message:INIT});requests.at(-1).callback({message:VALID});
 instance.choose('length_code','2');
 const cascade=requests.at(-1);assert.match(cascade.method,/get_stock_fixture_cascading_options$/);assert.deepEqual(JSON.parse(cascade.args.selections),{length_code:'2'});
 cascade.callback({message:{updated_options:{cct:[{value:'3000K',label:'3000K'}]}}});requests.at(-1).callback({message:{...VALID,part_number:'LIN-LN01-2-30-BK'}});
 instance.scheduleTarget.lineValue=()=>3;instance.scheduleSnapshot.lines=[{idx:3,line_key:'STABLE'}];
 instance.$('#familyLineId').val('A1');instance.$('#familyQty').val(12);instance.save();
 const save=requests.at(-1);assert.match(save.method,/portal\.stock_fixture_configuration\.save$/);
 assert.equal(save.args.template,'VND-LN01');assert.equal(save.args.line_key,'STABLE');
 assert.deepEqual(JSON.parse(save.args.selections),{length_code:'2',cct:'3000K'});
 assert.deepEqual(JSON.parse(save.args.metadata),{line_id:'A1',location:'',qty:12,notes:''});
 assert.equal(save.args.item_code,undefined,'the server resolves the Item');
 dom.window.close();
});

test('a fixture with one variant validates without steps, and the desk host owns the save',()=>{
 let saved=null;
 const {dom,requests,instance}=setup('Pre-Assembled Linear',{initial_request:null,saveHandler:payload=>{saved=payload;}});
 requests.at(-1).callback({message:{...INIT,steps:[],options:{}}});
 const validate=requests.at(-1);assert.match(validate.method,/validate_stock_fixture_configuration$/);assert.deepEqual(JSON.parse(validate.args.selections),{});
 validate.callback({message:VALID});instance.save();
 assert.deepEqual(JSON.parse(JSON.stringify(saved)),{product_type:'Pre-Assembled Linear',template:'VND-LN01',selections:{}});
 dom.window.close();
});
