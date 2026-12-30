// Instrument shape.js, or the file named last, with one method left out, run
// it and write Istanbul's coverage of that run as JSON and as LCOV. Two such
// runs number their counters
// differently, which Istanbul's own merge knows and a sum of counters does not.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import vm from "node:vm";
import libCoverage from "istanbul-lib-coverage";
import { createInstrumenter } from "istanbul-lib-instrument";
import libReport from "istanbul-lib-report";
import reports from "istanbul-reports";

// What each run leaves out, and which way it takes through the method middle.
const RUNS = { first: true, last: false };

function measured(skipped, oneLine, file) {
  const written = readFileSync(file, "utf8");
  const source = oneLine ? written.replace(/\n\s*/g, " ") : written;
  const instrumenter = createInstrumenter({ ignoreClassMethods: [skipped] });
  const context = vm.createContext({ yes: RUNS[skipped] });
  vm.runInContext(instrumenter.instrumentSync(source, file), context);
  return libCoverage.createCoverageMap(context.__coverage__);
}

function summary(map) {
  const total = map.getCoverageSummary();
  return ["statements", "branches", "functions", "lines"]
    .map((name) => `${name} ${total[name].covered}/${total[name].total}`)
    .join(", ");
}

const [which, out, shape, name = "shape.js"] = process.argv.slice(2);
const oneLine = shape === "one-line";
const file = resolve(name);
const both = measured("first", oneLine, file);
both.merge(measured("last", oneLine, file));
const map = which === "merged" ? both : measured(which, oneLine, file);
const context = libReport.createContext({ dir: out, coverageMap: map });
for (const kind of ["json", "lcovonly"]) {
  reports.create(kind, { projectRoot: resolve(".") }).execute(context);
}
const said = which === "merged" ? "both runs" : `${which} left out`;
console.log(`${said}: ${summary(map)}`);
console.log(`Istanbul's own merge of both runs: ${summary(both)}`);
