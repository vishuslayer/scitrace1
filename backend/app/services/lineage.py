"""The graph is derived from stored foreign keys, so it cannot disagree with the records."""
from sqlalchemy import select
from backend.app.models import Comparison, DatasetVersion, Experiment, QualityRun


def _related(parents: dict, focus: str) -> set:
    """Focus plus its ancestors and descendants. The seen sets also stop cycles."""
    children: dict = {}
    for child, parent in parents.items():
        children.setdefault(parent, []).append(child)
    found = {focus}
    for step in (lambda n: [parents.get(n)], lambda n: children.get(n, [])):
        todo, seen = [focus], {focus}
        while todo:
            for n in step(todo.pop()):
                if n in parents and n not in seen:
                    seen.add(n)
                    todo.append(n)
        found |= seen
    return found


def build_graph(db, dataset_id: str, focus: str | None = None) -> dict:
    versions = db.scalars(select(DatasetVersion).where(DatasetVersion.dataset_id == dataset_id)
                          .order_by(DatasetVersion.number)).all()
    keep = {v.id for v in versions}
    if focus:
        keep = _related({v.id: v.parent_version_id for v in versions}, focus)
    nodes, edges = {}, []

    def node(key, kind, label, **data):
        nodes[key] = {"id": key, "kind": kind, "label": label, "data": data}

    def edge(a, b, label):
        edges.append({"id": f"{a}>{b}", "source": a, "target": b, "label": label})

    for v in (v for v in versions if v.id in keep):
        node(v.id, "version", f"Version {v.number}", version_id=v.id, rows=v.row_count,
             columns=v.column_count, filename=v.source_filename, source_sha256=v.source_sha256,
             output_sha256=v.processed_sha256 or v.source_sha256, derived=bool(v.processed_artifact))
        parent = v.parent_version_id if v.parent_version_id in keep else None
        if v.processed_artifact:
            if parent:
                step = f"step:{v.id}"
                node(step, "step", ", ".join(s["op"] for s in v.config["steps"]), steps=v.config["steps"])
                edge(parent, step, "input")
                edge(step, v.id, "output")
        else:
            source = f"source:{v.source_sha256}"
            node(source, "source", v.source_filename, sha256=v.source_sha256)
            edge(source, v.id, "uploaded")
            if parent:
                edge(parent, v.id, "parent")
        run = db.scalar(select(QualityRun).where(QualityRun.version_id == v.id)
                        .order_by(QualityRun.sequence.desc()).limit(1))
        if run:
            node(f"quality:{v.id}", "quality", f"Quality: {run.status.replace('_', ' ')}",
                 version_id=v.id, status=run.status, results=run.results)
            edge(v.id, f"quality:{v.id}", "checked")
    for c in db.scalars(select(Comparison).where(Comparison.dataset_id == dataset_id)
                        .order_by(Comparison.created_at)):
        if c.baseline_id in keep and c.current_id in keep and c.baseline_id != c.current_id:
            key = f"drift:{c.id}"
            node(key, "drift", "Comparison", comparison_id=c.id, baseline_id=c.baseline_id,
                 current_id=c.current_id, findings=c.report["findings"],
                 columns=[f["column"] for f in c.report["features"]])
            edge(c.baseline_id, key, "baseline")
            edge(c.current_id, key, "current")
    for e in db.scalars(select(Experiment).where(Experiment.dataset_id == dataset_id)
                        .order_by(Experiment.created_at)):
        if e.version_id in keep:
            key = f"experiment:{e.id}"
            node(key, "experiment", e.config["model"].replace("_", " "), version_id=e.version_id,
                 config=e.config, **e.result)
            edge(e.version_id, key, "trained")
    return {"nodes": list(nodes.values()), "edges": edges}
