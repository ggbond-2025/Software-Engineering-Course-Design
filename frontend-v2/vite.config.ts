import { defineConfig } from 'vite'
import tailwindcss from '@tailwindcss/vite'

const target = `http://127.0.0.1:${process.env.SMART_HOME_PORT || 8000}`
const server = {
  host: '127.0.0.1',
  port: Number(process.env.SMART_HOME_V2_PORT || 8001),
  strictPort: true,
  // The backend uses the incoming Host port to scope session cookies.
  proxy: { '/api': { target }, '/ws': { target, ws: true } },
}

export default defineConfig({
  plugins: [tailwindcss()],
  cacheDir: process.env.QI_TEST_CACHE,
  define: {
    "import.meta.env.QI_LIVE": JSON.stringify(process.env.QI_LIVE === "1"),
    "import.meta.env.QI_SIM": JSON.stringify(process.env.QI_SIM || "8003"),
  },
  server, preview: server,
})
