import { useCallback, useEffect, useState } from "react";

export async function api(path: string, method = "GET", body?: unknown): Promise<any> {
  const form = body instanceof FormData;
  const r = await fetch("/api/v1" + path, {
    method, body: form ? body : body ? JSON.stringify(body) : undefined,
    headers: { Authorization: `Bearer ${sessionStorage.token}`, ...(body && !form ? { "Content-Type": "application/json" } : {}) },
  });
  if (r.status === 401) { sessionStorage.removeItem("token"); location.reload(); }
  const reply = r.status === 204 ? null : await r.json().catch(() => null);
  if (!r.ok) throw Error(reply?.error?.message ?? "The server did not respond.");
  return reply;
}

/** Waits for a background job and throws its error message if it failed. */
async function job(started: Promise<any>) {
  let j = await started;
  for (let i = 0; i < 900 && !["succeeded", "failed"].includes(j.status); i++) {
    await new Promise((r) => setTimeout(r, 1000));
    j = await api(`/jobs/${j.id}`);
  }
  if (j.status !== "succeeded") throw Error(j.error_message ?? "The job is still running. Check again later.");
  return j;
}

const show = (v: any) => (v === null || v === undefined ? "" : Array.isArray(v) && v[0]?.$$typeof ? v : typeof v === "object" ? JSON.stringify(v) : String(v));

const BADGES = ["severity", "status", "passed"];
function cell(column: string, v: any) {
  if (column.endsWith("_at") && v) return new Date(v).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
  if (BADGES.includes(column) && v !== null && v !== undefined)
    return <span className={`badge ${String(v)}`}>{column === "passed" ? (v ? "passed" : "failed") : String(v).replaceAll("_", " ")}</span>;
  return show(v);
}

function Table({ rows, columns }: { rows?: any[]; columns: string[] }) {
  if (!rows) return <p>Loading…</p>;
  if (!rows.length) return <p>Nothing recorded yet.</p>;
  return (
    <div className="scroll"><table>
      <thead><tr>{columns.map((c) => <th key={c}>{c.replaceAll("_", " ")}</th>)}</tr></thead>
      <tbody>{rows.map((r, i) => <tr key={r.id ?? i}>{columns.map((c) => <td key={c}>{cell(c, r[c])}</td>)}</tr>)}</tbody>
    </table></div>
  );
}

const names = (f: FormData, k: string) => f.getAll(k).map(String);

