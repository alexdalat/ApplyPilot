import "server-only";

export const DASHBOARD_MODULE = "applypilot.dashboard";

function required(name: string): string {
  const value = process.env[name];
  if (!value)
    throw new Error(
      `${name} is not set; start the app with \`applypilot dashboard\``,
    );
  return value;
}

export function dataDir(): string {
  return required("APPLYPILOT_WEB_DATA");
}

export function pythonBin(): string {
  return required("APPLYPILOT_PYTHON");
}

export function initialMinScore(): number {
  const raw = process.env.APPLYPILOT_MIN_SCORE;
  if (raw === undefined || !/^\d+$/.test(raw))
    throw new Error(`APPLYPILOT_MIN_SCORE must be a whole number, got ${raw}`);
  return Number(raw);
}
