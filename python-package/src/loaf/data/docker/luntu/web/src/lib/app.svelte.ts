// Shared application state: account, settings, project list, GPU state and theme.
import { untrack } from 'svelte';
import { api, ApiError, type Gpus, type Id, type Project, type Restoring } from './api';
import { system, type Summary } from './system';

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
	done: 0, // counts finished commands: pages reload their data when it changes
	online: false,
	prepare: false,
	sources: false,
	projects: [] as Project[],
	gpus: null as Gpus | null,
	error: '',
	panel: false, // the account panel is open
	theme: 'system' as Theme
});

export function fail(e: unknown) {
	// While loaf recreates Luntu the API answers 502 or not at all: that is a short wait, not an error.
	if (pausing(e)) return;
	if (unreachable(e)) return void (app.reconnecting = true);
	app.error = e instanceof Error ? e.message : String(e);
}

/** Whether the account has the permission (the server checks every request again). */
export const can = (id: string) => app.permissions.includes(id);

/** The System pages and who may open them: the reading permission, or the one that works the page. */
export const systemPages: { id: string; text: string; see: () => boolean }[] = [
	{ id: 'overview', text: 'Overview', see: () => can('s.view') },
	{ id: 'config', text: 'Configuration', see: () => can('s.view') },
	{ id: 'models', text: 'Models', see: () => can('s.view') || can('m.edit') || (can('m.download') && !can('r.view')) },
	{ id: 'secrets', text: 'Secrets', see: () => can('s.view') || can('x.secrets') },
	{ id: 'images', text: 'Images', see: () => can('s.view') },
	{ id: 'volumes', text: 'Volumes', see: () => can('s.view') },
	{ id: 'backups', text: 'Exports / Backups', see: () => can('s.view') },
	{ id: 'activity', text: 'Activity', see: () => can('s.view') }
];
export const mayOpen = (id: string) => !!systemPages.find((p) => p.id === id)?.see();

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
		app.projects = await api.projects();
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

export async function refreshGpus() {
	try {
		app.gpus = await api.gpus();
	} catch {
		app.gpus = null;
	}
}

export async function loadMe() {
	try {
		const m = await system.me();
		app.account = m.name;
		app.role = m.role;
		app.permissions = m.permissions;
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

/** A command left the summary: report a failure, and let the pages reload. */
async function finished(id: string) {
	try {
		const c = await system.commandDetail(id);
		if (['queued', 'running'].includes(c.status)) return; // not started yet: the summary will list it
		if (['failed', 'refused', 'interrupted'].includes(c.status)) app.failure = { title: c.title, text: c.result ?? c.status, command: c.command };
	} catch { /* Luntu is being recreated: nothing to report */ }
	app.done++;
	void refreshSettings();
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
			if (!pausing(e) && unreachable(e)) app.reconnecting = true;
		}
		clearTimeout(timer);
		if (!stopped) timer = setTimeout(poll, app.summary?.command ? 1500 : 5000);
	};
	const failed = sessionStorage.getItem('luntu-restore-failed');
	if (failed) {
		sessionStorage.removeItem('luntu-restore-failed');
		app.failure = { title: 'The restore failed', text: failed };
	}
	void loadMe();
	void refreshSettings();
	refreshProjects();
	refreshGpus();
	pollNow = poll;
	void poll();
	const t = setInterval(refreshGpus, 5000);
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
	};
}

/** Right after a command was accepted: show it at once and poll fast. */
export function commandStarted(c: { id: string; title: string; status: string }) {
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
