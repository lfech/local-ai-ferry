// Admit OpenLIT's own instance administrator to the raw dashboard.
const { execFileSync } = require("node:child_process");
const { randomBytes } = require("node:crypto");
const { readFile, rename, writeFile } = require("node:fs/promises");
const http = require("node:http");
const { createRequire } = require("node:module");
const { setTimeout: delay } = require("node:timers/promises");

const origin = new URL(process.env.NEXTAUTH_URL);
const backend = `http://127.0.0.1:${process.env.DOCKER_PORT}`;
const passwordFile = "/run/secrets/openlit-password";
const databasePasswordFile = "/run/secrets/openlit-clickhouse";
// Line 1: the account whose password loaf has set. Line 2: bcrypt of that password, missing in markers of v0.13.1 and before.
const bootstrapMarker = "/app/client/data/.loaf-admin-bootstrap";
const seededEmail = "user@openlit.io";
// OpenLIT 2.3.0 seeds this published credential after every database migration.
const seededHash = "$2a$10$gh6Odw7fhLRrE1A1OxaHfeWOWKiZEEQpkOAhhCQ.RHx8VWOngwlHO";
const originHeaders = {
	host: origin.host,
	"x-forwarded-host": origin.host,
	"x-forwarded-proto": origin.protocol.slice(0, -1),
};
let ready = false;

// Bcrypt through the image's libc crypt(), with the password supplied on stdin.
function bcrypt(password, salt) {
	return execFileSync("perl", ["-e", 'local $/; print crypt(<STDIN>, $ARGV[0])', salt],
		{ input: password, encoding: "utf8" });
}

function hashPassword(password) {
	const salt = randomBytes(16).toString("hex").slice(0, 21) + "u";
	const hash = bcrypt(password, `$2b$10$${salt}`);
	if (!/^\$2b\$10\$[./A-Za-z0-9]{53}$/.test(hash)) throw new Error("Could not hash the OpenLIT administrator password");
	return hash;
}

async function writeMarker(id, hash) {
	await writeFile(bootstrapMarker + ".new", `${id}\n${hash}\n`, { mode: 0o600 });
	await rename(bootstrapMarker + ".new", bootstrapMarker);
}

// Set loaf's password on the first start and after a renewal. In between, a password changed inside OpenLIT stays.
async function provision() {
	const { PrismaClient } = createRequire("/app/client/")("@prisma/client");
	const prisma = new PrismaClient();
	try {
		// OpenLIT stores the connection of its first start and never updates it: after a renewal or an import it needs the
		// current password. Connections to other databases stay.
		await prisma.databaseConfig.updateMany({
			where: { host: process.env.INIT_DB_HOST, port: process.env.INIT_DB_PORT, username: process.env.INIT_DB_USERNAME },
			data: { password: (await readFile(databasePasswordFile, "utf8")).trim() },
		});

		// Match the pinned app's order for determining its sole instance administrator.
		const admin = await prisma.user.findFirst({ orderBy: [{ createdAt: "asc" }, { id: "asc" }] });
		if (!admin) throw new Error("OpenLIT did not seed an administrator");

		const previous = await readFile(bootstrapMarker, "utf8").catch(error => {
			if (error.code === "ENOENT") return "";
			throw error;
		});
		const [owner, known] = previous.split("\n").map(line => line.trim());
		const password = (await readFile(passwordFile, "utf8")).trim();
		if (owner !== admin.id || admin.password === seededHash || (known && bcrypt(password, known) !== known)) {
			if (!password || Buffer.byteLength(password) > 72 || bcrypt(password, seededHash) === seededHash) {
				throw new Error("Renew the OpenLIT password with 'loaf secrets renew openlit-password'");
			}
			await prisma.user.update({ where: { id: admin.id }, data: { password: hashPassword(password) } });
			await writeMarker(admin.id, hashPassword(password));
			console.info(`OpenLIT administrator password set: ${admin.email}`);
		} else if (!known) {
			// Whether the account still has loaf's password is unknown here: keep it and only notice later renewals.
			await writeMarker(admin.id, hashPassword(password));
		}

		// Imported databases can have an administrator who predates the seeded account.
		if (admin.email !== seededEmail) {
			await prisma.user.updateMany({
				where: { email: seededEmail, password: seededHash },
				data: { password: null },
			});
		}
	} finally {
		await prisma.$disconnect();
	}
}

function upstream(path, headers = {}) {
	return fetch(backend + path, {
		headers: { ...headers, ...originHeaders },
		redirect: "manual",
		signal: AbortSignal.timeout(3000),
	});
}

async function upstreamHealthy() {
	const response = await upstream("/api/auth/csrf");
	return response.ok && typeof (await response.json()).csrfToken === "string";
}

