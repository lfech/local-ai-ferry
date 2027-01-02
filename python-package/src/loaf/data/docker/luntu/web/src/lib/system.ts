// Control center: accounts, permissions and the System API (the HTTP contract of the control center).
import { call, get, post, q } from './api';

export interface PermissionItem { id: string; label: string; help: string; needs: string | null }
export interface PermissionGroup { label: string; items: PermissionItem[] }
export interface Role { name: string; permissions: string[] | null; note: string }
export interface Permissions { groups: PermissionGroup[]; roles: Role[] }
export interface Me { account: string; name: string; permissions: string[]; role: string; secrets?: SecretState; pins?: PinState | null }
/** The other secrets of the deployment are encrypted with the Luntu password of `account` once `sealed`; `ask` prompts for it. */
export interface SecretState { sealed: boolean; account: string | null; ask: boolean }
/** One pin group of an image: a base with its digest (`tag@sha256:…`), or a release such as Docling's. */
export interface PinRow { image: string; name: string; field: string; label: string; current: string; shipped: string }
/** The pins of `release` that this deployment does not build on yet (`offered`); `ask` prompts to adopt or keep them. */
export interface PinState { release: string; offered: PinRow[]; ask: boolean }
/** offered: a new pin of this release; own: the administrator's choice; kept: "Keep current" for this shipped value. */
export interface ImagePin { field: string; label: string; current: string; shipped: string; state: 'offered' | 'own' | 'kept' }
export interface Account {
	id: string;
	name: string;
	permissions: string[];
	role: string;
	blocked: boolean;
	created?: string;
	me?: boolean;
	last_admin?: boolean;
	encrypts?: boolean; // its password encrypts the secrets: only the host can replace it, and the account stays
	password?: string; // only in the answer that creates the account or renews its password
}

export interface Entry { url?: string | null; available: boolean; reason: string | null; status?: string | null }
export interface CommandState {
	id: string;
	title: string;
	status: string;
	progress?: string | null;
	started?: string;
	waiting?: number;
}
export interface Summary {
	online: boolean;
	mode: string;
	chat: Entry;
	insight: Entry;
	research: Entry;
	models: Entry;
	command: CommandState | null;
	guard: boolean;
}
export type CommandBody = { type: string } & Record<string, unknown>;
export interface Preview {
	title: string; text: string; docker: string[]; verb: string; danger: boolean; reconnects: boolean;
	stops_luntu?: boolean; // the command stops Luntu itself: the page stays unavailable until restart runs on the host
	restart?: string;
	lists?: { title: string; note?: string; items: { label: string; note?: string; size?: string }[] }[]; // what the command takes or changes
	facts?: { label: string; value: string }[];
	points?: string[]; // what else happens, one short sentence each
	warning?: string; // the one thing to know before confirming
}
/** An entry of the audit trail: sign-ins and changes of accounts, passwords and secrets. New kinds may appear. */
export interface AuditEvent { id: number; time: string; kind: string; account: string | null; detail: Record<string, unknown>; account_name?: string | null; target_name?: string | null; redacted?: boolean }

export interface CommandEntry {
	id: string;
	type?: string; // "loaf": a command of the host's command line
	time: string;
	account: string;
	command: string;
	title: string;
	docker: string[];
	status: string;
	result: string | null;
	finished?: string | null;
	log?: string;
	progress?: string | null;
}

