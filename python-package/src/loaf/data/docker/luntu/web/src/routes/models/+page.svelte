<script lang="ts">
	import { onMount, tick } from 'svelte';
	import { api, ACTIVE, type ExportCheck, type ExportOptions, type Models, type OllamaModel, type Project, type Run, type Checkpoint } from '../../lib/api';
	import { can, fail, Loader, mayOpen, reloadOnCommand } from '../../lib/app.svelte';
	import { deleteCheckpoint } from '../../lib/actions';
	import { confirmAction, errorText, runCommand } from '../../lib/command.svelte';
	import { system, type SystemExport, type SystemExports } from '../../lib/system';
	import { bytes, checkpointName, num, withOwner } from '../../lib/util';
	import Loading from '../../lib/Loading.svelte';
	import Owner from '../../lib/Owner.svelte';
	import Icon from '../../lib/Icon.svelte';
	import Info from '../../lib/Info.svelte';
	import { List } from '../../lib/list.svelte';
	import ListSearch from '../../lib/ListSearch.svelte';
	import Pager from '../../lib/Pager.svelte';
	import Rail from '../../lib/Rail.svelte';
	import RunList from '../../lib/RunList.svelte';
	import Section from '../../lib/Section.svelte';
	import { Sort } from '../../lib/sort.svelte';
	import SortHead from '../../lib/SortHead.svelte';
	import Modal from '../../lib/Modal.svelte';
	import Offer from '../../lib/Offer.svelte';

	let m = $state<Models | null>(null);
	let ollama = $state<OllamaModel[] | null>(null);
	let ollamaLoadError = $state<string | null>(null);
	let projects = $state<Project[]>([]);
	let allRuns = $state<Run[]>([]);
	let resourcesLoaded = $state(false);
	let sourceKind = $state<'training' | 'model'>('training');
	let selectedProject = $state('');
	let selectedCheckpoint = $state('');
	let exportModel = $state('');
	let exportName = $state('');
	let exportCheck = $state<ExportCheck | null>(null);
	let exportError = $state('');
	let checking = $state(false);
	let exporting = $state(false);
	let ollamaError = $state('');
	let renaming = $state<string | null>(null);
	let renamingModel = $state<string | null>(null);
	let renameModelValue = $state('');
	let renameValue = $state('');
	let busy = $state(false);
	let timer: ReturnType<typeof setTimeout> | undefined;
	let polling: ReturnType<typeof setInterval> | undefined;
	let lastInfoRun = '';
	let expandedProjects = $state<string[]>([]);
	let promoteProject = $state('');
	let promoteCheckpoint = $state('');
	let promoteName = $state('');
	let promoting = $state(false);
	let promoteError = $state('');
	let exportOptions = $state<ExportOptions | null>(null);
	let exportQuantization = $state('Q8_0');
	let exportTemplate = $state('');
	const fallbackQuantizations = ['Q8_0', 'Q6_K', 'Q5_K_M', 'Q4_K_M', 'F16'];
	const quantizations = $derived(exportOptions?.quantizations?.length ? exportOptions.quantizations : fallbackQuantizations);
	let exportsData = $state<SystemExports | null>(null);
	let exportsError = $state('');
	let keeping = $state<string | null>(null);
	let keepValue = $state('');
	let keepError = $state('');
	let measureTarget = $state<SystemExport | null>(null);
	let measureDataset = $state('');
	let measureType = $state('');
	let measureLimit = $state('');
	let measureBusy = $state(false);
	let measureError = $state('');
	const checkpointGroups = $derived.by(() => {
		const groups = new Map<string, { id: string; name: string; projectId: string | null; created: string; checkpoints: any[] }>();
		for (const cp of m?.checkpoints ?? []) {
			const run = allRuns.find((r) => String(r.id) === String(cp.run_id));
			const projectId = run?.project == null ? null : String(run.project);
			const key = projectId ?? `none ${cp.owner?.id ?? ''}`;
			const project = projects.find((p) => String(p.id) === projectId);
			if (!groups.has(key)) groups.set(key, { id: key, name: project?.name ?? 'No training', projectId, created: '', checkpoints: [] });
			const group = groups.get(key)!;
			group.checkpoints.push(cp);
			if ((run?.created ?? '') > group.created) group.created = run!.created!;
		}
		return [...groups.values()].map((g) => ({ ...g, checkpoints: g.checkpoints.slice().sort((a: any, b: any) => (a.step ?? 0) - (b.step ?? 0)) }))
			.sort((a, b) => Number(!a.projectId) - Number(!b.projectId) || b.created.localeCompare(a.created) || a.name.localeCompare(b.name));
	});
	const groupList = new List(() => checkpointGroups, (g) => `${g.name} ${g.checkpoints[0]?.owner?.name ?? ''}`, 5);
	const modelList = new List(() => m?.models ?? [], (x) => `${x.name} ${x.model_type ?? ''}`, 5);
	const chatSort = new Sort<'name' | 'size' | 'new'>('new', { size: -1, new: -1 });
	const chatList = new List(() => chatSort.rows(ollama ?? [], (x, key) => (key === 'new' ? x.modified_at : x[key]), (x) => x.name),
		(x) => `${x.name} ${x.family ?? ''} ${x.quantization_level ?? ''} ${exportFor(x.name)?.name ?? ''}`);
	const unservedList = new List(() => unservedExports, (e) => `${e.name} ${e.chat ?? ''}`);
	// Steps of one training repeat their numbers, so the job is named too.
	const checkpointLabel = (c: { path: string; run_id?: string | number; best?: boolean }) => `${checkpointName(c.path)}${c.run_id !== undefined ? ` of ${c.run_id}` : ''}${c.best ? ' (best)' : ''}`;
	/** Puts a source from the list above into the export form, and brings the form into view. */
	async function publish(source: { model: string } | { project: string; checkpoint: string }) {
		if ('model' in source) {
			sourceKind = 'model';
			exportModel = source.model;
		} else {
			sourceKind = 'training';
			selectedProject = source.project;
			selectedCheckpoint = source.checkpoint;
		}
		await tick();
		await changeSource();
		document.getElementById('publish-export')?.scrollIntoView({ block: 'start' });
		nameField?.focus({ preventScroll: true });
	}
	let nameField = $state<HTMLInputElement>();
	function toggleProject(id: string) {
		expandedProjects = expandedProjects.includes(id) ? expandedProjects.filter((x) => x !== id) : [...expandedProjects, id];
	}

	// Only the trainings that this account may change: its own ones first.
	const usableProjects = $derived(projects.filter((p) => !p.read_only));
	const training = (id: string) => projects.find((p) => String(p.id) === id);
	const readableModels = $derived((m?.models ?? []).filter((x) => x.readable !== false && x.export_name));
	const exportJobs = $derived(allRuns.filter((r) => r.type === 'export'));
	const promoteJobs = $derived(allRuns.filter((r) => r.type === 'promote'));
	const promoteTrainingCheckpoints = $derived.by(() => {
		if (!promoteProject) return [];
		const runIds = new Set(allRuns.filter((r) => String(r.project) === promoteProject).map((r) => String(r.id)));
		return (m?.checkpoints ?? []).filter((c) => runIds.has(String(c.run_id)))
			.slice().sort((a, b) => (a.step ?? 0) - (b.step ?? 0));
	});
	const promoteCheckpointInfo = $derived(promoteTrainingCheckpoints.find((c) => c.path === promoteCheckpoint) ?? null);
	const promoteRunId = $derived.by(() => {
		const cp = promoteCheckpointInfo;
		if (!cp?.run_id) return '';
		const run = allRuns.find((r) => String(r.id) === String(cp.run_id));
		return run ? String(run.id) : '';
	});
	const trainingCheckpoints = $derived.by(() => {
		if (sourceKind !== 'training' || !selectedProject) return [];
		const runIds = new Set(allRuns.filter((r) => String(r.project) === selectedProject).map((r) => String(r.id)));
		return (m?.checkpoints ?? []).filter((c) => runIds.has(String(c.run_id)))
			.slice().sort((a, b) => (a.step ?? 0) - (b.step ?? 0));
	});
	const selectedCheckpointInfo = $derived(trainingCheckpoints.find((c) => c.path === selectedCheckpoint) ?? null);
	const exportRunId = $derived.by(() => {
		const cp = selectedCheckpointInfo;
		if (!cp?.run_id) return '';
		const run = allRuns.find((r) => String(r.id) === String(cp.run_id));
		return run ? String(run.id) : '';
	});
	const blocked = $derived(!!exportCheck && exportCheck.exists && !exportCheck.replaceable);
	const missingSource = $derived(sourceKind === 'training' ? (!exportRunId || !selectedCheckpoint) : !exportModel);
	const tagOf = (name: string) => {
		const at = name.indexOf(':');
		return at >= 0 ? name.slice(at + 1) : 'latest';
	};
	const keepHint = (name: string) => {
		const tag = tagOf(name);
		return tag.toLowerCase() === 'latest' ? 'not "latest"' : `not "latest" or ${tag}`;
	};
	const keepValid = $derived.by(() => {
		const v = keepValue.trim();
		if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(v) || v.toLowerCase() === 'latest') return false;
		return !keeping || v.toLowerCase() !== tagOf(keeping).toLowerCase();
	});
	const measureLimitValid = $derived.by(() => {
		const v = measureLimit.trim();
		return v === '' || /^[1-9]\d*$/.test(v);
	});
	const measureReady = $derived(!!measureTarget && !!measureDataset && measureLimitValid && !measureBusy);

	const exportFor = (chat: string) => {
		const matches = (exportsData?.exports ?? []).filter((x) => x.chat === chat);
		return matches.find((x) => x.served) ?? matches.at(-1) ?? null;
	};
	const unservedExports = $derived.by(() => {
		if (!exportsData || ollama === null || ollamaLoadError) return [];
		const served = new Set(ollama.map((x) => x.name));
		return exportsData.exports.filter((x) => !x.chat || !served.has(x.chat));
	});

	const loader = new Loader(loadModels, () => m !== null);
	async function loadModels() {
		m = await api.models();
		const readable = (m.models ?? []).filter((x) => x.readable !== false && x.export_name);
		if (exportModel && !(m.models ?? []).some((x) => x.path === exportModel)) exportModel = '';
		if (!exportModel && readable.length) exportModel = readable[0].path;
	}
	async function loadExportOptions() {
		try {
			const o = await api.exportOptions();
			exportOptions = o;
			if (o.quantizations.length && !o.quantizations.includes(exportQuantization)) exportQuantization = o.default;
		} catch { /* the default Q8_0 stays available */ }
	}
	async function loadExports() {
		try {
			exportsData = await system.exports();
			exportsError = '';
		} catch (e) {
			if (!exportsData) exportsData = { exports: [], datasets: [], measure_types: [] };
			exportsError = e instanceof Error ? e.message : String(e);
		}
	}
	// A research model is deleted by loaf's typed command, as on System → Models; the lists follow when it has ended.
	reloadOnCommand(() => {
		if (m === null) return;
		loadModels().catch(fail);
		loadOllama();
		loadExports();
	});
	async function removeResearchModel(x: { path: string; name: string }) {
		try {
			const row = (await system.models()).research.find((r) => (r.path ?? `/models/${r.name}`) === x.path);
			if (!row) throw new Error(`loaf does not list the research model ${x.name}.`);
			await runCommand({ type: 'model.delete', kind: 'research', name: row.name });
		} catch (e) {
			fail(e);
		}
	}
	async function loadOllama() {
		try {
			const answer = await api.ollamaModels();
			ollama = answer.models ?? [];
			ollamaLoadError = answer.error ?? null;
		} catch (e) {
			ollama = [];
			ollamaLoadError = e instanceof Error ? e.message : String(e);
		}
	}
	async function loadRuns() {
		const before = exportJobs.map((r) => `${r.id}:${r.status}`).join(',');
		const hadPromoted = new Set(allRuns.filter((r) => r.type === 'promote' && r.status === 'succeeded').map((r) => String(r.id)));
		allRuns = await api.runs();
		const jobs = exportJobs;
		if (before !== jobs.map((r) => `${r.id}:${r.status}`).join(',') && jobs.some((r) => r.status === 'succeeded')) {
			api.models().then((x) => (m = x)).catch(() => {});
			loadOllama();
			loadExports();
		}
		if (allRuns.some((r) => r.type === 'promote' && r.status === 'succeeded' && !hadPromoted.has(String(r.id)))) {
			api.models().then((x) => (m = x)).catch(() => {});
		}
	}
	$effect(() => {
		if (!resourcesLoaded || !usableProjects.length) return;
		if (!selectedProject || !usableProjects.some((p) => String(p.id) === selectedProject)) {
			selectedProject = String((usableProjects.find((p) => allRuns.some((r) => String(r.project) === String(p.id))) ?? usableProjects[0]).id);
		}
	});
	$effect(() => {
		if (!resourcesLoaded || !usableProjects.length) return;
		if (!promoteProject || !usableProjects.some((p) => String(p.id) === promoteProject)) {
			promoteProject = String((usableProjects.find((p) => allRuns.some((r) => String(r.project) === String(p.id))) ?? usableProjects[0]).id);
		}
	});
	$effect(() => {
		const paths = promoteTrainingCheckpoints.map((c) => c.path);
		if (!paths.includes(promoteCheckpoint)) promoteCheckpoint = paths.at(-1) ?? '';
	});
	$effect(() => {
		if (sourceKind !== 'training') return;
		const paths = trainingCheckpoints.map((c) => c.path);
		if (!paths.includes(selectedCheckpoint)) selectedCheckpoint = paths.at(-1) ?? '';
	});
	$effect(() => {
		if (sourceKind !== 'training') return;
		const rid = exportRunId;
		if (!rid || rid === lastInfoRun) return;
		lastInfoRun = rid;
		exportCheck = null;
		api.exportInfo(rid).then((info) => {
			if (sourceKind === 'training' && exportRunId === rid) {
				exportName = info.name;
				checkExport();
			}
		}).catch((e) => {
			exportError = e instanceof Error ? e.message : String(e);
		});
	});
	async function changeSource() {
		exportCheck = null;
		exportError = '';
		if (sourceKind === 'model') {
			exportTemplate = '';
			const picked = readableModels.find((x) => x.path === exportModel) ?? readableModels[0];
			if (picked) exportModel = picked.path;
			exportName = picked?.export_name ?? picked?.name ?? '';
			checkExport();
		} else {
			lastInfoRun = '';
			if (exportRunId) {
				api.exportInfo(exportRunId).then((info) => {
					lastInfoRun = exportRunId;
					exportName = info.name;
					checkExport();
				}).catch((e) => { exportError = e instanceof Error ? e.message : String(e); });
			}
		}
	}
	function changeModel() {
		const picked = readableModels.find((x) => x.path === exportModel);
		exportName = picked?.export_name ?? picked?.name ?? '';
		exportCheck = null;
		exportError = '';
		checkExport();
	}
	async function checkExport() {
		clearTimeout(timer);
		exportError = '';
		if (!exportName.trim() || missingSource) {
			exportCheck = null;
			return;
		}
		checking = true;
		try {
			exportCheck = sourceKind === 'training'
				? await api.exportCheck(exportRunId, exportName.trim())
				: await api.modelExportCheck(exportModel, exportName.trim());
		} catch (e) {
			exportCheck = null;
			exportError = e instanceof Error ? e.message : String(e);
		} finally {
			checking = false;
		}
	}
	function scheduleCheck() {
		clearTimeout(timer);
		timer = setTimeout(() => checkExport(), 300);
	}
	async function startExport() {
		exporting = true;
		exportError = '';
		// A research model is converted directly; only a training checkpoint takes the MS-SWIFT template.
		const options = sourceKind === 'training'
			? { quantization: exportQuantization, template: exportTemplate }
			: { quantization: exportQuantization };
		try {
			if (sourceKind === 'training') await api.startExport(exportRunId, exportName.trim(), selectedCheckpoint, options);
			else await api.startModelExport(exportModel, exportName.trim(), options);
			await Promise.all([loadRuns(), loadModels(), loadExports()]);
			exportCheck = null;
		} catch (e) {
			exportError = e instanceof Error ? e.message : String(e);
		} finally {
			exporting = false;
		}
	}
	function checkLine() {
		if (exportError) return exportError;
		if (checking) return 'Checking the name...';
		if (!exportCheck) return '';
		if (exportCheck.reason === 'new') return 'New model name.';
		if (exportCheck.reason === 'replace') return 'Replaces the model created by the last export of this name.';
		if (exportCheck.reason === 'kept') return 'This is a kept version and is never replaced. Choose another name.';
		if (exportCheck.reason === 'account') return 'This model belongs to another research account and is not replaced. Choose another name.';
		return 'Ollama already has this model from another source. Choose another name.';
	}
	function beginModelRename(x: { path: string; name: string }) {
		renamingModel = x.path;
		renameModelValue = x.name;
		keeping = null;
		ollamaError = '';
	}
	async function saveModelRename(x: { path: string; name: string }) {
		const name = renameModelValue.trim();
		if (busy || !name || name === x.name) { renamingModel = null; return; }
		busy = true;
		ollamaError = '';
		try {
			const updated = await api.renameResearchModel(x.path, name);
			renamingModel = null;
			if (exportModel === x.path) exportModel = updated.path;
			await loadModels();
			await checkExport();
		} catch (e) {
			ollamaError = e instanceof Error ? e.message : String(e);
		} finally {
			busy = false;
		}
	}
	async function removeModel(name: string) {
		const ok = await confirmAction({
			title: `Delete ${name}?`, text: 'The model leaves Ollama and Open WebUI. Chats that used it need another model. The checkpoint it came from stays.',
			verb: 'Delete', danger: true, run: () => api.deleteOllamaModel(name)
		});
		if (!ok) return;
		ollamaError = '';
		await Promise.all([loader.run(), loadOllama(), loadExports()]);
		await checkExport();
	}
	function beginRename(name: string) {
		renaming = name;
		renameValue = name;
		keeping = null;
		ollamaError = '';
	}
	async function saveRename(name: string) {
		if (!renameValue.trim() || renameValue.trim() === name) {
			renaming = null;
			return;
		}
		busy = true;
		ollamaError = '';
		try {
			await api.renameOllamaModel(name, renameValue.trim());
			renaming = null;
			await Promise.all([loadModels(), loadOllama(), loadExports()]);
			await checkExport();
		} catch (e) {
			ollamaError = e instanceof Error ? e.message : String(e);
		} finally {
			busy = false;
		}
	}
	function beginKeep(name: string) {
		keeping = name;
		keepValue = '';
		keepError = '';
		renaming = null;
		ollamaError = '';
	}
	function cancelKeep() {
		keeping = null;
		keepValue = '';
		keepError = '';
	}
	async function saveKeep(name: string) {
		if (busy || keeping !== name || !keepValid) return;
		const version = keepValue.trim();
		busy = true;
		keepError = '';
		try {
			if (await runCommand({ type: 'model.keep', name, version }, (e) => (keepError = errorText(e)))) cancelKeep();
		} catch (e) {
			keepError = errorText(e);
		} finally {
			busy = false;
		}
	}
	function openMeasure(ex: SystemExport) {
		measureTarget = ex;
		measureDataset = '';
		measureType = '';
		measureLimit = '';
		measureError = '';
		measureBusy = false;
	}
	function closeMeasure() {
		measureTarget = null;
		measureDataset = '';
		measureType = '';
		measureLimit = '';
		measureError = '';
		measureBusy = false;
	}
	async function submitMeasure() {
		const target = measureTarget;
		if (!target || !measureDataset || !measureLimitValid || measureBusy) return;
		const limit = measureLimit.trim();
		const body = {
			type: 'model.measure',
			export: target.name,
			dataset: measureDataset,
			...(measureType ? { dataset_type: measureType } : {}),
			...(limit ? { limit: Number(limit) } : {})
		};
		measureBusy = true;
		measureError = '';
		try {
			if (await runCommand(body, (e) => (measureError = errorText(e)))) closeMeasure();
		} catch (e) {
			measureError = errorText(e);
		} finally {
			measureBusy = false;
		}
	}

	async function removeCheckpoint(c: Checkpoint) {
		const path = c.path;
		if (!(await deleteCheckpoint(path, c))) return;
		if (selectedCheckpoint === path) selectedCheckpoint = '';
		if (promoteCheckpoint === path) promoteCheckpoint = '';
		await Promise.all([loader.run(), loadRuns().catch(fail)]);
	}
	async function createResearchModel() {
		const name = promoteName.trim().toLowerCase();
		promoteError = '';
		if (!promoteRunId || !promoteCheckpoint || !name) {
			promoteError = 'Choose a training, a checkpoint and a name.';
			return;
		}
		promoting = true;
		try {
			await api.promoteModel({ run_id: promoteRunId, checkpoint: promoteCheckpoint, name });
			promoteName = '';
			await Promise.all([loadModels(), loadRuns()]);
		} catch (e) {
			promoteError = e instanceof Error ? e.message : String(e);
		} finally {
			promoting = false;
		}
	}

	onMount(() => {
		void loader.run();
		loadOllama();
		loadExports();
		loadExportOptions();
		(async () => {
			try {
				const [p, r] = await Promise.all([api.projects(), api.runs()]);
				projects = [...p.filter((x) => !x.owner), ...p.filter((x) => x.owner)];
				allRuns = r;
				resourcesLoaded = true;
			} catch { /* the export form still works from a research model */ }
		})();
		polling = setInterval(() => {
			if (exportJobs.some((r) => ACTIVE.includes(r.status)) || promoteJobs.some((r) => ACTIVE.includes(r.status))) loadRuns().catch(() => {});
		}, 2000);
		return () => {
			clearInterval(polling);
			clearTimeout(timer);
		};
	});
