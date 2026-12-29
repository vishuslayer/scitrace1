import { Background, Controls, ReactFlow } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { Bar, BarChart, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Edge, layout, Node } from "./layout";
import { Landing } from "./landing";
import "./style.css";
import { api, Workspace } from "./workspace";

function useApi<T>(url: string | null) {
  const [state, set] = useState<{ data?: T; error?: string; loading?: boolean }>({});
  useEffect(() => {
    if (!url) return set({});
    let live = true;
    set({ loading: true });
    fetch("/api/v1" + url, { headers: { Authorization: `Bearer ${sessionStorage.token}` } })
      .then(async (r) => {
        if (r.status === 401) { sessionStorage.removeItem("token"); location.reload(); }
        const body = await r.json();
        if (!r.ok) throw Error(body.error?.message);
        if (live) set({ data: body });
      })
      .catch((e) => live && set({ error: e.message || "The server did not respond." }));
    return () => { live = false; };
  }, [url]);
  return state;
}

function Pick({ label, url, value, onChange }: { label: string; url: string | null; value: string; onChange: (v: string) => void }) {

  const { data, error } = useApi<{ id: string; name: string }[]>(url);
  return (
    <label>{label}{" "}
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">{error ?? (data?.length === 0 ? "None yet" : "Choose")}</option>
        {data?.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
      </select>
    </label>
  );
}

function Evidence({ id, column }: { id: string; column: string }) {
  const { data, error, loading } = useApi<any>(`/comparisons/${id}/feature?column=${encodeURIComponent(column)}`);
  if (loading) return <p>Loading evidence…</p>;
  if (!data) return <p role="alert">{error}</p>;
  const f = data.feature;
  const chart = f.distribution?.labels.map((name: string, i: number) => ({ name, baseline: f.distribution.baseline[i], current: f.distribution.current[i] }));
  return (
    <section>
      {chart ? (
        <ResponsiveContainer width="100%" height={220}>
          <BarChart data={chart}>
            <XAxis dataKey="name" /><YAxis /><Tooltip /><Legend />
            <Bar isAnimationActive={false} dataKey="baseline" name={`Version ${data.baseline.number} share`} fill="#8a97a8" />
            <Bar isAnimationActive={false} dataKey="current" name={`Version ${data.current.number} share`} fill="#0b6e75" />
          </BarChart>
        </ResponsiveContainer>
      ) : <p>{f.note ?? "No distribution was recorded."}</p>}
      {f.tests.map((t: any) => (
        <p key={t.method}>{t.method}: <b>{t.statistic}</b>, threshold {t.threshold}
          {t.p_value !== undefined && `, p = ${t.p_value.toPrecision(2)}`} ({t.severity})</p>
      ))}
      <p>Samples: {f.baseline_sample} and {f.current_sample}</p>
      {(["baseline", "current"] as const).map((s) => (
        <div key={s}>
          <h4>Version {data[s].number} quality</h4>
          <p>{data[s].profile ? `${data[s].profile.missing_percent}% missing, ${data[s].profile.unique_count} distinct` : "No profile stored."}</p>
          {data[s].rules.map((r: any) => <p key={r.rule}>{r.rule}: {r.explanation}</p>)}
        </div>
      ))}
      <h4>Experiments using this column</h4>
      {data.experiments.length === 0 && <p>None recorded.</p>}
      {data.experiments.map((e: any) => <p key={e.id}>{e.model.replaceAll("_", " ")} on version {e.version_id === data.baseline.version_id ? data.baseline.number : data.current.number}</p>)}
      <p className="note">A measured difference is an association, not proof of cause or of model failure.</p>
    </section>
  );
}

function Details({ node, go }: { node: Node; go: (id: string) => void }) {
  const d = node.data;
  const [column, setColumn] = useState("");
  return (
    <>
      <h2>{node.label}</h2>
      {node.kind === "source" && <p className="hash">SHA-256 {d.sha256}</p>}
      {node.kind === "version" && <>
        <p>{d.rows} rows, {d.columns} columns, {d.derived ? "derived" : "uploaded"} from {d.filename}</p>
        <p className="hash">Output SHA-256 {d.output_sha256}</p>
      </>}
      {node.kind === "step" && <ol>{d.steps.map((s: any, i: number) => <li key={i}><code>{JSON.stringify(s)}</code></li>)}</ol>}
      {node.kind === "quality" && <>
        {d.results.length === 0 && <p>No quality rules are defined.</p>}
        {d.results.map((r: any) => <p key={r.rule}>{r.rule} ({r.severity}): {r.explanation}</p>)}
        <button onClick={() => go(d.version_id)}>Show version</button>
      </>}
      {node.kind === "experiment" && <>
        <p>{d.config.task} of {d.config.target} from {d.config.features.join(", ")}; seed {d.config.seed}, {d.test_rows} test rows</p>
        {Object.entries(d.metrics).map(([k, v]) => <p key={k}>{k.replaceAll("_", " ")}: {JSON.stringify(v)}</p>)}
        {d.warnings.map((w: string) => <p key={w} className="note">{w}</p>)}
        <button onClick={() => go(d.version_id)}>Show version</button>
      </>}
      {node.kind === "drift" && <>
        {d.findings.map((f: any) => <p key={f.kind}>{f.kind.replaceAll("_", " ")}: {f.columns.join(", ") || "dataset as a whole"}</p>)}
        <button onClick={() => go(d.baseline_id)}>Show baseline</button>{" "}
        <button onClick={() => go(d.current_id)}>Show current</button>
        <p><label>Feature{" "}
          <select value={column} onChange={(e) => setColumn(e.target.value)}>
            <option value="">Choose</option>
            {d.columns.map((c: string) => <option key={c}>{c}</option>)}
          </select></label></p>
        {column && <Evidence id={d.comparison_id} column={column} />}
      </>}
    </>
  );
}

function App() {
  const [project, setProject] = useState("");
  const [dataset, setDataset] = useState("");
  const [selected, setSelected] = useState("");
  const [tab, setTab] = useState("Home");
  const [lists, setLists] = useState(0);
  const graph = useApi<{ nodes: Node[]; edges: Edge[] }>(dataset && tab === "Lineage" ? `/datasets/${dataset}/lineage` : null);
  const nodes = graph.data ? layout(graph.data.nodes, graph.data.edges) : [];
  const node = nodes.find((n) => n.id === selected);
  const message = graph.error ?? (graph.loading ? "Loading lineage…" : !dataset ? "Choose a project and dataset." : nodes.length ? "" : "No versions yet. Upload a CSV through the API.");
  return (
    <main className={tab === "Lineage" ? "" : "plain"}>
      <header>
      <h1>Scitrace</h1>
        <Pick label="Project" url={`/projects?limit=200&v=${lists}`} value={project} onChange={(v) => { setProject(v); setDataset(""); setSelected(""); }} />
        <Pick label="Dataset" url={project ? `/projects/${project}/datasets?limit=200&v=${lists}` : null} value={dataset} onChange={(v) => { setDataset(v); setSelected(""); }} />
        <nav>{["Home", "Versions", "Quality", "Compare", "Lineage", "Experiments", "Monitoring", "Alerts"].map((t) => (
          <button key={t} aria-current={t === tab ? "page" : undefined} onClick={() => setTab(t)}>{t}</button>))}
          <button onClick={async () => { await api("/auth/logout", "POST").catch(() => {}); sessionStorage.removeItem("token"); location.reload(); }}>Sign out</button></nav>
      </header>
      {tab !== "Lineage" ? <Workspace tab={tab} project={project} dataset={dataset} reloadLists={() => setLists((n) => n + 1)} /> : <>
      <div className="graph" onKeyDown={(e) => {
        const id = (e.target as HTMLElement).dataset.id;
        if (id && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); setSelected(id); }
      }}>
        {message ? <p className="empty" role="status">{message}</p> : (
          <ReactFlow key={dataset} fitView nodesDraggable={false} nodesConnectable={false}
            nodes={nodes.map((n) => ({ id: n.id, position: n.position, data: { label: n.label }, className: n.kind, selected: n.id === selected, sourcePosition: "right" as any, targetPosition: "left" as any }))}
            edges={graph.data!.edges}
            onNodesChange={(changes) => changes.forEach((c) => c.type === "select" && c.selected && setSelected(c.id))}>
            <Background /><Controls showInteractive={false} />
          </ReactFlow>
        )}
      </div>
      <aside>{node ? <Details key={node.id} node={node} go={setSelected} /> : <p>Select a node to see its record.</p>}</aside>
      </>}
    </main>
  );
}

