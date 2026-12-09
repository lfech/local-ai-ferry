// gate.js - The only way into OpenLIT's dashboard: pages and APIs need a session that this gate issued.
//
// With the login service, a session needs the Ferry admin grant, which the gate checks with Rauthy on each request.
// Without it, a session needs LOAF_OPENLIT_ADMIN_PASSWORD. The gate then signs in to OpenLIT as its first account, the
// instance administrator, and passes requests on with that sign-in. Browsers never see OpenLIT's own cookies. OpenLIT
// listens on loopback, so its own accounts and their published default password cannot be used from outside.
const { execFileSync } = require("node:child_process");
const { createHash, randomBytes, timingSafeEqual } = require("node:crypto");
const http = require("node:http");
const { createRequire } = require("node:module");

const issuer = process.env.LOAF_OPENLIT_ISSUER;
const clientId = "openlit";
const clientSecret = process.env.LOAF_OPENLIT_CLIENT_SECRET;
const localPassword = process.env.LOAF_OPENLIT_ADMIN_PASSWORD;
const origin = new URL(process.env.NEXTAUTH_URL);
const backend = `http://127.0.0.1:${process.env.DOCKER_PORT}`;
// Browsers share cookies between the ports of one host, so deployments on one host need different names.
const cookieName = `loaf-openlit-${origin.port || "443"}`;
const SESSION_MS = 12 * 60 * 60 * 1000;
const SIGN_IN_MS = 10 * 60 * 1000;
// OpenLIT's own sessions are short; sign in again well before they end.
const UPSTREAM_MS = 5 * 60 * 1000;
const FORM_LIMIT = 4096;
const ENTRY_LIMIT = 1000;

// --- Gate sessions and sign-ins in progress, in memory: a restart asks for a new sign-in ---
const sessions = new Map();
const signIns = new Map();

const token = () => randomBytes(32).toString("base64url");

// Add an entry that expires, dropping expired ones and, at the limit, the oldest.
function remember(entries, key, value, lifetime) {
	const now = Date.now();
	for (const [name, entry] of entries) if (entry.expires <= now) entries.delete(name);
	if (entries.size >= ENTRY_LIMIT) entries.delete(entries.keys().next().value);
	entries.set(key, { ...value, expires: now + lifetime });
}

// Read an entry that has not expired.
function recall(entries, key) {
	const entry = key && entries.get(key);
	return entry && entry.expires > Date.now() ? entry : null;
}

// Read the gate's cookie from a request.
function cookie(request) {
	for (const part of (request.headers.cookie ?? "").split(";")) {
		const [name, value] = part.trim().split("=");
		if (name === cookieName) return value;
	}
	return null;
}

function setCookie(value, seconds) {
	return `${cookieName}=${value}; Path=/; Max-Age=${seconds}; HttpOnly; SameSite=Lax` +
		(origin.protocol === "https:" ? "; Secure" : "");
}

// --- The login service ---

// Rauthy validates the token and looks up the current user, including current roles, on every call.
async function hasAdminGrant(accessToken) {
	if (typeof accessToken !== "string") return false;
	try {
		const payload = JSON.parse(Buffer.from(accessToken.split(".")[1], "base64url"));
		const audiences = Array.isArray(payload.aud) ? payload.aud : [payload.aud];
		// Rauthy includes the trailing slash in its issuer claim; compose passes the URL without it.
		if (payload.iss !== `${issuer}/` || !payload.sub || payload.typ !== "Bearer" ||
			payload.azp !== clientId || !audiences.includes(clientId) ||
			!Number.isFinite(payload.exp) || payload.exp <= Date.now() / 1000) {
			return false;
		}
		const response = await fetch(`${issuer}/oidc/userinfo`, {
			headers: { Authorization: `Bearer ${accessToken}` }, redirect: "error", signal: AbortSignal.timeout(3000),
		});
		if (!response.ok) return false;
		const user = await response.json();
		return user.sub === payload.sub && Array.isArray(user.roles) && user.roles.includes("admin");
	} catch {
		return false;
	}
}

const callback = () => `${origin.origin}/loaf/callback`;

async function discovery() {
	const response = await fetch(`${issuer}/.well-known/openid-configuration`,
		{ redirect: "error", signal: AbortSignal.timeout(3000) });
	if (!response.ok) throw new Error(`the login service answered ${response.status}`);
	return response.json();
}

