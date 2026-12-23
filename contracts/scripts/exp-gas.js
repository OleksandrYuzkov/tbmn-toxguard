const fs = require("fs");
const path = require("path");
const { ethers } = require("hardhat");

const REPEATS = 5;
const OUT = path.join(__dirname, "..", "..", "experiments", "results", "gas.json");
const DAY = 24 * 60 * 60;

function params(maxJurors) {
  return {
    appealStake: ethers.parseEther("0.01"),
    jurorBond: ethers.parseEther("0.05"),
    commitPeriod: DAY,
    revealPeriod: DAY,
    maxJurors,
    quorum: 3,
    minReputation: 0,
  };
}

async function deploy(maxJurors = 5) {
  const [admin, oracle] = await ethers.getSigners();
  const registry = await (await ethers.getContractFactory("PostRegistry")).deploy(admin.address);
  const engine = await (await ethers.getContractFactory("ModerationEngine")).deploy(admin.address, oracle.address, await registry.getAddress());
  const court = await (await ethers.getContractFactory("AppealCourt")).deploy(admin.address, await registry.getAddress(), await engine.getAddress(), params(maxJurors));
  const MOD = await registry.MODERATOR_ROLE();
  await registry.grantRole(MOD, await engine.getAddress());
  await registry.grantRole(MOD, await court.getAddress());
  await engine.grantRole(await engine.APPEALS_ROLE(), await court.getAddress());
  const model = ethers.sha256(ethers.toUtf8Bytes("model"));
  await engine.registerModel(model, 5000, "card");
  return { registry, engine, court, admin, oracle, model };
}

async function gasOf(txPromise) {
  const rc = await (await txPromise).wait();
  return Number(rc.gasUsed);
}

function text(n) {
  return "x".repeat(n);
}

async function post(registry, author, body) {
  const salt = ethers.hexlify(ethers.randomBytes(32));
  const hash = ethers.solidityPackedKeccak256(["bytes32", "string"], [salt, body]);
  const gas = await gasOf(registry.connect(author).createPost(hash, ethers.id(body + salt)));
  return { gas, id: await registry.postCount(), hash };
}

async function wallets(n) {
  const [admin] = await ethers.getSigners();
  const out = [];
  for (let i = 0; i < n; i++) {
    const w = ethers.Wallet.createRandom().connect(ethers.provider);
    await admin.sendTransaction({ to: w.address, value: ethers.parseEther("1") });
    out.push(w);
  }
  return out;
}

async function bySize() {
  const sizes = [16, 64, 256, 1024, 4096, 16384];
  const { registry } = await deploy();
  const [, , author] = await ethers.getSigners();
  const alt = await (await ethers.getContractFactory("OnChainTextRegistry")).deploy();
  await post(registry, author, "warm");
  await alt.connect(author).createPost("warm");
  const rows = [];
  for (const n of sizes) {
    for (let r = 0; r < REPEATS; r++) {
      const body = text(n);
      rows.push({ design: "hash", bytes: n, repeat: r, gas: (await post(registry, author, body)).gas });
      rows.push({ design: "text_on_chain", bytes: n, repeat: r, gas: await gasOf(alt.connect(author).createPost(body)) });
    }
    console.log("size", n, rows.slice(-2).map((x) => x.gas));
  }
  return rows;
}

async function byRecords() {
  const { registry, engine, oracle, model } = await deploy();
  const [, , author] = await ethers.getSigners();
  const checkpoints = new Set([1, 10, 100, 500, 1000, 2000]);
  const rows = [];
  for (let i = 1; i <= 2000; i++) {
    const p = await post(registry, author, `post ${i}`);
    if (checkpoints.has(i)) {
      const dec = await gasOf(engine.connect(oracle).submitDecision(p.id, model, p.hash, 9000, 1));
      const view = Number(await registry.getPostsByAuthor.estimateGas(author.address, 0, i));
      rows.push({ records: i, createPost: p.gas, submitDecision: dec, getPostsByAuthor_estimate: view });
      console.log("records", rows[rows.length - 1]);
      for (let r = 1; r < REPEATS; r++) {
        const q = await post(registry, author, `extra ${i} ${r}`);
        rows.push({ records: i, repeat: r, createPost: q.gas });
      }
    }
  }
  return rows;
}

async function byJurors() {
  const rows = [];
  for (const n of [3, 5, 7, 9, 11, 13, 15]) {
    for (let r = 0; r < REPEATS; r++) {
      const c = await deploy(15);
      const [, , author] = await ethers.getSigners();
      const js = await wallets(n);
      for (const j of js) await c.court.connect(j).joinJury({ value: ethers.parseEther("0.05") });
      const p = await post(c.registry, author, `appeal ${n} ${r}`);
      await c.engine.connect(c.oracle).submitDecision(p.id, c.model, p.hash, 9000, 1);
      const open = await gasOf(c.court.connect(author).openAppeal(p.id, { value: ethers.parseEther("0.01") }));
      const aid = await c.court.appealCount();
      const votes = js.map((_, i) => i % 3 !== 2);
      const salts = js.map((_, i) => ethers.zeroPadValue(ethers.toBeHex(i + 1), 32));
      for (let i = 0; i < n; i++) {
        const cm = await c.court.commitmentOf(aid, votes[i], salts[i], js[i].address);
        await c.court.connect(js[i]).commitVote(aid, cm);
      }
      await ethers.provider.send("evm_increaseTime", [DAY]);
      await ethers.provider.send("evm_mine", []);
      for (let i = 0; i < n; i++) await c.court.connect(js[i]).revealVote(aid, votes[i], salts[i]);
      await ethers.provider.send("evm_increaseTime", [DAY]);
      await ethers.provider.send("evm_mine", []);
      rows.push({ jurors: n, repeat: r, openAppeal: open, resolve: await gasOf(c.court.resolve(aid)) });
    }
    console.log("jurors", n, rows[rows.length - 1].resolve);
  }
  return rows;
}

async function main() {
  const out = { repeats: REPEATS, size: await bySize(), records: await byRecords(), jurors: await byJurors() };
  fs.mkdirSync(path.dirname(OUT), { recursive: true });
  fs.writeFileSync(OUT, JSON.stringify({ experiment: "gas", finished: new Date().toISOString(), ...out }, null, 2));
  console.log("збережено", OUT);
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
