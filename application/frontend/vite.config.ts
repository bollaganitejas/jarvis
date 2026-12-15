import fs from "node:fs";
import path from "node:path";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";

function syncToBackendStatic(): Plugin {
  return {
    name: "sync-to-backend-static",
    closeBundle() {
      const distDir = path.resolve(__dirname, "dist");
      const staticDir = path.resolve(__dirname, "../backend/src/jarvis/static");
      if (!fs.existsSync(distDir)) return;
      fs.rmSync(staticDir, { recursive: true, force: true });
      fs.cpSync(distDir, staticDir, { recursive: true });
    },
  };
}

export default defineConfig({
  plugins: [react(), tailwindcss(), syncToBackendStatic()],
  server: {
    port: 5173,
    proxy: {
      "/v1": { target: "http://127.0.0.1:8000", ws: true },
      "/api": { target: "http://127.0.0.1:8000" },
      "/health": { target: "http://127.0.0.1:8000" },
      "/metrics": { target: "http://127.0.0.1:8000" },
      "/.well-known": { target: "http://127.0.0.1:8000" },
      "/a2a": { target: "http://127.0.0.1:8000" },
    },
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
    rollupOptions: {
      output: {
        manualChunks: {
          "vendor-react": ["react", "react-dom", "react-router-dom", "zustand"],
          "vendor-icons": ["lucide-react"],
        },
      },
    },
  },
});
