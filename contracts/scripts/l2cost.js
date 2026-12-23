const fs = require("fs");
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

async function prices() {
  const r = await fetch("https://api.coingecko.com/api/v3/simple/price?ids=ethereum,polygon-ecosystem-token&vs_currencies=usd");
  const j = await r.json();
  return { eth: j.ethereum.usd, pol: j["polygon-ecosystem-token"].usd };
}

async function main() {
  const sc = JSON.parse(fs.readFileSync("reports/scenario_localhost.json", "utf8"));
  const steps = sc.steps;
  const usd = await prices();
  const out = { fetchedAt: new Date().toISOString(), usd, totalGas: sc.totalGas, networks: {} };

  for (const [name, url] of Object.entries(RPC)) {
    const p = new ethers.JsonRpcProvider(url);
    const block = await p.getBlock("latest");
    const fee = await p.getFeeData();
    const gasPriceWei = fee.gasPrice;
    let l1FeeWei = 0n;
    if (name === "optimism" || name === "base") {
      const c = new ethers.Contract(OP_ORACLE, ["function getL1FeeUpperBound(uint256) view returns (uint256)"], p);
      for (const s of steps) l1FeeWei += await c.getL1FeeUpperBound(s.calldataBytes + 68);
    }
    if (name === "arbitrum") {
      const c = new ethers.Contract(
        ARB_NODE,
        ["function gasEstimateL1Component(address,bool,bytes) payable returns (uint64,uint256,uint256)"],
        p
      );
      for (const s of steps) {
        const [l1Gas] = await c.gasEstimateL1Component.staticCall(ethers.ZeroAddress, false, s.data);
        l1FeeWei += l1Gas * gasPriceWei;
      }
    }
    const execWei = BigInt(sc.totalGas) * gasPriceWei;
    const native = name === "polygon" ? usd.pol : usd.eth;
    const totalWei = execWei + l1FeeWei;
    out.networks[name] = {
      block: block.number,
      gasPriceGwei: Number(ethers.formatUnits(gasPriceWei, "gwei")),
      execNative: Number(ethers.formatEther(execWei)),
      l1DataNative: Number(ethers.formatEther(l1FeeWei)),
      totalNative: Number(ethers.formatEther(totalWei)),
      totalUsd: Number(ethers.formatEther(totalWei)) * native,
      nativeToken: name === "polygon" ? "POL" : "ETH",
    };
    console.log(name, JSON.stringify(out.networks[name]));
  }
  fs.writeFileSync("reports/l2_cost.json", JSON.stringify(out, null, 2));
  console.log("ETH", usd.eth, "POL", usd.pol);
}

main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
