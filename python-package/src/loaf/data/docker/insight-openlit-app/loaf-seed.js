// Local AI Ferry: the seeded first account of OpenLIT carries loaf's administrator address, admin@[login] tls_host.
// OpenLIT treats its oldest account as instance administrator, and its seed makes it the default organisation's
// owner. Signing in through the login service with that verified address uses this account.
const bcrypt = require("./loaf-bcrypt/node_modules/bcryptjs");

const SEED_EMAIL = "user@openlit.io";

// Memoized result so repeated seed calls rename the seeded account only once.
let chosen;

// Resolve the administrator address, renaming the seeded account if needed.
async function seedEmail(prisma) {
	if (chosen) return chosen;

	const email = (process.env.LOAF_OPENLIT_ADMIN_EMAIL || "").trim().toLowerCase();
	if (!email || email === SEED_EMAIL) return (chosen = SEED_EMAIL);

	// Rename the seeded account once; an account that already has the address stays as it is.
	if (!(await prisma.user.findUnique({ where: { email } }))) {
		await prisma.user.updateMany({ where: { email: SEED_EMAIL }, data: { email } });
	}

	return (chosen = email);
}

// Replace the upstream seed's published default password with LOAF_OPENLIT_ADMIN_PASSWORD from
// [insight.openlit] secret_file. A password changed in OpenLIT no longer matches the default and stays.
// The seed runs before the dashboard starts listening, so the default is never accepted.
async function seedPassword(prisma, user, defaultHash) {
	const password = process.env.LOAF_OPENLIT_ADMIN_PASSWORD;
	if (!password || user.password !== defaultHash) return;

	await prisma.user.update({ where: { id: user.id }, data: { password: bcrypt.hashSync(password, 10) } });
	console.log("Local AI Ferry: set the administrator password from the deployment's secret file");
}

module.exports = { seedEmail, seedPassword };
