// What the Hugging Face download fields of the Models and Datasets pages share: reading what was typed or pasted, and
// the size line of a search suggestion.
import { sizeText } from './system';

export const REPOSITORY = /^[\w.-]+\/[\w.-]+$/;

export interface HubSource {
	repository: string; // owner/name, or the text typed so far
	revision: string; // from a pasted …/tree/REV/… or …/blob/REV/… link, else ''
	tag: string; // models: the quantization after `:` (hf.co/owner/name:Q4_K_M), else ''
	link: boolean; // whether a link was pasted (then the text is not searched while it is incomplete)
}

/** Read `owner/name`, `hf.co/owner/name:TAG` or a page link such as
 *  `https://huggingface.co/datasets/owner/name/tree/main/data?x=1`; datasets carry `datasets/` in their links. */
export function parseHubSource(value: string, kind: 'model' | 'dataset'): HubSource {
	let text = value.trim();
	const host = /^(?:https?:\/\/)?(?:www\.)?(?:huggingface\.co|hf\.co)(?:\/|$)/i;
	const link = host.test(text);
	if (link) {
		text = text.replace(host, '').replace(/[?#].*$/, '');
		if (kind === 'dataset') text = text.replace(/^datasets\//i, '');
	}
	const parts = text.split('/');
	let revision = '';
	if (link && parts.length >= 4 && ['tree', 'blob', 'resolve'].includes(parts[2])) {
		try { revision = decodeURIComponent(parts[3]); } catch { revision = parts[3]; }
	}
	let repository = (link ? parts.slice(0, 2) : parts).join('/').replace(/\/+$/, '');
	let tag = '';
	const cut = kind === 'model' ? repository.indexOf(':') : -1;
	if (cut >= 0) {
		tag = repository.slice(cut + 1).trim();
		repository = repository.slice(0, cut);
	}
	return { repository: repository.trim(), revision, tag, link };
}

/** The search text for the suggestions: what was typed, never a link to another site or one still being typed. */
export const searchText = (source: HubSource, typed: string) =>
	/^https?:/i.test(typed.trim()) && !source.link ? '' : source.repository;

export const countText = (n: number) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `${Math.round(n / 1e3)}k` : String(n));

/** 494032768 → "0.5B params". */
export function paramsText(n: number | null | undefined): string {
	if (!n) return '';
	return n >= 1e9 ? `${(n / 1e9).toFixed(n >= 1e10 ? 0 : 1)}B params` : n >= 1e6 ? `${Math.round(n / 1e6)}M params` : `${n} params`;
}

/** The row class of a dataset card: "10K<n<100K" → "10K–100K rows", "n<1K" → "<1K rows". */
export function rowsText(value: string | null | undefined): string {
	if (!value) return '';
	const range = /^([\w.]+)<n<([\w.]+)$/.exec(value);
	if (range) return `${range[1]}–${range[2]} rows`;
	const bound = /^n([<>])([\w.]+)$/.exec(value);
	return bound ? `${bound[1]}${bound[2]} rows` : '';
}

export interface HubHit {
	id: string;
	downloads?: number | null;
	likes?: number | null;
	parameters?: number | null; // models
	rows?: string | null; // datasets: the size class of the card
	size?: number | null; // bytes of the download when Hugging Face knows them
}

/** "0.5B params · 988 MB" or "10K–100K rows · 24.3 MB"; empty when nothing is known. */
export const hitSize = (hit: HubHit) =>
	[paramsText(hit.parameters), rowsText(hit.rows), hit.size ? sizeText(hit.size) : ''].filter(Boolean).join(' · ');
