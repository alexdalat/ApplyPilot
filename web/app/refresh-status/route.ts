import { connection } from "next/server";
import { refreshStatus } from "@/lib/refreshRun";

export async function GET() {
  // Answered per request: the build would otherwise prerender one reply.
  await connection();
  return Response.json(await refreshStatus());
}
