import { Bug, CheckCircle2, Crosshair, FileText, Lock, Play, Plus, ShieldAlert } from "lucide-react";
import { useEffect, useState } from "react";
import { jarvisApi } from "../../lib/api";
import type {
  SecurityEngagement,
  SecurityFinding,
  SecurityProgram,
  SecurityReportItem,
} from "../../lib/types";
import { useAppStore } from "../../store";

interface Props {
  section?: "overview" | "programs" | "engagements" | "findings" | "reports";
}

export function SecurityDashboard({ section = "overview" }: Props) {
  const [programs, setPrograms] = useState<SecurityProgram[]>([]);
  const [engagements, setEngagements] = useState<SecurityEngagement[]>([]);
  const [findings, setFindings] = useState<SecurityFinding[]>([]);
  const [reports, setReports] = useState<SecurityReportItem[]>([]);
  const [domains, setDomains] = useState<string[]>([
    "web_api",
    "ai_llm",
    "source_code",
    "smart_contract",
    "mobile",
    "cloud",
    "iot",
  ]);
  const [summary, setSummary] = useState<{
    programs: number;
    engagements: number;
    findings: number;
    reports: number;
    by_severity: Record<string, number>;
  } | null>(null);

  // Forms
  const [progName, setProgName] = useState("");
  const [progType, setProgType] = useState("local_lab");
  const [progDomains, setProgDomains] = useState("127.0.0.1, localhost");
  const [progExcl, setProgExcl] = useState("prod.external.com");
  const [progRepos, setProgRepos] = useState("");

  const [scopeProgramId, setScopeProgramId] = useState("");
  const [scopeTarget, setScopeTarget] = useState("http://127.0.0.1:3000");
  const [scopeDomain, setScopeDomain] = useState("web_api");
  const [scopeArtifact, setScopeArtifact] = useState("");
  const [scopeResult, setScopeResult] = useState<{ allowed: boolean; reason: string } | null>(null);
  const [pendingApprovalId, setPendingApprovalId] = useState<string | null>(null);
  const [pendingAnalyze, setPendingAnalyze] = useState(false);

  const [findingEngId, setFindingEngId] = useState("");
  const [findingSev, setFindingSev] = useState("medium");
  const [findingTitle, setFindingTitle] = useState("");
  const [findingDesc, setFindingDesc] = useState("");
  const [activeReport, setActiveReport] = useState<SecurityReportItem | null>(null);

  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const refreshApprovals = useAppStore((s) => s.refreshApprovals);

  const load = async () => {
    try {
      const [ov, pr, en, fn, rp] = await Promise.all([
        jarvisApi.securityOverview(),
        jarvisApi.securityPrograms(),
        jarvisApi.securityEngagements(),
        jarvisApi.securityFindings(),
        jarvisApi.securityReports(),
      ]);
      setSummary(ov.summary);
      setDomains(ov.domains);
      setPrograms(pr.programs);
      setEngagements(en.engagements);
      setFindings(fn.findings);
      setReports(rp.reports);
      if (!scopeProgramId && pr.programs.length > 0) setScopeProgramId(pr.programs[0].id);
      if (!findingEngId && en.engagements.length > 0) setFindingEngId(en.engagements[0].id);
      setErr("");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed loading security workspace");
    }
  };

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const createProgram = async () => {
    if (!progName.trim()) return;
    setErr("");
    setMsg("");
    try {
      const created = await jarvisApi.createSecurityProgram({
        name: progName.trim(),
        program_type: progType,
        authorized_by: "owner",
        domains: progDomains.split(",").map((s) => s.trim()).filter(Boolean),
        repo_paths: progRepos.split(",").map((s) => s.trim()).filter(Boolean),
        excluded_targets: progExcl.split(",").map((s) => s.trim()).filter(Boolean),
      });
      setScopeProgramId(created.id);
      setProgName("");
      setMsg(`Registered authorized program '${created.name}'.`);
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed creating program");
    }
  };

  const checkScope = async () => {
    if (!scopeProgramId) return;
    setErr("");
    try {
      const res = await jarvisApi.checkSecurityScope({
        program_id: scopeProgramId,
        target: scopeTarget,
        domain: scopeDomain,
      });
      setScopeResult(res);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Scope check failed");
    }
  };

  const startEngagement = async (approvedId?: string) => {
    if (!scopeProgramId) return;
    setErr("");
    setMsg("");
    try {
      const res = await jarvisApi.startSecurityEngagement({
        program_id: scopeProgramId,
        domain: scopeDomain,
        target: scopeTarget,
        approved_id: approvedId,
      });
      if (res.approval_required && res.approval_id) {
        setPendingApprovalId(res.approval_id);
        setMsg(`HITL authorization required (approval ${res.approval_id}) before scanning target.`);
        await refreshApprovals();
        return;
      }
      setPendingApprovalId(null);
      setFindingEngId(res.id);
      setMsg(`Started authorized ${res.domain} engagement (${res.id}).`);
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Engagement blocked");
    }
  };

  const approveAndStart = async () => {
    if (!pendingApprovalId) return;
    await jarvisApi.resolveApproval(pendingApprovalId, true);
    await refreshApprovals();
    if (pendingAnalyze) {
      await runAnalyzer(pendingApprovalId);
    } else {
      await startEngagement(pendingApprovalId);
    }
  };

  const runAnalyzer = async (approvedId?: string) => {
    if (!scopeProgramId) return;
    setErr("");
    setMsg("");
    try {
      const res = await jarvisApi.analyzeSecurityDomain({
        program_id: scopeProgramId,
        domain: scopeDomain,
        target: scopeTarget,
        artifact: scopeArtifact,
        approved_id: approvedId,
      });
      if (res.approval_required && res.approval_id) {
        setPendingAnalyze(true);
        setPendingApprovalId(res.approval_id);
        setMsg(`HITL authorization required (approval ${res.approval_id}) before analyzing.`);
        await refreshApprovals();
        return;
      }
      setPendingAnalyze(false);
      setPendingApprovalId(null);
      if (res.engagement) setFindingEngId(res.engagement.id);
      setMsg(`Completed ${scopeDomain} analysis (${res.finding_count ?? 0} finding(s) recorded).`);
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Analyzer blocked");
    }
  };

  const addFinding = async () => {
    if (!findingEngId || !findingTitle.trim()) return;
    setErr("");
    try {
      await jarvisApi.createSecurityFinding({
        engagement_id: findingEngId,
        severity: findingSev,
        title: findingTitle.trim(),
        description: findingDesc.trim() || "Recorded via Security Console.",
      });
      setFindingTitle("");
      setFindingDesc("");
      setMsg("Recorded confidential finding locally in security.db.");
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed recording finding");
    }
  };

  const triageFinding = async (id: string, status: string) => {
    await jarvisApi.triageSecurityFinding(id, status);
    await load();
  };

  const generateReport = async (engId: string) => {
    setErr("");
    try {
      const rep = await jarvisApi.generateSecurityReport(engId);
      setActiveReport(rep);
      setMsg(`Generated report '${rep.title}'.`);
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed generating report");
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold text-slate-100 flex items-center gap-2">
          <ShieldAlert className="h-5 w-5 text-amber-400" /> Jarvis Security Research Console
        </h1>
        <p className="text-sm text-slate-400">
          Scope-enforced assessment across Web/API, AI/LLM, Source Code, Smart Contracts, Mobile, Cloud & IoT.
        </p>
      </div>

      {msg && (
        <div className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-4 py-2 text-xs text-emerald-300 flex items-center gap-1.5">
          <CheckCircle2 className="h-4 w-4" /> {msg}
        </div>
      )}
      {err && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-xs text-rose-300">
          {err}
        </div>
      )}

      {/* Overview Stats */}
      {summary && (
        <div className="grid gap-3 grid-cols-2 lg:grid-cols-4 text-xs">
          <div className="rounded-xl border border-amber-500/20 bg-slate-900/80 p-3.5">
            <div className="text-slate-400">Authorized Programs</div>
            <div className="mt-1 text-2xl font-bold text-slate-100">{summary.programs}</div>
          </div>
          <div className="rounded-xl border border-amber-500/20 bg-slate-900/80 p-3.5">
            <div className="text-slate-400">Engagements</div>
            <div className="mt-1 text-2xl font-bold text-slate-100">{summary.engagements}</div>
          </div>
          <div className="rounded-xl border border-amber-500/20 bg-slate-900/80 p-3.5">
            <div className="text-slate-400">Confidential Findings</div>
            <div className="mt-1 text-2xl font-bold text-amber-300">{summary.findings}</div>
          </div>
          <div className="rounded-xl border border-amber-500/20 bg-slate-900/80 p-3.5">
            <div className="text-slate-400">Reports Generated</div>
            <div className="mt-1 text-2xl font-bold text-slate-100">{summary.reports}</div>
          </div>
        </div>
      )}

      {/* Programs & Scope Enforcer */}
      {(section === "overview" || section === "programs") && (
        <div className="grid gap-4 lg:grid-cols-2 text-xs">
          <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4 space-y-3">
            <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
              <Plus className="h-4 w-4 text-amber-400" /> Register Authorized Program / Lab Scope
            </div>
            <div className="grid gap-2 sm:grid-cols-2">
              <input
                value={progName}
                onChange={(e) => setProgName(e.target.value)}
                placeholder="Program name (e.g. Local OWASP Lab)"
                className="rounded border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
              />
              <select
                value={progType}
                onChange={(e) => setProgType(e.target.value)}
                className="rounded border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
              >
                <option value="local_lab">Local Security Lab</option>
                <option value="bug_bounty">Authorized Bug Bounty</option>
                <option value="internal_audit">Internal Audit</option>
                <option value="ctf">CTF Challenge</option>
              </select>
            </div>
            <input
              value={progDomains}
              onChange={(e) => setProgDomains(e.target.value)}
              placeholder="In-scope domains (comma separated)"
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-slate-100"
            />
            <input
              value={progRepos}
              onChange={(e) => setProgRepos(e.target.value)}
              placeholder="Authorized local repo paths (optional, comma separated)"
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-slate-100"
            />
            <input
              value={progExcl}
              onChange={(e) => setProgExcl(e.target.value)}
              placeholder="Excluded targets (always blocked)"
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-slate-100"
            />
            <button
              type="button"
              onClick={() => void createProgram()}
              className="rounded-lg bg-amber-600 px-3 py-2 font-semibold text-white hover:bg-amber-500"
            >
              Register Program Scope
            </button>
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4 space-y-3">
            <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
              <Lock className="h-4 w-4 text-amber-400" /> Registered Programs ({programs.length})
            </div>
            {programs.length === 0 ? (
              <p className="py-6 text-center text-slate-400">Register an authorized lab or program scope first.</p>
            ) : (
              <div className="max-h-56 space-y-2 overflow-y-auto">
                {programs.map((p) => (
                  <div key={p.id} className="rounded-lg border border-slate-800 bg-slate-950/70 p-2.5">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-slate-100">{p.name}</span>
                      <span className="rounded bg-amber-500/15 px-2 py-0.5 text-[10px] text-amber-300">
                        {p.program_type}
                      </span>
                    </div>
                    <div className="mt-1 font-mono text-[10px] text-slate-400">
                      Allow: {p.domains.join(", ") || p.repo_paths.join(", ") || "none"} · Exclude:{" "}
                      {p.excluded_targets.join(", ") || "none"}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Engagements & Scope Gate */}
      {(section === "overview" || section === "engagements") && (
        <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4 space-y-3 text-xs">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
            <Crosshair className="h-4 w-4 text-amber-400" /> Launch Scope-Verified Research Engagement
          </div>
          <div className="grid gap-3 md:grid-cols-4">
            <select
              value={scopeProgramId}
              onChange={(e) => setScopeProgramId(e.target.value)}
              className="rounded border border-slate-700 bg-slate-950 px-2.5 py-2 text-slate-100"
            >
              <option value="">Select authorized program...</option>
              {programs.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
            <select
              value={scopeDomain}
              onChange={(e) => setScopeDomain(e.target.value)}
              className="rounded border border-slate-700 bg-slate-950 px-2.5 py-2 text-slate-100"
            >
              {domains.map((d) => (
                <option key={d} value={d}>
                  {d}
                </option>
              ))}
            </select>
            <input
              value={scopeTarget}
              onChange={(e) => setScopeTarget(e.target.value)}
              placeholder="Target URL, host, CIDR or repo path"
              className="md:col-span-2 rounded border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-slate-100"
            />
          </div>
          <textarea
            rows={2}
            value={scopeArtifact}
            onChange={(e) => setScopeArtifact(e.target.value)}
            placeholder="Optional code, Solidity contract, IAM JSON, AndroidManifest snippet, or config to inspect..."
            className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-1.5 font-mono text-slate-100"
          />
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => void checkScope()}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-slate-200 hover:border-amber-500/40"
            >
              Verify Scope Gate
            </button>
            <button
              type="button"
              onClick={() => {
                setPendingAnalyze(false);
                void startEngagement();
              }}
              className="inline-flex items-center gap-1 rounded-lg bg-amber-600 px-3 py-1.5 font-semibold text-white hover:bg-amber-500"
            >
              <Play className="h-3.5 w-3.5" /> Request Engagement Start
            </button>
            <button
              type="button"
              onClick={() => {
                setPendingAnalyze(true);
                void runAnalyzer();
              }}
              className="inline-flex items-center gap-1 rounded-lg border border-amber-500/50 bg-amber-500/15 px-3 py-1.5 font-semibold text-amber-300"
            >
              <Play className="h-3.5 w-3.5" /> Run Scoped Domain Analyzer
            </button>
            {pendingApprovalId && (
              <button
                type="button"
                onClick={() => void approveAndStart()}
                className="rounded-lg bg-emerald-600 px-3 py-1.5 font-semibold text-white hover:bg-emerald-500"
              >
                Confirm HITL & Start Now
              </button>
            )}
          </div>
          {scopeResult && (
            <div
              className={`rounded border px-3 py-2 ${
                scopeResult.allowed
                  ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-200"
                  : "border-rose-500/40 bg-rose-500/10 text-rose-200"
              }`}
            >
              {scopeResult.allowed ? "ALLOWED" : "BLOCKED"}: {scopeResult.reason}
            </div>
          )}

          {engagements.length > 0 && (
            <div className="grid gap-2 pt-2 md:grid-cols-2">
              {engagements.map((en) => (
                <div key={en.id} className="rounded-lg border border-slate-800 bg-slate-950/70 p-3 flex items-center justify-between gap-2">
                  <div>
                    <div className="font-semibold text-slate-100">{en.title}</div>
                    <div className="font-mono text-[10px] text-slate-400">
                      {en.domain} · {en.target}
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => void generateReport(en.id)}
                    className="rounded border border-slate-700 bg-slate-900 px-2.5 py-1 text-[11px] text-amber-300 hover:border-amber-500/50"
                  >
                    Generate Report
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Findings Triage */}
      {(section === "overview" || section === "findings") && (
        <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4 space-y-3 text-xs">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
            <Bug className="h-4 w-4 text-amber-400" /> Confidential Findings Triage ({findings.length})
          </div>

          <div className="grid gap-2 sm:grid-cols-4">
            <select
              value={findingEngId}
              onChange={(e) => setFindingEngId(e.target.value)}
              className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
            >
              <option value="">Select engagement...</option>
              {engagements.map((e) => (
                <option key={e.id} value={e.id}>
                  {e.title}
                </option>
              ))}
            </select>
            <select
              value={findingSev}
              onChange={(e) => setFindingSev(e.target.value)}
              className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
            >
              <option value="critical">Critical</option>
              <option value="high">High</option>
              <option value="medium">Medium</option>
              <option value="low">Low</option>
              <option value="info">Info</option>
            </select>
            <input
              value={findingTitle}
              onChange={(e) => setFindingTitle(e.target.value)}
              placeholder="Finding title"
              className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
            />
            <div className="flex gap-1.5">
              <input
                value={findingDesc}
                onChange={(e) => setFindingDesc(e.target.value)}
                placeholder="Technical notes"
                className="flex-1 rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
              />
              <button
                type="button"
                onClick={() => void addFinding()}
                className="rounded bg-amber-600 px-3 py-1.5 font-semibold text-white"
              >
                Log
              </button>
            </div>
          </div>

          {findings.length === 0 ? (
            <p className="py-4 text-center text-slate-400">No findings recorded yet.</p>
          ) : (
            <div className="space-y-2">
              {findings.map((f) => (
                <div key={f.id} className="rounded-lg border border-slate-800 bg-slate-950/70 p-3 flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div className="font-semibold text-slate-100">
                      <span className="uppercase text-amber-300 mr-1.5">[{f.severity}]</span>
                      {f.title}
                    </div>
                    <div className="text-slate-400">{f.description}</div>
                  </div>
                  <select
                    value={f.status}
                    onChange={(e) => void triageFinding(f.id, e.target.value)}
                    className="rounded border border-slate-700 bg-slate-900 px-2 py-1 text-slate-200"
                  >
                    <option value="open">Open</option>
                    <option value="triaged">Triaged</option>
                    <option value="remediated">Remediated</option>
                    <option value="false_positive">False Positive</option>
                  </select>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Security Reports */}
      {(section === "overview" || section === "reports") && (
        <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4 space-y-3 text-xs">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
            <FileText className="h-4 w-4 text-amber-400" /> Generated Security Reports ({reports.length})
          </div>
          {reports.map((rep) => (
            <div
              key={rep.id}
              onClick={() => setActiveReport(rep)}
              className="cursor-pointer rounded-lg border border-slate-800 bg-slate-950/70 p-2.5 hover:border-amber-500/40"
            >
              <div className="font-semibold text-slate-100">{rep.title}</div>
              <div className="text-[10px] text-slate-400">{rep.created_at}</div>
            </div>
          ))}
          {activeReport && (
            <pre className="max-h-72 overflow-auto rounded-lg border border-slate-800 bg-slate-950 p-3 font-mono text-[11px] text-slate-200">
              {activeReport.content}
            </pre>
          )}
        </div>
      )}
    </div>
  );
}
