"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { api, type AuditEntry, type License, type LicenseSecret } from "@/lib/api";
import { PLAN_LABELS, REGIONS } from "@/lib/referentiel";
import { logout, useSession } from "@/lib/useSession";

const ACTION_LABELS: Record<string, string> = {
  create: "Création",
  update: "Modification",
  rotate: "Rotation",
  revoke: "Révocation",
};

function formatDate(iso: string | null): string {
  return iso ? new Date(iso).toLocaleDateString("fr-FR", { day: "numeric", month: "short", year: "numeric" }) : "—";
}

function regionsLabel(codes: string[]): string {
  return codes.includes("*") ? "Toutes" : codes.map((code) => REGIONS[code] ?? code).join(", ");
}

function status(license: License): { label: string; className: string } {
  if (!license.active) return { label: "Révoquée", className: "bg-red-50 text-red-800" };
  if (license.expires_at && new Date(license.expires_at) <= new Date()) {
    return { label: "Expirée", className: "bg-stone-100 text-stone-600" };
  }
  if (license.expires_at) {
    return { label: `Expire le ${formatDate(license.expires_at)}`, className: "bg-amber-50 text-amber-900" };
  }
  return { label: "Active", className: "bg-green-50 text-green-800" };
}

export default function AdminPage() {
  const me = useSession({ adminOnly: true });
  const [licenses, setLicenses] = useState<License[]>([]);
  const [audit, setAudit] = useState<AuditEntry[]>([]);
  const [creating, setCreating] = useState(false);
  const [issued, setIssued] = useState<LicenseSecret | null>(null);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    const [list, log] = await Promise.all([
      api<License[]>("/api/admin/licenses"),
      api<AuditEntry[]>("/api/admin/audit?limit=30"),
    ]);
    setLicenses(list);
    setAudit(log);
  }, []);

  useEffect(() => {
    if (me) refresh().catch((err) => setError(err.message));
  }, [me, refresh]);

  /** Exécute une action, affiche son erreur éventuelle, puis recharge les listes. */
  async function run(action: () => Promise<void>) {
    setError(null);
    try {
      await action();
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erreur inattendue");
    }
  }

  function show(secret: LicenseSecret) {
    setIssued(secret);
    setCopied(false);
  }

  function create(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const regions = form.getAll("regions").map(String);
    const expires = String(form.get("expires_at") ?? "");
    run(async () => {
      const secret = await api<LicenseSecret>("/api/admin/licenses", {
        method: "POST",
        body: JSON.stringify({
          label: form.get("label"),
          plan: form.get("plan"),
          allowed_regions: form.get("all_regions") ? ["*"] : regions,
          contact_email: form.get("contact_email") || null,
          expires_at: expires ? new Date(`${expires}T23:59:59`).toISOString() : null,
        }),
      });
      show(secret);
      setCreating(false);
    });
  }

  function rotate(license: License) {
    if (!confirm(`Émettre une nouvelle clé pour « ${license.label} » ?\nL'ancienne clé restera valable 24 heures.`)) return;
    run(async () => show(await api<LicenseSecret>(`/api/admin/licenses/${license.key_prefix}/rotate`, { method: "POST" })));
  }

  function revoke(license: License) {
    if (!confirm(`Révoquer « ${license.label} » ?\nLa clé cessera de fonctionner immédiatement.`)) return;
    run(() => api(`/api/admin/licenses/${license.key_prefix}`, { method: "DELETE" }));
  }

  if (!me) return <p className="p-10 text-stone-500">Chargement…</p>;

  return (
    <section className="mx-auto max-w-7xl space-y-6 px-6 py-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-sm text-stone-500">Administration</p>
          <h1 className="mt-1 text-2xl">Licences</h1>
        </div>
        <div className="flex gap-2">
          <Link href="/dashboard" className="btn-ghost text-xs">
            Tableau de bord
          </Link>
          <button onClick={logout} className="btn-ghost text-xs">
            Déconnexion
          </button>
          <button onClick={() => setCreating(true)} className="btn-primary">
            Nouvelle licence
          </button>
        </div>
      </div>

      {error && (
        <p role="alert" className="rounded border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
          {error}
        </p>
      )}

      {issued && (
        <div className="card border-brand-500 bg-brand-50">
          <p className="font-medium">Clé de « {issued.license.label} »</p>
          <p className="mt-1 text-sm text-stone-700">
            Copiez-la maintenant et transmettez-la par un canal sûr : elle ne sera plus jamais affichée.
          </p>
          <code className="mt-3 block break-all rounded bg-white p-3 font-mono text-sm">{issued.api_key}</code>
          <div className="mt-3 flex gap-2">
            <button
              className="btn-primary text-xs"
              onClick={() => navigator.clipboard.writeText(issued.api_key).then(() => setCopied(true))}
            >
              {copied ? "Copiée" : "Copier"}
            </button>
            <button className="btn-ghost text-xs" onClick={() => setIssued(null)}>
              J&apos;ai noté la clé
            </button>
          </div>
        </div>
      )}

      {creating && (
        <form onSubmit={create} className="card space-y-4">
          <h2 className="text-lg">Nouvelle licence</h2>
          <div className="grid gap-4 md:grid-cols-2">
            <div>
              <label className="label" htmlFor="label">
                Titulaire
              </label>
              <input id="label" name="label" className="input" required maxLength={200} placeholder="ARS Bretagne" />
            </div>
            <div>
              <label className="label" htmlFor="plan">
                Plan
              </label>
              <select id="plan" name="plan" className="input" defaultValue="ars">
                {Object.entries(PLAN_LABELS).map(([slug, label]) => (
                  <option key={slug} value={slug}>
                    {label}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="label" htmlFor="contact_email">
                Contact (facultatif)
              </label>
              <input id="contact_email" name="contact_email" type="email" className="input" />
            </div>
            <div>
              <label className="label" htmlFor="expires_at">
                Date de fin (facultative)
              </label>
              <input id="expires_at" name="expires_at" type="date" className="input" />
            </div>
          </div>
          <fieldset>
            <legend className="label">Régions autorisées</legend>
            <label className="mb-2 flex items-center gap-2 text-sm font-medium text-brand-700">
              <input type="checkbox" name="all_regions" /> Toutes les régions
            </label>
            <div className="grid grid-cols-2 gap-x-4 gap-y-1 sm:grid-cols-3">
              {Object.entries(REGIONS).map(([code, label]) => (
                <label key={code} className="flex items-center gap-2 text-sm">
                  <input type="checkbox" name="regions" value={code} /> {label}
                </label>
              ))}
            </div>
          </fieldset>
          <div className="flex gap-2">
            <button type="submit" className="btn-primary">
              Créer
            </button>
            <button type="button" className="btn-ghost" onClick={() => setCreating(false)}>
              Annuler
            </button>
          </div>
        </form>
      )}

      <div className="card overflow-x-auto p-0">
        <table className="w-full text-sm">
          <thead className="border-b border-stone-200 bg-stone-50 text-left text-xs uppercase tracking-wider text-stone-500">
            <tr>
              <th className="px-4 py-3">Titulaire</th>
              <th className="px-4 py-3">Plan</th>
              <th className="px-4 py-3">Régions</th>
              <th className="px-4 py-3">Clé</th>
              <th className="px-4 py-3">État</th>
              <th className="px-4 py-3 text-right">Actions</th>
            </tr>
          </thead>
          <tbody>
            {licenses.map((license) => {
              const state = status(license);
              return (
                <tr key={license.key_prefix} className="border-b border-stone-100 last:border-0">
                  <td className="px-4 py-3">
                    <p className="font-medium">{license.label}</p>
                    <p className="text-xs text-stone-500">
                      {license.contact_email ?? "—"} · créée le {formatDate(license.created_at)}
                    </p>
                  </td>
                  <td className="px-4 py-3">{PLAN_LABELS[license.plan] ?? license.plan}</td>
                  <td className="max-w-xs px-4 py-3 text-xs">{regionsLabel(license.allowed_regions)}</td>
                  <td className="px-4 py-3 font-mono text-xs text-stone-500">{license.key_prefix}_…</td>
                  <td className="px-4 py-3">
                    <span className={"whitespace-nowrap rounded px-2 py-0.5 text-xs font-medium " + state.className}>
                      {state.label}
                    </span>
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 text-right">
                    <button className="btn-ghost mr-2 px-3 py-1 text-xs" disabled={!license.active} onClick={() => rotate(license)}>
                      Nouvelle clé
                    </button>
                    <button
                      className="btn border border-red-200 px-3 py-1 text-xs text-red-700 hover:bg-red-50"
                      disabled={!license.active}
                      onClick={() => revoke(license)}
                    >
                      Révoquer
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <div>
        <h2 className="mb-3 text-lg">Journal d&apos;audit</h2>
        <div className="card overflow-x-auto p-0">
          <table className="w-full text-sm">
            <tbody>
              {audit.map((entry, index) => (
                <tr key={index} className="border-b border-stone-100 last:border-0">
                  <td className="whitespace-nowrap px-4 py-2 text-xs text-stone-500">
                    {new Date(entry.at).toLocaleString("fr-FR")}
                  </td>
                  <td className="px-4 py-2">{ACTION_LABELS[entry.action] ?? entry.action}</td>
                  <td className="px-4 py-2 font-mono text-xs">{entry.target}</td>
                  <td className="px-4 py-2 text-xs text-stone-600">{entry.details}</td>
                  <td className="px-4 py-2 text-right font-mono text-xs text-stone-400">par {entry.actor}</td>
                </tr>
              ))}
              {audit.length === 0 && (
                <tr>
                  <td className="px-4 py-3 text-sm text-stone-500">Aucune action enregistrée.</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
