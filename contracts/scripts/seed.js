const { ethers, network } = require("hardhat");
const store = require("../offchain/store");
const { contracts } = require("./common");

const TEXTS = [
  "Thanks for fixing the citation in the history section.",
  "I disagree with this edit, the source from 2019 says otherwise.",
  "You are a stupid idiot, stop editing this page.",
  "Could someone add a photo of the bridge?",
  "Shut up, loser, nobody cares about your opinion.",
  "Great article, the timeline is very clear now.",
];

async function main() {
  const { registry, court, d } = await contracts();
  const signers = await ethers.getSigners();
  const live = network.name === "sepolia";
  const authors = live ? [signers[0]] : signers.slice(2, 5);
  for (let i = 0; i < TEXTS.length; i++) {
    const a = authors[i % authors.length];
    const rec = store.save(TEXTS[i], a.address);
    const tx = await registry.connect(a).createPost(rec.hash, rec.ref);
    await tx.wait();
    console.log(`допис ${await registry.postCount()} від ${a.address.slice(0, 8)}: ${rec.id}`);
  }
  if (!live) {
    for (const j of signers.slice(5, 10)) {
      await (await court.connect(j).joinJury({ value: BigInt(d.params.jurorBond) })).wait();
      console.log(`присяжний ${j.address}`);
    }
  }
}

main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