export interface ServiceRow {
	id: string;
	name: string;
	info: string;
	url: string | null;
	service: string;
	state: string;
	label: string;
	reason: string | null;
	image: string; // the image it starts from
	build: boolean; // the image is missing, and nothing builds it yet
	start: boolean;
	stop: boolean;
	recreate: boolean;
}
export interface Overview {
	online: boolean;
	images: { missing: string[]; building: string[] }; // names of the images that the enabled services still need
	cards: { label: string; value: string }[];
	groups: { id: string; title: string; services: ServiceRow[] }[];
	cpu?: boolean;
	ollama_mode?: string;
}
export interface Setting {
	group?: string;
	depends?: string;
	key: string;
	label: string;
	help: string;
	kind: 'switch' | 'choice' | 'text' | 'number';
	choices?: string[];
	value: string;
	default: string;
	applied: string;
	state?: string | null;
	tone?: 'ok' | 'warn' | 'muted' | 'accent' | null;
}
export interface Section {
	id: string;
	title: string;
	help: string;
	recreates: string[];
	enabled: boolean;
	switch: string | null;
	settings: Setting[];
}
export interface Config { sections: Section[]; pending: string[] }
export interface ConfigCheck { errors: Record<string, string>; recreates: string[]; builds: string[] }
export interface ImageRow {
	id: string;
	name: string;
	reference: string;
	digest: string | null;
	pinnable: boolean;
	versioned?: boolean; // MCPO: a package release instead of a base image; loaf locks it online
	versions?: { key: string; label: string; value: string; shipped: string; changed: boolean }[]; // releases it builds from
	changed: boolean;
	shipped: string;
	size: number | null;
	time: string | null;
	state: 'ready' | 'missing' | 'building';
	needed: boolean;
	delete: boolean;
	reason: string | null;
	variants?: ImageVariant[]; // the MS-SWIFT worker: one is in use, the others keep a tag of their own
	pins?: ImagePin[]; // its pins that differ from those that loaf ships
}
export interface ImageVariant {
	id: string;
	note: string;
	active: boolean;
	state: 'ready' | 'missing' | 'building';
	ready: boolean; // built from the base that the settings name, so a switch needs no build
	size: number | null;
	time: string | null;
	delete: boolean;
	reason: string | null;
}
export interface Images {
	images: ImageRow[];
	untagged: { count: number; size: number };
	cache: { size: number; reclaimable: number };
	online: boolean;
}
/** What the clean commands of the Images page remove, with the disk space that deleting frees (shared layers stay). */
export interface Leftovers {
	images: { id: string; created: string | null; size: number; unique: number; shared: number; origin: string }[];
	images_freed: number;
	cache: { id: string; type: string; description: string; size: number; shared: boolean; in_use: boolean; last_used: string | null; reclaimable: boolean }[];
	cache_freed: number;
}
export interface VolumeRow {
	id: string;
	volume: string;
	name: string;
	size: number | null;
	time: string | null;
	driver: string;
	mountpoint: string;
	used_by: string[];
	delete: boolean;
	reason: string | null;
}
export interface SecretRow { id: string; name: string; help: string; stored: boolean; renew: boolean; time?: string | null; sealed?: boolean; /** Of the export password: the account whose password it comes from. */ derived?: string | null; /** An export password that another one replaced. */ former?: boolean }
export interface ModelRow { name: string; path?: string; source: string; size: number | null; time: string | null; default: boolean }
export interface SystemModels {
	chat: ModelRow[];
	research: ModelRow[];
	missing_defaults: string[];
	online: boolean;
	error: string | null;
	local_root?: string;
	/** The folder that takes models exported as files; the guard cannot write elsewhere in the project. */
	export_root?: string;
}
export interface ExportMeasurement {
	score: number;
	samples: number;
	measured?: string;
	dataset: { name: string; sha256?: string; type: string };
	scores?: Record<string, number>;
	limit?: number | null;
	/** The questions that the training data of the checkpoint holds too. */ overlap?: { samples: number; found: number; lines: number[]; unchecked: string[] };
}
export interface SystemExport {
	name: string;
	chat: string | null;
	kept: boolean;
	served: boolean;
	checkpoint: string | null;
	quantization: string | null;
	template: string | null;
	gguf_sha256: string | null;
	measurement: ExportMeasurement | null;
}
export interface SystemExports {
	exports: SystemExport[];
	datasets: string[];
	measure_types: string[];
}

