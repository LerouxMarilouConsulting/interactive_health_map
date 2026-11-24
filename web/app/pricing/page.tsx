import Link from "next/link";

import { PLANS } from "@/lib/referentiel";

export const metadata = { title: "Tarifs — Déserts médicaux" };

export default function PricingPage() {
  return (
    <section className="mx-auto max-w-7xl px-6 py-16">
      <div className="mx-auto max-w-2xl text-center">
        <h1 className="text-4xl">Un tarif par périmètre</h1>
        <p className="mt-4 text-stone-600">
          Vous payez pour le territoire que vous suivez. Les prix sont indicatifs et hors taxes.
        </p>
      </div>

      <div className="mt-14 grid gap-6 md:grid-cols-2 xl:grid-cols-5">
        {PLANS.map((plan) => (
          <div
            key={plan.slug}
            className={"card flex flex-col " + (plan.highlighted ? "border-brand-500 ring-2 ring-brand-100" : "")}
          >
            <h2 className="text-lg">{plan.label}</h2>
            <p className="mt-1 min-h-10 text-sm text-stone-500">{plan.audience}</p>
            <p className="mt-6 text-3xl font-semibold">{plan.price}</p>
            <p className="text-sm text-stone-500">{plan.period}</p>
            <ul className="mt-6 flex-1 space-y-2 text-sm text-stone-700">
              {plan.features.map((feature) => (
                <li key={feature} className="flex gap-2">
                  <span aria-hidden className="text-brand-700">
                    ✓
                  </span>
                  {feature}
                </li>
              ))}
            </ul>
            <Link href="/login" className={"mt-8 " + (plan.highlighted ? "btn-primary" : "btn-ghost")}>
              {plan.slug === "free" ? "Essayer" : "Nous contacter"}
            </Link>
          </div>
        ))}
      </div>
    </section>
  );
}
