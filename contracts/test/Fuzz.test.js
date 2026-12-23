const { expect } = require("chai");
const { ethers } = require("hardhat");
const { time } = require("@nomicfoundation/hardhat-toolbox/network-helpers");
const { DAY, MODEL, PARAMS, contentHash, deployAll } = require("./helpers");

function rng(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const SEEDS = [1, 42, 2026];
const STEPS = 250;

describe("Фазинг послідовностей дій з інваріантами @skip-on-coverage", function () {
  for (const seed of SEEDS) {
    it(`seed ${seed}: ${STEPS} випадкових дій, 4 інваріанти після кожної`, async function () {
      const ctx = await deployAll();
      const { registry, engine, court, oracle, admin } = ctx;
      const rand = rng(seed);
      const pick = (arr) => arr[Math.floor(rand() * arr.length)];
      const signers = await ethers.getSigners();
      const authors = signers.slice(10, 14);
      const jurors = signers.slice(3, 9);
      const everyone = [admin, ...authors, ...jurors];
      const posts = [];
      const appeals = [];
      const prevState = new Map();
      const stats = { ok: 0, reverted: 0 };

      for (const j of jurors) await court.connect(j).joinJury({ value: PARAMS.jurorBond });

      const actions = [
        async () => {
          const a = pick(authors);
          const salt = ethers.hexlify(ethers.randomBytes(32));
          await registry.connect(a).createPost(contentHash(salt, `t${posts.length}`), ethers.ZeroHash);
          posts.push({ id: await registry.postCount(), author: a, hash: contentHash(salt, `t${posts.length}`) });
        },
        async () => {
          const p = pick(posts);
          const good = rand() < 0.85;
          await engine
            .connect(oracle)
            .submitDecision(p.id, MODEL, good ? p.hash : ethers.id("fake"), Math.floor(Math.sqrt(rand()) * 10001), Math.floor(rand() * 64));
        },
        async () => {
          const hidden = [];
          for (const q of posts) if ((await registry.getPost(q.id)).state === 3n) hidden.push(q);
          const p = hidden.length && rand() < 0.9 ? pick(hidden) : pick(posts);
          await court.connect(rand() < 0.85 ? p.author : pick(jurors)).openAppeal(p.id, { value: PARAMS.appealStake });
          appeals.push(await court.appealCount());
        },
        async () => {
          const id = pick(appeals);
          const j = pick(jurors);
          const vote = rand() < 0.6;
          const salt = ethers.zeroPadValue(ethers.toBeHex(Number(id) * 100 + jurors.indexOf(j)), 32);
          j.votes = j.votes || {};
          j.votes[id] = vote;
          await court.connect(j).commitVote(id, await court.commitmentOf(id, vote, salt, j.address));
        },
        async () => {
          const id = pick(appeals);
          const j = pick(jurors);
          const vote = j.votes && j.votes[id] !== undefined ? j.votes[id] : rand() < 0.5;
          const salt = ethers.zeroPadValue(ethers.toBeHex(Number(id) * 100 + jurors.indexOf(j)), 32);
          await court.connect(j).revealVote(id, vote, salt);
        },
        async () => court.connect(pick(everyone)).resolve(pick(appeals)),
        async () => court.connect(pick(everyone)).withdraw(),
        async () => registry.connect(pick(everyone)).finalizeExpired(pick(posts).id),
        async () => registry.connect(pick(everyone)).setState(pick(posts).id, Math.floor(rand() * 7)),
        async () => time.increase(Math.floor(rand() * DAY / 2)),
        async () => court.connect(pick(jurors)).leaveJury(),
        async () => court.connect(pick(jurors)).joinJury({ value: PARAMS.jurorBond }),
      ];

      for (let step = 0; step < STEPS; step++) {
        const weights = [3, 3, 3, 5, 4, 2, 1, 1, 1, 2, 1, 1];
        let r = rand() * weights.reduce((x, y) => x + y, 0);
        let idx = 0;
        while (r >= weights[idx]) r -= weights[idx++];
        if (posts.length === 0) idx = 0;
        try {
          await actions[idx]();
          stats.ok++;
        } catch (e) {
          stats.reverted++;
        }

        let owed = 0n;
        for (const s of everyone) owed += (await court.credit(s.address)) + (await court.jurors(s.address)).bond;
        for (let a = 1n; a <= (await court.appealCount()); a++) {
          const ap = await court.getAppeal(a);
          if (ap.state === 1n) owed += ap.stake + (await court.carryOf(a));
        }
        expect(await ethers.provider.getBalance(await court.getAddress()), "I1 баланс = зобов'язання").to.equal(owed);

        const [dec, hid, ovr] = await engine.modelStats(MODEL);
        expect(hid <= dec && ovr <= hid, "I2 overturned <= hidden <= decisions").to.equal(true);

        let decided = 0n;
        let restored = 0n;
        for (const p of posts) {
          const st = (await registry.getPost(p.id)).state;
          const prev = prevState.get(p.id) ?? 1n;
          if (st !== prev) expect(await registry.isAllowed(prev, st), `I3 перехід ${prev}->${st}`).to.equal(true);
          prevState.set(p.id, st);
          if (st !== 1n) decided++;
          if (st === 5n) restored++;
        }
        expect(dec, "I4 рішень = дописів не в Pending").to.equal(decided);
        expect(ovr, "I4 скасованих = відновлених").to.equal(restored);
      }
      console.log(`      seed ${seed}: успішних дій ${stats.ok}, відхилених ${stats.reverted}, дописів ${posts.length}, апеляцій ${appeals.length}`);
      expect(stats.ok).to.be.greaterThan(STEPS / 4);
    });
  }
});
