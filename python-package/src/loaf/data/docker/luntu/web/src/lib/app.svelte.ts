// Shared application state: account, settings, project list, GPU state and theme.
import { untrack } from 'svelte';
import { ACTIVE, api, ApiError, type Gpus, type Id, type Project, type Restoring, type Run, type RunStatus } from './api';
import { system, type PinState, type SecretState, type Summary } from './system';
import { runDetail, runTitle } from './util';

export type Theme = 'system' | 'light' | 'dark';

export const app = $state({
	account: '',
	role: '',
	permissions: [] as string[],
	loaded: false, // the account and its permissions are known
	summary: null as Summary | null,
	reconnecting: false, // loaf recreates Luntu: requests fail for some seconds
	stopped: null as string | null, // Luntu was stopped from its Overview: the host command that starts it again
	restoring: null as Restoring | null, // a backup restore pauses Luntu: only its progress is shown
	failure: null as { title: string; text: string; command?: string } | null, // the last failed command, until it is dismissed
	success: null as { id: string; title: string } | null, // the last finished command, shown for some seconds
	ended: [] as { id: string; title: string; detail: string; status: RunStatus }[], // own jobs that ended while Luntu was open
	title: '', // what the open page adds to the tab title (a training's name, a job's progress)
	secrets: null as SecretState | null, // whether the other secrets are encrypted with a Luntu password
	pins: null as PinState | null, // the image pins of this release that the deployment does not build on yet
	edits: {} as Record<string, string>, // unsaved configuration changes: they survive a visit to another page
	done: 0, // counts finished commands: pages reload their data when it changes
	online: false,
	prepare: false,
	sources: false,
	projects: [] as Project[],
	recent: [] as string[], // trainings opened lately, newest first: this browser keeps them
	working: [] as Run[], // the jobs that run or wait now, with their progress
	gpus: null as Gpus | null,
	resourcePause: 5, // seconds between two updates of them: this browser keeps the choice
	error: '',
	creating: false, // the New project dialog is wanted
	sealing: false, // the dialog that encrypts the secrets is open
	pinning: false, // the dialog about new image pins is open; it follows the one that encrypts the secrets
	signedOut: false, // the session has ended: every request answers 401
	panel: false, // the account panel is open
	theme: 'system' as Theme
});

export function fail(e: unknown) {
	// While loaf recreates Luntu the API answers 502 or not at all: that is a short wait, not an error.
	if (pausing(e)) return;
	if (e instanceof ApiError && e.status === 401) return void (app.signedOut = true);
	if (unreachable(e)) return void (app.reconnecting = true);
	app.error = e instanceof Error ? e.message : String(e);
}

/** Whether the account has the permission (the server checks every request again). */
export const can = (id: string) => app.permissions.includes(id);

/** The System pages and who may open them: the reading permission, or the one that works the page. */
export const systemPages: { id: string; text: string; see: () => boolean }[] = [
	{ id: 'overview', text: 'Overview', see: () => can('s.view') },
	{ id: 'config', text: 'Configuration', see: () => can('s.view') },
	{ id: 'models', text: 'Models', see: () => can('s.view') || can('m.edit') || can('m.download') },
	{ id: 'secrets', text: 'Secrets', see: () => can('s.view') || can('x.secrets') },
	{ id: 'images', text: 'Images', see: () => can('s.view') },
	{ id: 'volumes', text: 'Volumes', see: () => can('s.view') },
	{ id: 'backups', text: 'Exports / Backups', see: () => can('s.view') },
	{ id: 'activity', text: 'Activity', see: () => can('s.view') }
];
export const mayOpen = (id: string) => !!systemPages.find((p) => p.id === id)?.see();

/** Loads the data of a page. A failure of the first load stays at its place (see Loading.svelte), a later one keeps the
 *  shown data and goes to the banner. */
export class Loader {
	error = $state('');
	status = $state(0);
	busy = $state(false);
	/** `has` tells whether the page already shows data. */
	constructor(private load: () => Promise<unknown>, private has: () => boolean) {}
	run = async () => {
		this.busy = true;
		try {
			await this.load();
			this.error = '';
			this.status = 0;
		} catch (e) {
			const short = e instanceof ApiError && (!!e.restoring || e.status === 401 || unreachable(e));
			if (this.has() || short) fail(e);
			if (!this.has()) {
				this.error = e instanceof Error ? e.message : String(e);
				this.status = e instanceof ApiError ? e.status : 0;
			}
		} finally {
			this.busy = false;
		}
	};
}

/** Calls `load` now, whenever a command has ended or Luntu has come back, and every `every` ms when that is set. */
export function reloadOnCommand(load: () => unknown, every = 0) {
	$effect(() => {
		app.done;
		untrack(load);
	});
	$effect(() => {
		if (!every) return;
		const t = setInterval(load, every);
		return () => clearInterval(t);
	});
}

export async function refreshProjects() {
	try {
		// The own trainings come first, then those of the other accounts.
		const list = await api.projects();
		app.projects = [...list.filter((p) => !p.owner), ...list.filter((p) => p.owner)];
	} catch (e) {
		fail(e);
	}
}