/** A part of a backup (CTL-14): a group with children, or a part to check. */
export type PurposeId = 'transfer' | 'local' | 'backup';
export interface BackupNode {
	id: string;
	label: string;
	/** Of a group: whether its parts can be fetched again or exist only here. */ origin?: 'fetched' | 'local';
	purposes?: PurposeId[];
	/** Whether the services stop for it. */ stops?: boolean;
	/** What a restore does with it, and whether that replaces the present data. */ effect?: string; replaces?: boolean;
	note?: string;
	children?: BackupNode[];
	available?: boolean;
	reason?: string | null;
	default?: boolean;
	size?: number | null;
	requires?: string[];
}
export interface BackupImage { tag: string; id: string | null; size: number | null; layers: number | null }
export interface BackupItem {
	type: string; label: string; note?: string | null; files: number; bytes: number;
	members: { path: string; size: number }[]; images?: BackupImage[];
}
export interface BackupDetails {
	loaf: string | null; client: 'cli' | 'luntu' | null; format: string | null; version: number | null; deployment: string | null;
	archive: string | null; archive_size: number | null; launcher: { size: number; sha256: string } | null;
	encrypted: boolean; /** The Luntu password of its administrator opens it too. */ from_luntu: boolean;
	skip_terminal_server: boolean; skip_mcpo: boolean; skip_web_search: boolean;
	files: number; bytes: number; items: BackupItem[];
}
export interface Backup {
	name: string; created: string | null; size: number | null; namespace: string; launcher: boolean;
	parts: BackupNode[]; details: BackupDetails | null; error: string | null;
	/** When this archive passed a complete check on this host. */ verified?: string | null;
}
export interface Backups {
	dir: string;
	writable: boolean;
	launcher: boolean;
	/** The setting that new exports are encrypted. */ encrypt: boolean;
	parts: BackupNode[];
	backups: Backup[];
	running: null | { id: string; type: string; title: string; progress: string | null };
}
export interface BackupInspection extends Backup {
	path: string;
	kind: 'folder' | 'archive';
	modified: string | null;
	archive_mtime: string | null;
}

export const system = {
	me: () => get<Me>('me'),
	changePassword: (current: string, next: string) => post<{ ok: boolean }>('me/password', { current, new: next }),
	permissions: () => get<Permissions>('permissions'),
	accounts: () => get<Account[]>('accounts'),
	createAccount: (name: string, permissions: string[]) => post<Account>('accounts', { name, permissions }),
	updateAccount: (id: string, body: { name?: string; permissions?: string[]; blocked?: boolean }) =>
		post<Account>(`accounts/${q(id)}`, body),
	renewPassword: (id: string) => post<{ password: string }>(`accounts/${q(id)}/password`),
	deleteAccount: (id: string) => call<{ deleted: string }>('DELETE', `accounts/${q(id)}`),

	summary: () => get<Summary>('system/summary'),
	preview: (body: CommandBody) => post<Preview>('system/commands/preview', body),
	command: (body: CommandBody) => post<{ id: string; title: string; status: string }>('system/commands', body),
	commands: (before?: string) => get<CommandEntry[]>(`system/commands?limit=100${before ? `&before=${q(before)}` : ''}`),
	audit: (limit = 200) => get<AuditEvent[]>(`system/audit?limit=${limit}`),
	commandDetail: (id: string) => get<CommandEntry>(`system/commands/${q(id)}`),
	overview: () => get<Overview>('system/overview'),
	config: () => get<Config>('system/config'),
	configFile: () => get<{ name: string; text: string }>('system/config/file'),
	checkConfig: (changes: Record<string, string>) => post<ConfigCheck>('system/config/check', { changes }),
	images: () => get<Images>('system/images'),
	leftovers: () => get<Leftovers>('system/images/leftovers'),
	digest: (reference: string) => post<{ reference: string }>('system/images/digest', { reference }),
	/** "Keep current": the offered pins stay until a release ships other ones. */
	keepPins: () => post<{ pins: PinState }>('system/images/pins/keep', {}),
	volumes: () => get<VolumeRow[]>('system/volumes'),
	secrets: () => get<SecretRow[]>('system/secrets'),
	/** The password is needed once the secrets are encrypted. */
	showSecret: (id: string, password?: string) =>
		post<{ value: string }>(`system/secrets/${q(id)}/show`, password === undefined ? undefined : { password }),
	sealSecrets: (password: string) => post<{ secrets: SecretState }>('system/secrets/seal', { password }),
	/** Makes the export password from the password of the signed-in administrator. */
	deriveExportPassword: (password: string) => post<{ ok: true }>('system/secrets/derive', { password }),
	/** The saved export password that opens each encrypted export, by its name; null when none does. */
	backupLocks: () => get<{ locks: Record<string, string | null> }>('system/backups/locks'),
	/** Without a password, loaf tries the export passwords of this deployment. */
	unlockBackup: (name: string, password?: string) =>
		post<{ unlocked: boolean }>(`system/backups/${q(name)}/unlock`, password === undefined ? {} : { password }),
	/** Gives the guard the password for the next export; the export command names it by the reference. */
	enterExportPassword: (password: string) => post<{ entered: string }>('system/backups/password', { password }),
	models: () => get<SystemModels>('system/models'),
	exports: () => get<SystemExports>('system/exports'),
	backups: () => get<Backups>('system/backups'),
	backupParts: () => get<BackupNode[]>('system/backups/parts'),
	inspectBackup: (path: string) => get<BackupInspection>(`system/backups/inspect?path=${q(path)}`)
};