function SignIn() {
  const [error, setError] = useState("");
  return (
    <form className="signin" onSubmit={async (e) => {
      e.preventDefault();
      const body = JSON.stringify(Object.fromEntries(new FormData(e.currentTarget)));
      const r = await fetch("/api/v1/auth/login", { method: "POST", headers: { "Content-Type": "application/json" }, body }).catch(() => null);
      const reply = await r?.json().catch(() => null);
      if (r?.ok) { sessionStorage.token = reply.token; location.reload(); }
      else setError(reply?.error?.message ?? "The server did not respond.");
    }}>
      <a href="#">← Home</a>
      <h1>Scitrace</h1>
      <p className="note">Dataset versions, drift and lineage in one place.</p>
      <p><label>Username <input name="username" autoComplete="username" required /></label></p>
      <p><label>Password <input name="password" type="password" autoComplete="current-password" required /></label></p>
      <button>Sign in</button>{" "}
      <button type="button" onClick={async (e) => {
        const body = JSON.stringify(Object.fromEntries(new FormData(e.currentTarget.form!)));
        const r = await fetch("/api/v1/auth/register", { method: "POST", headers: { "Content-Type": "application/json" }, body }).catch(() => null);
        setError(r?.ok ? "Account created. Sign in now." : (await r?.json().catch(() => null))?.error?.message ?? "Use 3+ characters and a password of 10+.");
      }}>Create account</button> <span role="alert">{error}</span>
    </form>
  );
}

function Public() {
  const [hash, setHash] = useState(location.hash);
  useEffect(() => {
    const change = () => { setHash(location.hash); window.scrollTo(0, 0); };
    const listen = () => location.hash === "#signin" || hash === "#signin" ? change() : undefined;
    addEventListener("hashchange", listen);
    return () => removeEventListener("hashchange", listen);
  }, [hash]);
  return hash === "#signin" ? <SignIn /> : <Landing />;
}

createRoot(document.getElementById("root")!).render(sessionStorage.token ? <App /> : <Public />);
