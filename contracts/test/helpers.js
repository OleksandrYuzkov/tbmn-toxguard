const { ethers } = require("hardhat");

const DAY = 24 * 60 * 60;
const MODEL = ethers.sha256(ethers.toUtf8Bytes("tfidf-lr-baseline-v1"));
const MODEL2 = ethers.sha256(ethers.toUtf8Bytes("bilstm-v1"));
const State = { None: 0n, Pending: 1n, Published: 2n, Hidden: 3n, UnderAppeal: 4n, Restored: 5n, HiddenFinal: 6n };
const Appeal = { None: 0n, Open: 1n, Restored: 2n, Upheld: 3n };
const PARAMS = {
  appealStake: ethers.parseEther("0.01"),
  jurorBond: ethers.parseEther("0.05"),
  commitPeriod: DAY,
  revealPeriod: DAY,
  maxJurors: 5,
  quorum: 3,
  minReputation: 0,
};

function contentHash(salt, text) {
  return ethers.solidityPackedKeccak256(["bytes32", "string"], [salt, text]);
}

async function deployAll() {
  const [admin, oracle, author, j1, j2, j3, j4, j5, j6, eve] = await ethers.getSigners();
  const registry = await (await ethers.getContractFactory("PostRegistry")).deploy(admin.address);
  const engine = await (await ethers.getContractFactory("ModerationEngine")).deploy(
    admin.address,
    oracle.address,
    await registry.getAddress()
  );
  const court = await (await ethers.getContractFactory("AppealCourt")).deploy(
    admin.address,
    await registry.getAddress(),
    await engine.getAddress(),
    PARAMS
  );
  const MOD = await registry.MODERATOR_ROLE();
  await registry.grantRole(MOD, await engine.getAddress());
  await registry.grantRole(MOD, await court.getAddress());
  await engine.grantRole(await engine.APPEALS_ROLE(), await court.getAddress());
  await engine.registerModel(MODEL, 5000, "ipfs://model-card-v1");
  return { registry, engine, court, admin, oracle, author, jurors: [j1, j2, j3, j4, j5], j6, eve };
}

async function newPost(registry, author, text = "hello world") {
  const salt = ethers.hexlify(ethers.randomBytes(32));
  const hash = contentHash(salt, text);
  const ref = ethers.id(`db:${text}`);
  await registry.connect(author).createPost(hash, ref);
  const id = await registry.postCount();
  return { id, salt, hash, text };
}

async function hiddenPost(ctx, text = "you are an idiot") {
  const p = await newPost(ctx.registry, ctx.author, text);
  await ctx.engine.connect(ctx.oracle).submitDecision(p.id, MODEL, p.hash, 9100, 0b001001);
  return p;
}

async function joinAll(court, jurors) {
  for (const j of jurors) await court.connect(j).joinJury({ value: PARAMS.jurorBond });
}

function salted(i) {
  return ethers.zeroPadValue(ethers.toBeHex(1000 + i), 32);
}

async function commitAll(court, appealId, jurors, votes) {
  for (let i = 0; i < jurors.length; i++) {
    const c = await court.commitmentOf(appealId, votes[i], salted(i), jurors[i].address);
    await court.connect(jurors[i]).commitVote(appealId, c);
  }
}

async function revealAll(court, appealId, jurors, votes) {
  for (let i = 0; i < jurors.length; i++) {
    await court.connect(jurors[i]).revealVote(appealId, votes[i], salted(i));
  }
}

module.exports = { DAY, MODEL, MODEL2, State, Appeal, PARAMS, contentHash, deployAll, newPost, hiddenPost, joinAll, salted, commitAll, revealAll };
