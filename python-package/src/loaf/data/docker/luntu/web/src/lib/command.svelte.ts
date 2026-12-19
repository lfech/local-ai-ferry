// The one confirmation of every change: preview the command, show it, send it when it is confirmed.
import { ApiError } from './api';
import { commandStarted, fail } from './app.svelte';
import { system, type CommandBody, type Preview } from './system';

export interface Question extends Pick<Preview, 'title' | 'text' | 'verb' | 'danger'> {
	docker: string[];
	/** Runs when it is confirmed; throws to show its error in the dialog. */
	run: () => Promise<unknown>;
	done: (ok: boolean) => void;
}

export const ask = $state({ question: null as Question | null });

/** Asks first; resolves true when the action ran, false when it was cancelled. */
export function confirmAction(q: Omit<Question, 'done' | 'docker'> & { docker?: string[] }): Promise<boolean> {
	return new Promise((done) => (ask.question = { docker: [], ...q, done }));
}

/** Previews a typed command, asks, then sends it. The command then shows in the bar until it ends. */
export async function runCommand(body: CommandBody): Promise<boolean> {
	let preview: Preview;
	try {
		preview = await system.preview(body);
	} catch (e) {
		fail(e);
		return false;
	}
	return confirmAction({
		...preview,
		run: async () => commandStarted(await system.command(body))
	});
}

export const errorText = (e: unknown) => (e instanceof ApiError || e instanceof Error ? e.message : String(e));
