// One shard of a run: it takes one way through target.cjs, or never loads it.
const way = process.argv[2];

if (way !== "none") {
  require("./target.cjs")(way === "yes");
}
console.log(`ok ${way}`);
