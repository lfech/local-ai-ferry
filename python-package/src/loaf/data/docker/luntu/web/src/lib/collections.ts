// Many datasets as few lines: those of one download, or of one named collection, are listed and chosen as one.
import type { Dataset } from './api';
import { matches } from './util';

/** A line of a list of datasets: one dataset, or a collection of several. */
export interface Entry { key: string; name: string; items: Dataset[]; whole: number }

const keyOf = (d: Dataset) => (d.collection ? [d.source === 'downloads' ? `hub/${d.folder}` : 'own', d.collection, d.owner?.id ?? ''].join('|') : '');

/** The lines of a list, in its order. `all` is what a collection may hold beside the datasets of this list. */
export function entriesOf(list: Dataset[], all: Dataset[] = list): Entry[] {
	const sizes = new Map<string, number>();
	for (const d of all) if (d.collection) sizes.set(keyOf(d), (sizes.get(keyOf(d)) ?? 0) + 1);
	const found = new Map<string, Entry>();
	for (const d of list) {
		const whole = sizes.get(keyOf(d)) ?? 1;
		// A collection of one dataset is just that dataset.
		const key = d.collection && whole > 1 ? keyOf(d) : `d|${d.id}`;
		const entry = found.get(key);
		if (entry) entry.items.push(d);
		else found.set(key, { key, name: key.startsWith('d|') ? d.name : d.collection!, items: [d], whole });
	}
	return [...found.values()];
}
export const isCollection = (e: Entry) => !e.key.startsWith('d|');

/** Names without what they share: the folders and the ending of downloaded files, unless two would then be the same. */
export function shortNames(names: string[]): Map<string, string> {
	const short = (name: string) => name.split('/').pop()!.replace(/(\.jsonl?)+$/i, '') || name;
	const count = new Map<string, number>();
	for (const name of names) count.set(short(name), (count.get(short(name)) ?? 0) + 1);
	return new Map(names.map((name) => [name, count.get(short(name)) === 1 ? short(name) : name.includes('/') ? name.slice(name.indexOf('/') + 1) : name]));
}

/** The datasets of a job in one short text; many are counted. */
export function datasetNames(list: { name: string }[] | null | undefined): string {
	const names = (list ?? []).map((d) => d.name).filter(Boolean);
	if (names.length <= 2) return names.join(', ');
	const folder = names[0].includes('/') ? names[0].split('/')[0] : '';
	if (folder && names.every((n) => n.startsWith(`${folder}/`))) return `${folder.replace('--', '/')} (${names.length} datasets)`;
	return `${names[0]}, ${names[1]} and ${names.length - 2} more`;
}

export const rowsOf = (items: Dataset[]) => (items.some((d) => d.rows != null) ? items.reduce((sum, d) => sum + (d.rows ?? 0), 0) : null);
export const formatsOfItems = (items: Dataset[]) => [...new Set(items.map((d) => d.format).filter((f) => !!f))].join(', ');

/** The datasets of a line that a search means: all when it names the line itself, else those that it names. */
export function found(entry: Entry, query: string, text: (d: Dataset) => string = (d) => d.name): Dataset[] {
	if (!query.trim() || matches(query, entry.name)) return entry.items;
	const own = entry.items.filter((d) => matches(query, `${entry.name} ${text(d)}`));
	return own.length ? own : entry.items;
}
