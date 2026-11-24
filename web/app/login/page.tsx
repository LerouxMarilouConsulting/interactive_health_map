"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { api, type Me } from "@/lib/api";

export default function LoginPage() {
  const router = useRouter();
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const me = await api<Me>("/api/session", { method: "POST", body: JSON.stringify({ api_key: key.trim() }) });
      router.push(me.is_admin ? "/admin" : "/dashboard");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Connexion impossible");
      setBusy(false);
    }
  }

  return (
    <section className="mx-auto max-w-md px-6 py-20">
      <form onSubmit={submit} className="card space-y-4">
        <div>
          <h1 className="text-2xl">Connexion</h1>
          <p className="mt-2 text-sm text-stone-600">Saisissez la clé API de votre licence.</p>
        </div>
        <div>
          <label className="label" htmlFor="api-key">
            Clé API
          </label>
          <input
            id="api-key"
            type="password"
            autoComplete="off"
            className="input font-mono"
            placeholder="dm_…"
            value={key}
            onChange={(event) => setKey(event.target.value)}
            required
            autoFocus
          />
        </div>
        {error && (
          <p role="alert" className="rounded bg-red-50 px-3 py-2 text-sm text-red-800">
            {error}
          </p>
        )}
        <button type="submit" className="btn-primary w-full" disabled={busy}>
          {busy ? "Vérification…" : "Se connecter"}
        </button>
        <p className="text-xs text-stone-500">
          La clé est conservée dans un cookie de session inaccessible aux scripts de la page.
        </p>
      </form>
    </section>
  );
}
