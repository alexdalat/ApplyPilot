const REFRESH_ON_START = "1";

export async function register() {
  // `applypilot dashboard` sets the flag when it serves the previous snapshot at once; a build never has it.
  if (
    process.env.NEXT_RUNTIME === "nodejs" &&
    process.env.APPLYPILOT_REFRESH_ON_START === REFRESH_ON_START
  ) {
    const { startRun } = await import("./server/runs/spawnRun");
    // Not awaited: the server answers requests while the run starts; the Runs page shows how it went.
    void startRun("refresh").then((result) => {
      if ("error" in result)
        console.error(`Refresh at start failed: ${result.error}`);
    });
  }
}
