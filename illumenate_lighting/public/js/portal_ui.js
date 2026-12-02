/* One interaction kit for portal pages (UI-3): calls that fail one way, toasts, a focus-managed
 * dialog and confirm, one escape helper and inline field errors. Pages update the DOM in place after a
 * success instead of showing a dialog and reloading. */
(function () {
	'use strict';
	const t = (text, args) => (typeof __ === 'function' ? __(text, args) : String(text).replace(/\{(\d)\}/g, (_, i) => args[i]));
	const GENERIC = 'The request could not be completed. Retry, or reload the page if it keeps failing.';
	const NETWORK = 'You appear to be offline. Check your connection and retry.';

	function escape(value) {
		return String(value === undefined || value === null ? '' : value)
			.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
			.replace(/"/g, '&quot;').replace(/'/g, '&#39;');
	}

	// Plan 2.5: markup built by html`` escapes every interpolated value unless it is itself
	// html``/raw() output; arrays are joined. Assign the result to innerHTML directly.
	function SafeHTML(value) { this.value = value; }
	SafeHTML.prototype.toString = function () { return this.value; };

	function fragment(value) {
		if (value instanceof SafeHTML) return value.value;
		if (Array.isArray(value)) return value.map(fragment).join('');
		return escape(value);
	}

	function html(strings, ...values) {
		let out = strings[0];
		values.forEach((value, i) => { out += fragment(value) + strings[i + 1]; });
		return new SafeHTML(out);
	}

	// Trusted, static markup only (icons, translated chrome). Never pass user or server data.
	function raw(markup) { return new SafeHTML(String(markup === undefined || markup === null ? '' : markup)); }

	// Parse into an inert document: a live-document element would load <img onerror> payloads.
	function plain(markup) {
		const doc = new DOMParser().parseFromString(String(markup || ''), 'text/html');
		return (doc.body ? doc.body.textContent : '').trim();
	}

	// Frappe sends frappe.throw text as a JSON list of JSON-encoded {message} objects.
	function serverMessage(payload) {
		if (!payload) return '';
		if (typeof payload === 'string') return plain(payload);
		if (payload._server_messages) {
			try {
				const messages = JSON.parse(payload._server_messages).map(item => {
					try { const parsed = JSON.parse(item); return parsed.message || parsed; } catch (e) { return item; }
				});
				const text = messages.map(plain).filter(Boolean).join(' ');
				if (text) return text;
			} catch (e) { /* fall through */ }
		}
		if (payload.message && typeof payload.message === 'object' && payload.message.error) return plain(payload.message.error);
		if (payload.responseJSON) return serverMessage(payload.responseJSON);
		if (payload.status === 0) return t(NETWORK);
		return '';
	}

	function setBusy(button, busy) {
		if (!button) return;
		if (busy) {
			button.dataset.portalBusy = '1';
			button.disabled = true;
			button.setAttribute('aria-busy', 'true');
		} else if (button.dataset.portalBusy) {
			delete button.dataset.portalBusy;
			button.disabled = false;
			button.removeAttribute('aria-busy');
		}
	}

	// Plan 2.4: structured details from a {success:false} reply or a portal_error() response.
	// Transient means the request never got an application answer (offline, gateway, overload).
	function errorDetails(payload) {
		const body = payload && payload.responseJSON ? payload.responseJSON : payload;
		const structured = body && typeof body === 'object' && body.portal_error && typeof body.portal_error === 'object' ? body.portal_error : {};
		const status = payload && typeof payload.status === 'number' ? payload.status : null;
		return {
			code: structured.code || null,
			field: structured.field || null,
			hint: structured.hint || null,
			status,
			transient: status === 0 || status === 502 || status === 503 || status === 504,
			serverText: structured.message ? plain(structured.message) : '',
		};
	}

	function call(method, args, options) {
		options = options || {};
		setBusy(options.busy, true);
		return new Promise((resolve, reject) => {
			const fail = (message, details) => {
				details = details || {};
				const error = new Error(details.serverText || message || t(GENERIC));
				error.portal = true;
				error.code = details.code || null;
				error.field = details.field || null;
				error.hint = details.hint || null;
				error.status = details.status === undefined ? null : details.status;
				error.transient = !!details.transient;
				reject(error);
			};
			const send = () => {
				try {
					frappe.call({
						method,
						args: args || {},
						type: options.type || 'POST',
						callback(r) {
							const message = r ? r.message : undefined;
							if (message && typeof message === 'object' && message.success === false) {
								fail(plain(message.error), {code: message.error_code, field: message.field, hint: message.hint && plain(message.hint)});
								return;
							}
							if (options.successToast) toast(options.successToast, 'green');
							resolve(message);
						},
						error(payload) { fail(serverMessage(payload), errorDetails(payload)); },
					});
				} catch (error) {
					fail(error && error.message);
				}
			};
			// Frappe writes frappe.csrf_token in a script at the very end of <body>, after the page's
			// own scripts. A call made while the page is still parsing would send no token and get
			// "Invalid Request" (HTTP 400), so it waits for the document to finish parsing first.
			if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', send, {once: true});
			else send();
		}).finally(() => setBusy(options.busy, false));
	}

	let toastRegion;
	let announcer;
	// Frappe's alert container is not a live region, so screen readers hear the same text from a
	// visually hidden status region (UI-7). The region exists before its text changes so it is announced.
	function announce(message) {
		if (!announcer || !announcer.isConnected) {
			announcer = document.createElement('div');
			announcer.className = 'sr-only ill-announcer';
			announcer.setAttribute('role', 'status');
			announcer.setAttribute('aria-live', 'polite');
			document.body.append(announcer);
		}
		announcer.textContent = '';
		setTimeout(() => { announcer.textContent = String(message); }, 50);
	}

	function toast(message, tone) {
		if (frappe.show_alert) {
			frappe.show_alert({message: escape(message), indicator: tone || 'green'});
			announce(message);
			return;
		}
		if (!toastRegion || !toastRegion.isConnected) {
			toastRegion = document.createElement('div');
			toastRegion.className = 'ill-toasts';
			toastRegion.setAttribute('role', 'status');
			toastRegion.setAttribute('aria-live', 'polite');
			document.body.append(toastRegion);
		}
		const item = document.createElement('div');
		item.className = 'ill-toast ill-toast--' + (tone || 'green');
		item.textContent = message;
		toastRegion.append(item);
		setTimeout(() => item.remove(), 5000);
	}

	// Plan 8.3: the one portal dialog. Focus moves inside, Tab and Shift+Tab stay inside, Escape
	// and a backdrop click cancel, and focus returns to the opener. `content` is a DOM node, never
	// markup. Returns {element, close(value), closed}; `closed` resolves with the close value.
	const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';
	function dialog(options) {
		options = options || {};
		const previous = document.activeElement;
		const backdrop = document.createElement('div');
		backdrop.className = ('ill-dialog ' + (options.className || '')).trim();
		const box = document.createElement('div');
		box.setAttribute('role', options.role || 'dialog');
		box.setAttribute('aria-modal', 'true');
		box.setAttribute('tabindex', '-1');
		box.className = options.className ? 'ill-dialog__box ' + options.className + '__dialog' : 'ill-dialog__box';
		const title = document.createElement('h2');
		title.className = 'h5 mb-2';
		title.id = 'ill-dialog-' + Math.random().toString(36).slice(2);
		title.textContent = options.title || '';
		box.setAttribute('aria-labelledby', title.id);
		box.append(title);
		if (options.content) box.append(options.content);
		backdrop.append(box);
		let open = true;
		let settle;
		const closed = new Promise(resolve => { settle = resolve; });
		const close = value => {
			if (!open) return;
			open = false;
			document.removeEventListener('keydown', onKey, true);
			backdrop.remove();
			if (previous && previous.focus && previous.isConnected) previous.focus();
			settle(value);
		};
		const onKey = event => {
			if (event.key === 'Escape') {
				event.preventDefault();
				close(options.cancelValue);
			} else if (event.key === 'Tab') {
				const items = Array.from(box.querySelectorAll(FOCUSABLE));
				event.preventDefault();
				if (!items.length) { box.focus(); return; }
				const index = items.indexOf(document.activeElement);
				const next = index < 0 ? (event.shiftKey ? items.length - 1 : 0) : (index + (event.shiftKey ? -1 : 1) + items.length) % items.length;
				items[next].focus();
			}
		};
		backdrop.addEventListener('click', event => { if (event.target === backdrop) close(options.cancelValue); });
		document.addEventListener('keydown', onKey, true);
		document.body.append(backdrop);
		const first = options.initialFocus || box.querySelector(FOCUSABLE) || box;
		first.focus();
		return {element: box, close, closed};
	}

	function confirm(options) {
		options = options || {};
		const content = document.createDocumentFragment();
		const body = document.createElement('p');
		body.className = 'mb-4';
		body.textContent = options.body || '';
		const actions = document.createElement('div');
		actions.className = 'd-flex justify-content-end';
		const cancel = document.createElement('button');
		cancel.type = 'button'; cancel.className = 'btn btn-secondary mr-2'; cancel.textContent = options.cancelLabel || t('Cancel');
		const ok = document.createElement('button');
		ok.type = 'button'; ok.className = 'btn ' + (options.tone === 'danger' ? 'btn-danger' : 'btn-primary');
		ok.textContent = options.confirmLabel || t('Continue');
		actions.append(cancel, ok);
		content.append(body, actions);
		const box = dialog({title: options.title || t('Are you sure?'), content, className: 'ill-confirm', cancelValue: false, initialFocus: ok});
		cancel.addEventListener('click', () => box.close(false));
		ok.addEventListener('click', () => box.close(true));
		return box.closed;
	}

	function fieldErrors(form, errors) {
		form.querySelectorAll('.ill-field-error').forEach(node => node.remove());
		form.querySelectorAll('.is-invalid').forEach(node => { node.classList.remove('is-invalid'); node.removeAttribute('aria-invalid'); });
		let first = null;
		Object.entries(errors || {}).forEach(([name, message]) => {
			const input = form.querySelector('[name="' + name + '"]');
			if (!input) return;
			input.classList.add('is-invalid');
			input.setAttribute('aria-invalid', 'true');
			const note = document.createElement('div');
			note.className = 'invalid-feedback ill-field-error';
			note.id = (input.id || name) + '-error';
			note.textContent = message;
			input.setAttribute('aria-describedby', note.id);
			input.insertAdjacentElement('afterend', note);
			first = first || input;
		});
		if (first) first.focus();
		return !!first;
	}

	// UI-5: async sections share one loading skeleton, one empty state and one error state with Retry.
	function skeleton(container, label, rows) {
		const note = document.createElement('span');
		note.className = 'sr-only';
		note.textContent = label || t('Loading…');
		const box = document.createElement('div');
		box.className = 'ill-skeleton';
		box.setAttribute('aria-hidden', 'true');
		for (let index = 0; index < (rows || 3); index += 1) {
			const line = document.createElement('div');
			line.className = 'ill-skeleton__line';
			box.append(line);
		}
		container.setAttribute('aria-busy', 'true');
		container.replaceChildren(note, box);
	}

	function state(container, className, options) {
		const box = document.createElement('div');
		box.className = 'ill-empty ill-empty--quiet ' + className;
		if (options.icon) {
			const icon = document.createElement('i');
			icon.className = 'fa fa-' + options.icon;
			icon.setAttribute('aria-hidden', 'true');
			box.append(icon);
		}
		if (options.title) {
			const title = document.createElement('h3');
			title.textContent = options.title;
			box.append(title);
		}
		if (options.text) {
			const text = document.createElement('p');
			text.textContent = options.text;
			box.append(text);
		}
		container.setAttribute('aria-busy', 'false');
		container.replaceChildren(box);
		return box;
	}

	function empty(container, options) {
		return state(container, 'ill-empty--none', options || {});
	}

	function failed(container, message, retry) {
		const box = state(container, 'ill-empty--error', {
			icon: 'exclamation-circle',
			title: t('This section could not load'),
			text: message || t(GENERIC),
		});
		box.setAttribute('role', 'alert');
		if (retry) {
			const button = document.createElement('button');
			button.type = 'button';
			button.className = 'btn btn-sm btn-outline-primary';
			button.textContent = t('Retry');
			button.addEventListener('click', () => retry());
			box.append(button);
		}
		return box;
	}

	/* Plan 2.3: the one portal API layer. PortalAPI.call(method, args, {button, form, retry, type,
	 * successToast, toast}) returns a promise, keeps the triggering button busy for the whole call
	 * (retries included), shows a field error under the named input of `form` when the server names
	 * a field, and otherwise shows one red toast (pass toast: false to handle it yourself). The
	 * rejected Error carries code/field/hint/status from the server. `retry` re-sends only after a
	 * transport failure (offline, 502/503/504) where the server gave no answer; pass it for reads
	 * and idempotent writes only. */
	const RETRY_DELAY_MS = 600;
	function apiCall(method, args, options) {
		options = options || {};
		const button = options.button || null;
		const form = options.form || null;
		const retries = Math.max(0, Math.min(3, parseInt(options.retry, 10) || 0));
		if (form) fieldErrors(form, {});
		setBusy(button, true);
		const attempt = left => call(method, args, {type: options.type, successToast: options.successToast}).catch(error => {
			if (left > 0 && error.transient) {
				return new Promise(resolve => setTimeout(resolve, RETRY_DELAY_MS * (retries - left + 1))).then(() => attempt(left - 1));
			}
			throw error;
		});
		return attempt(retries).catch(error => {
			const text = error.hint ? error.message + ' ' + error.hint : error.message;
			const inline = !!(form && error.field) && fieldErrors(form, {[error.field]: text});
			if (!inline && options.toast !== false) toast(text, 'red');
			error.shown = inline || options.toast !== false;
			throw error;
		}).finally(() => setBusy(button, false));
	}

	// Plan 8.3: tablists marked [role="tablist"][data-ill-tabs] follow the WAI-ARIA tabs pattern.
	// Left/Right wrap, Home/End jump, and only the selected tab is in the Tab order. Selection
	// itself stays with the page (Bootstrap's tab plugin), which reacts to the synthetic click.
	function syncTabs(list) {
		list.querySelectorAll('[role="tab"]').forEach(tab => {
			const selected = tab.classList.contains('active');
			tab.setAttribute('aria-selected', String(selected));
			tab.setAttribute('tabindex', selected ? '0' : '-1');
		});
	}
	document.addEventListener('keydown', event => {
		const tab = event.target && event.target.closest && event.target.closest('[data-ill-tabs] [role="tab"]');
		if (!tab) return;
		const tabs = Array.from(tab.closest('[data-ill-tabs]').querySelectorAll('[role="tab"]'));
		const index = tabs.indexOf(tab);
		const next = {ArrowRight: index + 1, ArrowLeft: index - 1, Home: 0, End: tabs.length - 1}[event.key];
		if (next === undefined) return;
		event.preventDefault();
		const target = tabs[(next + tabs.length) % tabs.length];
		target.focus();
		target.click();
	});
	document.addEventListener('click', event => {
		const list = event.target && event.target.closest && event.target.closest('[data-ill-tabs]');
		if (list) setTimeout(() => syncTabs(list), 0);
	});

	window.PortalUI = {call, toast, announce, confirm, dialog, syncTabs, escape, html, raw, plain, fieldErrors, serverMessage, skeleton, empty, failed};
	window.PortalAPI = {call: apiCall};
})();