export async function refreshSettings() {
	try {
		const s = await api.settings();
		app.online = !!s.online;
		app.prepare = !!s.prepare;
		app.sources = !!s.sources;
	} catch { /* keep the last state */ }
}

let reading = false;
async function readGpus() {
	if (reading) return; // a GPU check may take longer than the pause between two updates
	reading = true;
	try {
		app.gpus = await api.gpus();
	} catch {
		app.gpus = null;
	} finally {
		reading = false;
	}
}
export async function refreshGpus() {
	await readGpus();
	await watchRuns();
}

/** The seconds between two updates of the resource monitor that can be chosen. The runner checks the GPUs with a
 *  container, at most every 5 seconds for all browsers together; the CPU and the memory are read each time. */
export const RESOURCE_PAUSES = [2, 5, 10, 30, 60];
const PAUSE = 'luntu-resource-pause';
let gpuTimer: ReturnType<typeof setInterval> | undefined;
function readResourcePause() {
	try {
		const stored = Number(localStorage.getItem(PAUSE));
		if (RESOURCE_PAUSES.includes(stored)) app.resourcePause = stored;
	} catch { /* storage blocked: the default */ }
}
function startResourceTimer() {
	clearInterval(gpuTimer);
	gpuTimer = setInterval(readGpus, app.resourcePause * 1000);
}
export function setResourcePause(seconds: number) {
	if (!RESOURCE_PAUSES.includes(seconds)) return;
	app.resourcePause = seconds;
	try { localStorage.setItem(PAUSE, String(seconds)); } catch { /* private mode: until the page is reloaded */ }
	startResourceTimer();
	void readGpus();
}

// The own jobs that were active at the last look. Their end is reported on every page, because a training runs for hours.
const active = new Map<string, RunStatus>();
let counted = '';
async function watchRuns() {
	if (!app.gpus || !app.loaded || !can('r.view')) return;
	const count = `${app.gpus.running}/${app.gpus.queued}`;
	// The counters come with every poll; the list is read only while something runs or when they change.
	if (count === counted && !app.working.length) return;
	counted = count;
	try {
		const runs = await api.runs();
		app.working = runs.filter((run) => ACTIVE.includes(run.status));
		for (const run of runs) {
			const id = String(run.id);
			if (run.owner) continue;
			if (ACTIVE.includes(run.status)) active.set(id, run.status);
			else if (active.delete(id) && run.status !== 'cancelled' && !location.hash.startsWith(`#/jobs/${id}`))
				app.ended = [...app.ended, { id, title: runTitle(run), detail: runDetail(run), status: run.status }].slice(-3);
		}
	} catch { /* the next poll looks again */ }
}

/** Notes the training that is open, so that the sidebar of a long list keeps it. */
const RECENT = 'luntu-recent-trainings';
export function openedTraining(id: string) {
	if (app.recent[0] === id) return;
	app.recent = [id, ...app.recent.filter((x) => x !== id)].slice(0, 5);
	try { localStorage.setItem(RECENT, JSON.stringify(app.recent)); } catch { /* private mode */ }
}
function readRecent() {
	try {
		const saved: unknown = JSON.parse(localStorage.getItem(RECENT) ?? '[]');
		if (Array.isArray(saved)) app.recent = saved.map(String).slice(0, 5);
	} catch { /* private mode, or a value of something else */ }
}

/** The Configuration banner that asks for the Luntu password. Closing it holds for this browser until the next sign-in. */
const BANNER = 'luntu-seal-closed';
export const sealBanner = $state({
	closed: false,
	close: () => {
		sealBanner.closed = true;
		try { localStorage.setItem(BANNER, '1'); } catch { /* private mode: it then lasts for this page */ }
	}
});
/** The Images and Configuration banner about new image pins. Closing it holds for this browser until the next sign-in. */
const PIN_BANNER = 'luntu-pins-closed';
export const pinBanner = $state({
	closed: false,
	close: () => {
		pinBanner.closed = true;
		try { localStorage.setItem(PIN_BANNER, '1'); } catch { /* private mode: it then lasts for this page */ }
	}
});
/** The gate marks the first page after a sign-in with ?signed-in: ask for the password and about new image pins there,
 *  then drop the mark. */
function afterSignIn() {
	const query = new URLSearchParams(location.search);
	const fresh = query.has('signed-in');
	try {
		if (fresh) {
			localStorage.removeItem(BANNER);
			localStorage.removeItem(PIN_BANNER);
		}
		sealBanner.closed = localStorage.getItem(BANNER) === '1';
		pinBanner.closed = localStorage.getItem(PIN_BANNER) === '1';
	} catch { /* private mode */ }
	if (!fresh) return;
	if (app.secrets?.ask) app.sealing = true;
	app.pinning = !!app.pins?.ask;
	query.delete('signed-in');
	const rest = query.toString().replace(/=(?=&|$)/g, '');
	history.replaceState(history.state, '', location.pathname + (rest ? `?${rest}` : '') + location.hash);
}

