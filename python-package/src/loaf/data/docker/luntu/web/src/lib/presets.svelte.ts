// Advanced-setting presets, loaded per command and shared by every draft step of this account.
import { api, type ImportedPreset, type Preset, type PresetFile } from './api';

export const presetState = $state({
	byCommand: {} as Record<string, Preset[]>,
	loaded: {} as Record<string, boolean>
});

export async function loadPresets(command: string, force = false): Promise<void> {
	if (!force && presetState.loaded[command]) return;
	presetState.byCommand[command] = await api.presets(command);
	presetState.loaded[command] = true;
}

export async function savePreset(command: string, name: string, overrides: Record<string, unknown>, lotse?: Preset['lotse']): Promise<Preset> {
	const saved = await api.savePreset({ command, name, overrides, ...(lotse !== undefined ? { lotse } : {}) });
	await loadPresets(command, true);
	return saved;
}

export async function deletePreset(command: string, name: string): Promise<void> {
	await api.deletePreset(command, name);
	await loadPresets(command, true);
}

/** Every loaded command reloads: a preset of the Presets page has a row per command. */
export async function reloadPresets(): Promise<void> {
	await Promise.all(Object.keys(presetState.loaded).map((command) => loadPresets(command, true)));
}

/** Checks a preset file against the pinned schema; with `save` it becomes the account's preset of every command in it. */
export async function importPresetFile(document: unknown, options: { save?: boolean; command?: string } = {}): Promise<ImportedPreset> {
	const imported = await api.importPreset(document, options);
	if (imported.saved) await reloadPresets();
	return imported;
}

export const PRESET_SUFFIX = '.loaf-preset.json';
const MAX_FILE_BYTES = 400_000;

export function presetFileName(name: string): string {
	const safe = name.trim().replace(/[^A-Za-z0-9._-]/g, '-').replace(/^[-.]+|[-.]+$/g, '') || 'preset';
	return safe.slice(0, 80) + PRESET_SUFFIX;
}

export function downloadPresetFile(file: PresetFile): void {
	const url = URL.createObjectURL(new Blob([JSON.stringify(file, null, 2) + '\n'], { type: 'application/json' }));
	const a = document.createElement('a');
	a.href = url;
	a.download = presetFileName(file.name);
	a.click();
	URL.revokeObjectURL(url);
}

/** The JSON of a chosen file; Luntu itself checks what it holds. */
export async function readPresetFile(file: File): Promise<unknown> {
	if (file.size > MAX_FILE_BYTES) throw new Error(`The file is larger than ${MAX_FILE_BYTES / 1000} kB: no preset file of Luntu.`);
	try {
		return JSON.parse(await file.text());
	} catch {
		throw new Error('The file is no JSON: choose a .loaf-preset.json file.');
	}
}
