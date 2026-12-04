import { cloudResearch } from '../../frontend/server/veritas/cloud-research.mjs';
export function POST(request: Request) { return cloudResearch(request, process.env); }
