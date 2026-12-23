const { expect } = require("chai");
const { ethers } = require("hardhat");
const { loadFixture, time } = require("@nomicfoundation/hardhat-toolbox/network-helpers");
const { DAY, MODEL, MODEL2, State, PARAMS, deployAll, newPost, joinAll, commitAll, revealAll } = require("./helpers");

describe("Інтеграція: головний сценарій теми", function () {
  it("публікація -> модель приховує -> апеляція -> журі за автора -> відновлення і повернення застави", async function () {
    const { registry, engine, court, oracle, author, jurors } = await loadFixture(deployAll);
    await joinAll(court, jurors.slice(0, 3));

    const p = await newPost(registry, author, "Your edit was wrong, read the sources first");
    expect(await registry.verifyContent(p.id, p.salt, p.text)).to.equal(true);
    await engine.connect(oracle).submitDecision(p.id, MODEL, p.hash, 7300, 0b000001);
    expect((await registry.getPost(p.id)).state).to.equal(State.Hidden);

    const before = await ethers.provider.getBalance(author.address);
    const openTx = await court.connect(author).openAppeal(p.id, { value: PARAMS.appealStake });
    const openRc = await openTx.wait();

    const votes = [true, true, true];
    await commitAll(court, 1, jurors.slice(0, 3), votes);
    await time.increase(DAY);
    await revealAll(court, 1, jurors.slice(0, 3), votes);
    await time.increase(DAY);
    await court.connect(jurors[0]).resolve(1);

    expect((await registry.getPost(p.id)).state).to.equal(State.Restored);
    const d = await engine.getDecision(p.id);
    expect(d.overturned).to.equal(true);
    expect(d.modelId).to.equal(MODEL);

    const wTx = await court.connect(author).withdraw();
    const wRc = await wTx.wait();
    const gas = openRc.gasUsed * openRc.gasPrice + wRc.gasUsed * wRc.gasPrice;
    expect(await ethers.provider.getBalance(author.address)).to.equal(before - gas);
  });

  it("аудит: статистика двох моделей рахується незалежно", async function () {
    const { registry, engine, court, oracle, author, jurors } = await loadFixture(deployAll);
    await engine.registerModel(MODEL2, 7000, "ipfs://bilstm");
    await joinAll(court, jurors.slice(0, 3));
    const scores = [[MODEL, 9000], [MODEL, 200], [MODEL2, 6500], [MODEL2, 8000], [MODEL2, 9900]];
    const ids = [];
    for (const [m, s] of scores) {
      const p = await newPost(registry, author, `text ${s}`);
      await engine.connect(oracle).submitDecision(p.id, m, p.hash, s, 0);
      ids.push(p.id);
    }
    await court.connect(author).openAppeal(ids[3], { value: PARAMS.appealStake });
    await commitAll(court, 1, jurors.slice(0, 3), [true, true, false]);
    await time.increase(DAY);
    await revealAll(court, 1, jurors.slice(0, 3), [true, true, false]);
    await time.increase(DAY);
    await court.resolve(1);
    expect(await engine.modelStats(MODEL)).to.deep.equal([2n, 1n, 0n]);
    expect(await engine.modelStats(MODEL2)).to.deep.equal([3n, 2n, 1n]);

    const logs = await engine.queryFilter(engine.filters.DecisionOverturned());
    expect(logs.map((l) => l.args.postId)).to.deep.equal([ids[3]]);
  });

  it("скомпрометований оракул: пауза, заміна ключа, нові рішення від нового ключа", async function () {
    const { registry, engine, admin, oracle, author, eve } = await loadFixture(deployAll);
    const p1 = await newPost(registry, author, "a");
    await engine.connect(oracle).submitDecision(p1.id, MODEL, p1.hash, 9999, 63);
    await engine.connect(admin).pause();
    const p2 = await newPost(registry, author, "b");
    await expect(engine.connect(oracle).submitDecision(p2.id, MODEL, p2.hash, 9999, 63)).to.be.revertedWithCustomError(
      engine,
      "EnforcedPause"
    );
    await engine.setOracle(oracle.address, eve.address);
    await engine.unpause();
    await expect(engine.connect(oracle).submitDecision(p2.id, MODEL, p2.hash, 9999, 63)).to.be.reverted;
    await engine.connect(eve).submitDecision(p2.id, MODEL, p2.hash, 100, 0);
    expect((await registry.getPost(p2.id)).state).to.equal(State.Published);
  });

  it("баланс контракту апеляцій дорівнює сумі зобов'язань після кількох справ", async function () {
    const ctx = await loadFixture(deployAll);
    const { registry, engine, court, oracle, author, jurors } = ctx;
    await joinAll(court, jurors);
    for (let k = 0; k < 3; k++) {
      const p = await newPost(registry, author, `case ${k}`);
      await engine.connect(oracle).submitDecision(p.id, MODEL, p.hash, 9000, 1);
      await court.connect(author).openAppeal(p.id, { value: PARAMS.appealStake });
    }
    const plans = [[true, true, true, false, false], [false, false, false, true, true], [true, false, true, false, true]];
    for (let a = 1; a <= 3; a++) await commitAll(court, a, jurors, plans[a - 1]);
    await time.increase(DAY);
    for (let a = 1; a <= 3; a++) await revealAll(court, a, jurors.slice(0, 4), plans[a - 1].slice(0, 4));
    await time.increase(DAY);
    for (let a = 1; a <= 3; a++) await court.resolve(a);

    let owed = 0n;
    for (const s of [author, ctx.admin, ...jurors]) {
      owed += await court.credit(s.address);
      owed += (await court.jurors(s.address)).bond;
    }
    const third = await court.getAppeal(3);
    expect(third.state).to.equal(1n);
    expect(await court.roundOf(3)).to.equal(1);
    owed += third.stake + (await court.carryOf(3));
    expect(await ethers.provider.getBalance(await court.getAddress())).to.equal(owed);
  });
});
