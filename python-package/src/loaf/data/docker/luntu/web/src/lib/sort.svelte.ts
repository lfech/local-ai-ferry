// Sortable tables: the order state for SortHead and a sort that keeps rows without a value last in both directions.
export class Sort<K extends string> {
	key = $state() as K;
	dir = $state<1 | -1>(1);
	private first: Partial<Record<K, 1 | -1>>;

	/** `first` is the direction of the first click on a column (default ascending). */
	constructor(key: K, first: Partial<Record<K, 1 | -1>> = {}) {
		this.key = key;
		this.first = first;
		this.dir = first[key] ?? 1;
	}
	by(key: K) {
		if (this.key === key) this.dir = this.dir === 1 ? -1 : 1;
		else {
			this.key = key;
			this.dir = this.first[key] ?? 1;
		}
	}
	aria = (key: K) => (this.key === key ? (this.dir === 1 ? 'ascending' : 'descending') : 'none') as 'ascending' | 'descending' | 'none';
	mark = (key: K) => (this.key === key ? (this.dir === 1 ? '▲' : '▼') : '');
	/** Rows sorted by `value(row, key)`; a missing value (null) goes last either way. Ties sort by `tie(row)`. */
	rows<T>(rows: T[], value: (row: T, key: K) => string | number | null | undefined, tie: (row: T) => string): T[] {
		if (!this.key) return rows; // no column chosen yet: the order they came in
		return [...rows].sort((a, b) => {
			const x = value(a, this.key) ?? null;
			const y = value(b, this.key) ?? null;
			if (x === null || y === null) return Number(x === null) - Number(y === null) || tie(a).localeCompare(tie(b));
			const order = typeof x === 'number' && typeof y === 'number' ? x - y : String(x).toLowerCase().localeCompare(String(y).toLowerCase());
			return this.dir * order || tie(a).localeCompare(tie(b));
		});
	}
}
