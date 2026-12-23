const fs = require("fs");
const path = require("path");
const { contracts } = require("./common");

async function main() {
  const file = process.env.MODEL_CARD || path.join(__dirname, "..", "..", "ml", "artifacts", "serve", "model_card.json");
  const card = JSON.parse(fs.readFileSync(file, "utf8"));
  const { engine } = await contracts();
  const m = await engine.models(card.modelId);
  if (m.registeredAt > 0n) {
    console.log(`модель ${card.modelId} уже зареєстрована, поріг ${m.thresholdBps} б.п., активна ${m.active}`);
    return;
  }
  const tx = await engine.registerModel(card.modelId, card.contract_threshold_bps, `model_card.json ${card.name} ${card.version}`);
  const rc = await tx.wait();
  console.log(`зареєстровано ${card.name} ${card.version}: modelId ${card.modelId}, поріг ${card.contract_threshold_bps} б.п., tx ${tx.hash}, газ ${rc.gasUsed}`);
  if (process.env.DEACTIVATE_MODEL) {
    const old = await engine.models(process.env.DEACTIVATE_MODEL);
    if (old.active) {
      const t = await engine.deactivateModel(process.env.DEACTIVATE_MODEL);
      const r = await t.wait();
      console.log(`попередню версію ${process.env.DEACTIVATE_MODEL} вимкнено, tx ${t.hash}, газ ${r.gasUsed}`);
    }
  }
  if (process.env.DEACTIVATE_STUB === "1") {
    const d = require(path.join(__dirname, "..", "deployments", `${require("hardhat").network.name}.json`));
    await (await engine.deactivateModel(d.stubModelId)).wait();
    console.log(`модель-заглушку ${d.stubModelId} вимкнено`);
  }
}

main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
