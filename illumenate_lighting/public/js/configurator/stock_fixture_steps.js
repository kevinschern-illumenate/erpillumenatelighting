(function(root){
  'use strict';
  // Pre-Assembled fixture configurator (docs/PRE_ASSEMBLED_LINEAR_FIXTURES_PDR_2026_12.md, WP5): a
  // vendor-built linear fixture sold in set lengths. Pick a Pre-Assembled ilL-Fixture-Template,
  // choose its options and save the one matching Stock Variant's Item to a schedule line. Same
  // layout and element ids as the power supply configurator, whose code it reuses (driver_steps.js);
  // only the endpoints, the save and the wording differ.
  var IC=root.IllConfigurator,API='illumenate_lighting.illumenate_lighting.api.stock_fixture_configurator.';
  var FAMILY='Pre-Assembled Linear';
  function StockFixture(el,context){IC.Driver.call(this,el,context);this.kind=FAMILY;}
  StockFixture.prototype=Object.create(IC.Driver.prototype);StockFixture.prototype.constructor=StockFixture;
  // Driver.init, with the picker worded for fixtures.
  StockFixture.prototype.init=function(){
    var self=this;
    this.scheduleTarget=this.hostSaves()?null:IC.bindScheduleContext({instance:this,context:this.context,onChange:function(){self.fillFromLine();self.updateSave();}});
    var draft=this.context.draft||{};
    this.$('#familyLineId').val(draft.line_id||'');this.$('#familyLocation').val(draft.location||'');this.$('#familyQty').val(draft.qty||1);this.$('#familyNotes').val(draft.notes||'');
    this.$('#familySave').on('click',function(){self.save();});
    var select=this.$('#driverTemplateSelect');
    if(this.template)select.val(this.template);
    if(IC.renderTemplateCards)IC.renderTemplateCards({$container:this.$('#driverTemplatePicker'),$select:select,labels:{search:__('Search fixtures…'),empty:__('No fixtures match your search.'),count:function(n,total){return n===total?__('{0} fixtures',[total]):__('{0} of {1} fixtures',[n,total]);}}});
    select.on('change',function(){self.template=$(this).val();self.context.initial_request=null;self.delay(function(){self.load();},0);});
    this.load();
    return this;
  };
  StockFixture.prototype.load=function(){
    var self=this,revision=++this.revision;this.loading=true;this.result=null;this.steps=[];this.selections={};this.reachable={};this.updateSave();
    this.renderSteps();this.renderTemplateInfo({});this.renderPlaceholder();this.setStatus('Incomplete','secondary');
    if(!this.template){this.loading=false;return;}
    this.request({method:API+'get_stock_fixture_configurator_init',args:{template:this.template},callback:function(r){
      if(revision!==self.revision)return;var data=r.message||{};
      if(!data.success){self.loading=false;self.renderError(data.error||__('This fixture is unavailable.'));return;}
      self.loading=false;self.steps=data.steps||[];self.options=data.options||{};
      var requested=(self.context.initial_request||{}).selections||{};
      self.steps.forEach(function(step){var options=self.options[step.name]||[],chosen=options.find(function(o){return String(o.value)===String(requested[step.name]);})||options.find(function(o){return o.is_default;})||(options.length===1?options[0]:null);if(chosen)self.selections[step.name]=chosen.value;});
      self.renderTemplateInfo(data.template||{});self.renderSteps();self.validate();
    }});
  };
  StockFixture.prototype.changed=function(step){
    var self=this,revision=++this.revision;this.loading=true;this.result=null;this.updateSave();this.renderSteps();
    var partial={};partial[step]=this.selections[step];
    this.request({method:API+'get_stock_fixture_cascading_options',args:{template:this.template,step_name:step,selections:JSON.stringify(partial)},callback:function(r){
      if(revision!==self.revision)return;var data=r.message||{};self.loading=false;self.reachable=data.updated_options||{};
      Object.keys(self.reachable).forEach(function(key){if(!self.reachable[key].some(function(o){return String(o.value)===String(self.selections[key]);})){delete self.selections[key];if(self.reachable[key].length===1)self.selections[key]=self.reachable[key][0].value;}});
      self.renderSteps();self.validate();
    }});
  };
  StockFixture.prototype.validate=function(){
    var self=this,revision=this.revision;
    // A fixture sold in one variant has no steps: it validates as soon as it is chosen.
    if(!this.template||!this.steps.every(function(step){return self.selections[step.name]!=null&&self.selections[step.name]!=='';})){this.setStatus('Incomplete','secondary');if(this.template&&this.steps.length)this.renderPlaceholder(__('Choose an option for every step to see the part number.'));return;}
    this.request({method:API+'validate_stock_fixture_configuration',args:{template:this.template,selections:JSON.stringify(this.selections)},callback:function(r){if(revision!==self.revision)return;var data=r.message||{};self.result=data.success&&data.variant&&data.variant.item?data:null;self.renderResult(data);self.updateSave();}});
  };
  StockFixture.prototype.updateSave=function(){
    IC.Driver.prototype.updateSave.call(this);
    // Driver words its hint for power supplies; say it for a fixture.
    if(!this.saving&&!this.result&&!this.template)this.$('#driverSaveHint').text(__('Choose a fixture.')).prop('hidden',false);
  };
  StockFixture.prototype.save=function(){
    if(!this.result||this.saving)return;
    if(this.hostSaves()){this.context.saveHandler({product_type:FAMILY,template:this.template,selections:Object.assign({},this.selections)});return;}
    var selected=this.scheduleTarget.lineValue(),snapshot=this.scheduleSnapshot||{},line=(snapshot.lines||[]).find(function(l){return String(l.idx)===String(selected);});
    var meta=this.metadata();if(!String(meta.line_id||'').trim()){frappe.msgprint(__('Enter a fixture type for this fixture.'));return;}
    this.sendSave('illumenate_lighting.illumenate_lighting.portal.stock_fixture_configuration.save',{schedule_name:this.scheduleTarget.scheduleName(),template:this.template,selections:JSON.stringify(this.selections),expected_modified:snapshot.modified,line_key:line?line.line_key:null,line_idx:line?null:selected==='__new__'?null:selected,metadata:JSON.stringify(meta)});
  };
  StockFixture.prototype.renderPlaceholder=function(text){this.$('#familySummary').empty().append($('<div class="text-center text-muted py-3 ill-driver-placeholder">').append($('<i class="fa fa-lightbulb-o fa-2x mb-2" aria-hidden="true">'),$('<p class="mb-0">').text(text||__('Choose a fixture and its options to see its part number, specifications and pricing.'))));};
  // Template header: series, power, warranty and the spec sheet link.
  StockFixture.prototype.renderTemplateInfo=function(t){
    var box=this.$('#driverTemplateInfo').empty();if(!t.code){box.prop('hidden',true);return;}
    box.prop('hidden',false);
    var facts=$('<dl class="ill-driver-facts">');
    if(t.series_code)facts.append($('<dt>').text(__('Series')),$('<dd>').text(t.series_code));
    if(t.power_mode)facts.append($('<dt>').text(__('Power')),$('<dd>').text(t.power_mode));
    if(t.warranty)facts.append($('<dt>').text(__('Warranty')),$('<dd>').text(t.warranty));
    if(facts.children().length)box.append(facts);
    if(t.spec_sheet)box.append($('<a target="_blank" rel="noopener" class="btn btn-sm btn-outline-secondary">').attr('href',t.spec_sheet).append($('<i class="fa fa-file-pdf-o" aria-hidden="true">'),document.createTextNode(' '+__('View spec sheet'))));
  };
  // Validation result: our part number, the fixture's figures, its price and stock.
  StockFixture.prototype.renderResult=function(data){
    var box=this.$('#familySummary').empty();
    if(!data.success){this.renderError(data.error||__('Choose a valid configuration.'));return;}
    if(!data.variant||!data.variant.item){this.renderError(__('This configuration has no orderable item. Contact us to order it.'));return;}
    this.setStatus('Valid','success');
    box.append($('<div class="ill-driver-part">').append($('<small>').text(__('Part Number')),$('<code>').text(data.part_number)));
    if(data.template_name)box.append($('<p class="ill-driver-item">').text(data.template_name));
    var pricing=data.pricing||{};
    if(this.context.show_pricing&&pricing.total_msrp!=null)box.append($('<div class="ill-driver-price">').append($('<span>').text(__('MSRP each')),$('<strong>').text('$'+Number(pricing.total_msrp).toFixed(2))));
    if((data.specs||[]).length){var specs=$('<dl class="ill-driver-specs">');data.specs.forEach(function(row){specs.append($('<dt>').text(row.label),$('<dd>').text(row.value));});box.append(specs);}
    var stock=data.stock;if(stock&&stock.availability!=='unknown'){box.append($('<p class="ill-driver-stock">').addClass(stock.in_stock?'is-in-stock':'is-short').text(stock.in_stock?__('In stock'):__('Not in stock')));if(this.context.show_stock_qty&&stock.qty_available!=null)box.append($('<p class="small text-muted mb-0">').text(__('{0} available',[stock.qty_available])));}
  };
  IC.StockFixture=StockFixture;
})(window);