/** Permissions and their dependencies of the account panel: the closure that a selection needs. */
export function withNeeds(ids: string[], items: PermissionItem[]): string[] {
	const out = new Set(ids);
	for (const i of items) if (out.has(i.id) && i.needs) out.add(i.needs);
	return [...out];
}
export function withoutDependents(ids: string[], gone: string, items: PermissionItem[]): string[] {
	return ids.filter((x) => x !== gone && items.find((i) => i.id === x)?.needs !== gone);
}
export const roleOf = (ids: string[], roles: Role[]) =>
	roles.find((r) => r.permissions && r.permissions.length === ids.length && r.permissions.every((p) => ids.includes(p)))?.name
	?? 'Custom';

export const sizeText = (n: number | null | undefined) => {
	if (n == null) return '';
	if (n < 1000) return `${n} B`;
	const u = ['kB', 'MB', 'GB', 'TB'];
	let i = -1;
	let v = n;
	do { v /= 1000; i++; } while (v >= 1000 && i < u.length - 1);
	return `${v < 10 ? v.toFixed(2) : v < 100 ? v.toFixed(1) : Math.round(v)} ${u[i]}`;
};
/** A pin as a person reads it: a base by its reference without the digest, a release with its name. */
export const pinText = (p: { field: string; label: string }, value: string) =>
	p.field.endsWith('_version') ? `${p.label} ${value}` : value.split('@sha256:')[0];
const repository = (ref: string) => {
	const at = ref.lastIndexOf(':');
	return at > ref.lastIndexOf('/') ? ref.slice(0, at) : ref;
};
/** The shipped value of a pin in an image row: only the tag while the repository stays, and the vLLM base named. */
export function pinShort(p: { field: string; label: string; current: string; shipped: string }, value = p.shipped): string {
	if (p.field.endsWith('_version')) return pinText(p, value);
	const [from, to] = [p.current, value].map((v) => v.split('@sha256:')[0]);
	const shown = repository(from) === repository(to) && to.length > repository(to).length ? to.slice(repository(to).length + 1) : to;
	return p.label === 'base' ? shown : `${p.label} ${shown}`;
}

export const dateText = (iso: string | null | undefined) => {
	if (!iso) return '';
	const d = new Date(iso);
	if (isNaN(+d)) return iso;
	const p = (n: number) => String(n).padStart(2, '0');
	return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
};
/** The day of a time, such as 2026-12-28. */
export const dayText = (iso: string | null | undefined) => dateText(iso).slice(0, 10);
export const clock = (iso: string | null | undefined) => {
	const d = iso ? new Date(iso) : null;
	return d && !isNaN(+d) ? d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '';
};
