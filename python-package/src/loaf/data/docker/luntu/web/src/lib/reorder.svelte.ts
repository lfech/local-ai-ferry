/** Reorders a vertical list by a grip, like icons on a phone's home screen: the grabbed card lifts and follows the
 * pointer, the other cards glide out of its way, and on release it settles into the free place. The cards move by
 * transforms alone; the list itself changes once at the end, so the forms in the cards keep their state. */

const SETTLE_MS = 200; // the transition of .slot in the page that shows the list
const EDGE = 70; // distance from the edge of the scrolling area where dragging scrolls it

export class Reorder {
	key = $state<number | null>(null);
	settling = $state(false);
	#from = $state(0);
	#to = $state(0);
	#offset = $state(0);
	#space = $state(0); // height of the grabbed card and the gap below it
	#tops: number[] = [];
	#heights: number[] = [];
	#gap = 0;
	#grip = 0; // where in the card the pointer holds it
	#pointer = 0;
	#list: HTMLElement | null = null;
	#scroller: HTMLElement | null = null;
	#frame = 0;
	#timer: ReturnType<typeof setTimeout> | undefined;

	constructor(private move: (from: number, to: number) => void) {}

	/** Pointer down on the grip of the card `key`. Its slot is a direct child of the element with data-reorder. */
	grab(event: PointerEvent, key: number) {
		if (event.button !== 0 || this.key !== null) return;
		const slot = (event.currentTarget as HTMLElement).closest<HTMLElement>('[data-reorder] > *');
		const list = slot?.parentElement;
		if (!slot || !list || list.children.length < 2) return;
		event.preventDefault();
		const slots = [...list.children] as HTMLElement[];
		this.#tops = slots.map((s) => s.offsetTop - slots[0].offsetTop);
		this.#heights = slots.map((s) => s.offsetHeight);
		this.#from = this.#to = slots.indexOf(slot);
		this.#gap = this.#tops[1] - this.#heights[0];
		this.#space = this.#heights[this.#from] + this.#gap;
		this.#list = list;
		this.#scroller = list.closest('main');
		this.#pointer = event.clientY;
		this.#grip = event.clientY - slot.getBoundingClientRect().top;
		this.#offset = 0;
		this.key = key;
		document.documentElement.classList.add('reordering');
		addEventListener('pointermove', this.#onmove);
		addEventListener('pointerup', this.#onup);
		addEventListener('pointercancel', this.#oncancel);
		addEventListener('keydown', this.#onkey, true);
		this.#frame = requestAnimationFrame(this.#scroll);
	}

	/** Arrow keys on the focused grip move the card by one place. */
	nudge(event: KeyboardEvent, index: number, count: number) {
		const to = index + (event.key === 'ArrowUp' ? -1 : event.key === 'ArrowDown' ? 1 : 0);
		if (to === index || this.key !== null) return;
		event.preventDefault();
		if (to >= 0 && to < count) this.move(index, to);
	}

	/** The place that card `i` has while dragging, for its number. */
	place(i: number): number {
		if (this.key === null) return i;
		if (i === this.#from) return this.#to;
		if (i > this.#from && i <= this.#to) return i - 1;
		return i < this.#from && i >= this.#to ? i + 1 : i;
	}

	/** The transform of slot `i`. */
	transform(i: number): string | undefined {
		if (this.key === null) return undefined;
		const y = i === this.#from ? this.#offset : (this.place(i) - i) * this.#space;
		return `translateY(${y}px)`;
	}

	destroy() {
		clearTimeout(this.#timer);
		this.#release();
		this.key = null;
	}

	#onmove = (event: PointerEvent) => {
		this.#pointer = event.clientY;
		this.#follow();
	};
	#onup = () => this.#settle(this.#to);
	#oncancel = () => this.#settle(this.#from);
	#onkey = (event: KeyboardEvent) => {
		if (event.key !== 'Escape') return;
		event.stopPropagation();
		this.#settle(this.#from);
	};

	#follow() {
		const [from, tops, heights] = [this.#from, this.#tops, this.#heights];
		const last = tops.length - 1;
		const wanted = this.#pointer - this.#grip - this.#list!.getBoundingClientRect().top;
		// A card gives way once the edge of the dragged one passes its middle; the list's ends stop the drag.
		const top = Math.max(-this.#gap, Math.min(wanted, tops[last] + heights[last] - heights[from] + this.#gap));
		let to = from;
		for (let i = from + 1; i <= last && top + heights[from] > tops[i] + heights[i] / 2; i++) to = i;
		for (let i = from - 1; i >= 0 && top < tops[i] + heights[i] / 2; i--) to = i;
		this.#to = to;
		this.#offset = top - tops[from];
	}

	#scroll = () => {
		const area = this.#scroller?.getBoundingClientRect();
		if (area) {
			const above = area.top + EDGE - this.#pointer, below = this.#pointer - (area.bottom - EDGE);
			const step = above > 0 ? -above / 5 : below > 0 ? below / 5 : 0;
			if (step) {
				this.#scroller!.scrollTop += step;
				this.#follow();
			}
		}
		this.#frame = requestAnimationFrame(this.#scroll);
	};

	#settle(to: number) {
		this.#release();
		const [from, heights] = [this.#from, this.#heights];
		const passed = to > from ? heights.slice(from + 1, to + 1) : heights.slice(to, from);
		this.#to = to;
		this.#offset = Math.sign(to - from) * passed.reduce((sum, h) => sum + h + this.#gap, 0);
		this.settling = true;
		this.#timer = setTimeout(() => {
			this.settling = false;
			this.key = null;
			if (to !== from) this.move(from, to);
		}, matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : SETTLE_MS);
	}

	#release() {
		cancelAnimationFrame(this.#frame);
		document.documentElement.classList.remove('reordering');
		removeEventListener('pointermove', this.#onmove);
		removeEventListener('pointerup', this.#onup);
		removeEventListener('pointercancel', this.#oncancel);
		removeEventListener('keydown', this.#onkey, true);
	}
}
