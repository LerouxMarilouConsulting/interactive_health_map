import Link from "next/link";

const FEATURES = [
  {
    title: "Offre accessible par commune",
    body: "Nombre de praticiens à moins de N km du centre de chaque commune, pour dix spécialités, avec un seuil de désert réglable.",
  },
  {
    title: "Indicateur APL de la DREES",
    body: "L'accessibilité potentielle localisée aux médecins généralistes, la référence des zonages, affichée sur la même carte.",
  },
  {
    title: "Projection à 15 ans",
    body: "L'offre restante à mesure des départs en retraite, selon un modèle d'âge par spécialité dont les hypothèses sont documentées.",
  },
  {
    title: "Temps de trajet réel",
    body: "Des isochrones routiers à la place du vol d'oiseau : décisif en montagne et en zone rurale.",
  },
];

export default function HomePage() {
  return (
    <>
      <section className="mx-auto max-w-7xl px-6 py-20">
        <div className="max-w-3xl">
          <p className="mb-4 text-sm font-medium uppercase tracking-wider text-brand-700">
            Pour les ARS, les collectivités et les acteurs de santé
          </p>
          <h1 className="text-4xl leading-tight text-stone-900 sm:text-5xl">
            Où manque-t-il des médecins, <span className="text-brand-700">et où en manquera-t-il demain ?</span>
          </h1>
          <p className="mt-6 text-lg leading-relaxed text-stone-600">
            Une carte de l&apos;accès aux soins commune par commune, construite sur les données publiques de
            l&apos;Annuaire Santé et de la DREES, limitée au territoire dont vous avez la charge.
          </p>
          <div className="mt-10 flex gap-4">
            <Link href="/login" className="btn-primary">
              Ouvrir le tableau de bord
            </Link>
            <Link href="/pricing" className="btn-ghost">
              Voir les tarifs
            </Link>
          </div>
        </div>
      </section>

      <section className="border-y border-stone-200 bg-white">
        <div className="mx-auto grid max-w-7xl gap-10 px-6 py-16 md:grid-cols-2 lg:grid-cols-4">
          {FEATURES.map((feature) => (
            <div key={feature.title}>
              <h2 className="mb-2 text-lg text-stone-900">{feature.title}</h2>
              <p className="text-sm leading-relaxed text-stone-600">{feature.body}</p>
            </div>
          ))}
        </div>
      </section>

      <section className="mx-auto grid max-w-7xl items-start gap-10 px-6 py-20 lg:grid-cols-2">
        <div>
          <h2 className="text-3xl">Une licence, un territoire.</h2>
          <p className="mt-4 text-stone-600">
            Chaque licence ouvre une ou plusieurs régions. La restriction est appliquée par la base de données à
            chaque requête, pour la carte comme pour les exports et l&apos;API : aucune donnée hors périmètre ne
            quitte le serveur.
          </p>
          <p className="mt-4 text-stone-600">
            Les praticiens installés juste de l&apos;autre côté d&apos;une limite régionale restent comptés dans
            l&apos;offre accessible : vos habitants, eux, la franchissent.
          </p>
        </div>
        <div className="card">
          <p className="label">Par l&apos;API</p>
          <pre className="overflow-x-auto rounded bg-stone-900 p-4 text-xs leading-relaxed text-stone-100">
            {`curl -H "X-API-Key: dm_…" \\
  "https://votre-domaine/api/deserts?specialty=generaliste&region=76&radius_km=15"`}
          </pre>
          <p className="mt-4 text-sm text-stone-600">
            Mêmes résultats que la carte, en JSON, CSV, GeoJSON ou Shapefile pour vos outils SIG.
          </p>
        </div>
      </section>
    </>
  );
}
