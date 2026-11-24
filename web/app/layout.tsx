import "./globals.css";

import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "Déserts médicaux — cartographie de l'accès aux soins",
  description:
    "Carte de l'accès aux soins par commune, pour les ARS, les collectivités et les acteurs de santé.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="fr">
      <body className="flex min-h-screen flex-col">
        <header className="border-b border-stone-200 bg-white">
          <nav className="mx-auto flex max-w-7xl items-center justify-between px-6 py-4">
            <Link href="/" className="text-lg font-semibold text-brand-900">
              Déserts médicaux
            </Link>
            <div className="flex items-center gap-6 text-sm">
              <Link href="/pricing" className="text-stone-600 hover:text-stone-900">
                Tarifs
              </Link>
              <Link href="/dashboard" className="text-stone-600 hover:text-stone-900">
                Tableau de bord
              </Link>
              <Link href="/explorer" className="text-stone-600 hover:text-stone-900">
                Explorer
              </Link>
              <Link href="/login" className="btn-ghost">
                Connexion
              </Link>
            </div>
          </nav>
        </header>
        <main className="flex-1">{children}</main>
        <footer className="border-t border-stone-200 bg-white">
          <div className="mx-auto flex max-w-7xl flex-wrap justify-between gap-4 px-6 py-6 text-sm text-stone-500">
            <p>
              Données : Annuaire Santé (ANS), APL (DREES), API Géo, Géoplateforme (IGN), OpenStreetMap. Licence
              Ouverte 2.0 et ODbL.
            </p>
            <div className="flex gap-6">
              <a href="/api/docs" className="hover:text-stone-900">
                Documentation de l&apos;API
              </a>
              <Link href="/legal" className="hover:text-stone-900">
                Mentions légales
              </Link>
            </div>
          </div>
        </footer>
      </body>
    </html>
  );
}
