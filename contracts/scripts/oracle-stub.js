const { ethers, network } = require("hardhat");
const { contracts } = require("./common");
const { processPost } = require("./oracle-lib");

async function oracleSigner(d) {
  const signers = await ethers.getSigners();
  const s = signers.find((x) => x.address.toLowerCase() === d.oracle.toLowerCase());
  if (!s) throw new Error("ключ оракула не налаштований (ORACLE_PRIVATE_KEY)");
  return s;
}

async function runOnce(ctx) {
  const { registry, engine, d } = ctx;
  const events = await registry.queryFilter(registry.filters.PostCreated(), d.startBlock);
  let done = 0;
  for (const ev of events) {
    const r = await processPost({ ...ctx, modelId: d.stubModelId, postId: ev.args.postId, storageRef: ev.args.storageRef });
    if (r) done++;
  }
  console.log(`оброблено подій ${events.length}, записано рішень ${done}`);
}

async function main() {
  const c = await contracts();
  const oracle = await oracleSigner(c.d);
  const relayer = process.env.ORACLE_MODE === "eip712" ? (await ethers.getSigners())[0] : null;
  const ctx = { ...c, oracle, relayer };
  console.log(`оракул ${oracle.address}, мережа ${network.name}, режим ${relayer ? "EIP-712 через релеєр" : "push"}`);
  if (process.env.ORACLE_WATCH === "1") {
    for (;;) {
      await runOnce(ctx);
      await new Promise((r) => setTimeout(r, 5000));
    }
  }
  await runOnce(ctx);
}

main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
