/**
 * GOLD AI private backtest trigger.
 *
 * Required Worker bindings:
 *   GITHUB_TOKEN       Secret: fine-grained PAT scoped to dayan5946/gold-ai,
 *                      Actions permission: Read and write.
 *   GOLD_AI_ACCESS_KEY Secret: a long random password chosen by the owner.
 *   ALLOWED_ORIGIN     Variable: https://dayan5946.github.io
 *
 * Deploy this Worker separately; never put the GitHub token in index.html.
 */
const OWNER = "dayan5946";
const REPO = "gold-ai";
const WORKFLOW = "backtest.yml";
const API = "https://api.github.com";

function cors(origin, env) {
  const allowed = env.ALLOWED_ORIGIN;
  if (!allowed || origin !== allowed) return {};
  return {
    "Access-Control-Allow-Origin": allowed,
    "Access-Control-Allow-Methods": "POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, X-GOLD-AI-KEY",
    "Access-Control-Max-Age": "86400",
    "Vary": "Origin"
  };
}
function json(data, status, headers={}) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store", ...headers }
  });
}
export default {
  async fetch(request, env) {
    const origin = request.headers.get("Origin") || "";
    const headers = cors(origin, env);
    if (request.method === "OPTIONS") {
      if (!headers["Access-Control-Allow-Origin"]) return new Response(null, {status:403});
      return new Response(null, {status:204, headers});
    }
    if (origin !== env.ALLOWED_ORIGIN) return json({error:"Origin not allowed"},403);
    if (request.method !== "POST") return json({error:"Method not allowed"},405,headers);
    if (!env.GITHUB_TOKEN || !env.GOLD_AI_ACCESS_KEY || !env.ALLOWED_ORIGIN) {
      return json({error:"Worker secrets/configuration are incomplete"},500,headers);
    }
    const supplied = request.headers.get("X-GOLD-AI-KEY") || "";
    if (supplied.length !== env.GOLD_AI_ACCESS_KEY.length ||
        supplied !== env.GOLD_AI_ACCESS_KEY) return json({error:"کلید دسترسی نادرست است."},401,headers);

    let body;
    try { body = await request.json(); } catch { return json({error:"Invalid JSON"},400,headers); }
    if (body?.action !== "run-backtest") return json({error:"Unsupported action"},400,headers);

    const ghHeaders = {
      "Accept":"application/vnd.github+json",
      "Authorization":"Bearer " + env.GITHUB_TOKEN,
      "X-GitHub-Api-Version":"2022-11-28",
      "User-Agent":"GOLD-AI-Backtest-Trigger"
    };
    const runsResponse = await fetch(`${API}/repos/${OWNER}/${REPO}/actions/workflows/${WORKFLOW}/runs?per_page=5`, {headers:ghHeaders});
    if (!runsResponse.ok) return json({error:"GitHub status check failed: HTTP "+runsResponse.status},502,headers);
    const runs = await runsResponse.json();
    const recent = (runs.workflow_runs || []).find(run =>
      run.status === "queued" || run.status === "in_progress" ||
      (Date.now() - Date.parse(run.created_at) < 120000)
    );
    if (recent) return json({error:"یک بک‌تست همین حالا در صف یا در حال اجراست؛ کمی صبر کن.",run_id:recent.id},409,headers);

    const dispatch = await fetch(`${API}/repos/${OWNER}/${REPO}/actions/workflows/${WORKFLOW}/dispatches`, {
      method:"POST", headers:ghHeaders, body:JSON.stringify({ref:"main"})
    });
    if (dispatch.status !== 204) {
      const detail = await dispatch.text();
      return json({error:"GitHub dispatch failed: HTTP "+dispatch.status,detail:detail.slice(0,300)},502,headers);
    }
    return json({ok:true,message:"Backtest workflow dispatched"},202,headers);
  }
};