// Send the browser to Rauthy, bound to this browser by a cookie and to this sign-in by PKCE.
async function startSignIn(response) {
	const { authorization_endpoint: endpoint } = await discovery();
	const state = token();
	const verifier = token();
	remember(signIns, state, { verifier }, SIGN_IN_MS);
	const target = new URL(endpoint);
	target.search = new URLSearchParams({
		client_id: clientId, redirect_uri: callback(), response_type: "code", scope: "openid email profile", state,
		code_challenge: createHash("sha256").update(verifier).digest("base64url"), code_challenge_method: "S256",
	});
	response.writeHead(302, { Location: target.href, "Set-Cookie": setCookie(state, SIGN_IN_MS / 1000) }).end();
}

// Exchange the code for a token, and issue a session to an account with the admin grant.
async function finishSignIn(request, response, query) {
	const state = query.get("state");
	const started = state && state === cookie(request) ? recall(signIns, state) : null;
	signIns.delete(state);
	if (!started || !query.get("code")) return page(response, 400, "The sign-in expired. Try again.");

	const { token_endpoint: endpoint } = await discovery();
	const answer = await fetch(endpoint, {
		method: "POST", redirect: "error", signal: AbortSignal.timeout(5000),
		body: new URLSearchParams({
			grant_type: "authorization_code", code: query.get("code"), redirect_uri: callback(), client_id: clientId,
			client_secret: clientSecret, code_verifier: started.verifier,
		}),
	});
	const accessToken = answer.ok ? (await answer.json()).access_token : null;
	if (!await hasAdminGrant(accessToken)) return page(response, 403, "Your account has no access to this dashboard.");
	openSession(response, { accessToken });
}

// --- Local sign-in without the login service ---

// Compare digests, whose length does not depend on the passwords.
function samePassword(given) {
	const digest = text => createHash("sha256").update(text).digest();
	return Boolean(localPassword) && timingSafeEqual(digest(given), digest(localPassword));
}

async function localSignIn(request, response) {
	let body = "";
	for await (const chunk of request) {
		body += chunk;
		if (body.length > FORM_LIMIT) return page(response, 413, "The request is too large.");
	}
	if (!samePassword(new URLSearchParams(body).get("password") ?? "")) {
		await new Promise(resolve => setTimeout(resolve, 1000));
		return page(response, 403, localPassword ? "The password is wrong."
			: "This deployment has no password yet. Run 'loaf setup insight-key' and 'loaf restart'.");
	}
	openSession(response, {});
}

function openSession(response, session) {
	const id = token();
	remember(sessions, id, session, SESSION_MS);
	response.writeHead(303, { Location: "/", "Set-Cookie": setCookie(id, SESSION_MS / 1000) }).end();
}

// Whether the browser's session is valid now.
async function authorized(request) {
	const session = recall(sessions, cookie(request));
	return Boolean(session) && (!issuer || await hasAdminGrant(session.accessToken));
}

// The sign-in page. The message is one of the gate's own texts.
function page(response, status, message = "") {
	const form = issuer ? '<a href="/loaf/sign-in">Sign in with Local AI Ferry</a>'
		: '<form method="post" action="/loaf/sign-in"><input type="password" name="password" required autofocus ' +
			'autocomplete="current-password" aria-label="Password" placeholder="Administrator password"> ' +
			"<button>Sign in</button></form>";
	response.writeHead(status, {
		"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store",
		"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'",
	}).end(`<!DOCTYPE html><html lang="en"><meta charset="utf-8"><title>OpenLIT</title>` +
		`<style>body{font:1rem sans-serif;margin:20vh auto;max-width:24rem;text-align:center}</style>` +
		`<h1>OpenLIT</h1><p>${message}</p>${form}</html>`);
}

// --- OpenLIT on loopback ---
let upstream = null;
let signingIn = null;

// Give OpenLIT's first account, the instance administrator, a password that only this process knows.
async function setUpstreamPassword() {
	const { PrismaClient } = createRequire("/app/client/")("@prisma/client");
	const prisma = new PrismaClient();
	try {
		const account = await prisma.user.findFirst({ orderBy: [{ createdAt: "asc" }, { id: "asc" }] });
		if (!account) throw new Error("OpenLIT has no account yet");
		const password = randomBytes(24).toString("hex");
		// The system's crypt() hashes with bcrypt; the password goes through stdin, not the command line.
		const salt = randomBytes(16).toString("hex").slice(0, 21) + "u";
		const hash = execFileSync("perl", ["-e", 'my $p = <STDIN>; print crypt($p, $ARGV[0])', `$2b$10$${salt}`],
			{ input: password, encoding: "utf8" });
		if (!/^\$2b\$10\$.{53}$/.test(hash)) throw new Error("this system cannot hash OpenLIT's password");
		await prisma.user.update({ where: { id: account.id }, data: { password: hash } });
		return { email: account.email, password };
	} finally {
		await prisma.$disconnect();
	}
}

