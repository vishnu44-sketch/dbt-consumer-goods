// "" = same origin: the built page is served by the backend itself, so it calls /api/... there.
// `npm run dev` (port 3000) sets NEXT_PUBLIC_API_URL=http://localhost:8010 in .env.development.
export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "").replace(/\/+$/, "");

export const USE_MOCK = process.env.NEXT_PUBLIC_USE_MOCK === "true";

export const MAX_FILE_MB = 25;
