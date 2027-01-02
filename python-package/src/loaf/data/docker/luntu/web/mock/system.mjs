// Development only: the control center part of the mock server (accounts, permissions, the System API, typed commands).
// The state lives in fx.system and fx.accounts (fixtures.json); commands run for about two seconds and then change it.
// Act as another account with ?as=NAME on any request (a cookie keeps it) or MOCK_ACCOUNT=NAME.
// MOCK_WORKER=0 starts without the MS-SWIFT worker image, so Research is not available.
import { randomBytes } from 'node:crypto';
import { backends as lotseBackends } from './lotse.mjs';

const GROUPS = [
	['Research', [
		['r.view', 'Open Research', 'See and keep own trainings, datasets and jobs', null],
		['r.all', 'See all research', 'Trainings, datasets and jobs of every account, read only', null],
		['r.all.write', 'Change all research', 'Notes, renames, deletions and jobs on the research of every account; starting jobs needs Start jobs', 'r.all'],
		['r.run', 'Start jobs', 'Training, evaluation and dataset preparation on the GPU', 'r.view'],
		['r.publish', 'Publish models to chat', 'Export a checkpoint to Ollama', 'r.view']]],
	['System', [
		['s.view', 'See the system', 'Every System page and the accounts, read only. Secrets stay hidden.', null],
		['s.services', 'Control services', 'Start, stop and recreate', 's.view'],
		['s.mode', 'Switch online and offline', '', 's.view'],
		['s.images', 'Manage images', 'Build, upgrade, pin and delete', 's.view'],
		['s.config', 'Change configuration', '', 's.view']]],
	['Models', [
		['m.download', 'Download models', 'From Hugging Face, only while online', null],
		['m.edit', 'Rename and delete models', 'Chat and research models', null]]],
	['Sensitive', [
		['x.volumes', 'Delete volumes', 'Chats, models or trainings are lost', 's.view'],
		['x.secrets', 'Show and renew secrets', '', null],
		['x.users', 'Manage accounts', 'Can give only permissions they have', 's.view'],
		['x.backups', 'Export and restore', 'Restoring replaces data', 's.view']]]];
const ITEMS = GROUPS.flatMap(([, items]) => items);
const ALL = ITEMS.map((i) => i[0]);
const ROLES = [
	['Custom', null, 'Your own selection of permissions.'],
	['Viewer', ['r.all', 's.view'], 'Sees everything, changes nothing. Secrets stay hidden.'],
	['Operator', ['s.view', 's.services', 's.mode', 's.images', 'm.download', 'm.edit'], 'Keeps loaf running. Sees no research data, and secrets stay hidden.'],
	['Researcher', ['r.view', 'r.run', 'r.publish', 'm.download'], 'Trains, evaluates and publishes models. Does not see System.'],
	['Administrator', ALL, 'Has every permission.']];
const same = (a, b) => a.length === b.length && a.every((x) => b.includes(x));
const roleOf = (perms) => ROLES.find((r) => r[1] && same(r[1], perms))?.[0] ?? 'Custom';
const NAME = /^[a-z0-9][a-z0-9._-]{0,63}$/;
const NAME_TEXT = 'Names use lower-case letters, digits, dot, hyphen and underscore, and start with a letter or digit.';
const iso = (ms = Date.now()) => new Date(ms).toISOString();
const pass = () => `Pw-${randomBytes(8).toString('hex')}x7`;
const trim = (s) => String(s ?? '').trim();
const GENERAL = { 'openwebui.enabled': 'webui', 'open_terminal.enabled': 'terminal', 'mcpo.enabled': 'mcpo', 'searxng.enabled': 'web-search', 'luntu.enabled': 'runner', 'openlit.enabled': 'openlit', 'openlit.telemetry_enabled': 'telemetry' };
const BUILDING = 'Building the image, step 14 of 22. Its settings can be changed meanwhile.';
const LOCAL_ROOT = '/srv/ferry/project';
const EXPORT_ROOT = `${LOCAL_ROOT}/data/model-exports`;