// Browsers send a cookie to every port of the same host name, so the request carries the cookies of the host's other
// services, such as the sessions of Open WebUI. OpenLIT gets only its own, which are NextAuth's.
function ownCookies(header) {
	return (header ?? "").split(";").map(pair => pair.trim())
		.filter(pair => /^(?:__Secure-|__Host-)?next-auth\./.test(pair)).join("; ");
}

async function isAdministrator(request) {
	const cookie = ownCookies(request.headers.cookie);
	if (!cookie) return false;
	const reply = await upstream("/api/auth/session", { cookie });
	return reply.ok && (await reply.json())?.user?.isInstanceAdmin === true;
}

// Filter transport and internal routing headers, and retain native cookies in the response.
function proxyHeaders(headers) {
	const excluded = new Set(["connection", "keep-alive", "proxy-connection", "proxy-authenticate",
		"proxy-authorization", "te", "trailer", "transfer-encoding", "upgrade", "authorization",
		"x-matched-path", "x-now-route-matches",
		...(headers.connection ?? "").toLowerCase().split(",").map(name => name.trim())]);
	return Object.fromEntries(Object.entries(headers).filter(([name]) =>
		!excluded.has(name) && !/^(?:x-middleware-|x-forwarded-|x-invoke-|x-nextjs-)/.test(name)));
}

function forward(request, response, target) {
	const headers = { ...proxyHeaders(request.headers), ...originHeaders };
	const cookie = ownCookies(request.headers.cookie);
	if (cookie) headers.cookie = cookie;
	else delete headers.cookie;
	const call = http.request(backend + target.pathname + target.search, { method: request.method, headers }, reply => {
		response.writeHead(reply.statusCode, proxyHeaders(reply.headers));
		reply.pipe(response);
	});
	call.on("error", () => {
		if (response.headersSent) response.destroy();
		else response.writeHead(502).end();
	});
	response.on("close", () => call.destroy());
	request.pipe(call);
}

const publicReads = new Set(["/login", "/favicon.ico", "/api/auth/csrf", "/api/auth/providers",
	"/api/auth/session", "/api/auth/signin", "/api/auth/signout", "/api/auth/error"]);
// A path of plain names, so without a query, an escape or a step up.
const ownImage = /^\/(?:images|_next\/static\/media)(?:\/[\w-][\w.-]*)+$/;
const publicPosts = new Set(["/api/auth/callback/login", "/api/auth/signout"]);

async function handle(request, response) {
	let target, path;
	try {
		target = new URL(request.url, backend);
		path = decodeURI(target.pathname);
	} catch {
		return response.writeHead(400).end();
	}
	if (target.origin !== backend || /%2f|%5c|%25/i.test(target.pathname) || path.includes("//")) {
		return response.writeHead(400).end();
	}
	if (!ready) return response.writeHead(503).end();

	const read = request.method === "GET" || request.method === "HEAD";
	if (path === "/loaf/health" && read) {
		return response.writeHead(await upstreamHealthy() ? 200 : 503).end();
	}
	const source = request.headers.origin;
	if (!read && source !== undefined && source !== origin.origin) return response.writeHead(403).end();

	// The pinned app offers public self-registration. Expose only its native password sign-in.
	if (path === "/register" || path.startsWith("/register/")) return response.writeHead(404).end();
	// Next.js 14 has no fix for the critical faults of its image optimizer, so no request reaches it, also none of the
	// administrator: the browser gets OpenLIT's own images as they are.
	if (/^\/_next\/image(?:\/|$)/.test(path)) {
		const image = target.searchParams.get("url") ?? "";
		if (!read || path !== "/_next/image" || !ownImage.test(image)) return response.writeHead(404).end();
		target = new URL(image, backend);
		path = target.pathname;
	}
	const asset = /^\/(?:_next\/static|images|fonts)\//.test(path);
	if ((read && (publicReads.has(path) || asset)) || (request.method === "POST" && publicPosts.has(path))) {
		return forward(request, response, target);
	}
	if (path.startsWith("/api/auth/") && !(path === "/api/auth/session" && request.method === "POST")) {
		return response.writeHead(404).end();
	}

	if (await isAdministrator(request)) return forward(request, response, target);
	if (read && !path.startsWith("/api/")) {
		return response.writeHead(302, { Location: "/login", "Cache-Control": "no-store" }).end();
	}
	response.writeHead(401, { "Cache-Control": "no-store" }).end();
}

http.createServer((request, response) => {
	handle(request, response).catch(() => {
		if (response.headersSent) response.destroy();
		else response.writeHead(503).end();
	});
}).listen(3000, "0.0.0.0");

async function initialize() {
	// The upstream entrypoint completes its Prisma migration and seed before serving HTTP.
	while (!await upstreamHealthy().catch(() => false)) await delay(1000);
	await provision();
	ready = true;
}

initialize().catch(error => {
	console.error(`OpenLIT setup failed: ${error.message}`);
	process.exit(1);
});
