"use client";

import "leaflet/dist/leaflet.css";

import type { CircleMarker, LayerGroup, Map as LeafletMap } from "leaflet";
import { useEffect, useRef, useState } from "react";

import { api, type Commune, type Practitioner } from "@/lib/api";

const COLORS = { desert: "#a32d2d", fragile: "#d98a1c", covered: "#4f8a1d", unknown: "#a8a29e" };
// En dessous de ce niveau de zoom, afficher chaque praticien n'aurait pas de sens.
const PRACTITIONERS_MIN_ZOOM = 11;

function colorOf(commune: Commune, threshold: number): string {
  if (commune.value === null) return COLORS.unknown;
  if (commune.value < threshold) return COLORS.desert;
  if (commune.value < 2 * threshold) return COLORS.fragile;
  return COLORS.covered;
}

function escapeHtml(text: string): string {
  return text.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
}

interface Props {
  communes: Commune[];
  threshold: number;
  /** Libellé de la valeur affichée dans l'infobulle, ex. « praticiens à moins de 10 km ». */
  valueLabel: string;
  specialty: string;
  /** Change quand le territoire affiché change : la carte se recadre alors. */
  scopeKey: string;
}

export default function DesertMap({ communes, threshold, valueLabel, specialty, scopeKey }: Props) {
  const container = useRef<HTMLDivElement>(null);
  const map = useRef<LeafletMap | null>(null);
  const communeLayer = useRef<LayerGroup | null>(null);
  const practitionerLayer = useRef<LayerGroup | null>(null);
  const fittedScope = useRef<string | null>(null);
  const [ready, setReady] = useState(false);
  const [zoomedIn, setZoomedIn] = useState(false);

  // Création de la carte (Leaflet a besoin du navigateur : import dynamique).
  useEffect(() => {
    let cancelled = false;
    import("leaflet").then(({ default: L }) => {
      if (cancelled || !container.current || map.current) return;
      // Rendu sur canvas : indispensable pour afficher 35 000 communes de façon fluide.
      const instance = L.map(container.current, { preferCanvas: true }).setView([46.6, 2.5], 6);
      L.tileLayer("https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png", {
        attribution: "© OpenStreetMap, © CARTO",
        maxZoom: 16,
      }).addTo(instance);
      communeLayer.current = L.layerGroup().addTo(instance);
      practitionerLayer.current = L.layerGroup().addTo(instance);
      instance.on("zoomend", () => setZoomedIn(instance.getZoom() >= PRACTITIONERS_MIN_ZOOM));
      map.current = instance;
      setReady(true);
    });
    return () => {
      cancelled = true;
      map.current?.remove();
      map.current = null;
    };
  }, []);

  // Communes.
  useEffect(() => {
    if (!ready) return;
    let cancelled = false;
    import("leaflet").then(({ default: L }) => {
      const layer = communeLayer.current;
      if (cancelled || !layer || !map.current) return;
      layer.clearLayers();
      for (const commune of communes) {
        const color = colorOf(commune, threshold);
        const marker: CircleMarker = L.circleMarker([commune.lat, commune.lon], {
          radius: Math.max(3, Math.min(14, Math.sqrt(commune.population) / 60)),
          color,
          fillColor: color,
          fillOpacity: commune.desert ? 0.85 : 0.55,
          weight: 1,
        });
        // Contenu construit à l'ouverture seulement : pas de coût pour 35 000 marqueurs.
        marker.bindTooltip(
          () =>
            `<b>${escapeHtml(commune.name)}</b> (${escapeHtml(commune.departement)})<br>` +
            (commune.value === null
              ? "Pas de donnée"
              : `${commune.value.toLocaleString("fr-FR")} ${escapeHtml(valueLabel)}`) +
            `<br>${commune.population.toLocaleString("fr-FR")} habitants`,
          { sticky: true },
        );
        marker.addTo(layer);
      }
      if (communes.length > 0 && fittedScope.current !== scopeKey) {
        fittedScope.current = scopeKey;
        map.current.fitBounds(L.latLngBounds(communes.map((c) => [c.lat, c.lon])), { padding: [24, 24] });
      }
    });
    return () => {
      cancelled = true;
    };
  }, [ready, communes, threshold, valueLabel, scopeKey]);

  // Praticiens, une fois la carte suffisamment zoomée.
  useEffect(() => {
    const instance = map.current;
    const layer = practitionerLayer.current;
    if (!ready || !instance || !layer) return;
    if (!zoomedIn) {
      layer.clearLayers();
      return;
    }
    let cancelled = false;
    const load = async () => {
      const bounds = instance.getBounds();
      const query = new URLSearchParams({
        specialty,
        west: String(bounds.getWest()),
        south: String(bounds.getSouth()),
        east: String(bounds.getEast()),
        north: String(bounds.getNorth()),
      });
      try {
        const [practitioners, { default: L }] = await Promise.all([
          api<Practitioner[]>(`/api/practitioners?${query}`),
          import("leaflet"),
        ]);
        if (cancelled) return;
        layer.clearLayers();
        for (const p of practitioners) {
          L.circleMarker([p.lat, p.lon], { radius: 3, color: "#042c53", fillColor: "#185fa5", fillOpacity: 0.9, weight: 1 })
            .bindTooltip(
              `${escapeHtml(p.first_name)} ${escapeHtml(p.last_name)}<br>` +
                `${escapeHtml(p.address)}, ${escapeHtml(p.postal_code)} ${escapeHtml(p.city)}`,
            )
            .addTo(layer);
        }
      } catch {
        /* l'affichage des praticiens est un complément : on ignore l'échec */
      }
    };
    load();
    instance.on("moveend", load);
    return () => {
      cancelled = true;
      instance.off("moveend", load);
    };
  }, [ready, zoomedIn, specialty]);

  return (
    <div className="relative">
      <div ref={container} className="h-[620px] w-full rounded-lg border border-stone-200" />
      <div className="mt-3 flex flex-wrap items-center gap-x-5 gap-y-1 text-xs text-stone-600">
        <Legend color={COLORS.desert} label="Désert (sous le seuil)" />
        <Legend color={COLORS.fragile} label="Fragile (moins de 2 fois le seuil)" />
        <Legend color={COLORS.covered} label="Couvert" />
        <Legend color={COLORS.unknown} label="Sans donnée" />
        <Legend color="#185fa5" label="Praticiens (en zoomant)" />
      </div>
    </div>
  );
}

function Legend({ color, label }: { color: string; label: string }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className="inline-block h-3 w-3 rounded-full" style={{ backgroundColor: color }} />
      {label}
    </span>
  );
}
