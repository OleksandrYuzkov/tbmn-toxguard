const fs = require("fs");
const path = require("path");
const { ethers, network } = require("hardhat");

const DEPLOY_DIR = path.join(__dirname, "..", "deployments");
const REPORT_DIR = path.join(__dirname, "..", "reports");
const STUB_MODEL = ethers.sha256(ethers.toUtf8Bytes("toxguard-oracle-stub-v1"));

function loadDeployment() {
  const file = path.join(DEPLOY_DIR, `${network.name}.json`);
  if (!fs.existsSync(file)) throw new Error(`немає ${file}, спершу запустіть deploy`);
  return JSON.parse(fs.readFileSync(file, "utf8"));
}

async function contracts() {
  const d = loadDeployment();
  return {
    d,
    registry: await ethers.getContractAt("PostRegistry", d.PostRegistry),
    engine: await ethers.getContractAt("ModerationEngine", d.ModerationEngine),
    court: await ethers.getContractAt("AppealCourt", d.AppealCourt),
  };
}

function explorer(hash) {
  return network.name === "sepolia" ? `https://sepolia.etherscan.io/tx/${hash}` : hash;
}

async function send(label, txPromise, log) {
  const tx = await txPromise;
  const rc = await tx.wait(network.name === "sepolia" ? 1 : undefined);
  const row = { step: label, hash: tx.hash, gasUsed: Number(rc.gasUsed), block: rc.blockNumber, data: tx.data, calldataBytes: ethers.getBytes(tx.data).length };
  log.push(row);
  console.log(`${label.padEnd(34)} gas ${String(rc.gasUsed).padStart(7)}  ${explorer(tx.hash)}`);
  return rc;
}

function saveReport(name, data) {
  fs.mkdirSync(REPORT_DIR, { recursive: true });
  fs.writeFileSync(path.join(REPORT_DIR, `${name}_${network.name}.json`), JSON.stringify(data, null, 2));
}

async function warp(seconds) {
  if (network.name === "sepolia") {
    console.log(`очікування ${seconds} с у реальному часі...`);
    await new Promise((r) => setTimeout(r, (seconds + 15) * 1000));
  } else {
    await network.provider.send("evm_increaseTime", [seconds]);
    await network.provider.send("evm_mine");
  }
}

module.exports = { DEPLOY_DIR, STUB_MODEL, loadDeployment, contracts, send, saveReport, warp, explorer };
