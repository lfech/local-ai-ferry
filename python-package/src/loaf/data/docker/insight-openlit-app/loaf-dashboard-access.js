const http = require("node:http");

const issuer = process.env.LOAF_OPENLIT_ISSUER;
const adminEmail = process.env.LOAF_OPENLIT_ADMIN_EMAIL?.trim().toLowerCase();
const backend = "http://127.0.0.1:3010";
const authPaths = new Set([
	"/login", "/api/auth/csrf", "/api/auth/providers", "/api/auth/session", "/api/auth/error",
	"/api/auth/signin", "/api/auth/signin/okta", "/api/auth/callback/okta", "/api/auth/callback/login",
	"/api/auth/signout", "/favicon.ico",
]);

// Rauthy validates the token and looks up the current user, including current roles, on every call.
async function hasAdminGrant(accessToken, subject) {
	if (typeof accessToken !== "string" || !subject) return false;
	try {
		const payload = JSON.parse(Buffer.from(accessToken.split(".")[1], "base64url"));
		const audiences = Array.isArray(payload.aud) ? payload.aud : [payload.aud];
		// Rauthy includes the trailing slash in its issuer claim; compose passes the URL without it.
		if (payload.iss !== `${issuer}/` || payload.sub !== subject || payload.typ !== "Bearer" ||
			payload.azp !== "openlit" || !audiences.includes("openlit") ||
			!Number.isFinite(payload.exp) || payload.exp <= Date.now() / 1000) {
			return false;
		}
		const response = await fetch(`${issuer}/oidc/userinfo`, {
			headers: { Authorization: `Bearer ${accessToken}` },
			redirect: "error",
			signal: AbortSignal.timeout(3000),
		});
		if (!response.ok) return false;
		const user = await response.json();
		return user.sub === subject && Array.isArray(user.roles) && user.roles.includes("admin");
	} catch {
		return false;
	}
}

// Call NextAuth's normal account checks only after the configured dashboard sign-in is authorized.
function authOptions(options) {
	const upstream = options.callbacks;
	return {
		...options,
		providers: options.providers.filter(provider => (provider.options?.id ?? provider.id) === (issuer ? "okta" : "login")),
		callbacks: {
			...upstream,
			async signIn(context) {
				const { account, user } = context;
				const allowed = issuer
					? account?.provider === "okta" && await hasAdminGrant(account.access_token, account.providerAccountId)
					: account?.provider === "login" && user?.email === adminEmail;
				return allowed && await upstream.signIn(context);
			},
			async jwt(context) {
				const { account, token } = context;
				if (account) {
					token.loafDashboardIssuer = issuer ?? "local";
					token.loafDashboardSubject = account.providerAccountId;
				}
				if (token.loafDashboardIssuer !== (issuer ?? "local")) return null;
				if (issuer) {
					const accessToken = account ? account.access_token : token.accessToken;
					if (!await hasAdminGrant(accessToken, token.loafDashboardSubject)) return null;
				} else if (token.email !== adminEmail) {
					return null;
				}
				return upstream.jwt(context);
			},
			async session(context) {
				const session = await upstream.session(context);
				return { ...session, loafDashboardAuthorized: true };
			},
		},
	};
}

// An OpenLIT API key or an old session must not get around the browser authorization check.
async function hasDashboardSession(cookie) {
	if (!cookie) return false;
	try {
		const response = await fetch(`${backend}/api/auth/session`, {
			headers: { Cookie: cookie }, redirect: "error", signal: AbortSignal.timeout(4000),
		});
		return response.ok && (await response.json())?.loafDashboardAuthorized === true;
	} catch {
		return false;
	}
}

function proxyHeaders(headers) {
	const excluded = new Set(["connection", "keep-alive", "proxy-connection", "proxy-authenticate",
		"proxy-authorization", "te", "trailer", "transfer-encoding", "upgrade",
		...(headers.connection ?? "").toLowerCase().split(",").map(name => name.trim())]);
	return Object.fromEntries(Object.entries(headers).filter(([name]) =>
		!excluded.has(name) && !name.startsWith("x-middleware-") && !name.startsWith("x-forwarded-")));
}

// Place the session check in front of every application route. The upstream Next.js server binds to loopback.
function listen() {
	const origin = new URL(process.env.NEXTAUTH_URL);
	http.createServer(async (request, response) => {
		let target;
		try {
			target = new URL(request.url, backend);
		} catch {
			response.writeHead(400).end();
			return;
		}
		const path = target.pathname;
		if (target.origin !== backend || /%2f|%5c/i.test(path) || path.includes("//")) {
			response.writeHead(400).end();
			return;
		}
		const staticAsset = /^\/_next\/static\/[A-Za-z0-9._/-]+$/.test(path);
		if (!authPaths.has(path) && !staticAsset &&
			!await hasDashboardSession(request.headers.cookie)) {
			if (request.method === "GET" && !path.startsWith("/api/")) response.writeHead(302, { Location: "/login" });
			else response.writeHead(401);
			response.end();
			return;
		}
		const headers = { ...proxyHeaders(request.headers), host: origin.host,
			"x-forwarded-host": origin.host, "x-forwarded-proto": origin.protocol.slice(0, -1) };
		const upstream = http.request(`${backend}${path}${target.search}`, { method: request.method, headers }, reply => {
			response.writeHead(reply.statusCode, proxyHeaders(reply.headers));
			reply.pipe(response);
		});
		upstream.on("error", () => {
			if (response.headersSent) response.destroy();
			else response.writeHead(502).end();
		});
		response.on("close", () => upstream.destroy());
		request.pipe(upstream);
	}).listen(3000, "0.0.0.0");
}

module.exports = { authOptions, listen };