export async function loadMe() {
	try {
		const m = await system.me();
		app.account = m.name;
		app.role = m.role;
		app.permissions = m.permissions;
		app.secrets = m.secrets ?? null;
		app.pins = m.pins ?? null;
		if (!app.loaded) afterSignIn();
		app.loaded = true;
	} catch (e) {
		if (!(e instanceof ApiError) || e.status < 502) fail(e);
	}
}

/** A restore pauses Luntu: every request answers 503 with the restore's state, which the app then shows alone. */
function pausing(e: unknown): boolean {
	if (!(e instanceof ApiError) || !e.restoring) return false;
	app.restoring = e.restoring;
	pollNow();
	return true;
}
const unreachable = (e: unknown) => e instanceof ApiError && (e.status === 0 || e.status >= 502);

let successTimer: ReturnType<typeof setTimeout>;
function succeeded(note: { id: string; title: string }) {
	app.success = note;
	clearTimeout(successTimer);
	successTimer = setTimeout(() => (app.success = null), 6000);
}

/** A command left the summary: report a failure, and let the pages reload. */
async function finished(id: string) {
	try {
		const c = await system.commandDetail(id);
		if (['queued', 'running'].includes(c.status)) return; // not started yet: the summary will list it
		if (['failed', 'refused', 'interrupted'].includes(c.status)) app.failure = { title: c.title, text: c.result ?? c.status, command: c.command };
		else if (c.status === 'done') succeeded({ id, title: c.title });
	} catch { /* Luntu is being recreated: nothing to report */ }
	app.done++;
	void refreshSettings();
	// A pin, an unpin or an adoption changes what the pin notice lists.
	void loadMe();
}

let timer: ReturnType<typeof setTimeout>;
let stopped = false;
let pollNow = () => {};

/** Loads the account and settings, then polls the summary and the GPU state until the returned function is called. */
export function startApp(): () => void {
	stopped = false;
	const poll = async () => {
		clearTimeout(timer);
		const before = app.summary?.command;
		if (app.signedOut) return;
		if (app.stopped) return; // nothing answers until Luntu is started again on the host
		if (app.restoring) {
			try {
				const s = await api.restoreStatus();
				if (s.restoring) app.restoring = { title: s.title, progress: s.progress };
				else {
					// The restored volume may hold other accounts, settings and trainings: start again from the server.
					if (s.result === 'failed') sessionStorage.setItem('luntu-restore-failed', s.error ?? 'The restore failed.');
					// Wait until Luntu itself is no longer paused, or the reload would land on a stale 503 and loop.
					try {
						await api.settings();
					} catch (e) {
						if (pausing(e)) return;
					}
					location.reload();
					return;
				}
			} catch { /* Luntu is being recreated: ask again */ }
			clearTimeout(timer);
			if (!stopped) timer = setTimeout(poll, 1500);
			return;
		}
		try {
			app.summary = await system.summary();
			if (app.reconnecting) {
				app.reconnecting = false;
				void loadMe();
				void refreshProjects();
				app.done++;
			}
			if (before && app.summary.command?.id !== before.id) await finished(before.id);
		} catch (e) {
			if (e instanceof ApiError && e.status === 401) app.signedOut = true;
			else if (!pausing(e) && unreachable(e)) app.reconnecting = true;
		}
		clearTimeout(timer);
		if (!stopped) timer = setTimeout(poll, app.summary?.command ? 1500 : 5000);
	};
	const failed = sessionStorage.getItem('luntu-restore-failed');
	if (failed) {
		sessionStorage.removeItem('luntu-restore-failed');
		app.failure = { title: 'The restore failed', text: failed };
	}
	readRecent();
	void loadMe();
	void refreshSettings();
	refreshProjects();
	refreshGpus();
	pollNow = poll;
	void poll();
	readResourcePause();
	startResourceTimer();
	// The end of a job is noticed as fast as ever, however seldom the resources are read.
	const t = setInterval(watchRuns, 5000);
	try {
		const stored = localStorage.getItem('luntu-theme');
		if (stored === 'light' || stored === 'dark') app.theme = stored;
	} catch {
		/* storage blocked: stay on system */
	}
	return () => {
		stopped = true;
		clearTimeout(timer);
		clearInterval(t);
		clearInterval(gpuTimer);
	};
}

/** Right after a command was accepted: show it at once and poll fast. */
export function commandStarted(c: { id: string; title: string; status: string }) {
	app.success = null;
	if (app.summary) app.summary.command = { id: c.id, title: c.title, status: c.status, started: new Date().toISOString() };
	pollNow();
}

export function setTheme(t: Theme) {
	app.theme = t;
	try {
		if (t === 'system') localStorage.removeItem('luntu-theme');
		else localStorage.setItem('luntu-theme', t);
	} catch {
		/* the choice then only lasts for this page */
	}
	if (t === 'system') delete document.documentElement.dataset.theme;
	else document.documentElement.dataset.theme = t;
}

export const projectName = (id: Id | undefined) =>
	app.projects.find((p) => String(p.id) === String(id))?.name ?? '';
