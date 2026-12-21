// Celio-Client src/environments/environment, pointed at the local Celio-Server.
export const environment = { production: false, apiUrl: globalThis.CELIO_URL ?? process.env.CELIO_URL ?? 'http://127.0.0.1:443' };