// Sign in like OpenLIT's own login page, and keep the cookies.
async function signInUpstream() {
	const cookies = new Map();
	const call = async (path, options = {}) => {
		const response = await fetch(backend + path, {
			...options, redirect: "manual", signal: AbortSignal.timeout(10000),
			headers: { Cookie: [...cookies].map(([name, value]) => `${name}=${value}`).join("; ") },
		});
		for (const line of response.headers.getSetCookie()) {
			const [name, ...value] = line.split(";")[0].split("=");
			cookies.set(name, value.join("="));
		}
		return response;
	};

	// OpenLIT answers once its database is ready.
	const { csrfToken } = await (await call("/api/auth/csrf")).json();
	const { email, password } = await setUpstreamPassword();
	await call("/api/auth/callback/login", {
		method: "POST", body: new URLSearchParams({ csrfToken, email, password, json: "true" }),
	});
	const session = await (await call("/api/auth/session")).json();
	if (session?.user?.email !== email) throw new Error("OpenLIT refused its administrator's sign-in");
	return { cookies: [...cookies].map(([name, value]) => `${name}=${value}`).join("; "), until: Date.now() + UPSTREAM_MS };
}

// The cookies of a current sign-in to OpenLIT; concurrent requests share one sign-in.
async function upstreamCookies() {
	if (upstream?.until > Date.now()) return upstream.cookies;
	signingIn ??= signInUpstream().finally(() => { signingIn = null; });
	upstream = await signingIn;
	return upstream.cookies;
}

// Headers that may pass: no hop-by-hop, forwarding or credential headers in either direction.
function proxyHeaders(headers) {
	const excluded = new Set(["connection", "keep-alive", "proxy-connection", "proxy-authenticate",
		"proxy-authorization", "te", "trailer", "transfer-encoding", "upgrade", "cookie", "set-cookie", "authorization",
		...(headers.connection ?? "").toLowerCase().split(",").map(name => name.trim())]);
	return Object.fromEntries(Object.entries(headers).filter(([name]) =>
		!excluded.has(name) && !name.startsWith("x-middleware-") && !name.startsWith("x-forwarded-")));
}

async function forward(request, response, target) {
	const headers = { ...proxyHeaders(request.headers), cookie: await upstreamCookies(), host: origin.host,
		"x-forwarded-host": origin.host, "x-forwarded-proto": origin.protocol.slice(0, -1) };
	const call = http.request(backend + target.pathname + target.search, { method: request.method, headers }, reply => {
		// A refused request means that OpenLIT ended the sign-in; the next request starts a new one.
		if (reply.statusCode === 401 || /\/login(\?|$)/.test(reply.headers.location ?? "")) upstream = null;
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

async function handle(request, response) {
	let target;
	try {
		target = new URL(request.url, backend);
	} catch {
		return response.writeHead(400).end();
	}
	const path = target.pathname;
	if (target.origin !== backend || /%2f|%5c/i.test(path) || path.includes("//")) return response.writeHead(400).end();

	if (path === "/loaf/health") {
		await upstreamCookies();
		return response.writeHead(200).end();
	}

	// Another site must not act with this browser's session.
	const read = request.method === "GET" || request.method === "HEAD";
	const source = request.headers.origin;
	if (!read && source !== undefined && source !== origin.origin && source !== `http://${request.headers.host}`) {
		return response.writeHead(403).end();
	}

	if (path === "/loaf/sign-in" && issuer && request.method === "GET") return startSignIn(response);
	if (path === "/loaf/sign-in" && !issuer && request.method === "POST") return localSignIn(request, response);
	if (path === "/loaf/callback" && issuer && request.method === "GET") return finishSignIn(request, response, target.searchParams);

	if (!await authorized(request)) {
		if (request.method === "GET" && !path.startsWith("/api/")) return page(response, 401);
		return response.writeHead(401).end();
	}
	// OpenLIT's sign-out button ends the gate's session.
	if (path === "/api/auth/signout" && request.method === "POST") {
		sessions.delete(cookie(request));
		return response.writeHead(200, { "Content-Type": "application/json", "Set-Cookie": setCookie("", 0) })
			.end(JSON.stringify({ url: `${origin.origin}/` }));
	}
	await forward(request, response, target);
}

http.createServer((request, response) => {
	handle(request, response).catch(error => {
		// The message names no credential: every error here is the gate's own or a failed connection.
		console.error(`Dashboard gate: ${error.message}`);
		if (response.headersSent) response.destroy();
		else response.writeHead(503).end();
	});
}).listen(3000, "0.0.0.0");
