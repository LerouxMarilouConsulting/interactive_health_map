export const metadata = { title: "Mentions légales — Déserts médicaux" };

// Page à compléter avant toute mise en ligne publique : les mentions légales
// sont une obligation de l'éditeur et dépendent de sa situation.
export default function LegalPage() {
  return (
    <section className="mx-auto max-w-3xl space-y-6 px-6 py-16 text-stone-700">
      <h1 className="text-3xl text-stone-900">Mentions légales</h1>
      <p className="rounded border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900">
        Page à compléter par l&apos;éditeur : raison sociale, adresse, directeur de la publication, hébergeur,
        contact et politique de confidentialité.
      </p>
      <h2 className="text-xl text-stone-900">Sources des données</h2>
      <ul className="list-disc space-y-2 pl-6 text-sm">
        <li>Annuaire Santé (RPPS), Agence du numérique en santé — Licence Ouverte 2.0.</li>
        <li>Accessibilité potentielle localisée (APL), DREES — Licence Ouverte 2.0.</li>
        <li>Contours et populations des communes, API Géo — Licence Ouverte 2.0.</li>
        <li>Géocodage, Géoplateforme de l&apos;IGN (Base Adresse Nationale) — Licence Ouverte 2.0.</li>
        <li>Réseau routier et fond de carte, © les contributeurs d&apos;OpenStreetMap — ODbL.</li>
      </ul>
      <p className="text-sm">
        L&apos;Annuaire Santé contient des données nominatives de professionnels, publiques mais soumises au RGPD.
        Leur réutilisation doit rester compatible avec la finalité d&apos;information sur l&apos;offre de soins.
      </p>
    </section>
  );
}
