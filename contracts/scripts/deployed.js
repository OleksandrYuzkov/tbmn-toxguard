const fs = require("fs");
const path = require("path");

async function main() {
  const file = path.join(__dirname, "..", "deployments", "localhost.json");
  if (!fs.existsSync(file)) return false;
  const d = JSON.parse(fs.readFileSync(file, "utf8"));
  const url = process.env.CHAIN_URL || "http://127.0.0.1:8545";
  for (const name of ["PostRegistry", "ModerationEngine", "AppealCourt"]) {
    const r = await fetch(url, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "eth_getCode", params: [d[name], "latest"] }),
    }).then((x) => x.json());
    if (!r.result || r.result === "0x") return false;
  }
  console.log("контракти вже розгорнуто в цьому ланцюгу, deploy пропущено");
  return true;
}

main().then((ok) => process.exit(ok ? 0 : 1), () => process.exit(1));
