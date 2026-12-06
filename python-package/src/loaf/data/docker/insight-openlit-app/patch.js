// Apply loaf's OpenLIT changes to exact upstream text; any mismatch fails the image build.
const fs = require("fs");
const path = require("path");

// Replace exactly one occurrence; a mismatch means the pinned upstream text changed.
function replaceOnce(file, before, after) {
	const text = fs.readFileSync(file, "utf8");
	const count = text.split(before).length - 1;

	if (count !== 1) {
		throw new Error(`${file}: expected the upstream text once, found it ${count} times: ${before}`);
	}

	fs.writeFileSync(file, text.replace(before, after));
}

// 1. The seed uses the administrator address that loaf passes and replaces the published default password.
const seed = "/app/client/prisma/seed.js";
replaceOnce(seed, 'const { PrismaClient } = require("@prisma/client");',
	'const { PrismaClient } = require("@prisma/client");\nconst { seedEmail, seedPassword } = require("./loaf-seed");');
replaceOnce(seed, 'where: { email: "user@openlit.io" },', "where: { email: await seedEmail(prisma) },");
replaceOnce(seed, 'email: "user@openlit.io",', "email: await seedEmail(prisma),");
replaceOnce(seed, '\t\t},\n\t});\n\n\tconst defaultOrg',
	'\t\t},\n\t});\n\tawait seedPassword(prisma, user, hashedPassword);\n\n\tconst defaultOrg');

// Server chunks are located by their exact upstream text rather than a fixed file name.
const chunks = "/app/client/.next/server/chunks";

// Return the single server chunk that contains the given upstream text.
function chunk(text, label, directory = chunks) {
	const files = fs.readdirSync(directory).filter((name) => name.endsWith(".js"))
		.map((name) => path.join(directory, name))
		.filter((file) => fs.readFileSync(file, "utf8").includes(text));

	if (files.length !== 1) {
		throw new Error(`expected ${label} in one server chunk, found ${files.length}`);
	}

	return files[0];
}

// 2. Restrict sign-in and sessions to dashboard administrators; protect both pages and APIs at the listener.
const options = "return{...P,providers:[...e,...P.providers]}";
replaceOnce(chunk(options, "NextAuth's options"), options,
	'return require("/app/client/loaf-dashboard-access.js").authOptions({...P,providers:[...e,...P.providers]})');
replaceOnce("/app/client/server.js", "const currentPort = parseInt(process.env.PORT, 10) || 3000",
	'require("./loaf-dashboard-access.js").listen()\nconst currentPort = 3010');
replaceOnce("/app/client/server.js", "const hostname = process.env.HOSTNAME || '0.0.0.0'",
	"const hostname = '127.0.0.1'");

// 3. The Okta provider accepts exactly the login service's issuer, LOAF_OPENLIT_ISSUER, although it is served
// over http or under a name below localhost; every other issuer still has to pass OpenLIT's checks.
const issuer = 'let n=e.trim();if(!n||n.length>256)return null;try{t=new URL(n)}catch{return null}if("https:"!==t.protocol';
replaceOnce(chunk(issuer, "the Okta issuer check"), issuer,
	'let n=e.trim();if(n&&n===process.env.LOAF_OPENLIT_ISSUER)return n.replace(/\\/+$/,"");' + issuer.slice("let n=e.trim();".length));

// 4. The default ClickHouse connection is loaf's own service, so every start applies its current INIT_DB_* settings,
// such as a renamed host, where upstream keeps the first stored connection on upgrades.
replaceOnce("/app/client/prisma/seed-lib.js", "\t\t// Preserve existing host/user/password/database on upgrades.\n\t\tupdate: {},",
	"\t\t// Local AI Ferry: loaf's own ClickHouse; its connection follows the deployment.\n" +
	"\t\tupdate: { username: initDb.username, password: initDb.password, host: initDb.host, port: initDb.port, " +
	"database: initDb.database },");

// 5. Show the sign-in options that NextAuth returned for the deployment.
const providerState = '[x,H]=(0,s.useState)([]),h=(0,O.Z)()';
const loginPage = chunk(providerState, "the login form", "/app/client/.next/static/chunks");
replaceOnce(loginPage, providerState,
	'[x,H]=(0,s.useState)([]),[passwordProviders,setPasswordProviders]=(0,s.useState)([]),h=(0,O.Z)()');
replaceOnce(loginPage, 'H(Object.keys(e).filter(e=>!["login","register"].includes(e)))',
	'(H(Object.keys(e).filter(e=>!["login","register"].includes(e))),setPasswordProviders(Object.keys(e)))');
replaceOnce(loginPage, 'x.length>0&&(0,t.jsxs)("div",{className:"relative"',
	'x.length>0&&passwordProviders.includes(E)&&(0,t.jsxs)("div",{className:"relative"');
replaceOnce(loginPage, '(0,t.jsx)("form",{action:"login"===E?v:B',
	'passwordProviders.includes(E)&&(0,t.jsx)("form",{action:"login"===E?v:B');
replaceOnce(loginPage, '(0,t.jsxs)("div",{className:"text-sm text-stone-600 dark:text-stone-400",children:["login"===E?',
	'passwordProviders.includes("login"===E?"register":"login")&&(0,t.jsxs)("div",' +
	'{className:"text-sm text-stone-600 dark:text-stone-400",children:["login"===E?');
replaceOnce(loginPage, 'id:"okta",label:h.AUTH_CONTINUE_WITH_OKTA', 'id:"okta",label:"Local AI Ferry"');
