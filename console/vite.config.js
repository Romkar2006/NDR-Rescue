import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Built files are served by FastAPI under /console (hash routing for pages).
export default defineConfig({
  base: "/console/",
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://localhost:8000",
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
});