export function Workspace({ tab, project, dataset, reloadLists }: { tab: string; project: string; dataset: string; reloadLists: () => void }) {
  const [data, setData] = useState<any>({});
  const [version, setVersion] = useState("");
  const [detail, setDetail] = useState<any>(null);
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    const next: any = { alerts: await api("/alerts?limit=100") };
    if (dataset) {
      const d = `/datasets/${dataset}`;
      [next.versions, next.rules, next.experiments, next.monitor] = await Promise.all([
        api(d + "/versions?limit=200"), api(d + "/rules"), api(d + "/experiments?limit=100"), api(d + "/monitor")]);
    }
    setData(next);
  }, [dataset]);
  useEffect(() => { setData({}); setVersion(""); setDetail(null); load().catch((e) => setStatus(e.message)); }, [load]);
  useEffect(() => { setDetail(null); setStatus(""); }, [tab, version]);

  async function run(work: () => Promise<any>) {
    setBusy(true); setStatus("Working…");
    try { const result = await work(); if (result !== undefined) setDetail(result); await load(); setStatus("Done."); }
    catch (e: any) { setStatus(e.message); }
    setBusy(false);
  }
  const submit = (work: (f: FormData) => Promise<any>) => (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault(); const f = new FormData(e.currentTarget); run(() => work(f));
  };

  const versions: any[] = data.versions ?? [];
  const current = versions.find((v) => v.id === version);
  const columns: string[] = current?.schema.map((c: any) => c.name) ?? [];
  const choose = (name: string, label: string) => (
    <label>{label} <select name={name} required>
      {versions.map((v) => <option key={v.id} value={v.id}>Version {v.number}</option>)}
    </select></label>
  );
  const go = (label: string) => <button disabled={busy}>{label}</button>;
  const needsVersion = ["Versions", "Quality", "Experiments"].includes(tab);

  return (
    <section className="page">
      <h2 className="title">{tab === "Home" ? "Overview" : tab}</h2>
      <p role="status">{status}</p>
      {tab === "Home" && <>
        <div className="tiles">
          {[["Open alerts", data.alerts?.filter((a: any) => !a.acknowledged_at).length], ["Versions", data.versions?.length], ["Experiments", data.experiments?.length]]
            .map(([label, n]) => <div key={label as string}><b>{n ?? "–"}</b><span>{label}</span></div>)}
        </div>
        {!dataset && <p className="hint">Create or choose a project and dataset, then upload a CSV under Versions.</p>}
        <form onSubmit={submit(async (f) => { await api("/projects", "POST", { name: f.get("name") }); reloadLists(); })}>
          <label>New project <input name="name" required /></label> {go("Create project")}</form>
        {project && <form onSubmit={submit(async (f) => { await api(`/projects/${project}/datasets`, "POST", { name: f.get("name") }); reloadLists(); })}>
          <label>New dataset <input name="name" required /></label> {go("Create dataset")}</form>}
      </>}
      {tab === "Alerts" && <>
        <Table rows={data.alerts} columns={["created_at", "severity", "kind", "subject", "message", "evidence", "acknowledged_at"]} />
        {data.alerts?.filter((a: any) => !a.acknowledged_at).map((a: any) => (
          <button key={a.id} disabled={busy} onClick={() => run(async () => { await api(`/alerts/${a.id}`, "PATCH"); })}>Acknowledge: {a.message}</button>))}
      </>}
      {!["Home", "Alerts"].includes(tab) && !dataset && <p>Choose a project and dataset first.</p>}
      {dataset && needsVersion && <p><label>Version <select value={version} onChange={(e) => setVersion(e.target.value)}>
        <option value="">Choose</option>{versions.map((v) => <option key={v.id} value={v.id}>Version {v.number}</option>)}
      </select></label></p>}

      {dataset && tab === "Versions" && <>
        <form onSubmit={submit(async (f) => { await job(api(`/datasets/${dataset}/uploads`, "POST", f)); })}>
          <label>CSV file <input type="file" name="file" accept=".csv" required /></label> {go("Upload")}</form>
        <Table rows={data.versions} columns={["number", "source_filename", "row_count", "column_count", "created_at"]} />
        {current && <>
          <button disabled={busy} onClick={() => run(async () => (await api(`/versions/${version}/profile`)).columns)}>Show profile</button>{" "}
          <button disabled={busy} onClick={() => run(async () => [(await api(`/versions/${version}/manifest`)).manifest])}>Show manifest</button>
          {detail && <Table rows={detail} columns={Object.keys(Object.assign({}, ...detail))} />}
        </>}
      </>}

      {dataset && tab === "Quality" && data.rules && <>
        <form onSubmit={submit(async (f) => { await api(`/datasets/${dataset}/rules`, "PUT", JSON.parse(String(f.get("rules")))); })}>
          <label>Rules (JSON)<textarea name="rules" rows={6} defaultValue={JSON.stringify(data.rules, null, 1)} /></label>
          <p>Example: {'[{"name":"no gaps","type":"max_missing","column":"text","severity":"critical"}]'}</p>
          {go("Save rules")}</form>
        {current && <>
          <button disabled={busy} onClick={() => run(async () => { await job(api(`/versions/${version}/quality`, "POST")); return (await api(`/versions/${version}/quality`)).runs[0].results; })}>Run checks</button>{" "}
          <button disabled={busy} onClick={() => run(async () => { await api(`/versions/${version}/approve`, "POST"); })}>Approve version</button>
          {detail && <Table rows={detail} columns={["rule", "severity", "passed", "explanation"]} />}
          <form onSubmit={submit(async (f) => { await job(api(`/versions/${version}/preprocess`, "POST", JSON.parse(String(f.get("steps"))))); })}>
            <label>Preprocessing steps (JSON)<textarea name="steps" rows={3} defaultValue='[{"op":"drop_duplicates"}]' /></label>
            {go("Create derived version")}</form>
        </>}
      </>}

      {dataset && tab === "Compare" && <>
        <form onSubmit={submit(async (f) => {
          const j = await job(api(`/versions/${f.get("current")}/compare`, "POST", { reference_version_id: f.get("baseline") }));
          return { ...(await api(`/comparisons/${j.id}`)).report, id: j.id };
        })}>{choose("baseline", "Baseline")} {choose("current", "Current")} {go("Compare")}</form>
        {detail && <>
          <h2>Findings</h2><Table rows={detail.findings.map((f: any) => ({ finding: f.kind.replaceAll("_", " "), columns: f.columns.join(", ") || "dataset as a whole" }))} columns={["finding", "columns"]} />
          <h2>Features</h2><Table rows={detail.features.map((f: any) => ({ ...f, tests: f.tests.map((t: any) => <div key={t.method}>{t.method}: {t.statistic} (threshold {t.threshold}), {t.severity}</div>) }))} columns={["column", "status", "severity", "baseline_sample", "current_sample", "tests"]} />
          <button onClick={() => run(async () => {
            const r = await fetch(`/api/v1/comparisons/${detail.id}/export`, { headers: { Authorization: `Bearer ${sessionStorage.token}` } });
            if (!r.ok) throw Error("Export failed.");
            const a = document.createElement("a"); a.href = URL.createObjectURL(await r.blob()); a.download = "comparison.md"; a.click();
          })}>Export report</button>
          <ul>{detail.recommendations.map((r: string) => <li key={r}>{r}</li>)}</ul>
        </>}
      </>}

      {dataset && tab === "Experiments" && <>
        {current && <form onSubmit={submit(async (f) => {
          await job(api(`/versions/${version}/experiments`, "POST", {
            task: f.get("task"), model: f.get("model"), target: f.get("target"), features: names(f, "features"),
            seed: Number(f.get("seed")), test_size: Number(f.get("test_size")) }));
        })}>
          <label>Task <select name="task"><option>classification</option><option>regression</option></select></label>
          <label>Model <select name="model">{["logistic_regression", "ridge", "decision_tree", "random_forest"].map((m) => <option key={m}>{m}</option>)}</select></label>
          <label>Target <select name="target">{columns.map((c) => <option key={c}>{c}</option>)}</select></label>
          <label>Features <select name="features" multiple required>{columns.map((c) => <option key={c}>{c}</option>)}</select></label>
          <label>Seed <input name="seed" type="number" defaultValue={42} min={0} /></label>
          <label>Test share <input name="test_size" type="number" defaultValue={0.25} min={0.1} max={0.5} step={0.05} /></label>
          {go("Train")}</form>}
        <Table rows={data.experiments?.map((e: any) => ({ id: e.id, version: versions.find((v) => v.id === e.version_id)?.number, ...e.config, ...e.result.metrics, warnings: e.result.warnings }))}
          columns={["version", "model", "target", "features", "seed", "accuracy", "f1_macro", "rmse", "r2", "warnings"]} />
        {data.experiments?.length > 1 && <form onSubmit={submit(async (f) => api(`/experiments/compare?ids=${f.get("a")}&ids=${f.get("b")}`))}>
          {["a", "b"].map((k) => <label key={k}>Run {k} <select name={k}>{data.experiments.map((e: any, i: number) => <option key={e.id} value={e.id}>{i + 1}. {e.config.model}</option>)}</select></label>)}
          {go("Compare runs")}</form>}
        {detail?.runs && <>{detail.warnings.map((w: string) => <p key={w} role="alert">{w}</p>)}
          <Table rows={detail.runs} columns={["metrics", "difference_from_first"]} /></>}
      </>}

      {dataset && tab === "Monitoring" && data.versions && <>
        <form onSubmit={submit(async (f) => { await api(`/datasets/${dataset}/monitor`, "PUT", { reference_version_id: f.get("ref"), interval_minutes: Number(f.get("minutes")), active: f.get("active") === "on" }); })}>
          {choose("ref", "Reference")}
          <label>Every (minutes) <input name="minutes" type="number" min={1} max={10080} defaultValue={data.monitor?.interval_minutes ?? 60} /></label>
          <label><input name="active" type="checkbox" defaultChecked={data.monitor?.active ?? true} /> Active</label>
          {go("Save monitor")}</form>
        {data.monitor && <>
          <p>Next run: {data.monitor.next_run_at}</p>
          <form onSubmit={submit(async (f) => { await api(`/monitors/${data.monitor.id}/batches`, "POST", f); })}>
            <label>Batch CSV <input type="file" name="file" accept=".csv" required /></label> {go("Queue batch")}</form>
          <Table rows={data.monitor.history} columns={["created_at", "filename", "status", "error_code"]} />
        </>}
      </>}
    </section>
  );
}
