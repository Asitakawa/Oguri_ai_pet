import { defineConfig, loadEnv } from "vite";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const target = env.OGURI_API_TARGET;
  const token = env.OGURI_API_TOKEN;

  return {
    base: "./",
    build: {
      outDir: "dist",
      emptyOutDir: true,
    },
    server: {
      port: 5173,
      ...(target && token
        ? {
            proxy: {
              "/api": {
                target,
                changeOrigin: false,
                headers: { "X-Management-Token": token },
              },
            },
          }
        : {}),
    },
  };
});
