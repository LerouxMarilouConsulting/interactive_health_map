import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        brand: { 50: "#eef4fb", 100: "#d9e6f5", 500: "#185fa5", 700: "#0c447c", 900: "#042c53" },
        // Les trois états d'une commune sur la carte.
        desert: "#a32d2d",
        fragile: "#d98a1c",
        covered: "#4f8a1d",
      },
    },
  },
  plugins: [],
};

export default config;
