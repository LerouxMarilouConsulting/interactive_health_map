"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";

import TrendChart, { periodLabel } from "@/components/TrendChart";
import {
  api,
  type Explore,
  type ExploreRow,
  type History,
  type HistoryPoint,
  type Level,
  type Mode,
} from "@/lib/api";
import { logout, useSession } from "@/lib/useSession";

const LEVELS: { value: Level; label: string }[] = [
  { value: "commune", label: "Communes" },
  { value: "departement", label: "Départements" },
  { value: "region", label: "Régions" },
];
// Rayons pour lesquels l'historique mensuel est conservé (app/referentiel.py).
const RADII = [5, 10, 20];
const MAX_ROWS = 200;
// Le temps de trajet est exploré sur le réglage le plus courant ; la carte offre les autres.
const ISOCHRONE = { transport: "driving", minutes: 20 };
const MODES: Record<
  Mode,
  { label: string; column: (radius: number) => string }
> = {
  radius: {
    label: "Distance à vol d'oiseau",
    column: (radius) => `À moins de ${radius} km`,
  },
  isochrone: {
    label: "Temps de trajet (20 min en voiture)",
    column: () => "À moins de 20 min",
  },
  apl: { label: "APL (DREES)", column: () => "APL" },
};

interface Column {
  key: keyof ExploreRow;
  label: string;
  numeric?: boolean;
  format?: (row: ExploreRow) => string;
}

const number = (value: number | null | undefined, digits = 0) =>
  value == null
    ? "—"
    : value.toLocaleString("fr-FR", { maximumFractionDigits: digits });

function columnsFor(level: Level, valueLabel: string): Column[] {
  const shared: Column[] = [
    {
      key: "population",
      label: "Population",
      numeric: true,
      format: (r) => number(r.population),
    },
    {
      key: "practitioners",
      label: "Praticiens installés",
      numeric: true,
      format: (r) => number(r.practitioners),
    },
    {
      key: "density",
      label: "Pour 100 000 hab.",
      numeric: true,
      format: (r) => number(r.density, 1),
    },
  ];
  if (level === "commune") {
    return [
      { key: "name", label: "Commune" },
      { key: "departement", label: "Dép." },
      ...shared,
      {
        key: "value",
        label: valueLabel,
        numeric: true,
        format: (r) => number(r.value, 2),
      },
      {
        key: "desert",
        label: "Statut",
        format: (r) => (r.desert ? "Désert" : "Couvert"),
      },
    ];
  }
  return [
    { key: "name", label: level === "region" ? "Région" : "Département" },
    {
      key: "communes",
      label: "Communes",
      numeric: true,
      format: (r) => number(r.communes),
    },
    {
      key: "desert_communes",
      label: "En désert",
      numeric: true,
      format: (r) => number(r.desert_communes),
    },
    {
      key: "desert_population_pct",
      label: "Habitants en désert",
      numeric: true,
      format: (r) =>
        r.desert_population_pct == null
          ? "—"
          : `${number(r.desert_population_pct, 1)} %`,
    },
    ...shared,
  ];
}

function toCsv(columns: Column[], rows: ExploreRow[]): string {
  const cell = (value: unknown) =>
    `"${String(value ?? "").replace(/"/g, '""')}"`;
  const lines = [["code", ...columns.map((c) => c.label)].map(cell).join(";")];
  for (const row of rows)
    lines.push(
      [row.code, ...columns.map((c) => row[c.key])].map(cell).join(";"),
    );
  return "﻿" + lines.join("\n");
}

