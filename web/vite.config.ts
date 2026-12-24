import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv, type Plugin } from "vite";

const REPO = fileURLToPath(new URL("..", import.meta.url));

export default defineConfig(({ mode }) => {
  // Only these leave .env, and only for the dev server. The build contains none of them.
  const env = loadEnv(mode, REPO, [
    "NATS_WEB_PASSWORD",
    "NATS_WEBSOCKET_PORT",
    "WEB_PORT",
  ]);
  return {
    plugins: [react(), devConfig(env)],
    envDir: false,
    server: {
      host: "127.0.0.1",
      port: Number(env.WEB_PORT || 5173),
      strictPort: true, // NATS accepts this origin only
    },
  };
});

/** Serves /config.json like the web container does. See web/nginx/. */
function devConfig(env: Record<string, string>): Plugin {
  return {
    name: "orderflow-dev-config",
    configureServer(server) {
      server.middlewares.use("/config.json", (_request, response) => {
        response.setHeader("Content-Type", "application/json");
        response.setHeader("Cache-Control", "no-store");
        response.end(
          JSON.stringify({
            natsUrl: `ws://127.0.0.1:${env.NATS_WEBSOCKET_PORT || 8080}`,
            password: env.NATS_WEB_PASSWORD ?? "",
          }),
        );
      });
    },
  };
}
