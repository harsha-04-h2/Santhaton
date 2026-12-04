import { cloudResearch } from '../../frontend/server/veritas/cloud-research.mjs';
export function GET(request: Request) { return cloudResearch(request, process.env); }
