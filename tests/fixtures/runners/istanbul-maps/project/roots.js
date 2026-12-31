// Two packages that each hold a util.js. Both are run, and only the function
// of the first is called. Each package writes its own Cobertura report from its
// folder of tests, so both name their file "../util.js" below their own folder.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import vm from "node:vm";
import libCoverage from "istanbul-lib-coverage";
import { createInstrumenter } from "istanbul-lib-instrument";
import libReport from "istanbul-lib-report";
import reports from "istanbul-reports";

const [which, out] = process.argv.slice(2);
const files = ["a", "b"].map((name) => resolve(name, "util.js"));
const context = vm.createContext({ answers: [] });
for (const file of files) {
  const source = readFileSync(file, "utf8");
  vm.runInContext(createInstrumenter().instrumentSync(source, file), context);
}
context.answers[0]();

const all = libCoverage.createCoverageMap(context.__coverage__);
const map = libCoverage.createCoverageMap({});
for (const file of files) {
  if (which === "both" || file === resolve(which, "util.js")) {
    map.addFileCoverage(all.fileCoverageFor(file));
  }
}
const projectRoot = which === "both" ? resolve(".") : resolve(which, "tests");
const report = libReport.createContext({ dir: out, coverageMap: map });
reports.create("cobertura", { projectRoot }).execute(report);
const lines = map.getCoverageSummary().lines;
console.log(`${which}: lines ${lines.covered}/${lines.total}`);
