import { expect, test } from "vitest";
import { layout } from "./layout";
const n = (id: string) => ({ id, kind: "version", label: id, data: {} });
const e = (source: string, target: string) => ({ id: source + target, source, target, label: "" });
test("children sit to the right of every parent", () => {
  const x = layout([n("a"), n("b"), n("c")], [e("a", "b"), e("b", "c"), e("a", "c")]).map((v) => v.position.x);
  expect(x[0] < x[1] && x[1] < x[2]).toBe(true);
});
test("a cycle or missing node does not hang", () => {
  expect(layout([n("a"), n("b")], [e("a", "b"), e("b", "a"), e("a", "zz")])).toHaveLength(2);
});
