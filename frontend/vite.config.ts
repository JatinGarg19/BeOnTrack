import { hostname } from "node:os";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Reachable as http://<this-computer's-name>:5173 as well as localhost. Vite listens on all network interfaces, but only answers
// to the host names listed here (plus localhost and IP addresses), so another site cannot reach it through DNS rebinding.
// Add more names, e.g. a DNS alias, with BEONTRACK_ALLOWED_HOSTS=name1,name2 before `npm run dev`.
// The API stays on 127.0.0.1:8000 and is reached only through this server's /api proxy, so it is never exposed directly.
const machine = hostname();
const domain = process.env.USERDNSDOMAIN?.toLowerCase(); // set on Windows computers joined to a company domain
const allowedHosts = [
  machine,
  machine.toLowerCase(),
  ...(domain ? [`${machine.toLowerCase()}.${domain}`] : []),
  ...(process.env.BEONTRACK_ALLOWED_HOSTS ?? "").split(",").map((h) => h.trim()).filter(Boolean),
];

export default defineConfig({
  plugins: [react()],
  server: {
    host: true, // all interfaces, not only 127.0.0.1
    port: 5173,
    strictPort: true,
    allowedHosts,
    proxy: { "/api": "http://127.0.0.1:8000" },
  },
});
