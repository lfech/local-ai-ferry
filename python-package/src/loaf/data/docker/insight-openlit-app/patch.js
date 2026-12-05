// Apply loaf's four OpenLIT changes to exact upstream text; any mismatch fails the image build.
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

// 1. The seed uses the administrator address that loaf passes.
const seed = "/app/client/prisma/seed.js";
replaceOnce(seed, 'const { PrismaClient } = require("@prisma/client");',
	'const { PrismaClient } = require("@prisma/client");\nconst { seedEmail } = require("./loaf-seed");');
replaceOnce(seed, 'where: { email: "user@openlit.io" },', "where: { email: await seedEmail(prisma) },");
replaceOnce(seed, 'email: "user@openlit.io",', "email: await seedEmail(prisma),");

// Server chunks are located by their exact upstream text rather than a fixed file name.
const chunks = "/app/client/.next/server/chunks";

// Return the single server chunk that contains the given upstream text.
function chunk(text, label) {
	const files = fs.readdirSync(chunks).filter((name) => name.endsWith(".js"))
		.map((name) => path.join(chunks, name))
		.filter((file) => fs.readFileSync(file, "utf8").includes(text));

	if (files.length !== 1) {
		throw new Error(`expected ${label} in one server chunk, found ${files.length}`);
	}

	return files[0];
}

// 2. Without password sign-in, NextAuth offers only the configured OpenID provider.
const providers = "providers:[...e,...P.providers]";
replaceOnce(chunk(providers, "NextAuth's provider list"), providers,
	'providers:[...e,...("false"===process.env.LOAF_OPENLIT_PASSWORD_LOGIN?[]:P.providers)]');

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
