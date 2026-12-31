// One shard of a run: it takes one way through a file, only loads it, or
// never loads it.
const [way, file = "target.cjs"] = process.argv.slice(2);

if (way !== "none") {
  const loaded = require(`./${file}`);
  if (typeof loaded === "function") {
    loaded(way === "yes");
  }
}
console.log(`ok ${way}`);
