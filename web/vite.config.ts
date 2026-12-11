import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

// In development the page calls /api/* on its own origin and Vite forwards it to uvicorn, so there is
// no CORS to configure. In production FastAPI serves the built page itself (web/dist).
export default defineConfig({
  plugins: [react()],
  server: {
    // IPv4 explicitly: "localhost" can resolve to ::1 only, and uvicorn listens on 127.0.0.1.
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: { '/api': 'http://127.0.0.1:8000' },
  },
});
