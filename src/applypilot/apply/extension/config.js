// Per-worker config — overwritten by setup_worker_profile() with the correct workerId
// and the per-install API token. This fallback (no workerId, no token) is what an
// unpacked load of the source directory gets; it cannot call the worker API.
globalThis.WORKER_CONFIG = { workerId: null, serverPort: 7380, apiToken: null };
