/** A concrete next step the UI can offer for a failure or blocked state. */
export type Offer =
	| { kind: 'service'; service: string }
	| { kind: 'online' }
	| { kind: 'images' }
	| { kind: 'config' };

const SERVICES: [RegExp, string][] = [
	[/No serving Ollama runs|Ollama is not running|Ollama is stopped|Ollama is not reachable|Ollama request failed|Connection refused|ConnectionRefusedError/i, 'ollama'],
	[/the runner is not reachable|runner not reachable|The job runner is stopped|Job runner is stopped/i, 'runner'],
	[/(?:Open WebUI|Chat(?: \(Open ?WebUI\))?) is stopped|WebUI is not reachable/i, 'webui'],
	[/(?:OpenLIT|Insight(?: \(OpenLIT\))?) is stopped|OpenLIT is not reachable/i, 'openlit'],
];

/** The offer for a failure message or blocked state, if one is known. */
export function offerFor(text: string | null | undefined): Offer | null {
	const message = text ?? '';
	for (const [pattern, service] of SERVICES) {
		if (pattern.test(message)) return { kind: 'service', service };
	}
	if (/loaf is offline: (?:downloads need the internet|no image can be built)|loaf is offline, so no image can be built|switch the deployment online|Downloads are off/i.test(message)) {
		return { kind: 'online' };
	}
	if (/has no image yet|The worker image .* is missing|image is not built|image .* is missing/i.test(message)) {
		return { kind: 'images' };
	}
	// A training backend of Lotse that is off, has no engine build or another version: Configuration, Research.
	if (/Research is off|Research training is off|data preparation is not enabled|Lotse is off on this server|is off on this server; an administrator can switch it on|There is no engine build|engine build belongs to Lotse/i.test(message)) {
		return { kind: 'config' };
	}
	return null;
}

/** The service id for messages that ask to start a service, kept for callers that only need that. */
export function offeredService(text: string | null | undefined): string | null {
	const offer = offerFor(text);
	return offer?.kind === 'service' ? offer.service : null;
}
