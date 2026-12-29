// What a drawing's code may use in the sealed frame's worker (nova/web/viewport.py), as ``d3`` and ``Plot``. A worker has no document,
// so the build gives both a stand-in for one (standin.js, by esbuild's --inject): neither finds the browser's, there or anywhere.
import * as d3 from "d3";
import * as Plot from "@observablehq/plot";
Object.assign(globalThis, {d3, Plot});
