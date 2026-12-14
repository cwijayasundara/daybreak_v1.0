import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const backend = `http://127.0.0.1:${process.env.DAYBREAK_PORT ?? "8000"}`;

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: { "/api": backend, "/apps": backend, "/sdk": backend },
  },
});
