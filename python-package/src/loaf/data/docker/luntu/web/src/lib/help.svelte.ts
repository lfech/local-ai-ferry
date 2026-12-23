// The state of the Help tool: whether the next click explains, and the explanation that is open (lib/HelpLayer.svelte).
import { isTopic, SYMBOLS, TOPICS, type Topic, type TopicId } from './help';

export interface Explained {
	id: TopicId;
	topic: Topic;
	name: string; // the control that was clicked, '' for a part of the page
	note: string; // what that control itself does, or why it is off
	at: DOMRect;
}
export const helping = $state({ armed: false, open: null as Explained | null });

/** Explains one topic beside the element, as the small i does. */
export function explainTopic(id: TopicId, el: Element) {
	helping.armed = false;
	helping.open = { id, topic: TOPICS[id], name: '', note: '', at: el.getBoundingClientRect() };
}

const CONTROL = 'button, a, input, select, textarea, label, summary, [role="button"], [role="separator"]';
const oneLine = (text: string | null | undefined) => (text ?? '').replace(/\s+/g, ' ').trim();
function nameOf(el: HTMLElement): string {
	const field = el as HTMLInputElement;
	const text = oneLine(el.getAttribute('aria-label')) || oneLine(field.labels?.[0]?.querySelector('span')?.textContent)
		|| (/^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName) ? oneLine(field.labels?.[0]?.textContent) || oneLine(field.placeholder) : oneLine(el.innerText))
		|| oneLine(el.title);
	return text.length > 70 ? `${text.slice(0, 69)}…` : text;
}

/** What a click on the element explains: the control under the pointer and the nearest part of the page with a topic. */
export function target(el: Element, page: TopicId): { el: HTMLElement; id: TopicId; name: string; note: string } {
	const part = el.closest<HTMLElement>('[data-help]');
	const id = isTopic(part?.dataset.help) ? part.dataset.help : page;
	const control = el.closest<HTMLElement>(CONTROL);
	if (!control || (part && !part.contains(control))) return { el: part ?? (el as HTMLElement), id, name: '', note: '' };
	const name = nameOf(control);
	const symbol = oneLine(control.innerText) ? '' : SYMBOLS[control.querySelector<SVGElement>('svg[data-icon]')?.dataset.icon ?? ''] ?? '';
	const title = oneLine(control.title);
	const off = (control as HTMLButtonElement).disabled ? 'It is off at the moment.' : '';
	const own = title && title !== name ? (/[.!?]$/.test(title) ? title : `${title}.`) : '';
	const field = oneLine(control.closest<HTMLElement>('[data-note]')?.dataset.note); // what the server says about a setting
	return { el: control, id, name, note: [own || symbol || field, off].filter(Boolean).join(' ') };
}
export function explain(el: Element, page: TopicId) {
	const t = target(el, page);
	helping.armed = false;
	helping.open = { id: t.id, topic: TOPICS[t.id], name: t.name, note: t.note, at: t.el.getBoundingClientRect() };
}