export default function ExplorerPage() {
  const me = useSession();

  const [level, setLevel] = useState<Level>("commune");
  const [mode, setMode] = useState<Mode>("radius");
  const [specialty, setSpecialty] = useState("generaliste");
  const [region, setRegion] = useState("");
  const [radius, setRadius] = useState(10);
  const [threshold, setThreshold] = useState(2);
  const [search, setSearch] = useState("");
  const [sort, setSort] = useState<{
    key: keyof ExploreRow;
    ascending: boolean;
  }>({ key: "name", ascending: true });

  const [data, setData] = useState<Explore | null>(null);
  const [history, setHistory] = useState<HistoryPoint[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (me?.regions.length === 1) setRegion(me.regions[0].code);
  }, [me]);

  const scope = useMemo(() => {
    const params = new URLSearchParams({ specialty, mode });
    if (mode === "radius") params.set("radius_km", String(radius));
    if (mode === "isochrone") {
      params.set("transport", ISOCHRONE.transport);
      params.set("minutes", String(ISOCHRONE.minutes));
    }
    // L'APL se mesure en consultations par habitant : on garde le seuil de référence de l'API.
    if (mode !== "apl") params.set("threshold", String(threshold));
    if (region) params.set("region", region);
    return params.toString();
  }, [specialty, mode, radius, threshold, region]);

  // Tableau.
  useEffect(() => {
    if (!me) return;
    const controller = new AbortController();
    api<Explore>(`/api/explore?${scope}&level=${level}`, {
      signal: controller.signal,
    })
      .then((result) => {
        setData(result);
        setError(null);
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        setData(null);
        setError(err instanceof Error ? err.message : "Erreur inattendue");
      });
    return () => controller.abort();
  }, [me, scope, level]);

  // Évolution : mêmes réglages que le tableau.
  const hasHistory = me?.features.history ?? false;
  useEffect(() => {
    if (!me || !hasHistory) return;
    const controller = new AbortController();
    api<History>(`/api/history?${scope}`, { signal: controller.signal })
      .then((result) => setHistory(result.points))
      .catch(() => {
        if (!controller.signal.aborted) setHistory([]);
      });
    return () => controller.abort();
  }, [me, hasHistory, scope]);

  const columns = useMemo(
    () => columnsFor(level, MODES[mode].column(radius)),
    [level, mode, radius],
  );

  const rows = useMemo(() => {
    if (!data || data.level !== level) return [];
    const needle = search.trim().toLowerCase();
    const filtered = needle
      ? data.rows.filter(
          (r) =>
            r.name.toLowerCase().includes(needle) ||
            r.code.toLowerCase().includes(needle),
        )
      : data.rows;
    const direction = sort.ascending ? 1 : -1;
    return [...filtered].sort((a, b) => {
      const x = a[sort.key];
      const y = b[sort.key];
      if (x == null || y == null) return x == null ? (y == null ? 0 : 1) : -1; // valeurs absentes en dernier
      if (typeof x === "string" && typeof y === "string")
        return direction * x.localeCompare(y, "fr");
      return direction * (Number(x) - Number(y));
    });
  }, [data, level, search, sort]);

  function selectMode(next: Mode) {
    setMode(next);
    // L'APL n'existe que pour certaines spécialités.
    if (
      next === "apl" &&
      !me?.specialties.find((s) => s.slug === specialty)?.has_apl
    ) {
      setSpecialty(me?.specialties.find((s) => s.has_apl)?.slug ?? specialty);
    }
  }

  function selectLevel(next: Level) {
    setLevel(next);
    setSort({ key: "name", ascending: true });
  }

  function sortBy(key: keyof ExploreRow) {
    // Premier clic : du plus grand au plus petit pour un nombre, de A à Z pour un nom.
    setSort((current) =>
      current.key === key
        ? { key, ascending: !current.ascending }
        : { key, ascending: key === "name" },
    );
  }

  function exportCsv() {
    const url = URL.createObjectURL(
      new Blob([toCsv(columns, rows)], { type: "text/csv;charset=utf-8" }),
    );
    const link = document.createElement("a");
    link.href = url;
    link.download = `exploration_${specialty}_${level}.csv`;
    link.click();
    URL.revokeObjectURL(url);
  }

  if (!me) return <p className="p-10 text-stone-500">Chargement…</p>;

  const first = history?.[0];
  const last = history?.[history.length - 1];
  const delta =
    first && last ? last.desert_communes - first.desert_communes : 0;

  return (
    <section className="mx-auto max-w-7xl space-y-6 px-6 py-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-sm text-stone-500">
            {me.label} · plan {me.plan_label}
          </p>
          <h1 className="mt-1 text-2xl">Explorer les indicateurs</h1>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link href="/dashboard" className="btn-ghost text-xs">
            Carte
          </Link>
          {me.features.exports && (
            <button
              onClick={exportCsv}
              className="btn-ghost text-xs"
              disabled={rows.length === 0}
            >
              Exporter le tableau (CSV)
            </button>
          )}
          <button onClick={logout} className="btn-ghost text-xs">
            Déconnexion
          </button>
        </div>
      </div>

      <div className="card flex flex-wrap gap-4 [&>div]:min-w-[13rem] [&>div]:flex-1">
        <div className="!min-w-[19rem]">
          <span className="label">Niveau</span>
          <div className="grid grid-cols-3 gap-1 text-xs">
            {LEVELS.map((option) => (
              <button
                key={option.value}
                onClick={() => selectLevel(option.value)}
                className={
                  "rounded px-1 py-2 transition " +
                  (level === option.value
                    ? "bg-brand-700 text-white"
                    : "border border-stone-200 hover:bg-stone-50")
                }
              >
                {option.label}
              </button>
            ))}
          </div>
        </div>
        <div>
          <label className="label" htmlFor="specialty">
            Spécialité
          </label>
          <select
            id="specialty"
            className="input"
            value={specialty}
            onChange={(e) => setSpecialty(e.target.value)}
          >
            {me.specialties
              .filter((s) => mode !== "apl" || s.has_apl)
              .map((s) => (
                <option key={s.slug} value={s.slug}>
                  {s.label}
                </option>
              ))}
          </select>
        </div>
        {me.regions.length > 1 && (
          <div>
            <label className="label" htmlFor="region">
              Région
            </label>
            <select
              id="region"
              className="input"
              value={region}
              onChange={(e) => setRegion(e.target.value)}
            >
              <option value="">Toutes mes régions</option>
              {me.regions.map((r) => (
                <option key={r.code} value={r.code}>
                  {r.label}
                </option>
              ))}
            </select>
          </div>
        )}
        {me.features.modes.length > 1 && (
          <div>
            <label className="label" htmlFor="mode">
              Indicateur
            </label>
            <select
              id="mode"
              className="input"
              value={mode}
              onChange={(e) => selectMode(e.target.value as Mode)}
            >
              {me.features.modes.map((m) => (
                <option key={m} value={m}>
                  {MODES[m].label}
                </option>
              ))}
            </select>
          </div>
        )}
        {mode === "radius" && (
          <div>
            <label className="label" htmlFor="radius">
              Rayon à vol d&apos;oiseau
            </label>
            <select
              id="radius"
              className="input"
              value={radius}
              onChange={(e) => setRadius(Number(e.target.value))}
            >
              {RADII.map((km) => (
                <option key={km} value={km}>
                  {km} km
                </option>
              ))}
            </select>
          </div>
        )}
        {mode !== "apl" && (
          <div>
            <label className="label" htmlFor="threshold">
              Seuil de désert
            </label>
            <select
              id="threshold"
              className="input"
              value={threshold}
              onChange={(e) => setThreshold(Number(e.target.value))}
            >
              {[1, 2, 3, 4, 5, 6, 8, 10].map((n) => (
                <option key={n} value={n}>
                  moins de {n} praticien{n > 1 ? "s" : ""}
                </option>
              ))}
            </select>
          </div>
        )}
      </div>

      <div className="card">
        <h2 className="text-lg">Évolution des communes en désert</h2>
        {!hasHistory ? (
          <p className="mt-2 text-sm text-stone-600">
            Le suivi mensuel n&apos;est pas inclus dans le plan {me.plan_label}.{" "}
            <Link href="/pricing" className="text-brand-700 underline">
              Voir les plans
            </Link>
          </p>
        ) : !history ? (
          <p className="mt-2 text-sm text-stone-500">Chargement…</p>
        ) : history.length < 2 ? (
          <p className="mt-2 text-sm text-stone-600">
            {history.length === 0
              ? "Aucun relevé pour l'instant."
              : `Un seul relevé pour l'instant (${periodLabel(history[0].period)}) : ${number(history[0].desert_communes)} commune${history[0].desert_communes > 1 ? "s" : ""} en désert.`}{" "}
            {mode === "apl"
              ? "L'APL est suivie par millésime publié par la DREES ; la courbe apparaît à partir du deuxième."
              : "Un relevé est enregistré à chaque import mensuel des praticiens ; la courbe apparaît à partir du deuxième."}
          </p>
        ) : (
          <>
            <p className="mt-1 text-sm text-stone-600">
              {number(last!.desert_communes)} commune{last!.desert_communes > 1 ? "s" : ""} en{" "}
              {periodLabel(last!.period)}, soit{" "}
              <strong
                className={
                  delta > 0 ? "text-desert" : delta < 0 ? "text-covered" : ""
                }
              >
                {delta > 0 ? "+" : ""}
                {number(delta)}
              </strong>{" "}
              depuis {periodLabel(first!.period)}.
              {last!.practitioners != null &&
                first!.practitioners != null &&
                ` Praticiens installés : ${number(first!.practitioners)} → ${number(last!.practitioners)}.`}
            </p>
            <div className="mt-3">
              <TrendChart points={history} />
            </div>
          </>
        )}
      </div>

      {error && (
        <p
          role="alert"
          className="rounded border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800"
        >
          {error}
        </p>
      )}

      <div>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <input
            type="search"
            className="input max-w-xs"
            placeholder="Rechercher un nom ou un code…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            aria-label="Rechercher dans le tableau"
          />
          <p className="text-sm text-stone-500">
            {number(rows.length)} ligne{rows.length > 1 ? "s" : ""}
            {rows.length > MAX_ROWS &&
              ` · les ${MAX_ROWS} premières sont affichées`}
            {rows.length > MAX_ROWS &&
              me.features.exports &&
              ", l'export les contient toutes"}
          </p>
        </div>
        <div className="card overflow-x-auto p-0">
          <table className="w-full text-sm">
            <thead className="border-b border-stone-200 bg-stone-50 text-xs uppercase tracking-wider text-stone-500">
              <tr>
                {columns.map((column) => (
                  <th
                    key={column.key}
                    className={
                      "px-4 py-3 " +
                      (column.numeric ? "text-right" : "text-left")
                    }
                    aria-sort={
                      sort.key === column.key
                        ? sort.ascending
                          ? "ascending"
                          : "descending"
                        : undefined
                    }
                  >
                    <button
                      onClick={() => sortBy(column.key)}
                      className="uppercase tracking-wider hover:text-stone-900"
                    >
                      {column.label}
                      {sort.key === column.key &&
                        (sort.ascending ? " ▲" : " ▼")}
                    </button>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.slice(0, MAX_ROWS).map((row) => (
                <tr
                  key={row.code}
                  className="border-b border-stone-100 last:border-0"
                >
                  {columns.map((column) => (
                    <td
                      key={column.key}
                      className={
                        "px-4 py-2 " +
                        (column.numeric ? "text-right tabular-nums " : "") +
                        (column.key === "desert"
                          ? row.desert
                            ? "font-medium text-desert"
                            : "text-covered"
                          : "")
                      }
                    >
                      {column.format
                        ? column.format(row)
                        : String(row[column.key] ?? "—")}
                      {column.key === "name" && level === "commune" && (
                        <span className="ml-2 text-xs text-stone-400">
                          {row.code}
                        </span>
                      )}
                    </td>
                  ))}
                </tr>
              ))}
              {rows.length === 0 && (
                <tr>
                  <td
                    colSpan={columns.length}
                    className="px-4 py-6 text-center text-stone-500"
                  >
                    {data ? "Aucune ligne ne correspond." : error ? "Données indisponibles." : "Chargement…"}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
