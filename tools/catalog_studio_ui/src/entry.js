// The page's entry (catalog-studio.js?v=…): a few bytes that load the Studio from a content-hashed
// chunk. Dialog chunks import that chunk, never this file, so the ?v= on the page cannot load React
// twice, and every chunk can be cached until it changes (speed PDR SD5).
const studio = import('./main.jsx');

/** Render the Studio into `elementId`; resolves to the React root. */
export function mount(elementId, options = {}) {
  return studio.then(module => module.mount(elementId, options));
}

if (typeof window !== 'undefined') window.IllCatalogStudio = { mount };
