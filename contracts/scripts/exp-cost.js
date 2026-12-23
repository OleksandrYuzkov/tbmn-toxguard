const fs = require("fs");
const path = require("path");
const { ethers } = require("ethers");

const RPC = {
  ethereum: "https://ethereum-rpc.publicnode.com",
  arbitrum: "https://arbitrum-one-rpc.publicnode.com",
  optimism: "https://optimism-rpc.publicnode.com",
  base: "https://base-rpc.publicnode.com",
  polygon: "https://polygon-bor-rpc.publicnode.com",
};
const OP_ORACLE = "0x420000000000000000000000000000000000000F";
const ARB_NODE = "0x00000000000000000000000000000000000000C8";
const OUT = path.join(__dirname, "..", "..", "experiments", "results", "cost.json");
const SAMPLES = 5;
const LOAD = { postsPerDay: 1000, hiddenShare: 0.1, appealShare: 0.2 };

async function prices() {
  const r = await fetch("https://api.coingecko.com/api/v3/simple/price?ids=ethereum,polygon-ecosystem-token&vs_currencies=usd");
  const j = await r.json();
  return { eth: j.ethereum.usd, pol: j["polygon-ecosystem-token"].usd };
}

function groups(steps) {
  const post = steps.filter((s) => s.step.startsWith("createPost") || s.step.startsWith("submitDecision"));
  const appeal = steps.filter((s) => !post.includes(s));
  return { post, appeal };
}

async function feeOf(name, p, steps, gasPrice) {
  let l1 = 0n;
  if (name === "optimism" || name === "base") {
    const c = new ethers.Contract(OP_ORACLE, ["function getL1FeeUpperBound(uint256) view returns (uint256)"], p);
    for (const s of steps) l1 += await c.getL1FeeUpperBound(s.calldataBytes + 68);
  }
  if (name === "arbitrum") {
    const c = new ethers.Contract(ARB_NODE, ["function gasEstimateL1Component(address,bool,bytes) payable returns (uint64,uint256,uint256)"], p);
    for (const s of steps) {
      const [l1Gas] = await c.gasEstimateL1Component.staticCall(ethers.ZeroAddress, false, s.data);
      l1 += l1Gas * gasPrice;
    }
  }
  const gas = steps.reduce((a, s) => a + BigInt(s.gasUsed), 0n);
  return Number(ethers.formatEther(gas * gasPrice + l1));
}

async function main() {
  const sc = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "reports", "scenario_localhost.json"), "utf8"));
  const g = groups(sc.steps);
  const samples = [];
  for (let k = 0; k < SAMPLES; k++) {
    const usd = await prices();
    const row = { at: new Date().toISOString(), usd, networks: {} };
    for (const [name, url] of Object.entries(RPC)) {
      const p = new ethers.JsonRpcProvider(url);
      const gasPrice = (await p.getFeeData()).gasPrice;
      const native = name === "polygon" ? usd.pol : usd.eth;
      const post = await feeOf(name, p, g.post, gasPrice);
      const appeal = await feeOf(name, p, g.appeal, gasPrice);
      const perDay = LOAD.postsPerDay * post + LOAD.postsPerDay * LOAD.hiddenShare * LOAD.appealShare * appeal;
      row.networks[name] = {
        gasPriceGwei: Number(ethers.formatUnits(gasPrice, "gwei")),
        postNative: post, appealNative: appeal,
        postUsd: post * native, appealUsd: appeal * native,
        monthUsd: perDay * 30 * native,
        token: name === "polygon" ? "POL" : "ETH",
      };
    }
    samples.push(row);
    console.log(k, JSON.stringify(Object.fromEntries(Object.entries(row.networks).map(([n, v]) => [n, Math.round(v.monthUsd * 100) / 100]))));
    if (k < SAMPLES - 1) await new Promise((r) => setTimeout(r, 60000));
  }
  const gas = { post: g.post.reduce((a, s) => a + s.gasUsed, 0), appeal: g.appeal.reduce((a, s) => a + s.gasUsed, 0) };
  fs.writeFileSync(OUT, JSON.stringify({ experiment: "cost", load: LOAD, gas, samples }, null, 2));
  console.log("збережено", OUT);
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
