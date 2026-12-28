// The one confirmation of every change: preview the command, show it, send it when it is confirmed.
import { ApiError } from './api';
import { app, commandStarted, fail } from './app.svelte';
import { system, type CommandBody, type Preview } from './system';

export interface Question extends Pick<Preview, 'title' | 'text' | 'verb' | 'danger' | 'restart' | 'lists' | 'facts' | 'points' | 'warning'> {
	docker: string[];
	/** The button that changes nothing (default Cancel). */
	keep?: string;
	/** Runs when it is confirmed; throws to show its error in the dialog. */
	run: () => Promise<unknown>;
	done: (ok: boolean) => void;
}

export const ask = $state({ question: null as Question | null });

/** Asks first; resolves true when the action ran, false when it was cancelled. */
export function confirmAction(q: Omit<Question, 'done' | 'docker'> & { docker?: string[] }): Promise<boolean> {
	return new Promise((done) => (ask.question = { docker: [], ...q, done }));
}

/** Previews a typed command, asks, then sends it. The command then shows in the bar until it ends.
 *  A caller that passes onPreviewError takes over showing preview validation errors. */
export async function runCommand(body: CommandBody, onPreviewError?: (error: unknown) => void): Promise<boolean> {
	let preview: Preview;
	try {
		preview = await system.preview(body);
	} catch (e) {
		if (onPreviewError) onPreviewError(e);
		else fail(e);
		return false;
	}
	return confirmAction({
		...preview,
		run: async () => {
			const started = await system.command(body);
			// Luntu stops itself: show how to bring it back instead of waiting for it to reconnect.
			if (preview.stops_luntu) app.stopped = preview.restart ?? 'loaf run';
			else commandStarted(started);
		}
	});
}

export const errorText = (e: unknown) => (e instanceof ApiError || e instanceof Error ? e.message : String(e));

/** The text of an error for the dialog or form it belongs to. An ended session shows the signed-out page instead. */
export function dialogError(e: unknown): string {
	if (e instanceof ApiError && e.status === 401) fail(e);
	return errorText(e);
}
