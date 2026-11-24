/** @type {import('next').NextConfig} */
const nextConfig = {
  // Sortie autonome : un serveur Node minimal, adapté à une image Docker légère.
  output: "standalone",
  poweredByHeader: false,
  async rewrites() {
    // En production, Caddy route /api vers l'API avant que la requête n'arrive ici.
    if (process.env.NODE_ENV === "production") return [];
    // En développement, on relaie vers l'API locale : même origine, donc le
    // cookie de session fonctionne sans configuration CORS.
    const target = process.env.API_URL ?? "http://localhost:8000";
    return [{ source: "/api/:path*", destination: `${target}/api/:path*` }];
  },
};

export default nextConfig;