</script>

<div class="page">
	<div>
		<div class="row"><h1>Publish to Chat</h1><Info topic="page.publish" /></div>
		<p class="muted">Export a training checkpoint or a research model to Ollama, so that it can be chosen in Open WebUI. {#if mayOpen('models')}Every model of the deployment is under <a href="#/system/models">Models</a>.{/if}</p>
	</div>
	{#if m === null}
		<Loading {loader} />
	{:else}
		<Rail label="Steps" parts={[
			{ id: 'publish-sources', text: 'Choose a source', count: m.models.length + m.checkpoints.length },
			...(can('r.publish') ? [{ id: 'publish-export', text: 'Export it' }] : []),
			{ id: 'publish-chat', text: 'Chat models', count: ollama?.length }
		]} />

		<Section title="Choose a source" step={1} id="publish-sources" topic="publish.sources" testid="publish-sources"
			note={can('r.publish') ? 'Publish puts a model or a checkpoint into the export form below.' : ''}>
		<Section title="Research models" count={m.models.length} topic="publish.research" fold="publish-research" testid="publish-research">
		{#if m.models.length}
			<ListSearch list={modelList} noun="research models" testid="research-search" />
			<div class="card flush" data-testid="research-models">
				<table class="mid">
					<thead><tr><th>Name</th><th>Type</th><th>Size</th><th>Path</th><th></th></tr></thead>
					<tbody>
						{#each modelList.shown as x (x.path)}
							<tr>
								<td>
									{#if renamingModel === x.path}
										<input bind:value={renameModelValue} aria-label="New research model name" data-testid="research-rename-input" disabled={busy}
											onkeydown={(e) => { if (e.key === 'Enter') { e.preventDefault(); void saveModelRename(x); } if (e.key === 'Escape') renamingModel = null; }} />
									{:else}
										{x.name}{#if !x.readable} <span class="pill failed" title={x.error ?? ''}>unreadable</span>{/if}
									{/if}
								</td>
								<td>{x.model_type ?? ''}</td><td class="nowrap">{bytes(x.size_bytes)}</td><td class="mono">{x.path}</td>
								<td><div class="btns">
									{#if renamingModel === x.path}
										<button class="btn icon-btn" aria-label="Save model name" data-testid="research-rename-save" disabled={busy} onclick={() => saveModelRename(x)}><Icon name="check" /></button>
										<button class="btn ghost icon-btn" aria-label="Cancel rename" onclick={() => (renamingModel = null)}><Icon name="close" /></button>
									{:else}
										{#if x.readable !== false && x.export_name && can('r.publish')}<button class="btn" data-testid="research-publish" onclick={() => publish({ model: x.path })}>Publish</button>{/if}
										{#if can('m.edit')}
										<button class="btn ghost icon-btn" title="Rename research model" aria-label="Rename {x.name}" data-testid="research-rename" disabled={busy} onclick={() => beginModelRename(x)}><Icon name="pencil" /></button>
										<button class="btn ghost icon-btn danger" title="Delete research model" aria-label="Delete {x.name}" data-testid="research-delete" disabled={busy} onclick={() => removeResearchModel(x)}><Icon name="trash" /></button>
										{/if}
									{/if}
								</div></td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
			<Pager list={modelList} noun="research models" testid="research-pages" />
		{:else}
			<p class="muted">No research model yet. {#if mayOpen('models')}Download one under <a href="#/system/models">Models</a>, or import{:else}Import{/if} one with <span class="mono">loaf model</span> on the host.</p>
		{/if}
		</Section>

		<Section title="Checkpoints by training" count={m.checkpoints.length} topic="publish.checkpoints" fold="publish-checkpoints" testid="publish-checkpoints">
		{#if checkpointGroups.length}
			<ListSearch list={groupList} noun="trainings" testid="checkpoint-group-search" />
			<div class="stack" data-testid="model-checkpoints">
				{#each groupList.shown as group (group.id)}
					{@const open = expandedProjects.includes(group.id)}
					<div class="card checkpoint-group" class:open>
						<div class="row">
							<button class="btn ghost icon-btn" aria-label="{open ? 'Fold' : 'Show'} the checkpoints of {group.name}" aria-expanded={open}
								data-testid="checkpoint-group-toggle" onclick={() => toggleProject(group.id)}><span class="arrow" class:open><Icon name="chevron" /></span></button>
							{#if group.projectId}
								<a href="#/trainings/{group.projectId}" data-testid="checkpoint-group-link">{group.name}</a>
							{:else}
								<strong>{group.name}</strong>
							{/if}
							<Owner item={group.checkpoints[0]} />
							<span class="muted small">{group.checkpoints.length} checkpoint{group.checkpoints.length === 1 ? '' : 's'}</span>
						</div>
						{#if open}
							<div style="padding:0;overflow-x:auto">
								<table data-testid="checkpoint-group-table">
									<thead><tr><th>Checkpoint</th><th>Step</th><th>Train loss</th><th>Run</th><th></th></tr></thead>
									<tbody>
										{#each group.checkpoints as c (c.path)}
											<tr><td class="mono checkpoint-path" title={c.path}>{checkpointName(c.path)}{#if c.best} <span class="pill succeeded">best</span>{/if}</td><td>{c.step ?? ''}</td><td>{num(c.train_loss)}</td><td>{#if c.run_id !== undefined}<a href="#/jobs/{c.run_id}">Job</a>{/if}</td>
												<td><div class="btns">{#if group.projectId && !c.read_only && can('r.publish')}<button class="btn" data-testid="checkpoint-publish" onclick={() => publish({ project: group.projectId!, checkpoint: c.path })}>Publish</button>{/if}
												{#if !c.read_only && can('r.run')}<button class="btn ghost icon-btn danger" title="Delete checkpoint" aria-label="Delete checkpoint {c.path}" data-testid="checkpoint-delete" onclick={() => removeCheckpoint(c)}><Icon name="trash" /></button>{/if}</div></td></tr>
										{/each}
									</tbody>
								</table>
							</div>
						{/if}
					</div>
				{/each}
			</div>
			<Pager list={groupList} noun="trainings" testid="checkpoint-group-pages" />
		{:else}
			<p class="muted">Checkpoints appear when a training run saves them.</p>
		{/if}
		</Section>

		{#if can('r.run') || promoteJobs.length}
		<Section title="Create a research model from a checkpoint" topic="publish.promote" fold="publish-promote" folded testid="publish-promote">
		{#if can('r.run')}
		<div class="card" data-testid="promote-model-form">
			<div class="row wrap">
				<label class="field">
					<span>Training</span>
					<select bind:value={promoteProject} data-testid="promote-training">
						{#if !usableProjects.length}<option value="">No training</option>{/if}
						{#each usableProjects as p (p.id)}<option value={String(p.id)}>{withOwner(p)}</option>{/each}
					</select>
				</label>
				<label class="field">
					<span>Checkpoint</span>
					<select bind:value={promoteCheckpoint} data-testid="promote-checkpoint">
						{#if !promoteTrainingCheckpoints.length}<option value="">No checkpoint yet</option>{/if}
						{#each promoteTrainingCheckpoints as c (c.path)}
							<option value={c.path} title={c.path}>{checkpointLabel(c)}</option>
						{/each}
					</select>
				</label>
				<label class="field">
					<span>Research model name</span>
					<input bind:value={promoteName} placeholder="new-model" autocomplete="off" spellcheck="false" data-testid="promote-name"
						onkeydown={(e) => { if (e.key === 'Enter') { e.preventDefault(); void createResearchModel(); } }} />
				</label>
				<button class="btn" data-testid="promote-start" disabled={promoting || !promoteRunId || !promoteCheckpoint || !promoteName.trim()}
					onclick={createResearchModel}>{promoting ? 'Creating...' : 'Create model'}</button>
			</div>
			<div class="small muted">Merges a LoRA checkpoint into its base model or copies a full-parameter checkpoint to /models/&lt;name&gt;. The new model appears under Research models (Luntu) and can be used as a training base or exported.</div>
			<Owner item={training(promoteProject)} acting="the job belongs to that account." />
			{#if promoteError}<div class="small error" role="alert" data-testid="promote-error">{promoteError}</div>{/if}
		</div>
		{/if}
		<RunList runs={promoteJobs} testid="promote-jobs" onchanged={() => { loadRuns().catch(fail); loadModels().catch(() => {}); }} />
		</Section>
		{/if}
		</Section>

		{#if can('r.publish') || exportJobs.length}
		<Section title="Export to Open WebUI" step={2} id="publish-export" topic="publish.export" testid="publish-export">
		{#if can('r.publish')}
		<div class="card" data-testid="model-export-form">
			<div class="row wrap">
				<label class="field">
					<span>Source</span>
					<select bind:value={sourceKind} onchange={changeSource} data-testid="model-export-source">
						<option value="training">Training checkpoint</option>
						<option value="model">Research model</option>
					</select>
				</label>
				{#if sourceKind === 'training'}
					<label class="field">
						<span>Training</span>
						<select bind:value={selectedProject} onchange={() => { selectedCheckpoint = ''; exportCheck = null; }} data-testid="model-export-training">
							{#if !usableProjects.length}<option value="">No training</option>{/if}
							{#each usableProjects as p (p.id)}<option value={String(p.id)}>{withOwner(p)}</option>{/each}
						</select>
					</label>
					<label class="field">
						<span>Checkpoint</span>
						<select bind:value={selectedCheckpoint} onchange={scheduleCheck} data-testid="model-export-checkpoint">
							{#if !trainingCheckpoints.length}<option value="">No checkpoint yet</option>{/if}
							{#each trainingCheckpoints as c (c.path)}
								<option value={c.path} title={c.path}>{checkpointLabel(c)}</option>
							{/each}
						</select>
					</label>
				{:else}
					<label class="field">
						<span>Research model</span>
						<select bind:value={exportModel} onchange={changeModel} data-testid="model-export-model">
							{#each readableModels as x (x.path)}
								<option value={x.path}>{x.name}</option>
							{/each}
						</select>
					</label>
				{/if}
				<div class="fld" data-help="export.name"><label class="field">
					<span>Ollama model name</span>
					<input bind:this={nameField} bind:value={exportName} oninput={scheduleCheck} placeholder="model:latest" data-testid="model-export-name" />
				</label><Info corner topic="export.name" /></div>
				<div class="fld quant" data-help="export.quantization"><label class="field">
					<span>Quantization</span>
					<select bind:value={exportQuantization} data-testid="model-export-quantization">
						{#each quantizations as quantization}<option value={quantization}>{quantization}</option>{/each}
					</select>
				</label><Info corner topic="export.quantization" /></div>
				{#if sourceKind === 'training'}
					<div class="fld template" data-help="export.template"><label class="field">
						<span>Template (optional)</span>
						<input bind:value={exportTemplate} data-testid="model-export-template" placeholder="MS-SWIFT template (default from checkpoint)" autocomplete="off" spellcheck="false" />
					</label><Info corner topic="export.template" /></div>
				{/if}
				<button class="btn primary" data-testid="model-export-start"
					disabled={checking || exporting || missingSource || !exportName.trim() || blocked}
					onclick={startExport}>{exporting ? 'Exporting...' : exportCheck?.reason === 'replace' ? 'Replace and export' : 'Export'}</button>
			</div>
			{#if sourceKind === 'training'}<Owner item={training(selectedProject)} acting="the export belongs to that account." />{/if}
			{#if checkLine()}
				<div class="small {blocked || exportError ? 'error' : 'muted'}" data-testid="model-export-check"
					data-reason={exportError ? 'error' : exportCheck?.reason ?? ''}>{checkLine()}</div>
				<Offer text={exportError} onchanged={() => (exportError = '')} />
			{/if}
		</div>
		{/if}
		<RunList runs={exportJobs} noun="exports" testid="model-export-jobs" onchanged={() => { loadRuns().catch(fail); loadOllama(); }} />
		</Section>
		{/if}

		<Section title="Chat models (Open WebUI)" step={can('r.publish') || exportJobs.length ? 3 : 2} id="publish-chat" count={ollama?.length} topic="publish.chat" testid="publish-chat">
		{#if exportsData === null && !exportsError}
			<div class="small muted" data-testid="exports-loading">Loading exports...</div>
		{:else if exportsError}
			<div class="small error" role="alert" data-testid="exports-error">Exports unavailable: {exportsError}</div>
			<Offer text={exportsError} onchanged={() => { exportsError = ''; loadExports(); }} />
		{:else if exportsData && !exportsData.exports.length}
			<div class="small muted" data-testid="exports-empty">No exports yet.</div>
		{/if}
		{#if ollama === null}
			<div class="card" data-testid="ollama-skeleton" style="padding:0;overflow-x:auto">
				<table aria-busy="true" aria-label="Loading Ollama models">
					<thead><tr><th>Name</th><th>Size</th><th>Changed</th><th>Details</th><th></th></tr></thead>
					<tbody>
						{#each Array(4) as _, i (i)}
							<tr class="placeholder-row">
								<td><span class="skeleton" style="width:{120 + i * 18}px"></span></td>
								<td><span class="skeleton" style="width:56px"></span></td>
								<td><span class="skeleton" style="width:48px"></span></td>
								<td><span class="skeleton" style="width:76px"></span></td>
								<td></td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
		{:else if ollamaLoadError}
			<p class="muted">Ollama models unavailable: {ollamaLoadError}</p>
			<Offer text={ollamaLoadError} onchanged={() => { ollamaError = ''; loadModels().catch(fail); loadOllama(); }} />
		{:else if ollama.length}
			{#if ollamaError}<div class="error small" role="alert">{ollamaError}</div><Offer text={ollamaError} onchanged={() => { ollamaError = ''; loadModels().catch(fail); loadOllama(); }} />{/if}
			<ListSearch list={chatList} noun="chat models" testid="ollama-search" />
			<div class="card flush" data-testid="ollama-models">
				<table class="ollama-table mid">
					<thead><tr><SortHead sort={chatSort} key="name" label="Name" /><SortHead sort={chatSort} key="size" label="Size" /><SortHead sort={chatSort} key="new" label="Changed" /><th>Details</th><th></th></tr></thead>
					<tbody>
						{#each chatList.shown as x (x.name)}
							{@const ex = exportFor(x.name)}
							<tr>
								<td>
									{#if keeping === x.name}
										<input bind:value={keepValue} aria-label="Version for {x.name}" placeholder="v1" data-testid="ollama-keep-input" disabled={busy}
											onkeydown={(e) => { if (e.key === 'Enter') { e.preventDefault(); void saveKeep(x.name); } if (e.key === 'Escape') cancelKeep(); }} />
										<div class="small muted">Save as {x.name.split(':')[0]}:{keepValue.trim() || 'version'} · {keepHint(x.name)}</div>
										{#if keepError}<div class="small error" role="alert" data-testid="ollama-keep-error">{keepError}</div>{/if}
									{:else if renaming === x.name}
										<input bind:value={renameValue} aria-label="New Ollama model name" data-testid="ollama-rename-input"
											onkeydown={(e) => { if (e.key === 'Enter') { e.preventDefault(); void saveRename(x.name); } if (e.key === 'Escape') renaming = null; }} />
									{:else}
										{x.name}
										{#if ex}
											<div class="small muted export-facts" data-testid="ollama-export-info">
												export {ex.name}{#if ex.quantization}{' '}· {ex.quantization}{/if}{#if ex.kept}{' '}· kept{/if}{#if !ex.served}{' '}· not served{/if}
											</div>
											{#if ex.measurement}
												<div class="small muted" data-testid="ollama-measurement">
													measured {Number(ex.measurement.score).toFixed(4)} on {ex.measurement.dataset.name} ({ex.measurement.samples} samples)
													{#each ['exact_match', 'abstention', 'false_abstention'].filter((name) => ex.measurement?.scores?.[name] !== undefined) as name (name)}{' '}· {name.replace('_', ' ')} {Number(ex.measurement.scores?.[name]).toFixed(2)}{/each}
												</div>
												{#if ex.measurement.overlap?.found}<div class="small warn" data-testid="ollama-overlap">{ex.measurement.overlap.found} of {ex.measurement.overlap.samples} questions also occur in the training data. Leave them out for a fair score.</div>{/if}
											{/if}
										{/if}
									{/if}
								</td>
								<td class="nowrap">{x.size != null ? bytes(x.size) : ''}</td>
								<td class="nowrap">{x.modified_at ? new Date(x.modified_at).toLocaleDateString() : ''}</td>
								<td class="small" title={x.digest ? `Digest ${x.digest}` : ''}>{[x.family, x.parameter_size, x.quantization_level].filter(Boolean).join(' · ')}
									<div class="mono muted">{x.digest ? x.digest.slice(0, 12) : ''}</div></td>
								<td><div class="btns">
									{#if keeping === x.name}
										<button class="btn icon-btn" aria-label="Save version" disabled={busy || !keepValid} data-testid="ollama-keep-save" onclick={() => saveKeep(x.name)}><Icon name="check" /></button>
										<button class="btn ghost icon-btn" aria-label="Cancel keep" data-testid="ollama-keep-cancel" onclick={cancelKeep}><Icon name="close" /></button>
									{:else if renaming === x.name}
										<button class="btn icon-btn" aria-label="Save name" disabled={busy} data-testid="ollama-rename-save" onclick={() => saveRename(x.name)}><Icon name="check" /></button>
										<button class="btn ghost icon-btn" aria-label="Cancel rename" onclick={() => (renaming = null)}><Icon name="close" /></button>
									{:else}
										{#if ex && can('r.publish')}
											<button class="btn" data-testid="ollama-keep" disabled={busy || !ex.served}
												title={ex.served ? 'Keep a fixed version of this exported model' : 'The export is not served by Ollama'} onclick={() => beginKeep(x.name)}>Keep version</button>
											<button class="btn" data-testid="ollama-measure" disabled={busy || !ex.served}
												title={ex.served ? 'Measure this export on a dataset' : 'The export is not served by Ollama'} onclick={() => openMeasure(ex)}>Measure</button>
										{/if}
										{#if can('m.edit')}
											<button class="btn ghost icon-btn" title="Rename model" aria-label="Rename {x.name}" disabled={busy} data-testid="ollama-rename" onclick={() => beginRename(x.name)}><Icon name="pencil" /></button>
											<button class="btn ghost icon-btn danger" title="Delete model" aria-label="Delete {x.name}" disabled={busy} data-testid="ollama-delete" onclick={() => removeModel(x.name)}><Icon name="trash" /></button>
										{/if}
									{/if}
								</div></td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
			<Pager list={chatList} noun="chat models" testid="ollama-pages" />
		{:else}
			<p class="muted">No chat models are available in Ollama.</p>
		{/if}

		{#if unservedExports.length}
			<Section title="Exports not served" count={unservedExports.length} topic="publish.unserved" fold="publish-unserved" folded={unservedExports.length > 5} testid="unserved-exports"
				note="These exports are not served in Ollama, so they cannot be measured or kept as a version yet.">
				<ListSearch list={unservedList} noun="exports" />
				<ul class="unserved-list">
					{#each unservedList.shown as e (e.name)}
						<li data-testid="unserved-export">
							<span class="mono">{e.name}</span>
							<span class="small muted">
								{e.chat ?? 'not imported'}{#if e.quantization}{' '}· {e.quantization}{/if}{#if e.kept}{' '}· kept{/if}{#if e.measurement}{' '}· measured {Number(e.measurement.score).toFixed(4)} on {e.measurement.dataset.name} ({e.measurement.samples} samples){/if}
							</span>
						</li>
					{/each}
				</ul>
				<Pager list={unservedList} noun="exports" />
			</Section>
		{/if}
		</Section>

		{#if measureTarget}
			<Modal label="Measure {measureTarget.name}" onclose={closeMeasure}>
				<div class="measure" data-testid="measure-dialog">
					<div class="row"><h2 class="grow">Measure {measureTarget.name}</h2>
						<button class="btn ghost icon-btn" title="Close" aria-label="Close" data-testid="measure-close" onclick={closeMeasure}><Icon name="close" /></button>
					</div>
					<p class="small muted">Runs the evaluation worker through the serving model {measureTarget.chat ?? measureTarget.name} and stores the latest measurement with the export.</p>
					<label class="field"><span>Dataset</span>
						<select bind:value={measureDataset} data-testid="measure-dataset" disabled={measureBusy}>
							<option value="" disabled>Choose a dataset</option>
							{#each exportsData?.datasets ?? [] as d}<option value={d}>{d}</option>{/each}
						</select>
					</label>
					{#if !(exportsData?.datasets?.length)}<div class="small muted" data-testid="measure-empty">No measurement dataset is available in research/datasets/.</div>{/if}
					<label class="field"><span>Type (optional)</span>
						<select bind:value={measureType} data-testid="measure-type" disabled={measureBusy}>
							<option value="">Auto</option>
							{#each exportsData?.measure_types ?? [] as t}<option value={t}>{t}</option>{/each}
						</select>
					</label>
					<label class="field"><span>Limit (optional)</span>
						<input type="number" min="1" step="1" value={measureLimit} oninput={(e) => (measureLimit = e.currentTarget.value)}
							placeholder="All samples" data-testid="measure-limit" disabled={measureBusy} />
					</label>
					{#if !measureLimitValid}<div class="small error" role="alert" data-testid="measure-limit-error">Enter a positive whole number of samples.</div>{/if}
					{#if measureError}<div class="error small" role="alert" data-testid="measure-error">{measureError}</div><Offer text={measureError} onchanged={() => (measureError = '')} />{/if}
					<div class="row end">
						<button class="btn" data-testid="measure-cancel" disabled={measureBusy} onclick={closeMeasure}>Cancel</button>
						<button class="btn primary" data-testid="measure-submit" disabled={!measureReady} onclick={submitMeasure}>{measureBusy ? 'Starting...' : 'Measure'}</button>
					</div>
				</div>
			</Modal>
		{/if}
	{/if}
</div>

<style>
	p { margin: 0; }
	.field, .fld { flex: 1 1 200px; }
	.quant { flex: 0 1 130px; min-width: 120px; }
	.template { flex: 0 1 190px; min-width: 150px; }
	.export-facts { overflow-wrap: anywhere; }
	.ollama-table td:last-child { padding: 6px 6px 6px 4px; }
	.ollama-table .btns { gap: 4px; }
	.ollama-table .btns .btn { padding: 5px 8px; }
	.unserved-list { list-style: none; margin: 0; padding: 0; display: grid; gap: 6px; }
	.unserved-list li { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 10px; }
	.measure { display: grid; gap: 12px; padding: 18px 20px 20px; }
	.measure h2, .measure p { margin: 0; }
	.arrow { display: flex; transition: transform .15s; }
	.arrow.open { transform: rotate(90deg); }
	.stack { display: grid; grid-template-columns: minmax(0, 1fr); gap: 6px; }
	.checkpoint-group { display: grid; gap: 8px; padding: 6px 12px; }
	.checkpoint-path { white-space: nowrap; }
	.skeleton { display: inline-block; height: 14px; border-radius: 7px; background: linear-gradient(90deg, var(--bg-sunk) 25%, var(--bg-hover) 50%, var(--bg-sunk) 75%); background-size: 200% 100%; animation: shimmer 1.20s linear infinite; }
	@keyframes shimmer { from { background-position: 200% 0; } to { background-position: -200% 0; } }
</style>
