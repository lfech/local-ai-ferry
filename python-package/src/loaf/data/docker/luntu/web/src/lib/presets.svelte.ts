// Advanced-setting presets, loaded per command and shared by every draft step of this account.
import { api, type Preset } from './api';

export const presetState = $state({
	byCommand: {} as Record<string, Preset[]>,
	loaded: {} as Record<string, boolean>
});

export async function loadPresets(command: string, force = false): Promise<void> {
	if (!force && presetState.loaded[command]) return;
	presetState.byCommand[command] = await api.presets(command);
	presetState.loaded[command] = true;
}

export async function savePreset(command: string, name: string, overrides: Record<string, unknown>): Promise<Preset> {
	const saved = await api.savePreset({ command, name, overrides });
	await loadPresets(command, true);
	return saved;
}

export async function deletePreset(command: string, name: string): Promise<void> {
	await api.deletePreset(command, name);
	await loadPresets(command, true);
}
