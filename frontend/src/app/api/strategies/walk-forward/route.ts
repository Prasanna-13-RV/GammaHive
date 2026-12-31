import type { NextRequest } from "next/server";

import { forwardStrategyResearch } from "@/lib/strategy-research";

export async function POST(request: NextRequest) {
  return forwardStrategyResearch(request, "walk-forward");
}
