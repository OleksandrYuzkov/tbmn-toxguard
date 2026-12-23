const fs = require("fs");
const path = require("path");
const { ethers } = require("hardhat");
const store = require("../offchain/store");

const LOG = path.join(__dirname, "..", "offchain", "oracle_log.jsonl");
const LEXICON = {
  0: ["idiot", "stupid", "moron", "dumb", "loser", "hate", "kill", "shut up", "trash"],
  2: ["damn", "crap"],
  3: ["kill", "hurt you"],
  4: ["idiot", "stupid", "moron", "loser"],
};

function stubModel(text) {
  const t = text.toLowerCase();
  let labels = 0;
  let hits = 0;
  for (const [bit, words] of Object.entries(LEXICON)) {
    for (const w of words) {
      if (t.includes(w)) {
        labels |= 1 << Number(bit);
        if (bit === "0") hits++;
      }
    }
  }
  const scoreBps = Math.min(9900, 300 + hits * 3500);
  return { scoreBps, labels };
}

function journal(entry) {
  fs.mkdirSync(path.dirname(LOG), { recursive: true });
  fs.appendFileSync(LOG, JSON.stringify({ at: new Date().toISOString(), ...entry }) + "\n");
}

async function processPost({ registry, engine, oracle, modelId, postId, storageRef, relayer, log }) {
  const post = await registry.getPost(postId);
  if (post.state !== 1n) {
    journal({ postId: Number(postId), action: "skip", reason: "not pending" });
    return null;
  }
  const record = store.findByRef(storageRef);
  if (!record) {
    journal({ postId: Number(postId), action: "skip", reason: "text not found" });
    return null;
  }
  const hash = store.hashOf(record.salt, record.text);
  if (hash !== post.contentHash) {
    journal({ postId: Number(postId), action: "reject", reason: "hash mismatch, text was tampered" });
    console.log(`допис ${postId}: текст у сховищі підмінено, рішення не надсилається`);
    return null;
  }
  const { scoreBps, labels } = stubModel(record.text);
  let tx;
  if (relayer) {
    const { chainId } = await ethers.provider.getNetwork();
    const deadline = (await ethers.provider.getBlock("latest")).timestamp + 3600;
    const domain = { name: "ToxGuard", version: "1", chainId, verifyingContract: await engine.getAddress() };
    const types = {
      Decision: [
        { name: "postId", type: "uint256" },
        { name: "modelId", type: "bytes32" },
        { name: "inputHash", type: "bytes32" },
        { name: "scoreBps", type: "uint16" },
        { name: "labels", type: "uint8" },
        { name: "deadline", type: "uint256" },
      ],
    };
    const sig = await oracle.signTypedData(domain, types, { postId, modelId, inputHash: hash, scoreBps, labels, deadline });
    tx = await engine.connect(relayer).submitDecisionBySig(postId, modelId, hash, scoreBps, labels, deadline, sig);
  } else {
    tx = await engine.connect(oracle).submitDecision(postId, modelId, hash, scoreBps, labels);
  }
  const rc = await tx.wait();
  const entry = { postId: Number(postId), action: "decision", scoreBps, labels, tx: tx.hash, gasUsed: Number(rc.gasUsed), mode: relayer ? "eip712" : "push" };
  journal(entry);
  if (log) log.push({ step: `submitDecision #${postId}${relayer ? " (EIP-712)" : ""}`, hash: tx.hash, gasUsed: Number(rc.gasUsed), block: rc.blockNumber, data: tx.data, calldataBytes: ethers.getBytes(tx.data).length });
  console.log(`допис ${postId}: score ${scoreBps} bps, мітки ${labels.toString(2).padStart(6, "0")}, tx ${tx.hash}`);
  return entry;
}

module.exports = { stubModel, processPost, journal };
