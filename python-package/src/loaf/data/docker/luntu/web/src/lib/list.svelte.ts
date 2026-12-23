import { matches } from './util';

// What a list shows of its rows: a search and one page at a time. The page of the app keeps the rows; this keeps the view,
// so a list stays short however many rows a deployment collects.
export class List<T> {
	query = $state('');
	wanted = $state(0); // the page asked for; `page` is the one that exists
	size = $state(10);
	small = $state(10); // a list up to this length needs no search
	private rows: () => T[];
	private text: (row: T) => string;

	/** `text` is what the search looks at. */
	constructor(rows: () => T[], text: (row: T) => string, size = 10) {
		this.rows = rows;
		this.text = text;
		this.small = size;
		this.size = size;
	}
	total = $derived.by(() => this.rows().length);
	found = $derived.by(() => (this.query.trim() ? this.rows().filter((row) => matches(this.query, this.text(row))) : this.rows()));
	pages = $derived(Math.max(1, Math.ceil(this.found.length / this.size)));
	page = $derived(Math.min(this.wanted, this.pages - 1));
	shown = $derived(this.found.slice(this.page * this.size, (this.page + 1) * this.size));
	/** Whether the list is long enough for a search and pages. */
	long = $derived(this.total > this.small || !!this.query);

	search(query: string) {
		this.query = query;
		this.wanted = 0;
	}
	resize(size: number) {
		const first = this.page * this.size;
		this.size = size;
		this.wanted = Math.floor(first / size);
	}
	/** Turns to the page that holds the row. */
	reveal(is: (row: T) => boolean) {
		let at = this.found.findIndex(is);
		if (at < 0 && this.query) {
			this.search('');
			at = this.rows().findIndex(is);
		}
		if (at >= 0) this.wanted = Math.floor(at / this.size);
	}
}

/** A choice that this browser keeps, such as which sections are folded. */
export function remembered(key: string, fallback: boolean): boolean {
	try {
		const saved = localStorage.getItem(`luntu-${key}`);
		return saved === null ? fallback : saved === '1';
	} catch { return fallback; }
}
export function remember(key: string, value: boolean) {
	try { localStorage.setItem(`luntu-${key}`, value ? '1' : '0'); } catch { /* private mode: it then lasts for this page */ }
}
