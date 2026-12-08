import { connection } from "next/server";
import { readStatus } from "@/server/status";

export async function GET() {
  // Answered per request: the build would otherwise prerender one reply.
  await connection();
  return Response.json(await readStatus());
}
