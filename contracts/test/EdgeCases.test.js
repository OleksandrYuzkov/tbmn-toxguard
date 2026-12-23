const { expect } = require("chai");
const { ethers } = require("hardhat");
const { loadFixture, time } = require("@nomicfoundation/hardhat-toolbox/network-helpers");
const { DAY, MODEL, MODEL2, PARAMS, deployAll, newPost, hiddenPost, joinAll, salted, commitAll } = require("./helpers");

describe("Граничні випадки", function () {
  it("AppealCourt: кожна нульова адреса і кожен нульовий параметр конструктора відхиляються", async function () {
    const { registry, engine, admin } = await loadFixture(deployAll);
    const F = await ethers.getContractFactory("AppealCourt");
    const r = await registry.getAddress();
    const e = await engine.getAddress();
    const Z = ethers.ZeroAddress;
    for (const args of [[admin.address, Z, e], [admin.address, r, Z]]) {
      await expect(F.deploy(...args, PARAMS)).to.be.revertedWithCustomError(F, "ZeroAddress");
    }
    for (const k of ["jurorBond", "commitPeriod", "revealPeriod", "quorum"]) {
      await expect(F.deploy(admin.address, r, e, { ...PARAMS, [k]: 0 })).to.be.revertedWithCustomError(F, "BadParams");
    }
  });

  it("ModerationEngine: нульовий адміністратор і нульовий реєстр відхиляються", async function () {
    const { registry, admin, oracle } = await loadFixture(deployAll);
    const F = await ethers.getContractFactory("ModerationEngine");
    await expect(F.deploy(ethers.ZeroAddress, oracle.address, await registry.getAddress())).to.be.revertedWithCustomError(F, "ZeroAddress");
    await expect(F.deploy(admin.address, oracle.address, ethers.ZeroAddress)).to.be.revertedWithCustomError(F, "ZeroAddress");
  });

  it("вимикати модель може лише адміністратор", async function () {
    const { engine, eve } = await loadFixture(deployAll);
    await expect(engine.connect(eve).deactivateModel(MODEL)).to.be.revertedWithCustomError(engine, "AccessControlUnauthorizedAccount");
  });

  it("повторне скасування рішення відхиляється", async function () {
    const { engine, registry, admin, oracle, author } = await loadFixture(deployAll);
    await engine.grantRole(await engine.APPEALS_ROLE(), admin.address);
    const p = await newPost(registry, author);
    await engine.connect(oracle).submitDecision(p.id, MODEL, p.hash, 9000, 1);
    await engine.markOverturned(p.id);
    await expect(engine.markOverturned(p.id)).to.be.revertedWithCustomError(engine, "AlreadyOverturned").withArgs(p.id);
  });

  it("AppealCourt: зняти паузу може лише PAUSER_ROLE", async function () {
    const { court, eve } = await loadFixture(deployAll);
    await court.pause();
    await expect(court.connect(eve).unpause()).to.be.revertedWithCustomError(court, "AccessControlUnauthorizedAccount");
  });

  it("оштрафований присяжний випадає з пулу, доки не поповнить заставу", async function () {
    const ctx = await loadFixture(deployAll);
    const { court, author, jurors } = ctx;
    await joinAll(court, jurors.slice(0, 3));
    const p1 = await hiddenPost(ctx, "case 1");
    const p2 = await hiddenPost(ctx, "case 2");
    await court.connect(author).openAppeal(p1.id, { value: PARAMS.appealStake });
    await commitAll(court, 1, jurors.slice(1, 3), [true, true]);
    await time.increase(DAY);
    await court.connect(jurors[1]).revealVote(1, true, salted(0));
    await court.connect(jurors[2]).revealVote(1, true, salted(1));
    await time.increase(DAY);
    await court.resolve(1);
    expect(await court.poolSize()).to.equal(2n);
    await expect(court.connect(author).openAppeal(p2.id, { value: PARAMS.appealStake })).to.be.revertedWithCustomError(court, "NotEnoughJurors");
    await court.connect(jurors[0]).joinJury({ value: PARAMS.jurorBond / 10n });
    expect((await court.jurors(jurors[0].address)).bond).to.equal(PARAMS.jurorBond);
    await court.connect(author).openAppeal(p2.id, { value: PARAMS.appealStake });
    expect(await court.selected(2, jurors[0].address)).to.equal(true);
  });

  it("штраф не перевищує залишок застави після багатьох пропущених справ", async function () {
    const ctx = await loadFixture(deployAll);
    const { court, registry, author, jurors } = ctx;
    await joinAll(court, jurors.slice(0, 3));
    const n = 11;
    for (let k = 0; k < n; k++) {
      const p = await hiddenPost(ctx, `spam ${k}`);
      await court.connect(author).openAppeal(p.id, { value: PARAMS.appealStake });
    }
    await time.increase(2 * DAY);
    for (let k = 1; k <= n; k++) await court.resolve(k);
    for (const j of jurors.slice(0, 3)) expect((await court.jurors(j.address)).bond).to.equal(0n);
    expect((await court.getJurors(1)).length).to.equal(3);
    expect(await court.poolSize()).to.equal(0n);
    expect(await registry.postCount()).to.equal(BigInt(n));
  });
});
