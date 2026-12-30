// Instrument shape.js with one method left out, run it and write
// Istanbul's coverage of that run. Two such runs number their counters
// differently, which Istanbul's own merge knows and a sum of counters does not.
import { readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import vm from "node:vm";
import libCoverage from "istanbul-lib-coverage";
import { createInstrumenter } from "istanbul-lib-instrument";

const HINT = "/* istanbul ignore next */ ";
const file = resolve("shape.js");

function measured(skipped) {
  const source = readFileSync(file, "utf8").replace(`  ${skipped}()`, `  ${HINT}${skipped}()`);
  const code = createInstrumenter().instrumentSync(source, file);
  const context = vm.createContext({});
  vm.runInContext(code, context);
  return context.__coverage__;
}

function summary(coverage) {
  const total = libCoverage.createCoverageMap(coverage).getCoverageSummary();
  return ["statements", "functions", "lines"]
    .map((name) => `${name} ${total[name].covered}/${total[name].total}`)
    .join(", ");
}

const [skipped, out] = process.argv.slice(2);
const own = measured(skipped);
writeFileSync(out, JSON.stringify(own));
console.log(`${skipped} left out: ${summary(own)}`);
const both = libCoverage.createCoverageMap(measured("first"));
both.merge(measured("last"));
console.log(`Istanbul's own merge of both runs: ${summary(both.toJSON())}`);
