// Code for the "(ilL) Transform to Webflow Format" node in the staging sync workflow (W2).
// Field mapping signed off by the owner on 2026-11-04/05: docs/erpnext_spec_sheet_redesign_plan.md
// sections 4.16 and 4.19. The template's fields come from payload.template (ERPNext
// webflow_sync_payload.template_section); the product's from payload.product (the export).
// Fields not listed here are never sent, so Webflow keeps whatever they hold.
const data = $('Set Brand Config').first().json;
const payload = data.payload || {};
const product = data.enriched_product || {};
const tpl = payload.template || null;
const brand = data.brand;

const baseUrl = String((payload.brand && payload.brand.erpnext_base_url) || 'https://stagingillumenate.v.frappe.cloud').replace(/\/$/, '');
// Spaces and other characters Webflow cannot fetch are percent-encoded; existing %XX escapes,
// slashes and brackets are kept, so an already encoded URL is not encoded twice.
const encodeUrl = url => String(url).replace(/[^A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]/g, ch => encodeURIComponent(ch));
const fullUrl = path => (!path ? null : encodeUrl(/^https?:\/\//.test(path) ? path : baseUrl + (path.startsWith('/') ? '' : '/') + path));
const json = list => (Array.isArray(list) && list.length ? JSON.stringify(list) : '');

// --- Status (plan 4.19 Q1; owner, 2026-12-01): Published/Discontinued are published; a Webflow
// Draft is published with hidden-from-public on; Archived is archived. Unknown values fail
// closed (never public).
const isDraft = false;
let isArchived = false;
let hiddenFromPublic = true;
// The template's Product Status can override the product's Webflow Status (owner, 2026-11-08,
// plan 4.3): ERPNext sends the status to use as webflow_state.effective_status.
const effectiveStatus = payload.webflow_state && payload.webflow_state.effective_status;
switch ((effectiveStatus != null ? effectiveStatus : product.custom_webflow_status) || '') {
  case 'Published':
  case 'Discontinued':
    hiddenFromPublic = false;
    break;
  case 'Archived':
    isArchived = true;
    break;
  default: // Webflow Draft, empty or unknown: published, hidden
}

// --- Kit components: grouped by component type in template order, the same output as the
// spec sheet's Get Product Info: [{component_type, component_description: JSON of
// [{hero_image}, {code, label}, ...]}].
function kitGroups(rows) {
  const groups = new Map();
  for (const row of rows || []) {
    if (!row.component_type) continue;
    if (!groups.has(row.component_type)) groups.set(row.component_type, {image: null, items: []});
    const group = groups.get(row.component_type);
    if (!group.image && row.component_image) group.image = fullUrl(row.component_image);
    group.items.push({code: row.component_item || '', label: String(row.component_description || '').trim()});
  }
  return Array.from(groups, ([type, group]) => ({
    component_type: type,
    component_description: JSON.stringify([...(group.image ? [{hero_image: group.image}] : []), ...group.items], null, 1),
  }));
}

let galleryFormatted = (product.gallery_images || [])
  .map(img => fullUrl(img.image_url || img.file_url || img.image))
  .filter(Boolean)
  .map(url => ({url}));

const generatedSlug = product.product_slug || String(product.name || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/(^-|-$)+/g, '');

// Pacific date at noon UTC.
const pt = new Date(new Date().toLocaleString('en-US', {timeZone: 'America/Los_Angeles'}));
const finalSyncDate = `${pt.getFullYear()}-${String(pt.getMonth() + 1).padStart(2, '0')}-${String(pt.getDate()).padStart(2, '0')}T12:00:00.000Z`;

// A controller's Series step (owner, 2026-12-04): the page's Series card takes its code from the
// template's Series (ilL-Attribute-Series code), not the product slug, and a step 0 "Series" entry
// is what makes the page do that. No Series on the template: no entry, the page keeps the slug.
const seriesStep = tpl && tpl.doctype === 'ilL-Controller-Template' && tpl.series_code
  ? [{
      option_step: 0, option_type: 'Series', option_label: 'Series', is_required: 1, depends_on_step: 0,
      allowed_values_json: JSON.stringify([{
        value: tpl.series_code, code: tpl.series_code, is_default: true,
        label: tpl.display_name || product.product_name || product.name,
      }]),
    }]
  : [];

const fieldData = {
  // 1, 2, 12, 14
  name: (tpl && tpl.display_name) || product.product_name || product.name,
  slug: generatedSlug,
  'last-synced': finalSyncDate,
  'erp-sync-id': product.name,
  // 3
  'hidden-from-public': hiddenFromPublic,
  // 7 to 10 (product)
  'short-description': product.short_description || '',
  'featured-image': fullUrl(product.featured_image),
  gallery: galleryFormatted.length ? galleryFormatted : null,
  'family-image': fullUrl(product.series_family_image),
  // 11, 26 (template)
  'series-display-name': tpl ? (tpl.series_name || '') : (product.series_display_name || ''),
  subheading: tpl ? (tpl.sublabel || '') : (product.sublabel || ''),
  // The product's Dimensions Image; the template's is for the spec sheet only (owner, 2026-11-06).
  dimensions: fullUrl(product.dimensions_image_light || product.dimensions_image),
  // 13, 15, 17, 19, 20, 28 (product)
  'is-configurable-3': product.is_configurable === 1 || product.is_configurable === true,
  'attribute-links-json': json(product.attribute_links),
  'compatible-products-json': json(product.compatible_products),
  // In display order, so the Spec Sheet (the stable spec_sheet_public_url link, order 1) is first.
  'documents-json': json((product.documents || []).slice().sort((a, b) => (a.display_order || 0) - (b.display_order || 0))),
  'features-json': product.features_json || json(product.features),
  'product-badge': product.product_badge || '',
  // Web Badge (owner, 2026-11-05): the product's webflow_badge into the new web-badge field.
  'web-badge': product.webflow_badge || '',
  // 16, 18, 22, 23 (template)
  'certifications-json': json(((tpl && tpl.certifications) || []).map(row => ({...row, badge_image: fullUrl(row.badge_image)}))),
  'configurator-options-json': json([...seriesStep, ...((tpl && tpl.configurator) || [])]),
  'kit-components-json': json(kitGroups(tpl ? tpl.kit_components : [])),
  'specifications-json': json(tpl ? tpl.specifications : []),
  // Not synced any more; sent empty so old rows on the item can't override the configurator
  // options' lengths and Required flags on the product page (owner, 2026-12-01).
  'feed-lengths-json': '',
};
// 25: template Price per Foot (MSRP), else Base Price (MSRP)
if (tpl && tpl.price_per_foot_msrp != null) fieldData['price-per-foot-msrp'] = tpl.price_per_foot_msrp;
// 6: category reference (this brand's category item)
if (product.category_webflow_item_id) fieldData.category = product.category_webflow_item_id;
// 5: product type, as its Webflow option ID (owner, 2026-12-01). Webflow has no COB Tape option,
// so COB Tape is sent as LED Tape. An unknown type is not sent, so Webflow keeps its value.
const PRODUCT_TYPE_OPTIONS = {
  'Fixture Template': '6ebdd5760554efa8efb93aada3926cce',
  Driver: '9a641944635868dc39dffe2ad9415bcf',
  Controller: 'ba7c9b585c4ba0bbccab8b1b72e875b6',
  'Extrusion Kit': '6f4f583d1e51922eab3650ff577d8bad',
  'LED Tape': '8301e740e645d6301a6ecb5f9d432d60',
  'COB Tape': '8301e740e645d6301a6ecb5f9d432d60',
  'LED Neon': '6569a2d428ac1771ae30d0956860f454',
  'LED Sheet': '60bc531bcb3fe5837cdebc71213fdb9f',
  Component: 'b99785bb4359ee22d84a82e11e1bcc91',
  Accessory: '2feafa65b6cd0e6b5629d6ff60934aa1',
};
if (PRODUCT_TYPE_OPTIONS[product.product_type]) fieldData['product-type'] = PRODUCT_TYPE_OPTIONS[product.product_type];
// Not fully launched (owner, 2026-12-17): the product's checkbox sets the switch (slug
// fully-launched) both ways. Sent only when ERPNext sends the field, so an older payload
// can't switch it off.
if (product.not_fully_launched != null) fieldData['fully-launched'] = product.not_fully_launched === 1 || product.not_fully_launched === true;

return {
  json: {
    originalProduct: {
      webflow_item_id: product.webflow_item_id || null,
      product_slug: generatedSlug,
      brand,
      job: data.job || '',
      token: data.token || '',
      revision_hash: data.revision_hash || '',
      payload_hash: data.payload_hash || '',
    },
    webflow_collection_id: data.webflow_collection_id,
    webflowData: {isArchived, isDraft, fieldData},
  },
};
