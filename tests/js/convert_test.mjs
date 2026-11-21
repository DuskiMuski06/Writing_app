// app/static/js/convert.js under Node. Argument: a JSON file { cases: [...], tallies: [...],
// seeds: [...] } (written by tests/test_convert.py, calendars already resolved).
// Prints { cases: [[outcome, value]...], tallies: [{kept, confirm, lost}...], seeds: [[...]...] }.
import { readFileSync } from "node:fs";
import { convert, isEmpty, seedOptions } from "../../app/static/js/convert.js";

const { cases, tallies, seeds } = JSON.parse(readFileSync(process.argv[2], "utf8"));
const out = {
  cases: cases.map((c) => convert(c.value, c.from, c.to, c.options ?? [], c.calendar ?? null)),
  tallies: tallies.map((t) => {
    const counts = { kept: 0, confirm: 0, lost: 0 };
    for (const v of t.values) {
      if (isEmpty(v)) continue;
      counts[convert(v, t.from, t.to, t.options ?? [], t.calendar ?? null)[0]] += 1;
    }
    return counts;
  }),
  seeds: seeds.map((values) => seedOptions(values)),
};
console.log(JSON.stringify(out));
