import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: process.env.VITE_BACKEND_BASE_URL ?? "http://127.0.0.1:18000",
        changeOrigin: true,
        ws: true,
      },
    },
  },
});
