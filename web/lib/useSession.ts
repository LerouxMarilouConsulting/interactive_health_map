"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { api, ApiError, type Me } from "./api";

/** Charge la licence courante ; renvoie vers /login si la session est absente. */
export function useSession(options: { adminOnly?: boolean } = {}): Me | null {
  const router = useRouter();
  const [me, setMe] = useState<Me | null>(null);
  const adminOnly = options.adminOnly ?? false;

  useEffect(() => {
    let cancelled = false;
    api<Me>("/api/me")
      .then((result) => {
        if (cancelled) return;
        if (adminOnly && !result.is_admin) router.replace("/dashboard");
        else setMe(result);
      })
      .catch((error) => {
        if (!cancelled && error instanceof ApiError && error.status === 401) router.replace("/login");
      });
    return () => {
      cancelled = true;
    };
  }, [router, adminOnly]);

  return me;
}

export async function logout(): Promise<void> {
  await api("/api/session", { method: "DELETE" }).catch(() => undefined);
  window.location.href = "/";
}
