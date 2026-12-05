// Let zod's email pattern in Langfuse's web application accept a domain without a dot; any mismatch fails the
// image build.
const fs = require("fs");
const path = require("path");

// The domain of zod's email pattern, as two zod versions write it: one or more dotted labels and then a top-level
// domain of letters. The replacement keeps the labels' characters and accepts any host name, also localhost.
const patterns = [
	["@([a-zA-Z0-9][a-zA-Z0-9-]*\\.)+[a-zA-Z]{2,}$/", "@([a-zA-Z0-9][a-zA-Z0-9-]*\\.)*[a-zA-Z0-9][a-zA-Z0-9-]*$/"],
	["@(?:[A-Za-z0-9][A-Za-z0-9\\-]*\\.)+[A-Za-z]{2,}$/",
		"@(?:[A-Za-z0-9][A-Za-z0-9\\-]*\\.)*[A-Za-z0-9][A-Za-z0-9\\-]*$/"],
];

// The server code, the browser code and zod's own package, which the server loads for some modules.
const zod = fs.readdirSync("/app/node_modules/.pnpm").filter((name) => name.startsWith("zod@"))
	.map((name) => `/app/node_modules/.pnpm/${name}/node_modules/zod`);
const roots = ["/app/web/.next/server", "/app/web/.next/static", ...zod];

// List the JavaScript files below a folder; source maps are not run and stay unchanged.
function scripts(folder) {
	return fs.readdirSync(folder, { withFileTypes: true }).flatMap((entry) => {
		const file = path.join(folder, entry.name);
		if (entry.isDirectory()) {
			return scripts(file);
		}
		return /\.(js|cjs|mjs)$/.test(entry.name) ? [file] : [];
	});
}

// Replace every occurrence and count them per root.
const counts = Object.fromEntries(roots.map((root) => [root, 0]));
for (const root of roots) {
	for (const file of scripts(root)) {
		let text = fs.readFileSync(file, "utf8");
		let changed = false;
		for (const [before, after] of patterns) {
			const count = text.split(before).length - 1;
			if (count > 0) {
				text = text.split(before).join(after);
				counts[root] += count;
				changed = true;
			}
		}
		if (changed) {
			fs.writeFileSync(file, text);
		}
	}
}

// The server and the browser each validate addresses; both must have had the pattern.
for (const root of ["/app/web/.next/server", "/app/web/.next/static"]) {
	if (counts[root] === 0) {
		throw new Error(`${root}: zod's email pattern was not found; the pinned upstream code changed`);
	}
}
console.log(Object.entries(counts).map(([root, count]) => `${root}: ${count} email patterns`).join("\n"));
