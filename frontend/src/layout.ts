export type Node = { id: string; kind: string; label: string; data: any };
export type Edge = { id: string; source: string; target: string; label: string };

/** Column = longest path from a root; the pass limit stops a cycle from looping. */
export function layout(nodes: Node[], edges: Edge[]) {
  const depth = new Map(nodes.map((n) => [n.id, 0]));
  for (let pass = 0; pass < nodes.length; pass++)
    for (const e of edges)
      if (depth.has(e.source) && depth.has(e.target))
        depth.set(e.target, Math.max(depth.get(e.target)!, depth.get(e.source)! + 1));
  const used: Record<number, number> = {};
  return nodes.map((n) => {
    const d = depth.get(n.id)!;
    used[d] = (used[d] ?? -1) + 1;
    return { ...n, position: { x: d * 230, y: used[d] * 90 } };
  });
}
