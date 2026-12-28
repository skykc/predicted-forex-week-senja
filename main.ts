// Entrypoint sandbox Senja Forex Momentum (predicted-forex-week-01).
// Satu tugas: menyalin PREDICTED.json (bind-by-receipt agen
// predicted.gg) ke /output/PREDICTED.json apa adanya, byte-identik
// di setiap jalan. Bot live berjalan di luar sandbox (bot.py)
// melawan api.predicted.gg selama lima hari trading forex; tidak
// ada secret yang dibaca atau ditulis di sini.
import { copyFileSync, existsSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const candidates = [join(here, "PREDICTED.json"), "/bot/PREDICTED.json"];
const source = candidates.find((p) => existsSync(p));
if (!source) {
  console.error("PREDICTED.json not found next to entrypoint");
  process.exit(1);
}
mkdirSync("/output", { recursive: true });
copyFileSync(source, "/output/PREDICTED.json");
console.log("PREDICTED.json copied to /output");
