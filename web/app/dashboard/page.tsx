"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";

import { api, type DataSource, type DesertMap as DesertMapData, type Mode, type Transport } from "@/lib/api";
import { logout, useSession } from "@/lib/useSession";

// Leaflet manipule `window` : la carte n'est rendue que dans le navigateur.
const DesertMap = dynamic(() => import("@/components/DesertMap"), {
  ssr: false,
  loading: () => <div className="h-[620px] rounded-lg border border-stone-200 bg-stone-100" />,
});

const MODES: { value: Mode; label: string }[] = [
  { value: "radius", label: "Rayon" },
  { value: "isochrone", label: "Temps de trajet" },
  { value: "apl", label: "APL DREES" },
];
const TRANSPORTS: { value: Transport; label: string }[] = [
  { value: "driving", label: "Voiture" },
  { value: "cycling", label: "Vélo" },
  { value: "walking", label: "À pied" },
];
const DEFAULT_THRESHOLD: Record<Mode, number> = { radius: 2, isochrone: 2, apl: 2.5 };

/** Renvoie `value` une fois qu'elle a cessé de changer depuis `delay` ms. */
function useDebounced<T>(value: T, delay = 300): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);
  return debounced;
}

export default function DashboardPage() {
  const me = useSession();

  const [mode, setMode] = useState<Mode>("radius");
  const [specialty, setSpecialty] = useState("generaliste");
  const [region, setRegion] = useState("");
  const [radius, setRadius] = useState(10);
  const [transport, setTransport] = useState<Transport>("driving");
  const [minutes, setMinutes] = useState(20);
  const [horizon, setHorizon] = useState(0);
  const [threshold, setThreshold] = useState(DEFAULT_THRESHOLD.radius);

  const [data, setData] = useState<DesertMapData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [freshness, setFreshness] = useState<string | null>(null);

  // Date des données sur les praticiens : celle de leur publication si elle est
  // connue, sinon celle de l'import.
  useEffect(() => {
    if (!me) return;
    api<DataSource[]>("/api/sources")
      .then((sources) => {
        const rpps = sources.find((source) => source.name === "rpps");
        if (!rpps) return;
        const day = new Date(rpps.source_date ?? rpps.imported_at);
        setFreshness(day.toLocaleDateString("fr-FR", { day: "numeric", month: "long", year: "numeric" }));
      })
      .catch(() => undefined);
  }, [me]);

  // Une licence mono-région n'a pas de choix de région à faire.
  useEffect(() => {
    if (me?.regions.length === 1) setRegion(me.regions[0].code);
  }, [me]);

  const specialtyInfo = me?.specialties.find((s) => s.slug === specialty);

  function selectMode(next: Mode) {
    setMode(next);
    setThreshold(DEFAULT_THRESHOLD[next]);
  }

  function selectSpecialty(next: string) {
    setSpecialty(next);
    // L'APL n'existe que pour certaines spécialités.
    if (mode === "apl" && !me?.specialties.find((s) => s.slug === next)?.has_apl) selectMode("radius");
  }

  const query = useMemo(() => {
    const params = new URLSearchParams({ specialty, mode, threshold: String(threshold) });
    if (region) params.set("region", region);
    if (mode === "radius") params.set("radius_km", String(radius));
    if (mode === "isochrone") {
      params.set("transport", transport);
      params.set("minutes", String(minutes));
    }
    if (mode !== "apl" && horizon > 0) params.set("years_ahead", String(horizon));
    return params.toString();
  }, [specialty, mode, threshold, region, radius, transport, minutes, horizon]);

  // Les curseurs émettent une valeur à chaque pixel : on attend qu'ils se posent.
  const settledQuery = useDebounced(query);

  useEffect(() => {
    if (!me) return;
    const controller = new AbortController();
    setLoading(true);
    api<DesertMapData>(`/api/deserts?${settledQuery}`, { signal: controller.signal })
      .then((result) => {
        setData(result);
        setError(null);
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        setError(err instanceof Error ? err.message : "Erreur inattendue");
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    // Une nouvelle requête annule la précédente : pas de réponse périmée affichée.
    return () => controller.abort();
  }, [me, settledQuery]);

  if (!me) return <p className="p-10 text-stone-500">Chargement…</p>;

  const valueLabel =
    mode === "apl"
      ? "consultations accessibles par an et par habitant"
      : mode === "radius"
        ? `praticien(s) à moins de ${radius} km`
        : `praticien(s) à moins de ${minutes} min`;
  const stats = data?.stats;

  return (
    <section className="mx-auto max-w-7xl px-6 py-8">
      <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-sm text-stone-500">
            {me.label} · plan {me.plan_label} · {me.regions.length} région{me.regions.length > 1 ? "s" : ""}
            {freshness && ` · praticiens à jour au ${freshness}`}
          </p>
          <h1 className="mt-1 text-2xl">Accès aux soins par commune</h1>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {me.features.exports &&
            (["csv", "geojson", "shp.zip"] as const).map((format) => (
              <a key={format} href={`/api/export/deserts.${format}?${query}`} className="btn-ghost text-xs">
                Export {format === "shp.zip" ? "Shapefile" : format === "csv" ? "CSV" : "GeoJSON"}
              </a>
            ))}
          {me.is_admin && (
            <Link href="/admin" className="btn-ghost text-xs">
              Administration
            </Link>
          )}
          <button onClick={logout} className="btn-ghost text-xs">
            Déconnexion
          </button>
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-[320px_1fr]">
        <aside className="card h-fit space-y-5">
          <div>
            <span className="label">Méthode</span>
            <div className="grid grid-cols-3 gap-1 text-xs">
              {MODES.map((option) => {
                const allowed =
                  me.features.modes.includes(option.value) && (option.value !== "apl" || !!specialtyInfo?.has_apl);
                return (
                  <button
                    key={option.value}
                    onClick={() => selectMode(option.value)}
                    disabled={!allowed}
                    title={allowed ? undefined : "Non disponible pour ce plan ou cette spécialité"}
                    className={
                      "rounded px-2 py-1.5 transition disabled:cursor-not-allowed disabled:opacity-40 " +
                      (mode === option.value
                        ? "bg-brand-700 text-white"
                        : "border border-stone-200 hover:bg-stone-50")
                    }
                  >
                    {option.label}
                  </button>
                );
              })}
            </div>
          </div>

          {me.regions.length > 1 && (
            <div>
              <label className="label" htmlFor="region">
                Région
              </label>
              <select id="region" className="input" value={region} onChange={(e) => setRegion(e.target.value)}>
                <option value="">Toutes mes régions</option>
                {me.regions.map((r) => (
                  <option key={r.code} value={r.code}>
                    {r.label}
                  </option>
                ))}
              </select>
            </div>
          )}

          <div>
            <label className="label" htmlFor="specialty">
              Spécialité
            </label>
            <select id="specialty" className="input" value={specialty} onChange={(e) => selectSpecialty(e.target.value)}>
              {me.specialties.map((s) => (
                <option key={s.slug} value={s.slug}>
                  {s.label}
                </option>
              ))}
            </select>
          </div>

          {mode === "radius" && (
            <Slider label="Rayon à vol d'oiseau" value={radius} onChange={setRadius} min={1} max={50} suffix=" km" />
          )}

          {mode === "isochrone" && (
            <>
              <div>
                <label className="label" htmlFor="transport">
                  Mode de transport
                </label>
                <select
                  id="transport"
                  className="input"
                  value={transport}
                  onChange={(e) => setTransport(e.target.value as Transport)}
                >
                  {TRANSPORTS.map((t) => (
                    <option key={t.value} value={t.value}>
                      {t.label}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="label" htmlFor="minutes">
                  Temps de trajet
                </label>
                <select
                  id="minutes"
                  className="input"
                  value={minutes}
                  onChange={(e) => setMinutes(Number(e.target.value))}
                >
                  {[10, 20, 30].map((m) => (
                    <option key={m} value={m}>
                      {m} minutes
                    </option>
                  ))}
                </select>
              </div>
            </>
          )}

          {mode === "apl" ? (
            <Slider
              label="Seuil de désert (APL)"
              value={threshold}
              onChange={setThreshold}
              min={0.5}
              max={5}
              step={0.1}
            />
          ) : (
            <Slider label="Seuil de désert (praticiens)" value={threshold} onChange={setThreshold} min={1} max={10} />
          )}

          {mode !== "apl" && (
            <div className="border-t border-stone-200 pt-4">
              <Slider
                label="Horizon de projection"
                value={horizon}
                onChange={setHorizon}
                min={0}
                max={15}
                suffix=" ans"
                disabled={!me.features.projection}
              />
              <p className="mt-1 text-xs text-stone-500">
                {me.features.projection
                  ? "Estime l'offre restante après les départs en retraite. Modèle indicatif."
                  : `Non inclus dans le plan ${me.plan_label}.`}
              </p>
            </div>
          )}
        </aside>

        <div className="space-y-4">
          {error && (
            <p role="alert" className="rounded border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
              {error}
            </p>
          )}

          <div className={"grid grid-cols-2 gap-3 md:grid-cols-4 " + (loading ? "opacity-60" : "")}>
            <Stat label="Communes en désert" value={stats ? stats.desert_communes.toLocaleString("fr-FR") : "—"} tone="bad" />
            <Stat
              label="Habitants concernés"
              value={stats ? stats.desert_population.toLocaleString("fr-FR") : "—"}
              tone="bad"
            />
            <Stat
              label="Population couverte"
              value={stats?.coverage_pct != null ? `${stats.coverage_pct.toLocaleString("fr-FR")} %` : "—"}
              tone="good"
            />
            <Stat
              label={data && data.years_ahead > 0 ? `Praticiens dans ${data.years_ahead} ans` : "Praticiens du territoire"}
              value={
                stats
                  ? Math.round(
                      data && data.years_ahead > 0 ? stats.practitioners_projected : stats.practitioners,
                    ).toLocaleString("fr-FR")
                  : "—"
              }
              hint={
                data && data.years_ahead > 0 && stats
                  ? `${stats.practitioners.toLocaleString("fr-FR")} aujourd'hui`
                  : undefined
              }
            />
          </div>

          {stats && stats.communes_without_data > 0 && (
            <p className="text-xs text-stone-500">
              {stats.communes_without_data.toLocaleString("fr-FR")} commune(s) sans donnée, exclues des totaux.
            </p>
          )}

          <DesertMap
            communes={data?.communes ?? []}
            threshold={data?.threshold ?? threshold}
            valueLabel={valueLabel}
            specialty={specialty}
            scopeKey={region || "toutes"}
          />
        </div>
      </div>
    </section>
  );
}

function Slider(props: {
  label: string;
  value: number;
  onChange: (value: number) => void;
  min: number;
  max: number;
  step?: number;
  suffix?: string;
  disabled?: boolean;
}) {
  const id = props.label.replace(/\W+/g, "-").toLowerCase();
  return (
    <div>
      <label htmlFor={id} className="label flex items-center justify-between">
        <span>{props.label}</span>
        <span className="font-mono normal-case text-stone-800">
          {props.value.toLocaleString("fr-FR")}
          {props.suffix}
        </span>
      </label>
      <input
        id={id}
        type="range"
        className="w-full accent-brand-700 disabled:opacity-40"
        min={props.min}
        max={props.max}
        step={props.step ?? 1}
        value={props.value}
        disabled={props.disabled}
        onChange={(e) => props.onChange(Number(e.target.value))}
      />
    </div>
  );
}

function Stat({ label, value, tone, hint }: { label: string; value: string; tone?: "bad" | "good"; hint?: string }) {
  const color = tone === "bad" ? "text-desert" : tone === "good" ? "text-covered" : "text-stone-900";
  return (
    <div className="rounded-lg bg-stone-100 p-3">
      <p className="text-xs uppercase tracking-wider text-stone-500">{label}</p>
      <p className={"mt-1 text-2xl font-semibold tabular-nums " + color}>{value}</p>
      {hint && <p className="text-xs text-stone-500">{hint}</p>}
    </div>
  );
}
