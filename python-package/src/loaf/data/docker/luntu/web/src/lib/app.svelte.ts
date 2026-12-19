// Shared application state: account, settings, project list, GPU state and theme.
import { api, type Gpus, type Id, type Project } from './api';

export type Theme = 'system' | 'light' | 'dark';

export const app = $state({
	account: '',
	online: false,
	prepare: false,
	sources: false,
	projects: [] as Project[],
	gpus: null as Gpus | null,
	error: '',
	theme: 'system' as Theme
});

export function fail(e: unknown) {
	app.error = e instanceof Error ? e.message : String(e);
}

export async function refreshProjects() {
	try {
		app.projects = await api.projects();
	} catch (e) {
		fail(e);
	}
}

export async function refreshGpus() {
	try {
		app.gpus = await api.gpus();
	} catch {
		app.gpus = null;
	}
}

/** Loads the account and settings, then polls the GPU state until the returned function is called. */
export function startApp(): () => void {
	api.me().then((m) => (app.account = m.account)).catch(fail);
	api.settings().then((s) => ((app.online = !!s.online), (app.prepare = !!s.prepare), (app.sources = !!s.sources))).catch(() => (app.online = false));
	refreshProjects();
	refreshGpus();
	const t = setInterval(refreshGpus, 5000);
	try {
		const stored = localStorage.getItem('luntu-theme');
		if (stored === 'light' || stored === 'dark') app.theme = stored;
	} catch {
		/* storage blocked: stay on system */
	}
	return () => clearInterval(t);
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
