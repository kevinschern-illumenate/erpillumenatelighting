// A fixture type's CAD symbol as a small inline SVG (fixture type library). The symbol comes from the
// drawing in drawing units with y up; it is scaled to fit the box, centred and flipped. Entities:
// line {a, b}, circle {c, r}, arc {c, r, start, end} (degrees, counter-clockwise), pline {points, closed}
// and text {at, height, text, rotation}. Elements are built with createElementNS and text is set as
// text, so nothing from the symbol is parsed as markup. Unknown or malformed entities are skipped.
var FixtureTypeSymbol = (function () {
	var NS = 'http://www.w3.org/2000/svg';

	function num(value) {
		var n = Number(value);
		return isFinite(n) ? n : null;
	}

	function point(value) {
		if (!Array.isArray(value) || value.length < 2) return null;
		var x = num(value[0]);
		var y = num(value[1]);
		return x === null || y === null ? null : [x, y];
	}

	function radians(degrees) { return degrees * Math.PI / 180; }

	// Counter-clockwise sweep from start to end in degrees, 0 < sweep <= 360.
	function sweepOf(start, end) {
		var sweep = ((end - start) % 360 + 360) % 360;
		return sweep === 0 ? 360 : sweep;
	}

	// Entities with their numbers checked, so drawing and bounds read the same values.
	function clean(symbol) {
		var entities = symbol && Array.isArray(symbol.entities) ? symbol.entities : [];
		var out = [];
		entities.forEach(function (entity) {
			if (!entity || typeof entity !== 'object') return;
			var c, r;
			switch (entity.kind) {
				case 'line':
					var a = point(entity.a), b = point(entity.b);
					if (a && b) out.push({ kind: 'line', a: a, b: b });
					break;
				case 'circle':
					c = point(entity.c); r = num(entity.r);
					if (c && r !== null && r > 0) out.push({ kind: 'circle', c: c, r: r });
					break;
				case 'arc':
					c = point(entity.c); r = num(entity.r);
					var start = num(entity.start), end = num(entity.end);
					if (c && r !== null && r > 0 && start !== null && end !== null) out.push({ kind: 'arc', c: c, r: r, start: start, end: end });
					break;
				case 'pline':
					var points = (Array.isArray(entity.points) ? entity.points : []).map(point).filter(Boolean);
					if (points.length > 1) out.push({ kind: 'pline', points: points, closed: !!entity.closed });
					break;
				case 'text':
					var at = point(entity.at), height = num(entity.height);
					var text = entity.text === undefined || entity.text === null ? '' : String(entity.text);
					if (at && height !== null && height > 0 && text) out.push({ kind: 'text', at: at, height: height, text: text, rotation: num(entity.rotation) || 0 });
					break;
			}
		});
		return out;
	}

	// Points that bound each entity: arc ends plus the quadrant points its sweep passes.
	function extents(entity) {
		switch (entity.kind) {
			case 'line': return [entity.a, entity.b];
			case 'circle': return [[entity.c[0] - entity.r, entity.c[1] - entity.r], [entity.c[0] + entity.r, entity.c[1] + entity.r]];
			case 'arc':
				var sweep = sweepOf(entity.start, entity.end);
				var angles = [entity.start, entity.start + sweep];
				for (var q = Math.ceil(entity.start / 90) * 90; q < entity.start + sweep; q += 90) angles.push(q);
				return angles.map(function (angle) {
					return [entity.c[0] + entity.r * Math.cos(radians(angle)), entity.c[1] + entity.r * Math.sin(radians(angle))];
				});
			case 'pline': return entity.points;
			case 'text':
				// Roughly the text's box before rotation; enough to keep labels inside the frame.
				var width = entity.height * 0.6 * entity.text.length;
				return [entity.at, [entity.at[0] + width, entity.at[1] + entity.height]];
		}
		return [];
	}

	function bounds(entities) {
		var box = null;
		entities.forEach(function (entity) {
			extents(entity).forEach(function (p) {
				if (!box) { box = { minX: p[0], minY: p[1], maxX: p[0], maxY: p[1] }; return; }
				box.minX = Math.min(box.minX, p[0]); box.maxX = Math.max(box.maxX, p[0]);
				box.minY = Math.min(box.minY, p[1]); box.maxY = Math.max(box.maxY, p[1]);
			});
		});
		return box;
	}

	function round(value) { return Math.round(value * 100) / 100; }

	function element(name, attrs) {
		var node = document.createElementNS(NS, name);
		Object.keys(attrs || {}).forEach(function (key) { node.setAttribute(key, String(attrs[key])); });
		return node;
	}

	// An <svg> of `size` px (default 64) or null when the symbol has nothing to draw.
	function svg(symbol, options) {
		options = options || {};
		var size = num(options.size) || 64;
		var pad = num(options.padding);
		if (pad === null) pad = 4;
		var entities = clean(symbol);
		var box = bounds(entities);
		if (!box) return null;
		var width = box.maxX - box.minX;
		var height = box.maxY - box.minY;
		var span = Math.max(width, height);
		var scale = span > 0 ? (size - 2 * pad) / span : 1;
		var offsetX = pad + ((size - 2 * pad) - width * scale) / 2;
		var offsetY = pad + ((size - 2 * pad) - height * scale) / 2;
		function x(value) { return round(offsetX + (value - box.minX) * scale); }
		function y(value) { return round(offsetY + (box.maxY - value) * scale); }

		var root = element('svg', { xmlns: NS, width: size, height: size, viewBox: '0 0 ' + size + ' ' + size, fill: 'none', stroke: 'currentColor', 'stroke-width': 1.25, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' });
		root.setAttribute('class', 'ill-fixture-type-symbol');
		if (options.label) {
			root.setAttribute('role', 'img');
			root.setAttribute('aria-label', String(options.label));
			var title = element('title');
			title.textContent = String(options.label);
			root.appendChild(title);
		} else {
			root.setAttribute('aria-hidden', 'true');
		}
		entities.forEach(function (entity) {
			switch (entity.kind) {
				case 'line':
					root.appendChild(element('line', { x1: x(entity.a[0]), y1: y(entity.a[1]), x2: x(entity.b[0]), y2: y(entity.b[1]) }));
					break;
				case 'circle':
					root.appendChild(element('circle', { cx: x(entity.c[0]), cy: y(entity.c[1]), r: round(entity.r * scale) }));
					break;
				case 'arc':
					var sweep = sweepOf(entity.start, entity.end);
					if (sweep >= 360) {
						root.appendChild(element('circle', { cx: x(entity.c[0]), cy: y(entity.c[1]), r: round(entity.r * scale) }));
						break;
					}
					var s = radians(entity.start), e = radians(entity.start + sweep);
					var r = round(entity.r * scale);
					// Counter-clockwise with y up is clockwise on screen (y down): sweep-flag 1.
					root.appendChild(element('path', {
						d: 'M ' + x(entity.c[0] + entity.r * Math.cos(s)) + ' ' + y(entity.c[1] + entity.r * Math.sin(s)) +
							' A ' + r + ' ' + r + ' 0 ' + (sweep > 180 ? 1 : 0) + ' 1 ' +
							x(entity.c[0] + entity.r * Math.cos(e)) + ' ' + y(entity.c[1] + entity.r * Math.sin(e)),
					}));
					break;
				case 'pline':
					root.appendChild(element(entity.closed ? 'polygon' : 'polyline', {
						points: entity.points.map(function (p) { return x(p[0]) + ',' + y(p[1]); }).join(' '),
					}));
					break;
				case 'text':
					var node = element('text', {
						x: x(entity.at[0]), y: y(entity.at[1]), 'font-size': round(entity.height * scale),
						fill: 'currentColor', stroke: 'none', 'font-family': 'sans-serif',
					});
					if (entity.rotation) node.setAttribute('transform', 'rotate(' + round(-entity.rotation) + ' ' + x(entity.at[0]) + ' ' + y(entity.at[1]) + ')');
					node.textContent = entity.text;
					root.appendChild(node);
					break;
			}
		});
		return root;
	}

	return { svg: svg, bounds: function (symbol) { return bounds(clean(symbol)); } };
})();
if (typeof window !== 'undefined') window.FixtureTypeSymbol = FixtureTypeSymbol;