export function createSystem(getFx, later) {
	let queue = [];
	let current = null;
	let downUntil = 0;
	let seq = 4;
	const fx = () => getFx();
	const sys = () => fx().system;
	const accounts = () => fx().accounts;

	// Called after the fixtures were loaded again.
	const reset = () => {
		queue = [];
		current = null;
		downUntil = 0;
		pause = null;
		seq = 4;
		wrong = 0;
		if (process.env.MOCK_WORKER === '0') sys().missing = ['swift'];
	};
	const isDown = () => Date.now() < downUntil;
	// A restore of Luntu's own volume pauses Luntu (CTL-14): its API answers 503 until the restore has ended.
	let pause = null;
	const restoreStatus = () => {
		if (!pause) return { restoring: false, title: null, progress: null, result: null, error: null };
		const left = pause.until - Date.now();
		return left > 0
			? { restoring: true, title: pause.title, progress: left > 1500 ? 'Import luntu.tar' : 'Reopen the settings database', result: null, error: null }
			: { restoring: false, title: pause.title, progress: null, result: 'done', error: null };
	};
	const paused = () => (pause && pause.until > Date.now() ? { title: pause.title, progress: restoreStatus().progress } : null);
	// The parts of an export by what they are for, as backups.GROUPS: [id, label, bytes, needs, stops services].
	const PART_TREE = [
		['fetched', 'docker-images', 'Docker images', [['image:ollama', 'Ollama', 5100000000], ['image:open-webui', 'Open WebUI', 610000000], ['image:open-terminal', 'Terminal server', 770000000], ['image:mcpo', 'MCP tools', 364000000], ['image:web-search', 'Web search', 277000000], ['image:swift', 'Research worker', 9800000000], ['image:insight', 'Insight', null]]],
		['fetched', 'setup-files', 'Installers and source', [['installers', 'Installers', 850000000], ['source', 'Source checkout', 42000000]]],
		['fetched', 'model-store', 'Models', [['models', 'Chat models', 4100000000], ['models-research', 'Research models', 988000000]]],
		['fetched', 'datasets', 'Datasets', [['datasets-hub', 'Downloaded datasets', 29000000]]],
		['local', 'luntu-data', 'Luntu', [['config', 'Settings', 120000], ['accounts', 'Accounts', 4000], ['projects', 'Projects and run history', 2000000, ['accounts']], ['secrets', 'Passwords and secrets', null, ['accounts']]]],
		['local', 'webui', 'Open WebUI', [['chats', 'Chats', 52000000, null, true], ['terminals', 'Terminal files', 8000000, ['chats'], true], ['tools', 'MCP tools', 1000000, null, true]]],
		['local', 'research', 'Research', [['models-training', 'Trainings', 2300000000], ['datasets-own', 'Own datasets', 2000000], ['datasets-sources', 'Dataset sources', 640000000]]],
		['local', 'traces', 'Traces and metrics', [['telemetry', 'Traces and metrics', null, null, true]]]];
	const PARTS = PART_TREE.flatMap(([, , , kids]) => kids);
	const PART_NOTES = { config: 'Configuration files and the settings of the database', installers: 'The cached installers for an offline setup', source: 'The loaf checkout', models: 'Also the trained models that were published to Chat', 'datasets-own': 'Uploaded or prepared by the accounts', 'datasets-sources': 'The files of the sources folder', chats: 'With the accounts of Open WebUI', terminals: 'Needs the chats that own the accounts', 'models-training': 'Runs, trained models and evaluations', accounts: 'Names and permissions, no passwords', projects: 'Needs the accounts that own them', secrets: "Of Luntu's accounts, OpenLIT and the exports. Encrypts the export", telemetry: "Insight's traces and dashboards" };
	const EFFECTS = { models: 'adds its models, keeps the others', 'models-research': 'adds what is missing', 'datasets-hub': 'adds what is missing', 'datasets-sources': 'adds what is missing', source: 'replaces files of the same name', accounts: 'merged', secrets: 'for the accounts it adds; replaces those of OpenLIT and the exports' };
	const KEPT = ['models', 'models-research', 'datasets-hub', 'datasets-sources', 'accounts'], OPTIONAL = ['datasets-sources', 'secrets'];
	const FETCHED = ['images', 'installers', 'source', 'models', 'models-research', 'datasets-hub'];
	const purposesOf = (id) => {
		const kind = id.startsWith('image:') ? 'images' : id;
		return OPTIONAL.includes(kind) ? [] : [FETCHED.includes(kind) ? 'transfer' : 'local', 'backup'];
	};
	const node = ([id, label, size, requires, stops]) => ({ id, label, size, default: !OPTIONAL.includes(id), available: true, reason: null, stops: !!stops, purposes: purposesOf(id), ...(requires ? { requires } : {}), ...(PART_NOTES[id] ? { note: PART_NOTES[id] } : {}) });
	const without = (leaf, reason) => ({ ...leaf, available: false, default: false, size: null, reason });
	const partLabel = (id) => (id === 'images' ? 'Docker images' : (PARTS.find((k) => k[0] === id)?.[1] ?? id));
	const createParts = () => PART_TREE.map(([origin, id, label, kids]) => ({ id, label, origin, children: kids.map((k) => (k[0] === 'telemetry' || k[0] === 'image:insight' ? without(node(k), 'Insight is off') : node(k))) }));
	const sizeOf = (ids) => PARTS.filter((k) => ids.includes(k[0])).reduce((n, k) => n + (k[2] ?? 0), 0);
	// A restore shows every part, the images as one.
	const holding = (ids) => PART_TREE.map(([origin, id, label, kids]) => {
		const images = ids.filter((x) => x.startsWith('image:'));
		const rows = id === 'docker-images' ? [['images', 'Docker images', sizeOf(images)]] : kids;
		return { id, label, origin, children: rows.map((k) => {
			const leaf = { ...node(k), default: true, purposes: [...new Set([...purposesOf(k[0]), 'backup'])], effect: EFFECTS[k[0]] ?? 'replaces', replaces: !KEPT.includes(k[0]), stops: !['images', 'installers', 'source', 'config'].includes(k[0]) };
			return (k[0] === 'images' ? images.length : ids.includes(k[0])) ? leaf : without(leaf, 'Not in this export');
		}) };
	});
	const IMAGE_TAGS = { 'image:ollama': 'loaf/ollama-offline:latest', 'image:open-webui': 'loaf/open-webui:latest', 'image:swift': 'loaf/swift:latest' };
	const backupDetails = (b) => {
		const chosen = PARTS.filter((k) => b.ids.includes(k[0]));
		const items = [];
		const images = chosen.filter((k) => k[0].startsWith('image:'));
		if (images.length) {
			const tags = images.map((k) => IMAGE_TAGS[k[0]] ?? k[0].slice(6));
			const imageDetails = images.map((k, i) => ({ tag: tags[i], id: 'sha256:' + String(i + 1).repeat(64), size: k[2] ?? 0, layers: 8 + i }));
			const bytes = images.reduce((n, k) => n + (k[2] ?? 0), 0);
			items.push({ type: 'images', label: 'Images', files: 1, bytes, members: [{ path: 'images.tar', size: bytes }], images: imageDetails });
		}
		for (const k of chosen.filter((k) => !k[0].startsWith('image:')))
			items.push({ type: k[0], label: k[1], note: PART_NOTES[k[0]], files: k[0] === 'config' ? 2 : 1, bytes: k[2] ?? 0, members: [{ path: `${k[0]}.tar`, size: k[2] ?? 0 }] });
		const bytes = items.reduce((n, i) => n + i.bytes, 0);
		const files = items.reduce((n, i) => n + i.files, 0);
		return {
			loaf: '0.10.0', client: 'luntu', format: 'loaf-archive', version: b.locked ? 8 : 7, deployment: b.namespace || 'loaf', encrypted: !!b.locked, from_luntu: !!b.locked,
			archive: `${b.name}.tar.gz`, archive_size: bytes + 18000000,
			launcher: b.launcher ? { size: 17800000, sha256: 'c'.repeat(64) } : null,
			skip_terminal_server: false, skip_mcpo: false, skip_web_search: false, files, bytes, items
		};
	};
	const backups = () => {
		sys().backups ??= [
			{ name: '20261220-1830_local-ai-ferry', created: '2026-12-20T18:30:00Z', namespace: 'loaf', launcher: true, ids: ['config', 'image:ollama', 'image:open-webui', 'image:swift', 'models', 'chats', 'accounts', 'projects'] },
			{ name: '20261212-0915_local-ai-ferry', created: '2026-12-12T09:15:00Z', namespace: 'loaf', launcher: false, locked: true, ids: ['config', 'chats', 'terminals'] },
			{ name: '20261205-0700_local-ai-ferry', created: '2026-12-05T07:00:00Z', namespace: 'loaf', launcher: true, locked: true, by: 'export-password-20261201', ids: ['config', 'datasets-own'] },
			{ name: 'broken-copy', created: null, namespace: '', launcher: false, ids: [], error: 'loaf.json is missing' }];
		const running = sys().commands.find((c) => c.type?.startsWith('backup.') && (c.status === 'queued' || c.status === 'running'));
		return {
			dir: '/srv/ferry/exports', writable: true, launcher: true, encrypt: false, parts: createParts(),
			backups: sys().backups.map((b) => ({ name: b.name, created: b.created, size: b.error ? null : sizeOf(b.ids), namespace: b.namespace, launcher: b.launcher, parts: b.error ? [] : holding(b.ids), details: b.error ? null : backupDetails(b), verified: b.verified ?? null, error: b.error ?? null })),
			running: running ? { id: running.id, type: running.type, title: running.title, progress: running.progress ?? null } : null
		};
	};
	// The saved export password that opens an encrypted export.
	const opener = (b) => (b.by && sys().secrets.some((s) => s[0] === b.by) ? b.by : null);
	const backupBusy = () => (sys().commands.some((c) => c.type?.startsWith('backup.') && (c.status === 'queued' || c.status === 'running')) ? 'An export command runs already.' : null);
	const backupOf = (b) => backups().backups.find((x) => x.name === b.name);
	const find = (name) => accounts().find((a) => a.name === name);
	const actor = (req, url) => {
		const cookie = /mock-as=([\w.-]+)/.exec(req.headers.cookie ?? '')?.[1];
		const asked = url.searchParams.get('as');
		const name = asked ?? cookie ?? process.env.MOCK_ACCOUNT ?? fx().account;
		if (asked) delete (fx().ended ?? {})[name]; // ?as= signs in again
		return { account: find(name) ?? accounts()[0], cookie: asked ? `mock-as=${asked}; Path=/luntu` : null, ended: !!fx().ended?.[name] };
	};
	// Encrypted secrets: a password that starts with "wrong" is wrong, every other one is right.
	const admins = () => accounts().filter((a) => same(a.permissions, ALL) && !a.blocked);
	// As accounts.keepers: only `admin` is asked while it can do it, otherwise every administrator.
	const keepers = () => { const able = admins(); return able.some((a) => a.id === 'admin') ? able.filter((a) => a.id === 'admin') : able; };
	const secretState = (me) => {
		const sealed = accounts().find((a) => a.id === sys().sealed)?.name ?? null;
		return { sealed: !!sealed, account: sealed ?? (keepers().find((a) => a.id === me.id) ?? keepers()[0])?.name ?? null, ask: !sealed && keepers().some((a) => a.id === me.id) };
	};
	let wrong = 0;
	const passwordProblem = (value, name, failed = () => {}) => {
		if (wrong >= 5) return [429, { error: 'Too many wrong passwords. Try again in a minute.' }];
		if (typeof value !== 'string' || !value) return [400, { error: 'The password is missing or not usable.' }];
		if (value.startsWith('wrong')) return wrong++, failed({ result: 'wrong password' }), [400, { error: `This is not the password of the Luntu account ${name}.` }];
		wrong = 0;
		return null;
	};
	const audit = (kind, account, detail = {}) => {
		const list = (sys().audit ??= []);
		list.push({ id: (list.at(-1)?.id ?? 0) + 1, time: new Date().toISOString(), kind, account, detail, account_name: accounts().find((a) => a.id === account)?.name ?? null, target_name: accounts().find((a) => a.id === detail.id)?.name ?? null });
	};
	const can = (a, id) => a.permissions.includes(id);
	const lastAdmin = (a) => same(a.permissions, ALL) && !a.blocked && accounts().filter((x) => same(x.permissions, ALL) && !x.blocked).length === 1;
	const present = (a, me) => ({ id: a.id, name: a.name, permissions: a.permissions, role: roleOf(a.permissions), blocked: a.blocked, created: a.created, me: a.id === me.id, last_admin: lastAdmin(a), encrypts: sys().sealed === a.id });


	// Research items of other accounts: only with r.all, with their owner, and read only without r.all.write. Shared samples pass.
	const owner = (item) => item._owner ?? 'a-anna';
	const view = (me, items) => items.flatMap(({ _owner, ...item }) => {
		if (!_owner && item.source && !['upload', 'import', 'prepare', 'generate'].includes(item.source)) return [item];
		const id = _owner ?? 'a-anna';
		if (id === me.id) return can(me, 'r.view') || can(me, 'r.all') ? [item] : [];
		const who = accounts().find((a) => a.id === id);
		return can(me, 'r.all') && who ? [{ ...item, owner: { id: who.id, name: who.name }, read_only: !can(me, 'r.all.write') }] : [];
	});

	// ---- State of the deployment ----
	const settings = () => sys().config.sections.flatMap((s) => s.settings);
	const setting = (key) => settings().find((s) => s.key === key);
	const applied = (key) => setting(key)?.applied === 'true';
	const ollamaMode = () => sys().ollama_mode ?? setting('ollama.build_for')?.value ?? 'cuda13';
	const image = (id) => sys().images.find((i) => i[0] === id);
	const imageState = (id) => (sys().building?.includes(id) ? 'building' : sys().missing?.includes(id) ? 'missing' : 'ready');
	const service = (id) => sys().services.find((s) => s.id === id);
	const serviceState = (svc) => {
		if (svc.switch && !applied(svc.switch)) return ['off', 'Off'];
		if (svc.needsImage && imageState(svc.image) !== 'ready') return ['missing', imageState(svc.image) === 'building' ? 'Building' : 'Not built'];
		if (sys().stopped.includes(svc.id)) return ['stopped', 'Stopped'];
		return ['running', 'Running'];
	};
	const entry = (id, url) => {
		const svc = service(id);
		const [state] = serviceState(svc);
		const name = id === 'openlit' ? 'Insight' : id === 'runner' ? 'Research' : svc.name;
		const reasons = {
			off: `${name} is off. Switch it on under Configuration, General.`,
			missing: 'The worker image is not built. Build it under Images.',
			stopped: `${name} is stopped. Start it on the Overview.`,
			paused: `${name} is paused while loaf is offline.`
		};
		const status = { off: 'Off', missing: 'Not built', stopped: 'Stopped', paused: 'Offline' }[state] ?? null;
		return state === 'running' ? { url, available: true, reason: null, status: null }
			: { url, available: false, reason: reasons[state], status };
	};
	const summary = () => {
		const { available, reason, status } = entry('runner');
		const shown = current ?? queue[0];
		return {
			online: fx().online, mode: fx().online ? 'online' : 'offline',
			chat: entry('webui', 'http://localhost:3000'), insight: entry('openlit', 'http://localhost:3001'),
			research: { available, reason, status }, models: { available: true, reason: null },
			command: shown && { id: shown.id, title: shown.title, status: shown.status, progress: shown.progress ?? null, started: shown.started, waiting: queue.length },
			guard: true
		};
	};
	// Lotse's training backends: the sentence of each state, as Luntu's lotse.backend_state gives it; off names the switch.
	const BACKEND_KEYS = { 'luntu.lotse_trl': 'trl', 'luntu.lotse_engine': 'lotse', 'luntu.lotse_vllm': 'vllm' };
	const backendState = (s) => {
		const b = lotseBackends()[BACKEND_KEYS[s.key]];
		if (!b) return [null, null];
		const unused = b.reason.endsWith(' No current module uses it.') ? ' No current module uses it.' : '';
		if (b.state !== 'planned' && !applied(s.key)) return [`${b.title} is off on this server; an administrator can switch it on under Research.${unused}`, 'muted'];
		return [b.reason, b.state === 'ready' ? 'ok' : 'warn'];
	};
	const rowState = (s) => {
		if (s.key in BACKEND_KEYS) return backendState(s);
		if (s.key === 'luntu.prepare') return !applied(s.key) ? ['Off', 'muted'] : imageState('prep') === 'building' ? [BUILDING, 'warn'] : ['Ready', 'ok'];
		const svc = service(GENERAL[s.key]);
		if (!svc) return [null, null];
		if (!applied(s.key)) return ['Off', 'muted'];
		if (imageState(svc.image) === 'building') return [BUILDING, 'warn'];
		if (s.key === 'searxng.enabled' && !fx().online) return ['Local network only', 'muted'];
		const [state, label] = serviceState(svc);
		return state === 'missing' ? ['The worker image is not built', 'warn'] : [label, state === 'running' ? 'ok' : 'muted'];
	};
	const config = () => ({
		sections: sys().config.sections.map((sec) => ({
			...sec, enabled: !sec.switch || applied(sec.switch),
			settings: sec.settings.map((s) => {
				if (sec.id !== 'general') return s;
				const [state, tone] = rowState(s);
				return { ...s, state, tone };
			})
		})),
		pending: settings().filter((s) => s.value !== s.applied).map((s) => s.key)
	});
	const checkConfig = (changes) => {
		const errors = {};
		const recreates = new Set();
		const builds = new Set();
		for (const [key, value] of Object.entries(changes)) {
			const s = setting(key);
			if (!s) { errors[key] = 'This setting does not exist.'; continue; }
			if (s.kind === 'number' && !/^[1-9]\d*$/.test(value)) errors[key] = 'expected a positive number';
			if (s.kind === 'choice' && !s.choices.includes(value)) errors[key] = `expected one of ${s.choices.join(', ')}`;
			const sec = sys().config.sections.find((x) => x.settings.includes(s));
			if (sec.id === 'general') { const svc = service(GENERAL[key]); if (svc) recreates.add(svc.name); } else sec.recreates.forEach((r) => recreates.add(r));
			if (key === 'ollama.build_for') builds.add('Ollama');
			if (key === 'searxng.enabled' && value === 'true' && imageState('sx') === 'missing') builds.add('SearXNG');
		}
		return { errors, recreates: [...recreates], builds: [...builds] };
	};
	// The releases that an image builds from besides its base, which loaf locks online.
	const RELEASES = { prep: [['docling', 'Docling', '2.159.1'], ['datajuicer', 'Data-Juicer', '1.6.5'], ['gitleaks', 'gitleaks', '8.30.1']] };
	// The worker's variants: the one in use is built when its image is; cpu is there from an earlier switch.
	const VARIANTS = [['cuda-slim', 'For NVIDIA GPUs, with vLLM from its packages: about 9 GB.', 9.1e9], ['cuda', 'For NVIDIA GPUs, on the complete vLLM image: about 27 GB.', 26.8e9], ['cpu', 'Without a GPU and without vLLM: about 2.6 GB. Slow, for tests.', 2.6e9]];
	const variantState = () => (sys().variants ??= { active: 'cuda-slim', kept: ['cpu'] });
	const variants = () => VARIANTS.map(([id, note, size]) => {
		const { active, kept } = variantState();
		const now = id === active ? imageState('swift') : kept.includes(id) ? 'ready' : 'missing';
		const ready = now === 'ready';
		return { id, note, active: id === active && now !== 'missing', state: now, ready, size: ready ? size : null, time: ready ? iso() : null, delete: ready, reason: null };
	});
	// The image pins that differ from those that loaf ships (pins.py): offered (new), own or kept. An own pin of the
	// Version dialog replaces a group, and the shipped version ends it.
	const pinGroups = () => (sys().pinGroups ??= []);
	const pinGroupsOf = (id) => pinGroups().filter((g) => g.image === id && !(g.label === 'base' && sys().pins?.[id]));
	const pinState = (me) => {
		const offered = can(me, 's.view') ? pinGroups().filter((g) => g.state === 'offered' && !(g.label === 'base' && sys().pins?.[g.image])).map(({ state, ...g }) => g) : [];
		return { release: '0.18.0', offered, ask: offered.length > 0 && can(me, 's.images') };
	};
	const images = () => ({
		images: sys().images.map(([id, name, ref, size, time]) => {
			const state = imageState(id);
			const users = sys().services.filter((s) => s.image === id && !s.needsImage && serviceState(s)[0] === 'running');
			const needed = users.length > 0 || id === 'luntu';
			const wanted = sys().services.some((s) => s.image === id && s.needsImage && (!s.switch || applied(s.switch)));
			const pin = sys().pins?.[id];
			// MCPO is a package release that loaf locks online, not a base image.
			if (id === 'mcpo') ref = '0.0.21';
			if (id === 'swift') { const v = VARIANTS.find(([x]) => x === variantState().active); size = v[2]; if (v[0] !== 'cuda') ref = 'python:3.15-slim-trixie'; }
			// A base that an earlier release pinned (or that the administrator chose or kept) is the reference until adopted.
			const groups = pinGroupsOf(id);
			const older = !pin && groups.find((g) => g.label === 'base');
			return {
				id, name, reference: pin ?? (older ? older.current.split('@')[0] : ref), digest: pin && id !== 'mcpo' ? `sha256:${'ab12'.repeat(16)}` : older ? older.current.split('@')[1] ?? null : null,
				pinnable: ref !== 'shipped with loaf', versioned: id === 'mcpo', changed: !!pin || !!groups.length || Object.keys(sys().releases?.[id] ?? {}).length > 0, shipped: ref,
				pins: groups.map(({ field, label, current, shipped, state }) => ({ field, label, current, shipped, state })),
				...(RELEASES[id] ? { versions: RELEASES[id].map(([key, label, shipped]) => { const value = sys().releases?.[id]?.[key] ?? groups.find((g) => g.field === `${key}_version`)?.current ?? shipped; return { key, label, value, shipped, changed: value !== shipped }; }) } : {}),
				size: state === 'ready' ? size : null, time: state === 'ready' ? (sys().built?.[id] ?? time) : null, state, needed: needed || wanted,
				delete: state === 'ready' && !needed, reason: needed ? `${users[0]?.name ?? 'Luntu'} runs` : state === 'ready' ? null : 'Not built',
				...(id === 'swift' ? { variants: variants() } : {})
			};
		}),
		untagged: sys().untagged, cache: sys().cache, online: fx().online
	});
	const volumes = () => sys().volumes.map(([id, volume, name, size, by, when]) => {
		const user = service(by);
		const usedBy = by === 'self' || by === 'luntu' ? ['Luntu'] : user && serviceState(user)[0] === 'running' ? [user.name] : [];
		return {
			id, volume, name, size, time: `2026-12-${when}:00Z`, driver: 'local', mountpoint: `/var/lib/docker/volumes/${volume}/_data`, used_by: usedBy,
			delete: !usedBy.length, reason: by === 'self' ? 'The settings database lives here' : usedBy.length ? `${usedBy[0]} uses it` : null
		};
	});
	const models = () => ({
		chat: sys().models.chat.map(([name, source, size, time, def]) => ({ name, source, size, time, default: def })),
		research: sys().models.research.map(([name, source, size, time, def]) => ({ name, path: `/models/${name}`, source, size, time, default: def })),
		missing_defaults: sys().models.missingDefaults ?? [], online: fx().online, error: null, local_root: LOCAL_ROOT, export_root: EXPORT_ROOT
	});
	const exportsList = () => ({
		exports: sys().exports ?? [], datasets: sys().measure_datasets ?? [], measure_types: ['general_qa', 'general_mcq']
	});
	const localResolved = (raw) => {
		const value = trim(raw);
		if (!value) return '';
		return value.startsWith('/') ? value : `${LOCAL_ROOT}/${value}`;
	};
	const exportResolved = (raw) => (!trim(raw) || trim(raw).startsWith('/') ? trim(raw) : `${EXPORT_ROOT}/${trim(raw)}`);
	const localCheck = (raw, what) => {
		const value = trim(raw);
		if (!value) return `Enter the ${what} path inside the project folder.`;
		const resolved = localResolved(value);
		if (resolved !== LOCAL_ROOT && !resolved.startsWith(`${LOCAL_ROOT}/`) && !resolved.startsWith('../')) return `The ${what} path must be inside the project folder ${LOCAL_ROOT}.`;
		if (resolved.split('/').includes('..')) return `The ${what} path must be inside the project folder ${LOCAL_ROOT}.`;
		return null;
	};
	const chatName = (raw) => {
		const value = trim(raw).toLowerCase();
		return !value || value.includes(':') ? value : `${value}:latest`;
	};
	const exportFolder = (chat) => {
		const [repo, tag] = chat.split(':');
		return tag === 'latest' ? repo : `${repo}@${tag}`;
	};
	const overview = () => {
		const mode = ollamaMode();
		const groups = {};
		for (const svc of sys().services) {
			const [state, label] = serviceState(svc);
			let reason = { off: 'Switched off under Configuration, General.', missing: 'The worker image is not built.', paused: 'Paused while loaf is offline.' }[state] ?? null;
			if (svc.id === 'web-search' && !fx().online && state !== 'off' && state !== 'missing') reason = 'Local network only';
			(groups[svc.group] ??= []).push({
				id: svc.id, name: svc.name, info: svc.info, url: svc.url ?? null, service: fx().online && svc.onlineService ? svc.onlineService : svc.service,
				image: svc.image ?? svc.id, build: state === 'missing' && imageState(svc.image) === 'missing',
				state, label, reason, start: state === 'stopped', stop: state === 'running', recreate: state === 'running'
			});
		}
		const running = sys().services.filter((s) => serviceState(s)[0] === 'running').length;
		return {
			online: fx().online, cpu: sys().cpu === true, ollama_mode: mode,
			images: Object.fromEntries(['missing', 'building'].map((s) => [s, images().images.filter((i) => i.needed && i.state === s).map((i) => i.name)])),
			cards: [{ label: 'Running', value: `${running} of ${sys().services.length} services` }, { label: 'Images', value: '39.4 GB' }, { label: 'Volumes', value: '8.1 GB' }, { label: 'Free disk', value: '412 GB' }],
			groups: Object.entries(groups).map(([title, services]) => ({ id: title.toLowerCase(), title, services }))
		};
	};
	const isFormer = (id) => /^export-password-\d{8}/.test(id);
	// A new export password; the present one stays as a former one.
	const replaceExportPassword = (value) => {
		const rows = sys().secrets, row = rows.find((s) => s[0] === 'export-password');
		const base = `export-password-${row[4].slice(0, 10).replaceAll('-', '')}`;
		let id = base;
		for (let n = 2; rows.some((s) => s[0] === id); n++) id = `${base}-${n}`;
		rows.splice(rows.indexOf(row) + 1, 0, [id, 'Former export password', 'Opens the exports that were made with it', row[3], row[4]]);
		for (const b of sys().backups ?? []) if (b.by === 'export-password') b.by = id;
		[row[3], row[4]] = [value, iso()];
	};
	const secrets = () => sys().secrets.map(([id, name, help, value, time]) => ({ id, name, help, stored: !!value, renew: !!value && !isFormer(id), time: time ?? null, ...(isFormer(id) ? { former: true } : {}), ...(id === 'export-password' ? { derived: sys().derived ?? null } : {}), sealed: !!sys().sealed && !!value }));

	// ---- Typed commands: check, preview, effect ----
	const facts = (...rows) => rows.filter(([, value]) => value).map(([label, value]) => ({ label, value: String(value) }));
	const dockerName = (s) => (fx().online && s.onlineService ? s.onlineService : s.service);
	const imgCheck = (b) => {
		if (!image(b.image)) return 'This is not an image of this deployment.';
		if (b.no_cache !== undefined && typeof b.no_cache !== 'boolean') return 'no_cache must be true or false.';
		if (b.with_apt_repos !== undefined && typeof b.with_apt_repos !== 'boolean') return 'with_apt_repos must be true or false.';
		if (b.with_apt_repos) {
			if (!applied('open_terminal.enabled')) return 'Configured APT sources need the Open Terminal service switched on.';
			if (!['term', 'terminal'].includes(b.image)) return 'Configured APT sources apply to the Open Terminal image.';
		}
		return null;
	};
	const OFFLINE_BUILD = 'loaf is offline: no image can be built. Switch the deployment online first.';
	const online = (check) => (b) => (fx().online ? check(b) : OFFLINE_BUILD);
	const imgPreview = (b, verb, cmd, pull = false, forceNoCache = false) => {
		const options = (pull ? ' --pull' : '') + ((forceNoCache || b.no_cache) ? ' --no-cache' : '');
		const text = 'Activity shows the progress. Running services keep the old image until you recreate them.'
			+ (b.with_apt_repos ? ' The configured APT sources are used.' : '');
		return { title: `${verb} ${image(b.image)[1]}?`, text, docker: [`${cmd}${options} ${b.image}`], verb };
	};
	const modelRow = (b) => sys().models[b.kind]?.find((m) => m[0] === b.name);
	const cfgCheck = (b) => Object.values(checkConfig(b.changes ?? {}).errors)[0] ?? null;
	const saveConfig = (changes) => { for (const [k, v] of Object.entries(changes ?? {})) setting(k).value = v; };
	// The images that a command builds: they show as building while it runs, and are ready when it ends.
	const builds = (cmd) => (cmd.type === 'images.build' ? [...(sys().missing ?? [])] : cmd.type === 'images.adopt' ? [...new Set(pinGroups().filter((g) => g.state === 'offered').map((g) => g.image))]
		: /^image\.(build|rebuild|upgrade|pin|unpin)$/.test(cmd.type) ? [cmd.body.image] : []);
	function buildImage(id) {
		sys().missing = (sys().missing ?? []).filter((x) => x !== id);
		(sys().built ??= {})[id] = iso();
	}
	// As the guard words it: the trainings that outlive a stop of Luntu.
	const trainingsNote = () => {
		const named = (status) => fx().runs.filter((r) => ['pt', 'sft', 'rlhf'].includes(r.type) && r.status === status).map((r) => `train-${r.type} ${r.id}`);
		const [running, waiting] = [named('running'), named('waiting')];
		const parts = [[running, 'running training'], [waiting, 'waiting training step']].filter(([n]) => n.length).map(([n, noun]) => `${n.length} ${noun}${n.length > 1 ? 's' : ''} (${n.join(', ')})`);
		if (!parts.length) return '';
		const [it, stays] = running.length + waiting.length > 1 ? ['them', 'stay'] : ['it', 'stays'];
		return `${parts.join(' and ')} ${stays}: the next start of Luntu takes ${it} over, and you can cancel ${it} there.`;
	};
	const types = {
		'service.start': { perm: 's.services', check: (b) => (service(b.service) ? null : 'Unknown service.'),
			preview: (b) => ({ title: `Start ${service(b.service).name}?`, text: 'loaf starts it and waits until it is healthy.', docker: [`docker compose up -d --no-build --pull never --wait ${dockerName(service(b.service))}`], verb: 'Start' }),
			run: (b) => { sys().stopped = sys().stopped.filter((x) => x !== b.service); } },
		'service.stop': { perm: 's.services', check: (b) => (!service(b.service) ? 'Unknown service.' : null),
			preview: (b) => service(b.service).self
				? { title: 'Stop Luntu?', text: 'This web page and the sign-in are unavailable until Luntu is started again on the host.', points: ['Chat, insight and your data stay.', 'A running training goes on, and queued ones wait for the next start.', 'Commands that wait in the queue end. The one that runs now is the last that Luntu records.', trainingsNote()].filter(Boolean), docker: ['docker compose stop luntu-gate luntu-ui luntu-runner luntu-guard'], verb: 'Stop Luntu', danger: true, reconnects: false, stops_luntu: true, restart: 'loaf --project-dir /srv/ferry run' }
				: { title: `Stop ${service(b.service).name}?`, text: 'Its data stays. Its container is removed; you can start it again here.', docker: [`docker compose rm --stop --force ${dockerName(service(b.service))}`], verb: 'Stop', danger: true },
			// The fixture server keeps serving: the walk reloads the page to go on.
			run: (b) => { if (!service(b.service).self) sys().stopped.push(b.service); } },
		'service.recreate': { perm: 's.services', check: (b) => (service(b.service) ? null : 'Unknown service.'),
			preview: (b) => { const s = service(b.service); return { title: `Recreate ${s.name}?`, text: s.self ? 'Luntu restarts. This page reconnects after a few seconds.' : 'loaf replaces the container with a fresh one. Its data stays.', docker: [`docker compose up -d --force-recreate --no-build --pull never --wait ${dockerName(s)}`], verb: 'Recreate', reconnects: !!s.self }; },
			run: (b) => { if (service(b.service).self) downUntil = Date.now() + 3500; } },
		'services.start': { perm: 's.services', preview: () => ({ title: 'Start all services?', text: 'Every service that is switched on starts.', docker: ['docker compose up -d --no-build --pull never --wait'], verb: 'Start all' }), run: () => { sys().stopped = []; } },
		'services.stop': { perm: 's.services', preview: () => ({ title: 'Stop all services?', text: 'Chat, research and insight stop and their containers are removed. Luntu keeps running, so you can start them again here.', docker: ['docker compose rm --stop --force (every service except Luntu)'], verb: 'Stop all', danger: true }),
			run: () => { sys().stopped = sys().services.filter((s) => !s.self).map((s) => s.id); } },
		'mode.set': { perm: 's.mode', check: (b) => (typeof b.online === 'boolean' ? null : 'online must be true or false.'),
			preview: (b) => (b.online
				? { title: 'Put loaf online?', text: 'Every service restarts with internet access. Open chats pause for about half a minute.', docker: ['docker compose stop ollama-offline open-webui', 'docker compose up -d --wait ollama-connected open-webui-online'], verb: 'Go online' }
				: { title: 'Put loaf offline?', text: 'Every service restarts without internet access. Open chats pause for about half a minute.', points: ['Web search reaches only the local network.', 'The local routes that you set stay open.'], docker: ['docker compose stop ollama-connected open-webui-online', 'docker compose up -d --wait ollama-offline open-webui'], verb: 'Go offline', danger: true }),
			run: (b) => { fx().online = b.online; } },
		'serving.cpu': { perm: 's.mode', check: (b) => {
				if (typeof b.cpu !== 'boolean') return 'cpu must be true or false.';
				if (!b.cpu && ollamaMode() === 'cpu') return 'Ollama is configured to serve on the CPU. Change its mode in Configuration first.';
				return null;
			},
			preview: (b) => (b.cpu
				? { title: 'Serve chat on the CPU?', text: 'Answers are slower. Chat restarts now if it runs, otherwise the next start uses the CPU.', docker: ['docker compose up -d --force-recreate --no-build --pull never --wait (chat services)'], verb: 'Switch to CPU' }
				: { title: 'Serve chat on the GPU?', text: 'Chat uses the configured GPU again. It restarts now if it runs, otherwise the next start uses the GPU.', docker: ['docker compose up -d --force-recreate --no-build --pull never --wait (chat services)'], verb: 'Switch to GPU' }),
			run: (b) => { sys().cpu = b.cpu; } },
		'resources.clean': { perm: 's.services',
			preview: () => ({ title: 'Clean up stopped containers and unused networks?', text: 'Removes what stopped services left behind.', points: ['Running services and jobs stay.', 'Terminal chats keep their files.', 'The networks that research reserves stay.'], docker: ['docker container rm <stopped Compose service containers>', 'docker network rm <unused Compose networks>'], verb: 'Clean up' }),
			run: () => {} },
		'image.build': { perm: 's.images', check: online(imgCheck), preview: (b) => imgPreview(b, 'Build', 'docker compose build'), run: (b) => buildImage(b.image), seconds: 2 },
		'image.rebuild': { perm: 's.images', check: online(imgCheck), preview: (b) => imgPreview(b, 'Rebuild', 'docker compose build', false, true), run: (b) => buildImage(b.image), seconds: 2 },
		'image.upgrade': { perm: 's.images', check: online(imgCheck), preview: (b) => imgPreview(b, 'Upgrade', 'docker compose build', true), run: (b) => buildImage(b.image), seconds: 2 },
		'image.variant': { perm: 's.images', check: (b) => { const v = variants().find((x) => x.id === b.variant); return b.image !== 'swift' || !v ? 'This is not a variant of the worker.' : v.active ? `The worker runs ${v.id} already.` : v.ready || fx().online ? null : OFFLINE_BUILD; },
			preview: (b) => { const v = variants().find((x) => x.id === b.variant); return { title: `Use the ${v.id} worker?`, text: v.note, points: [v.ready ? 'It is built already.' : 'loaf builds it first.', 'New jobs use it, and running jobs keep the one they started with.', "Luntu's job runner restarts.", 'The other variants stay until you delete them.'], docker: [v.ready ? `docker image tag loaf/swift-${v.id}:latest loaf/swift:latest` : 'docker compose build research-worker'], verb: v.ready ? 'Switch' : 'Build and switch' }; },
			run: (b) => { const s = variantState(); s.kept = [...new Set([...s.kept, ...(sys().missing?.includes('swift') ? [] : [s.active])])].filter((x) => x !== b.variant); s.active = b.variant; buildImage('swift'); }, seconds: 2 },
		'image.delete': { perm: 's.images', check: (b) => b.variant !== undefined ? (variants().find((v) => v.id === b.variant)?.delete ? null : 'The image is in use or not built.') : imgCheck(b) ?? (images().images.find((i) => i.id === b.image).delete ? null : 'The image is in use or not built.'),
			preview: (b) => ({ title: b.variant ? `Delete the ${b.variant} variant of ${image(b.image)[1]}?` : `Delete the ${image(b.image)[1]} image?`, text: 'Its section in the left bar locks until you build it again. Offline you cannot build it.', docker: [`docker image rm loaf/${b.image}:latest`], verb: 'Delete', danger: true }),
			run: (b) => { const s = variantState(); if (b.variant && b.variant !== s.active) s.kept = s.kept.filter((x) => x !== b.variant); else (sys().missing ??= []).push(b.image); } },
		'images.build': { perm: 's.images',
			check: (b) => (!fx().online ? OFFLINE_BUILD : b.no_cache !== undefined && typeof b.no_cache !== 'boolean' ? 'no_cache must be true or false.' : b.with_apt_repos !== undefined && typeof b.with_apt_repos !== 'boolean' ? 'with_apt_repos must be true or false.' : b.with_apt_repos && !applied('open_terminal.enabled') ? 'Configured APT sources need the Open Terminal service switched on.' : null),
			preview: (b) => ({ title: 'Build all missing images?', text: 'Only images that enabled services need.' + (b.with_apt_repos ? ' Configured APT sources are used.' : ''), docker: [`docker compose build${b.no_cache ? ' --no-cache' : ''} (missing images)`], verb: 'Build' }),
			run: () => { for (const id of [...(sys().missing ?? [])]) buildImage(id); }, seconds: 2 },
		'images.upgrade': { perm: 's.images',
			check: (b) => (!fx().online ? OFFLINE_BUILD : b.no_cache !== undefined && typeof b.no_cache !== 'boolean' ? 'no_cache must be true or false.' : b.with_apt_repos !== undefined && typeof b.with_apt_repos !== 'boolean' ? 'with_apt_repos must be true or false.' : b.with_apt_repos && !applied('open_terminal.enabled') ? 'Configured APT sources need the Open Terminal service switched on.' : null),
			preview: (b) => ({ title: 'Upgrade all images?', text: 'loaf pulls the pinned bases again and rebuilds every image.' + (b.with_apt_repos ? ' Configured APT sources are used.' : ''), docker: [`docker compose build --pull${b.no_cache ? ' --no-cache' : ''}`], verb: 'Upgrade all' }), run: () => {}, seconds: 2 },
		'image.pin': { perm: 's.images', check: (b) => (fx().online ? null : OFFLINE_BUILD) ?? imgCheck(b) ?? (b.version ? (RELEASES[b.image]?.some(([k]) => k === b.version) && /^\d+(\.\d+)*$/.test(b.reference ?? '') ? null : 'Use a release number such as 2.159.1.') : b.image === 'mcpo' ? (/^\d+(\.\d+)*$/.test(b.reference ?? '') ? null : 'Use a release number such as 0.0.21.') : /^[\w./-]+:[\w.-]+@sha256:[0-9a-f]{64}$/.test(b.reference ?? '') ? null : 'The reference needs a tag and a digest.'),
			preview: (b) => ({ title: 'Pin this version and rebuild?', text: 'A version that loaf did not test may not start. You can go back to the shipped one at any time.', docker: [`docker compose build --pull ${b.image}`], verb: 'Pin and rebuild' }),
			run: (b) => { if (b.version) ((sys().releases ??= {})[b.image] ??= {})[b.version] = b.reference; else (sys().pins ??= {})[b.image] = b.reference.split('@')[0];
				sys().pinGroups = pinGroups().filter((g) => g.image !== b.image || g.field !== (b.version ? `${b.version}_version` : g.label === 'base' ? g.field : '')); buildImage(b.image); }, seconds: 2 },
		'image.unpin': { perm: 's.images', check: online(imgCheck), preview: (b) => ({ title: 'Use the shipped version?', text: 'The image is rebuilt from the base that loaf ships.', docker: [`docker compose build ${b.image}`], verb: 'Use shipped version' }),
			run: (b) => { if (b.version) delete sys().releases?.[b.image]?.[b.version]; else { delete sys().pins?.[b.image]; delete sys().releases?.[b.image]; }
				sys().pinGroups = pinGroups().filter((g) => g.image !== b.image || (b.version && g.field !== `${b.version}_version`)); buildImage(b.image); }, seconds: 2 },
		'images.adopt': { perm: 's.images', check: (b) => (fx().online ? null : OFFLINE_BUILD) ?? (pinGroups().some((g) => g.state === 'offered') ? null : 'No new image pin is waiting.'),
			preview: () => {
				const offered = pinGroups().filter((g) => g.state === 'offered');
				const tag = (v) => v.split('@')[0];
				const built = [...new Set(offered.map((g) => image(g.image)[1]))];
				return { title: 'Adopt the new image pins and rebuild?', text: 'loaf 0.18.0 was tested with these versions. loaf saves them like a setting, applies them and rebuilds the images that use them.',
					lists: [{ title: 'New pins', items: offered.map((g) => ({ label: g.name + (g.label === 'base' ? '' : `, ${g.label}`), note: `${tag(g.current)} → ${tag(g.shipped)}` })) }],
					facts: facts(['Rebuilds', built.join(', ')]), docker: [`docker compose build (${built.join(', ')})`], verb: 'Adopt and rebuild' };
			},
			run: () => { const ids = [...new Set(pinGroups().filter((g) => g.state === 'offered').map((g) => g.image))]; sys().pinGroups = pinGroups().filter((g) => g.state !== 'offered'); ids.forEach(buildImage); }, seconds: 2 },
		'images.clean': { perm: 's.images', preview: () => ({ title: 'Remove untagged images?', text: 'Deletes 3 images left over from earlier builds. About 1.2 GB of disk space is freed. What another image still uses stays.', docker: ['docker image prune'], verb: 'Remove', danger: true }), run: () => { sys().untagged = { count: 0, size: 0 }; } },
		'cache.clean': { perm: 's.images', preview: () => ({ title: 'Clean the build cache?', text: 'About 4.1 GB of disk space is freed. The next build takes longer.', docker: ['docker builder prune'], verb: 'Clean up', danger: true }), run: () => { sys().cache = { size: 1000000000, reclaimable: 0 }; } },
		'volume.delete': { perm: 'x.volumes', check: (b) => { const v = volumes().find((x) => x.id === b.volume); return !v ? 'This is not a volume of this deployment.' : v.delete ? null : `In use: ${v.reason}.`; },
			preview: (b) => { const v = volumes().find((x) => x.id === b.volume); return { title: `Delete ${v.volume}?`, text: `This deletes: ${v.name.toLowerCase()}. It cannot be undone.`, docker: [`docker volume rm ${v.volume}`], verb: 'Delete', danger: true }; },
			run: (b) => { sys().volumes = sys().volumes.filter((v) => v[0] !== b.volume); } },
		'config.save': { perm: 's.config', check: cfgCheck, preview: (b) => ({ title: 'Save for later?', text: `loaf saves ${Object.keys(b.changes ?? {}).length} setting${Object.keys(b.changes ?? {}).length === 1 ? '' : 's'}. Nothing restarts until you apply.`, docker: [], verb: 'Save' }), run: (b) => saveConfig(b.changes) },
		'config.apply': { perm: 's.config', check: cfgCheck,
			preview: (b) => { const r = checkConfig(b.changes ?? {}); return { title: 'Save and apply?', text: r.recreates.length ? `loaf recreates ${r.recreates.join(', ')}.` : 'Nothing has to restart.', docker: r.recreates.length ? ['docker compose up -d --no-build --pull never --wait (changed services)'] : [], verb: 'Save and apply' }; },
			run: (b) => { saveConfig(b.changes); for (const s of settings()) s.applied = s.value; }, seconds: 2 },
		'secret.renew': { perm: 'x.secrets', check: (b) => (sys().secrets.some((s) => s[0] === b.secret && s[3] && !isFormer(s[0])) ? null : 'This secret cannot be renewed.'),
			preview: (b) => b.secret === 'export-password' ? { title: 'Renew Export password?', text: 'loaf creates a new random password for the next encrypted exports. The present one stays below as a former password, because the exports that it encrypted still need it.', docker: [], verb: 'Renew' } : ({ title: `Renew ${sys().secrets.find((s) => s[0] === b.secret)[1]}?`, text: 'loaf creates a new value and recreates the services that use it. The old value stops working.', docker: ['docker compose up -d --no-build --pull never --wait (services that use it)'], verb: 'Renew', danger: true }),
			run: (b) => {
				const value = `mock-renewed-${randomBytes(4).toString('hex')}`;
				if (b.secret === 'export-password') { replaceExportPassword(value); sys().derived = null; }
				else sys().secrets.find((s) => s[0] === b.secret)[3] = value;
			} },
		'secret.remove': { perm: 'x.secrets', check: (b) => (isFormer(b.secret ?? '') && sys().secrets.some((s) => s[0] === b.secret) ? null : 'Only a former export password can be removed.'),
			preview: (b) => ({ title: `Remove the former export password of ${sys().secrets.find((s) => s[0] === b.secret)[4].slice(0, 10)}?`, text: 'Exports that it encrypted then open only for somebody who enters it. loaf keeps no copy.', docker: [], verb: 'Remove', danger: true }),
			run: (b) => { sys().secrets = sys().secrets.filter((s) => s[0] !== b.secret); } },
		'model.download': { perm: 'm.download', check: (b) => (!fx().online ? 'loaf is offline: downloads need the internet.' : /^[\w.-]+\/[\w.-]+(:[\w.-]+)?$/.test(b.model ?? '') ? null : 'Use OWNER/REPO:QUANT.'),
			preview: (b) => ({ title: `Download ${b.model}?`, text: 'The download runs in the background. loaf checks every file when it arrives.', docker: [], verb: 'Download' }),
			run: (b) => {
				if (b.model.includes('fail')) throw new Error(`Hugging Face has no GGUF files for ${b.model}.`);
				sys().models.chat.push([b.model.split('/').pop().toLowerCase(), 'Downloaded from Hugging Face', 400000000, iso(), false]);
			}, seconds: 2 },
		'backup.create': { perm: 'x.backups', check: (b) => backupBusy() ?? (Array.isArray(b.parts) && b.parts.length ? null : 'Choose at least one part.') ?? (b.parts.includes('secrets') && b.encryption === 'plain' ? 'Passwords and secrets leave only in an encrypted export.' : null) ?? (b.encryption === 'entered-password' && !sys().entered?.includes(b._entered) ? 'The password for this export is not there any more. Enter it again. Nothing changed.' : null),
			preview: (b) => {
				const lists = [['local', 'Made here'], ['fetched', 'Downloaded or built']].map(([origin, title]) => ({ title, items: PART_TREE.filter((g) => g[0] === origin).map(([, , label, kids]) => {
					const names = kids.filter((k) => b.parts.includes(k[0])).map((k) => k[1]);
					return names.length ? { label, ...(names.join() === label ? {} : { note: names.join(', ') }) } : null;
				}).filter(Boolean) })).filter((l) => l.items.length);
				const warning = { 'saved-password': 'Keep a copy of the export password outside this deployment. Without it, nobody can open this export.', 'entered-password': 'loaf does not keep the password that you entered. Without it, nobody can open this export.' }[b.encryption];
				return { title: 'Create this export?', text: '', lists, facts: facts(['Saved in', 'a new folder of /srv/ferry/exports'],
					['Password', { 'saved-password': 'The saved export password', 'entered-password': 'The one that you entered' }[b.encryption] ?? 'None: whoever has the folder can read it'],
					['Services', b.parts.some((p) => ['chats', 'terminals', 'tools'].includes(p)) ? 'Open WebUI, Terminal server: stopped meanwhile, started again afterwards' : 'Keep running'],
					['Launcher', 'Included, it imports the export on another host']), ...(warning ? { warning } : {}), docker: ['loaf export --yes (the chosen parts)'], verb: 'Export' };
			},
			run: (b) => { backups(); const name = '20261221-1200_local-ai-ferry', same = sys().backups.filter((x) => x.name.startsWith(name)).length; sys().backups.unshift({ name: same ? `${name}-${same + 1}` : name, created: iso(), namespace: 'loaf', launcher: true, locked: b.encryption !== 'plain', by: b.encryption === 'saved-password' ? 'export-password' : undefined, ids: b.parts }); }, seconds: 2 },
		'backup.restore': { perm: 'x.backups', check: (b) => backupBusy() ?? (!backupOf(b) ? 'No such export.' : Array.isArray(b.parts) && b.parts.length ? null : 'Choose at least one part.'),
			preview: (b) => {
				const leaves = backupOf(b).parts.flatMap((g) => g.children);
				const DIRECT = ['config', 'installers', 'source', 'images'];
				const NOTES = { source: 'Only files of the same name' };
				const item = (id) => { const size = leaves.find((l) => l.id === id)?.size; return { label: partLabel(id), ...(NOTES[id] ? { note: NOTES[id] } : {}), ...(size == null ? {} : { size: `${Math.round(size / 1e6 * 10) / 10} MB` }) }; };
				const lists = [['Replaces your current data', 'It comes back if the restore fails.', b.parts.filter((id) => !KEPT.includes(id) && !DIRECT.includes(id))],
					['Replaces directly', 'The present version does not come back if a later step fails.', b.parts.filter((id) => DIRECT.includes(id))],
					['Adds', 'What you have stays.', b.parts.filter((id) => KEPT.includes(id))]].filter(([, , ids]) => ids.length).map(([title, note, ids]) => ({ title, note, items: ids.map(item) }));
				return { title: `Restore ${b.name}?`, text: '', lists, facts: facts(['Services', b.parts.some((id) => !DIRECT.includes(id)) ? 'Ollama, Open WebUI: stopped meanwhile, started again afterwards' : 'Keep running'],
					['Luntu', ['accounts', 'projects', 'secrets'].some((id) => b.parts.includes(id)) ? 'Pauses for its own data, then this page reloads' : ['models-research', 'datasets-hub', 'datasets-own', 'models-training'].some((id) => b.parts.includes(id)) ? 'Takes no upload, download or training meanwhile' : null]), docker: ['loaf import --yes (the chosen parts)'], verb: 'Restore', danger: false };
			},
			run: (b) => { if (['accounts', 'projects', 'secrets'].some((id) => b.parts.includes(id))) pause = { title: `Restoring ${b.name}`, until: Date.now() + 5000 }; }, seconds: 1 },
		'backup.delete': { perm: 'x.backups', check: (b) => backupBusy() ?? (!backupOf(b) ? 'No such export.' : null),
			preview: (b) => ({ title: `Delete ${b.name}?`, text: 'This deletes the folder with everything in it. It cannot be undone.', docker: [], verb: 'Delete', danger: true }),
			run: (b) => { sys().backups = sys().backups.filter((x) => x.name !== b.name); }, seconds: 1 },
		'backup.verify': { perm: 's.view', check: (b) => (!backupOf(b) ? 'No such export.' : null),
			preview: (b) => ({ title: `Verify ${b.name}?`, text: 'loaf checks that every file in the export is complete and undamaged. This changes nothing.', docker: [], verb: 'Verify' }),
			run: (b) => { sys().backups.find((x) => x.name === b.name).verified = iso(); }, seconds: 1 },
		'model.delete': { perm: 'm.edit', check: (b) => (modelRow(b) ? null : 'No such model.'),
			preview: (b) => ({ title: `Delete ${b.name}?`, text: modelRow(b)[4] ? 'This is a default model. loaf does not download it again unless you restore it.' : 'Chats or trainings that used it need another model.', docker: [], verb: 'Delete', danger: true }),
			run: (b) => { const row = modelRow(b); if (row[4]) (sys().models.missingDefaults ??= []).push(b.name); sys().models[b.kind] = sys().models[b.kind].filter((m) => m !== row); if (b.kind === 'research') fx().models = fx().models.filter((m) => m.path !== `/models/${b.name}`); } },
		// As commands.py: Luntu's delete of a Hugging Face download, which the guard checks, runs and lists in Activity.
		'dataset.delete': { perm: 'm.edit',
			check: (b) => (/^[A-Za-z0-9][\w.-]{0,254}$/.test(b.entry ?? '') && !String(b.entry).includes('..') && fx().datasets.some((x) => x.source === 'downloads' && x.folder === b.entry)
				? null : `There is no download ${trim(b.entry)} in hub/ of the research datasets.`),
			preview: (b) => ({ title: `Delete the download ${b.entry}?`, text: 'Every account loses its dataset files. Jobs and checkpoints that used them stay.', docker: [], verb: 'Delete', danger: true }),
			run: (b) => { fx().datasets = fx().datasets.filter((x) => !(x.source === 'downloads' && x.folder === b.entry)); }, seconds: 1 },
		'model.rename': { perm: 'm.edit', check: (b) => (!modelRow(b) ? 'No such model.' : /^[\w.:-]+$/.test(b.new ?? '') ? null : 'Use letters, digits, dot, hyphen and colon.'),
			preview: (b) => ({ title: `Rename ${b.name}?`, text: `The new name is ${b.new}.`, docker: [], verb: 'Rename' }), run: (b) => { modelRow(b)[0] = b.new; } },
		'model.keep': { perm: 'r.publish', check: (b) => {
				const source = chatName(b.name);
				if (!source) return 'Name a chat model.';
				if (!/^[a-z0-9][a-z0-9._-]{0,127}(?::[a-z0-9][a-z0-9._-]{0,127})?$/.test(source)) return `chat model name: invalid Ollama name ${trim(b.name)}: use letters, digits, dots, hyphens and underscores, with an optional :tag`;
				const version = trim(b.version);
				if (!version) return 'Enter a version name such as v1.';
				if (!/^[a-z0-9][a-z0-9._-]{0,127}$/i.test(version)) return `Version: invalid Ollama name ${version}: use letters, digits, dots, hyphens and underscores`;
				const target = chatName(`${source.split(':')[0]}:${version}`);
				if (target.endsWith(':latest')) return 'The version latest is the one that exports replace. Choose a fixed name, such as v1.';
				if (target === source) return 'Choose a version different from the current one.';
				return null;
			},
			preview: (b) => {
				const source = chatName(b.name);
				const target = chatName(`${source.split(':')[0]}:${trim(b.version)}`);
				return { title: `Keep ${target}?`, text: `Save the current ${source} as ${target}. Later exports of ${source.split(':')[0]} leave ${target} alone.`, docker: [], verb: 'Keep version' };
			},
			run: (b) => {
				const source = chatName(b.name);
				const target = chatName(`${source.split(':')[0]}:${trim(b.version)}`);
				const entry = (sys().exports ?? []).find((e) => e.chat === source);
				if (!entry || !entry.served) throw new Error(`Ollama serves no exported model ${source}. See loaf research list.`);
				if ((sys().exports ?? []).some((e) => e.chat === target) || (fx().ollama_models ?? []).some((m) => m.name === target)) throw new Error(`${target} exists already. Choose another version, or remove it with loaf model rm ${target}.`);
				const folder = exportFolder(target);
				sys().exports.push({ ...structuredClone(entry), name: folder, chat: target, kept: true });
				const original = (fx().ollama_models ?? []).find((m) => m.name === source);
				(fx().ollama_models ??= []).push({
					name: target, digest: 'c'.repeat(64), size: original?.size ?? 531067968, modified_at: iso(),
					family: original?.family ?? 'qwen2', parameter_size: original?.parameter_size ?? '0.5B',
					quantization_level: original?.quantization_level ?? 'Q8_0'
				});
			}, seconds: 2 },
		'model.measure': { perm: 'r.publish', check: (b) => {
				const name = trim(b.export);
				if (name.length > 255 || !/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}(?:@[A-Za-z0-9][A-Za-z0-9._-]{0,127})?$/.test(name)) return 'Choose the export folder to measure.';
				const datasets = sys().measure_datasets ?? [];
				const dataset = trim(b.dataset);
				if (!dataset || !datasets.includes(dataset)) return `Choose a dataset of research/datasets/ (${datasets.join(', ') || 'none'}).`;
				const kind = b.dataset_type;
				if (kind !== undefined && kind !== null && kind !== '' && !['general_qa', 'general_mcq'].includes(kind)) return 'dataset_type must be general_qa or general_mcq.';
				const limit = b.limit;
				if (limit !== undefined && limit !== null && limit !== '' && (typeof limit !== 'number' || !Number.isInteger(limit) || limit < 1)) return 'limit must be a positive number of samples.';
				return null;
			},
			preview: (b) => {
				return { title: `Measure ${trim(b.export)}?`, text: 'This takes a while. Ollama must be running and serve this export.', facts: facts(['Dataset', trim(b.dataset)], ['Type', b.dataset_type], ['Samples', b.limit ? `the first ${b.limit}` : 'all']), docker: ['docker run --rm ... measure.py (only the export folder is writable)'], verb: 'Measure' };
			},
			run: (b) => {
				const entry = (sys().exports ?? []).find((e) => e.name === trim(b.export));
				if (!entry) throw new Error(`There is no export ${trim(b.export)} in the training volume. See loaf research list.`);
				if (!entry.served) throw new Error(`Ollama does not serve the GGUF of export ${trim(b.export)}. Only a served export is measured.`);
				const dataset = trim(b.dataset);
				const type = b.dataset_type || (dataset.includes('mcq') ? 'general_mcq' : 'general_qa');
				const limit = b.limit ?? null;
				entry.measurement = {
					measured: iso(), chat: entry.chat, gguf_sha256: entry.gguf_sha256,
					dataset: { name: dataset, sha256: 'd'.repeat(64), type }, limit, samples: limit ?? 10,
					score: 0.8125, scores: type === 'general_mcq' ? { accuracy: 0.8125 } : { 'Rouge-1-F': 0.8125 }
				};
			}, seconds: 2 },
		'model.import': { perm: 'm.download', check: (b) => {
				const problem = localCheck(b.path, 'source');
				if (problem) return problem;
				const name = trim(b.name);
				if (!name) return 'Enter a name for the imported model.';
				if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(name)) return 'Use letters, digits, dot, hyphen and underscore for the model name.';
				if (localResolved(b.path).includes('missing')) return `No such file or folder: ${localResolved(b.path)}.`;
				return null;
			},
			preview: (b) => {
				const name = trim(b.name);
				return { title: `Import ${name}?`, text: 'loaf copies the model and adds it to the models list. Chat stops for the import and starts again afterwards.', facts: facts(['From', localResolved(b.path)], ['Name', name]), docker: ['docker run --rm --network none ... (offline model import)'], verb: 'Import' };
			},
			run: (b) => {
				const name = trim(b.name);
				const source = localResolved(b.path);
				const chat = /\.gguf$/i.test(source) || name.includes(':');
				if (chat) {
					const target = chatName(name);
					if (!(fx().ollama_models ?? []).some((m) => m.name === target)) {
						(fx().ollama_models ??= []).push({ name: target, digest: 'e'.repeat(64), size: 300000000, modified_at: iso(), family: 'qwen2', parameter_size: '0.5B', quantization_level: 'Q8_0' });
					}
					sys().models.chat.unshift([target, `Imported from ${source}`, 300000000, iso(), false]);
				} else {
					const target = name.toLowerCase();
					if (!(fx().models ?? []).some((m) => m.path === `/models/${target}`)) {
						fx().models.push({ name: target, path: `/models/${target}`, model_type: 'qwen3', size_bytes: 300000000, readable: true, error: null, export_name: target });
					}
					sys().models.research.unshift([target, `Imported from ${source}`, 300000000, iso(), false]);
				}
			}, seconds: 2 },
		'model.export': { perm: 'm.download', check: (b) => {
				const resolved = exportResolved(b.path);
				if (!resolved) return 'Enter the destination path inside the folder for model exports.';
				if (!resolved.startsWith(`${EXPORT_ROOT}/`) || resolved.split('/').includes('..')) return `The destination path must be inside the folder for model exports ${EXPORT_ROOT}.`;
				const name = trim(b.name);
				if (!name) return 'Choose a model or enter its name.';
				if (name.includes('/') || !/^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/.test(name)) return 'Name a chat or research model from the list.';
				if (resolved.includes('/exists')) return `${resolved} is not empty. Choose a new or empty folder with --to.`;
				return null;
			},
			preview: (b) => ({
				title: `Export ${trim(b.name)}?`,
				text: 'loaf copies the model into a folder. The model itself stays.', facts: facts(['Model', trim(b.name)], ['Folder', exportResolved(b.path)]),
				docker: ['docker run --rm --network none ... (copy from the model volume)'], verb: 'Export'
			}),
			run: (b) => { sys().local_exports = [...(sys().local_exports ?? []), { model: trim(b.name), path: exportResolved(b.path), time: iso() }]; }, seconds: 2 },
		'models.restore': { perm: 'm.download', check: () => (!fx().online ? 'loaf is offline: downloads need the internet.' : (sys().models.missingDefaults ?? []).length ? null : 'No default model is missing.'),
			preview: () => ({ title: 'Restore the default models?', text: `loaf downloads ${(sys().models.missingDefaults ?? []).join(' and ')} again.`, docker: [], verb: 'Restore' }),
			run: () => {
				for (const n of sys().models.missingDefaults) sys().models[n.includes(':') ? 'chat' : 'research'].push([n, 'Shipped with loaf', 222000000, iso(), true]);
				sys().models.missingDefaults = [];
			}, seconds: 2 }
	};

	function pump() {
		if (current || !queue.length) return;
		const cmd = (current = queue.shift());
		cmd.status = 'running';
		cmd.started = iso();
		sys().building = builds(cmd);
		const steps = 4;
		const total = (types[cmd.type].seconds ?? 2.2) * 1000;
		for (let i = 1; i <= steps; i++) later(() => {
			cmd.progress = cmd.type === 'backup.create' || cmd.type === 'backup.restore'
				? `${Math.round((i / steps) * 100)}% · Stage ${i}/${steps} ${cmd.type === 'backup.restore' ? 'Import volumes and data' : 'Save Docker volumes'}: ${Math.round((i / steps) * 100)}% (${i * 250} MiB / 1.0 GiB) · Total ETA ${(steps - i) * 12} s`
				: `step ${i} of ${steps}`;
		}, (total * i) / steps - 100);
		later(() => {
			try {
				types[cmd.type].run(cmd.body);
				cmd.status = 'done';
				cmd.result = `done in ${Math.round((Date.now() - Date.parse(cmd.started)) / 1000)} s`;
				cmd.log = cmd.body?.with_apt_repos ? 'Configured APT sources are used.' : '';
			} catch (e) {
				cmd.status = 'failed';
				cmd.result = e.message;
				cmd.log = '';
			}
			cmd.finished = iso();
			sys().building = [];
			current = null;
			pump();
		}, total);
	}
	const listed = (c) => ({ id: c.id, type: c.type ?? null, time: c.time, account: c.account, command: c.command, title: c.title, docker: c.docker, status: c.status, result: c.result, finished: c.finished ?? null });

	// Returns [status, data], or null when the request is not for this module.
	function handle(m, [a, b, c, d], url, body, me) {
		const deny = (perm) => [403, { error: `This account lacks the permission "${perm}".` }];
		if (a === 'me' && !b) return [200, { account: me.id, name: me.name, permissions: me.permissions, role: roleOf(me.permissions), secrets: secretState(me), pins: pinState(me) }];
		if (a === 'me' && b === 'password' && m === 'POST') {
			const problem = passwordProblem(body.current, me.name, (x) => audit('password.change', me.id, x));
			if (problem) return problem;
			if (typeof body.new !== 'string' || body.new.length < 12 || body.new.length > 256)
				return [400, { error: 'The new password needs 12 to 256 characters.' }];
			const classes = [/[a-z]/, /[A-Z]/, /\d/, /[^A-Za-z0-9]/].filter((pattern) => pattern.test(body.new)).length;
			if (classes < 3) return [400, { error: 'The new password needs at least three of lower-case letters, upper-case letters, digits and symbols.' }];
			(fx().ended ??= {})[me.name] = true;
			audit('password.change', me.id, { result: 'ok' });
			return [200, { ok: true }];
		}
		if (a === 'permissions') {
			return [200, { groups: GROUPS.map(([label, items]) => ({ label, items: items.map(([id, l, help, needs]) => ({ id, label: l, help, needs })) })), roles: ROLES.map(([name, permissions, note]) => ({ name, permissions, note })) }];
		}
		if (a === 'accounts') {
			if (m === 'GET') return can(me, 'x.users') || can(me, 's.view') ? [200, accounts().map((x) => present(x, me))] : deny('s.view');
			if (!can(me, 'x.users')) return deny('x.users');
			const lacking = (perms) => (perms ?? []).find((p) => !me.permissions.includes(p));
			if (m === 'POST' && !b) {
				const name = trim(body.name);
				if (!NAME.test(name)) return [400, { error: NAME_TEXT }];
				if (find(name)) return [409, { error: `The account ${name} exists already.` }];
				if (lacking(body.permissions)) return [409, { error: `You cannot give a permission that you lack: ${lacking(body.permissions)}.` }];
				const x = { id: name === 'admin' ? 'admin' : `a-${name}`, name, permissions: body.permissions ?? [], blocked: false, created: iso() };
				accounts().push(x);
				return [201, { ...present(x, me), password: pass() }];
			}
			const target = accounts().find((x) => x.id === b);
			if (!target) return [404, { error: 'No such account.' }];
			if (target.id === sys().sealed && (m === 'DELETE' || c === 'password')) return [409, { error: `The secrets are encrypted with the password of ${target.name}. Only the host can replace that password or delete the account: loaf research ui-account ${target.name}` }];
			if (m === 'DELETE') return lastAdmin(target) ? [409, { error: 'The last administrator cannot be deleted.' }] : (fx().accounts = accounts().filter((x) => x !== target), [200, { deleted: target.id }]);
			if (c === 'password') return [200, { password: pass() }];
			if (lacking(target.permissions)) return [409, { error: 'This account has more permissions than yours.' }];
			if (lacking(body.permissions)) return [409, { error: `You cannot give a permission that you lack: ${lacking(body.permissions)}.` }];
			if (lastAdmin(target) && ((body.permissions && !same(body.permissions, ALL)) || body.blocked)) return [409, { error: 'The last administrator keeps every permission and cannot be blocked.' }];
			if (body.name !== undefined) {
				const name = trim(body.name);
				if (!NAME.test(name)) return [400, { error: NAME_TEXT }];
				if (find(name) && find(name) !== target) return [409, { error: `The account ${name} exists already.` }];
				target.name = name;
			}
			if (body.permissions) target.permissions = body.permissions;
			if (typeof body.blocked === 'boolean') target.blocked = body.blocked;
			return [200, present(target, me)];
		}
		if (a !== 'system') return null;
		if (isDown()) return [502, { error: 'Luntu restarts.' }];
		if (b === 'summary') return [200, summary()];
		if (b === 'audit') return can(me, 's.view') ? [200, [...(sys().audit ?? [])].reverse().map((e) => (e.kind === 'sign-in' && !e.account_name && e.detail.name && me.id !== 'admin'
			? { ...e, account: null, detail: { ...e.detail, name: null }, redacted: true } : e)).slice(0, Number(url.searchParams.get('limit') ?? 200))] : deny('s.view');
		if (b === 'commands') {
			if (m === 'POST') {
				const t = types[body.type];
				if (!t) return [400, { error: 'Unknown command.' }];
				if (!can(me, t.perm)) return deny(t.perm);
				const problem = t.check?.(body);
				if (c === 'preview') return problem ? [409, { error: problem }] : [200, { danger: false, reconnects: false, ...t.preview(body) }];
				const preview = problem ? { title: body.type, docker: [] } : t.preview(body);
				const base = {
					id: `c${seq++}`, time: iso(), account: me.name, title: preview.title.replace(/\?$/, ''), docker: preview.docker,
					command: [body.type, ...Object.values(body).slice(1).filter((v) => typeof v === 'string')].join(' ')
				};
				if (problem) {
					sys().commands.unshift({ ...base, status: 'refused', result: problem, finished: iso() });
					return [409, { error: problem }];
				}
				const cmd = { ...base, type: body.type, body, status: 'queued', result: null };
				sys().commands.unshift(cmd);
				queue.push(cmd);
				later(pump, 50);
				return [202, { id: cmd.id, title: cmd.title, status: 'queued' }];
			}
			if (c) {
				const found = sys().commands.find((x) => x.id === c);
				if (!found) return [404, { error: 'No such command.' }];
				return can(me, 's.view') || found.account === me.name ? [200, { ...listed(found), log: found.log ?? '', progress: found.progress ?? null }] : deny('s.view');
			}
			if (!can(me, 's.view')) return deny('s.view');
			const all = sys().commands;
			const before = url.searchParams.get('before');
			const start = before ? all.findIndex((x) => x.id === before) + 1 : 0;
			return [200, all.slice(start, start + Number(url.searchParams.get('limit') ?? 100)).map(listed)];
		}
		if (b === 'models') return can(me, 's.view') || can(me, 'm.edit') || can(me, 'm.download') ? [200, models()] : deny('s.view');
		if (b === 'exports') return can(me, 'r.publish') || can(me, 'r.run') || can(me, 'r.view') || can(me, 'r.all') ? [200, exportsList()] : deny('r.publish');
		if (b === 'secrets') {
			if (c === 'seal' && m === 'POST') {
				if (sys().sealed) return [409, { error: 'The secrets are encrypted already.' }];
				if (!secretState(me).ask) return [403, { error: 'This account is not asked to encrypt the secrets.' }];
				const problem = passwordProblem(body.password, me.name, (x) => audit('secrets.seal', me.id, x));
				if (problem) return problem;
				sys().sealed = me.id;
				audit('secrets.seal', me.id, { result: 'ok' });
				return [200, { secrets: secretState(me) }];
			}
			if (c === 'derive' && m === 'POST') {
				if (!can(me, 'x.secrets') || !can(me, 'x.users')) return deny('x.secrets');
				const problem = passwordProblem(body.password, me.name, (x) => audit('export.password', me.id, x));
				if (problem) return problem;
				replaceExportPassword(`luntu:mock-${randomBytes(4).toString('hex')}`);
				sys().derived = me.name;
				audit('export.password', me.id, { result: 'ok' });
				return [200, { ok: true }];
			}
			if (d === 'show') {
				if (!can(me, 'x.secrets')) return deny('x.secrets');
				const s = sys().secrets.find((x) => x[0] === c);
				if (!s?.[3]) return [404, { error: 'No such secret.' }];
				if (sys().sealed) {
					const owner = secretState(me).account;
					if (!body.password) return [400, { error: `The secrets are encrypted. Enter the password of ${owner}.` }];
					const problem = passwordProblem(body.password, owner, (x) => audit('secret.show', me.id, { secret: c, ...x }));
					if (problem) return problem;
				}
				sys().commands.unshift({ id: `c${seq++}`, time: iso(), account: me.name, command: `secret.show ${c}`, title: `Show ${s[1]}`, docker: [], status: 'done', result: 'shown, value not recorded', finished: iso() });
				return [200, { value: s[3] }];
			}
			return can(me, 's.view') || can(me, 'x.secrets') ? [200, secrets()] : deny('s.view');
		}
		if (b === 'backups' && c === 'password' && m === 'POST') {
			if (!can(me, 'x.backups')) return deny('x.backups');
			if ((body.password ?? '').length < 12) return [400, { error: 'A password has 12 to 256 characters.' }];
			const entered = `entered-${seq++}`;
			(sys().entered ??= []).push(entered);
			return [200, { entered }];
		}
		if (b === 'backups' && d === 'unlock' && m === 'POST') {
			const row = (backups(), sys().backups.find((x) => x.name === c));
			if (!row) return [409, { error: 'No such export.' }];
			if (!body.password) return [200, { unlocked: !row.locked || !!row.open || !!opener(row) }];
			if (!can(me, 'x.backups')) return deny('x.backups');
			if (body.password.startsWith('wrong')) return [400, { error: 'This password does not open the export, or the export is damaged.' }];
			row.open = true;
			return [200, { unlocked: true }];
		}
		if (!can(me, 's.view')) return deny('s.view');
		if (b === 'overview') return [200, overview()];
		if (b === 'config' && c === 'check') return can(me, 's.config') ? [200, checkConfig(body.changes ?? {})] : deny('s.config');
		if (b === 'config' && c === 'file') {
			const parts = {};
			for (const s of config().sections.flatMap((x) => x.settings)) { const at = s.key.lastIndexOf('.'); (parts[s.key.slice(0, at)] ??= []).push(`${s.key.slice(at + 1)} = ${s.value}`); }
			return [200, { name: 'loaf-settings.ini', text: Object.entries(parts).map(([k, v]) => `[${k}]\n${v.join('\n')}\n`).join('\n') }];
		}
		if (b === 'config') return [200, config()];
		if (b === 'images' && c === 'leftovers') {
			if (!can(me, 's.view')) return deny('s.view');
			const images = [
				{ id: 'sha256:9f2c1e0a7b3d', created: '2026-12-18T21:40:00Z', size: 5100000000, unique: 3900000000, shared: 1200000000, origin: 'former loaf/ollama:latest' },
				{ id: 'sha256:41aa7c9e0d12', created: '2026-12-17T10:02:00Z', size: 610000000, unique: 0, shared: 610000000, origin: 'former loaf/open-webui:latest' },
				{ id: 'sha256:c07d55b1e9f3', created: '2026-12-16T08:15:00Z', size: 380000000, unique: 380000000, shared: 0, origin: 'build stage of loaf/luntu' }];
			const cache = [
				{ id: 'k1', type: 'regular', description: 'pip install --require-hashes -r /tmp/requirements-docling.txt', size: 2400000000, shared: false, in_use: false, last_used: '2026-12-19T11:00:00Z', reclaimable: true },
				{ id: 'k2', type: 'source.local', description: 'local source for context loaf', size: 12000000, shared: false, in_use: false, last_used: '2026-12-21T09:00:00Z', reclaimable: true },
				{ id: 'k3', type: 'regular', description: 'apt-get install ... (used by loaf/swift)', size: 900000000, shared: true, in_use: true, last_used: '2026-12-21T09:30:00Z', reclaimable: false }];
			return [200, { images, images_freed: images.reduce((n, i) => n + i.unique, 0), cache, cache_freed: cache.filter((c) => c.reclaimable).reduce((n, c) => n + c.size, 0) }];
		}
		if (b === 'images' && c === 'pins' && d === 'keep' && m === 'POST') {
			if (!can(me, 's.images')) return deny('s.images');
			const kept = pinGroups().filter((g) => g.state === 'offered');
			kept.forEach((g) => (g.state = 'kept'));
			audit('images.pins.keep', me.id, { pins: Object.fromEntries(kept.map((g) => [g.field, g.shipped])) });
			return [200, { pins: pinState(me) }];
		}
		if (b === 'images' && c === 'digest') {
			if (!can(me, 's.images')) return deny('s.images');
			return fx().online ? [200, { reference: `${trim(body.reference)}@sha256:${'cd34'.repeat(16)}` }] : [409, { error: 'loaf is offline: looking up a version needs the internet.' }];
		}
		if (b === 'images') return [200, images()];
		if (b === 'volumes') return [200, volumes()];
		if (b === 'backups' && c === 'locks') return can(me, 's.view') ? (backups(), [200, { locks: Object.fromEntries(sys().backups.filter((x) => x.locked).map((x) => [x.name, opener(x)])) }]) : deny('s.view');
		if (b === 'backups' && c === 'parts') return can(me, 's.view') ? [200, createParts()] : deny('s.view');
		if (b === 'backups' && c === 'inspect') {
			if (!can(me, 's.view')) return deny('s.view');
			const raw = url.searchParams.get('path') ?? '';
			const dir = '/srv/ferry/exports';
			if (!raw) return [400, { error: 'path is required.' }];
			if (!raw.startsWith(dir + '/')) return [403, { error: 'path must be inside the backup folder.' }];
			const name = raw.slice(dir.length + 1);
			const listing = backups().backups.find((x) => x.name === name);
			if (!listing) return [404, { error: `No such export or backup: ${raw}.` }];
			if (listing.error) return [409, { error: listing.error }];
			return [200, { ...listing, path: raw, kind: 'folder', modified: iso(), archive_mtime: iso() }];
		}
		if (b === 'backups') return can(me, 's.view') ? [200, backups()] : deny('s.view');
		return [404, { error: 'Not found.' }];
	}
	return { handle, actor, view, audit, reset, isDown, paused, restoreStatus };
}
