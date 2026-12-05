// Local AI Ferry: the seeded first account of OpenLIT carries loaf's administrator address, admin@[login] tls_host.
// OpenLIT treats its oldest account as instance administrator, and its seed makes it the default organisation's
// owner. Signing in through the login service with that verified address uses this account.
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

module.exports = { seedEmail };
