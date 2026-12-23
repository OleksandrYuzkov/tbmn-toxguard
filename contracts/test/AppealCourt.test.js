const { expect } = require("chai");
const { ethers } = require("hardhat");
const { loadFixture, time } = require("@nomicfoundation/hardhat-toolbox/network-helpers");
const { anyValue } = require("@nomicfoundation/hardhat-chai-matchers/withArgs");
const { DAY, MODEL, State, Appeal, PARAMS, deployAll, newPost, hiddenPost, joinAll, salted, commitAll, revealAll } = require("./helpers");

async function openedAppeal() {
  const ctx = await deployAll();
  await joinAll(ctx.court, ctx.jurors);
  const post = await hiddenPost(ctx);
  await ctx.court.connect(ctx.author).openAppeal(post.id, { value: PARAMS.appealStake });
  return { ...ctx, post, appealId: 1n };
}

describe("AppealCourt", function () {
  describe("журі", function () {
    it("присяжний вносить заставу і стає активним", async function () {
      const { court, jurors } = await loadFixture(deployAll);
      await expect(court.connect(jurors[0]).joinJury({ value: PARAMS.jurorBond }))
        .to.emit(court, "JurorJoined")
        .withArgs(jurors[0].address, PARAMS.jurorBond);
      const j = await court.jurors(jurors[0].address);
      expect(j.active).to.equal(true);
      expect(j.bond).to.equal(PARAMS.jurorBond);
    });

    it("замала застава відхиляється", async function () {
      const { court, jurors } = await loadFixture(deployAll);
      await expect(court.connect(jurors[0]).joinJury({ value: PARAMS.jurorBond - 1n }))
        .to.be.revertedWithCustomError(court, "BondTooLow")
        .withArgs(PARAMS.jurorBond - 1n, PARAMS.jurorBond);
    });

    it("користувач з негативною репутацією не може стати присяжним", async function () {
      const { court, registry, admin, eve } = await loadFixture(deployAll);
      await registry.grantRole(await registry.MODERATOR_ROLE(), admin.address);
      await registry.adjustReputation(eve.address, -1);
      await expect(court.connect(eve).joinJury({ value: PARAMS.jurorBond }))
        .to.be.revertedWithCustomError(court, "LowReputation")
        .withArgs(-1);
    });

    it("вихід з журі нараховує заставу, повторний вихід відхиляється", async function () {
      const { court, jurors } = await loadFixture(deployAll);
      await court.connect(jurors[0]).joinJury({ value: PARAMS.jurorBond });
      await expect(court.connect(jurors[0]).leaveJury()).to.emit(court, "JurorLeft").withArgs(jurors[0].address, PARAMS.jurorBond);
      expect(await court.credit(jurors[0].address)).to.equal(PARAMS.jurorBond);
      await expect(court.connect(jurors[0]).leaveJury()).to.be.revertedWithCustomError(court, "NotJuror");
    });

    it("присяжний у відкритій справі не може вийти", async function () {
      const { court, jurors, appealId } = await loadFixture(openedAppeal);
      await commitAll(court, appealId, [jurors[0]], [true]);
      await expect(court.connect(jurors[0]).leaveJury()).to.be.revertedWithCustomError(court, "JurorBusy").withArgs(1);
    });
  });

  describe("openAppeal", function () {
    it("автор відкриває апеляцію, допис переходить в UnderAppeal", async function () {
      const ctx = await loadFixture(deployAll);
      await joinAll(ctx.court, ctx.jurors);
      const p = await hiddenPost(ctx);
      const tx = ctx.court.connect(ctx.author).openAppeal(p.id, { value: PARAMS.appealStake });
      await expect(tx).to.emit(ctx.court, "AppealOpened");
      await expect(tx).to.emit(ctx.registry, "PostStateChanged").withArgs(p.id, State.Hidden, State.UnderAppeal);
      const a = await ctx.court.getAppeal(1);
      expect(a.postId).to.equal(p.id);
      expect(a.stake).to.equal(PARAMS.appealStake);
      expect(a.state).to.equal(Appeal.Open);
      expect(await ethers.provider.getBalance(await ctx.court.getAddress())).to.equal(PARAMS.appealStake + 5n * PARAMS.jurorBond);
    });

    it("не автор не може оскаржити", async function () {
      const ctx = await loadFixture(deployAll);
      const p = await hiddenPost(ctx);
      await expect(ctx.court.connect(ctx.eve).openAppeal(p.id, { value: PARAMS.appealStake }))
        .to.be.revertedWithCustomError(ctx.court, "NotAuthor")
        .withArgs(ctx.eve.address);
    });

    it("опублікований допис оскаржити не можна", async function () {
      const ctx = await loadFixture(deployAll);
      const p = await newPost(ctx.registry, ctx.author);
      await ctx.engine.connect(ctx.oracle).submitDecision(p.id, MODEL, p.hash, 100, 0);
      await expect(ctx.court.connect(ctx.author).openAppeal(p.id, { value: PARAMS.appealStake })).to.be.revertedWithCustomError(
        ctx.registry,
        "NotHidden"
      );
    });

    it("застава не дорівнює appealStake", async function () {
      const ctx = await loadFixture(deployAll);
      const p = await hiddenPost(ctx);
      await expect(ctx.court.connect(ctx.author).openAppeal(p.id, { value: 1n }))
        .to.be.revertedWithCustomError(ctx.court, "StakeMismatch")
        .withArgs(1n, PARAMS.appealStake);
    });

    it("після 7 днів апеляція не приймається", async function () {
      const ctx = await loadFixture(deployAll);
      const p = await hiddenPost(ctx);
      await time.increase(7 * DAY + 1);
      await expect(ctx.court.connect(ctx.author).openAppeal(p.id, { value: PARAMS.appealStake })).to.be.revertedWithCustomError(
        ctx.court,
        "AppealWindowClosed"
      );
    });

    it("повторна апеляція на той самий допис відхиляється", async function () {
      const { court, author, post } = await loadFixture(openedAppeal);
      await expect(court.connect(author).openAppeal(post.id, { value: PARAMS.appealStake }))
        .to.be.revertedWithCustomError(court, "AppealExists")
        .withArgs(1n);
    });

    it("на паузі нові апеляції і присяжні не приймаються", async function () {
      const ctx = await loadFixture(deployAll);
      const p = await hiddenPost(ctx);
      await expect(ctx.court.connect(ctx.eve).pause()).to.be.revertedWithCustomError(ctx.court, "AccessControlUnauthorizedAccount");
      await ctx.court.pause();
      await expect(ctx.court.connect(ctx.author).openAppeal(p.id, { value: PARAMS.appealStake })).to.be.revertedWithCustomError(
        ctx.court,
        "EnforcedPause"
      );
      await expect(ctx.court.connect(ctx.jurors[0]).joinJury({ value: PARAMS.jurorBond })).to.be.revertedWithCustomError(
        ctx.court,
        "EnforcedPause"
      );
      await ctx.court.unpause();
      await joinAll(ctx.court, ctx.jurors);
      await ctx.court.connect(ctx.author).openAppeal(p.id, { value: PARAMS.appealStake });
    });
  });

  describe("commit-reveal", function () {
    it("голос зберігається лише хешем, подія без змісту голосу", async function () {
      const { court, jurors, appealId } = await loadFixture(openedAppeal);
      const c = await court.commitmentOf(appealId, true, salted(0), jurors[0].address);
      await expect(court.connect(jurors[0]).commitVote(appealId, c)).to.emit(court, "VoteCommitted").withArgs(appealId, jurors[0].address);
      const v = await court.getVote(appealId, jurors[0].address);
      expect(v.commitment).to.equal(c);
      expect(v.revealed).to.equal(false);
    });

    it("автор не може голосувати у своїй справі", async function () {
      const { court, author, appealId } = await loadFixture(openedAppeal);
      await court.connect(author).joinJury({ value: PARAMS.jurorBond });
      await expect(court.connect(author).commitVote(appealId, ethers.id("x"))).to.be.revertedWithCustomError(court, "AuthorCannotVote");
    });

    it("не обраний, порожній і повторний commit відхиляються", async function () {
      const { court, jurors, eve, appealId } = await loadFixture(openedAppeal);
      await expect(court.connect(eve).commitVote(appealId, ethers.id("x"))).to.be.revertedWithCustomError(court, "NotSelected").withArgs(eve.address);
      await expect(court.connect(jurors[0]).commitVote(appealId, ethers.ZeroHash)).to.be.revertedWithCustomError(court, "EmptyCommitment");
      await court.connect(jurors[0]).commitVote(appealId, ethers.id("x"));
      await expect(court.connect(jurors[0]).commitVote(appealId, ethers.id("y"))).to.be.revertedWithCustomError(court, "AlreadyCommitted");
    });

    it("присяжний, що вступив після жеребу, не голосує у справі", async function () {
      const { court, j6, appealId } = await loadFixture(openedAppeal);
      await court.connect(j6).joinJury({ value: PARAMS.jurorBond });
      await expect(court.connect(j6).commitVote(appealId, ethers.id("x"))).to.be.revertedWithCustomError(court, "NotSelected");
    });

    it("commit після дедлайну і reveal до дедлайну відхиляються", async function () {
      const { court, jurors, appealId } = await loadFixture(openedAppeal);
      await commitAll(court, appealId, [jurors[0]], [true]);
      await expect(court.connect(jurors[0]).revealVote(appealId, true, salted(0))).to.be.revertedWithCustomError(court, "WrongPhase");
      await time.increase(DAY);
      await expect(court.connect(jurors[1]).commitVote(appealId, ethers.id("x"))).to.be.revertedWithCustomError(court, "WrongPhase");
    });

    it("reveal з іншим голосом або сіллю відхиляється", async function () {
      const { court, jurors, appealId } = await loadFixture(openedAppeal);
      await commitAll(court, appealId, [jurors[0]], [true]);
      await time.increase(DAY);
      await expect(court.connect(jurors[0]).revealVote(appealId, false, salted(0))).to.be.revertedWithCustomError(court, "BadReveal");
      await expect(court.connect(jurors[0]).revealVote(appealId, true, salted(9))).to.be.revertedWithCustomError(court, "BadReveal");
      await expect(court.connect(jurors[0]).revealVote(appealId, true, salted(0)))
        .to.emit(court, "VoteRevealed")
        .withArgs(appealId, jurors[0].address, true);
      await expect(court.connect(jurors[0]).revealVote(appealId, true, salted(0))).to.be.revertedWithCustomError(court, "AlreadyRevealed");
    });

    it("чужий хеш не можна розкрити від свого імені (front-running)", async function () {
      const { court, jurors, appealId } = await loadFixture(openedAppeal);
      const c = await court.commitmentOf(appealId, true, salted(0), jurors[0].address);
      await court.connect(jurors[0]).commitVote(appealId, c);
      await court.connect(jurors[1]).commitVote(appealId, c);
      await time.increase(DAY);
      await expect(court.connect(jurors[1]).revealVote(appealId, true, salted(0))).to.be.revertedWithCustomError(court, "BadReveal");
    });

    it("reveal без commit і після фази reveal відхиляється", async function () {
      const { court, jurors, appealId } = await loadFixture(openedAppeal);
      await commitAll(court, appealId, [jurors[0]], [true]);
      await time.increase(DAY);
      await expect(court.connect(jurors[1]).revealVote(appealId, true, salted(1))).to.be.revertedWithCustomError(court, "NotCommitted");
      await time.increase(DAY);
      await expect(court.connect(jurors[0]).revealVote(appealId, true, salted(0))).to.be.revertedWithCustomError(court, "WrongPhase");
    });

    it("операції з неіснуючою апеляцією відхиляються", async function () {
      const { court } = await loadFixture(deployAll);
      await expect(court.commitVote(9, ethers.id("x"))).to.be.revertedWithCustomError(court, "UnknownAppeal").withArgs(9);
      await expect(court.getAppeal(9)).to.be.revertedWithCustomError(court, "UnknownAppeal");
    });
  });

  describe("resolve", function () {
    it("до кінця фази reveal відхиляється", async function () {
      const { court, appealId } = await loadFixture(openedAppeal);
      await time.increase(DAY);
      await expect(court.resolve(appealId)).to.be.revertedWithCustomError(court, "WrongPhase");
    });

    it("більшість за автора: допис відновлено, застава повернута, рішення моделі скасоване", async function () {
      const { court, registry, engine, author, jurors, post, appealId } = await loadFixture(openedAppeal);
      const votes = [true, true, true, false];
      await commitAll(court, appealId, jurors.slice(0, 4), votes);
      await time.increase(DAY);
      await revealAll(court, appealId, jurors.slice(0, 4), votes);
      await time.increase(DAY);
      const tx = court.resolve(appealId);
      await expect(tx).to.emit(court, "AppealResolved").withArgs(appealId, post.id, true, 3, 1);
      await expect(tx).to.emit(engine, "DecisionOverturned").withArgs(post.id, MODEL);
      await expect(tx).to.emit(registry, "PostStateChanged").withArgs(post.id, State.UnderAppeal, State.Restored);
      await expect(tx).to.emit(court, "JurorSlashed").withArgs(appealId, jurors[3].address, PARAMS.jurorBond / 10n);
      await expect(tx).to.emit(court, "JurorSlashed").withArgs(appealId, jurors[4].address, PARAMS.jurorBond / 10n);
      expect(await court.credit(author.address)).to.equal(PARAMS.appealStake);
      expect(await registry.reputation(author.address)).to.equal(1n);
      expect((await engine.getDecision(post.id)).overturned).to.equal(true);
      expect(await engine.modelStats(MODEL)).to.deep.equal([1n, 1n, 1n]);
      const share = (2n * PARAMS.jurorBond) / 10n / 3n;
      for (const j of jurors.slice(0, 3)) expect(await court.credit(j.address)).to.equal(share);
      expect((await court.jurors(jurors[3].address)).bond).to.equal(PARAMS.jurorBond - PARAMS.jurorBond / 10n);
    });

    it("більшість проти автора: допис остаточно прихований, застава ділиться між більшістю", async function () {
      const { court, registry, author, jurors, post, appealId } = await loadFixture(openedAppeal);
      const votes = [false, false, true];
      await commitAll(court, appealId, jurors.slice(0, 3), votes);
      await time.increase(DAY);
      await revealAll(court, appealId, jurors.slice(0, 3), votes);
      await time.increase(DAY);
      await expect(court.resolve(appealId)).to.emit(court, "AppealResolved").withArgs(appealId, post.id, false, 1, 2);
      expect((await registry.getPost(post.id)).state).to.equal(State.HiddenFinal);
      expect(await court.credit(author.address)).to.equal(0n);
      expect(await registry.reputation(author.address)).to.equal(-1n);
      const pool = PARAMS.appealStake + (3n * PARAMS.jurorBond) / 10n;
      expect(await court.credit(jurors[0].address)).to.equal(pool / 2n);
    });

    it("без кворуму застава повертається автору, нерозкриті голоси штрафуються на користь платформи", async function () {
      const { court, registry, admin, author, jurors, post, appealId } = await loadFixture(openedAppeal);
      await commitAll(court, appealId, jurors.slice(0, 3), [true, true, true]);
      await time.increase(DAY);
      await revealAll(court, appealId, jurors.slice(0, 2), [true, true]);
      await time.increase(DAY);
      await court.connect(author).resolve(appealId);
      expect((await registry.getPost(post.id)).state).to.equal(State.HiddenFinal);
      expect(await court.credit(author.address)).to.equal(PARAMS.appealStake);
      expect(await court.credit(admin.address)).to.equal((3n * PARAMS.jurorBond) / 10n);
      expect(await court.credit(jurors[0].address)).to.equal(0n);
      expect(await registry.reputation(author.address)).to.equal(0n);
    });

    it("нічия запускає новий раунд з новим жеребом, штрафи переходять у раунд", async function () {
      const { court, registry, author, jurors, post, appealId } = await loadFixture(openedAppeal);
      const votes = [true, true, false, false];
      await commitAll(court, appealId, jurors.slice(0, 4), votes);
      await time.increase(DAY);
      await revealAll(court, appealId, jurors.slice(0, 4), votes);
      await time.increase(DAY);
      await expect(court.resolve(appealId)).to.emit(court, "AppealRetried");
      expect(await court.roundOf(appealId)).to.equal(1);
      expect(await court.carryOf(appealId)).to.equal(PARAMS.jurorBond / 10n);
      expect((await court.getAppeal(appealId)).state).to.equal(Appeal.Open);
      expect((await registry.getPost(post.id)).state).to.equal(State.UnderAppeal);
      expect(await court.credit(author.address)).to.equal(0n);
      expect(await court.poolSize()).to.equal(4n);
      const jury = (await court.getJurors(appealId)).map((a) => jurors.find((j) => j.address === a));
      expect(jury.length).to.equal(4);
      expect((await court.getVote(appealId, jurors[0].address)).commitment).to.equal(ethers.ZeroHash);
      const v2 = jury.map(() => true);
      await commitAll(court, appealId, jury, v2);
      await time.increase(DAY);
      await revealAll(court, appealId, jury, v2);
      await time.increase(DAY);
      await expect(court.resolve(appealId)).to.emit(court, "AppealResolved").withArgs(appealId, post.id, true, 4, 0);
      expect(await court.carryOf(appealId)).to.equal(0n);
      const share = PARAMS.jurorBond / 10n / 4n;
      for (const j of jury) expect(await court.credit(j.address)).to.equal(share);
    });

    it("після MAX_ROUNDS раундів без більшості справа закривається, застава автору", async function () {
      const ctx = await loadFixture(deployAll);
      const { court, registry, admin, author, jurors } = ctx;
      for (const j of jurors) await court.connect(j).joinJury({ value: 3n * PARAMS.jurorBond });
      const post = await hiddenPost(ctx);
      await court.connect(author).openAppeal(post.id, { value: PARAMS.appealStake });
      const appealId = 1n;
      const rounds = Number(await court.MAX_ROUNDS());
      for (let k = 1; k < rounds; k++) {
        await time.increase(2 * DAY);
        await expect(court.resolve(appealId)).to.emit(court, "AppealRetried").withArgs(appealId, k, anyValue, anyValue);
      }
      expect(await court.carryOf(appealId)).to.equal(BigInt(rounds - 1) * 5n * (PARAMS.jurorBond / 10n));
      expect(await court.roundOf(appealId)).to.equal(rounds - 1);
      await time.increase(2 * DAY);
      await expect(court.resolve(appealId)).to.emit(court, "AppealResolved");
      expect((await registry.getPost(post.id)).state).to.equal(State.HiddenFinal);
      expect(await court.credit(author.address)).to.equal(PARAMS.appealStake);
      expect(await court.credit(admin.address)).to.equal(BigInt(rounds) * 5n * (PARAMS.jurorBond / 10n));
    });

    it("якщо в пулі не лишилось кворуму, новий раунд не тягнеться", async function () {
      const ctx = await loadFixture(deployAll);
      const { court, registry, author, jurors } = ctx;
      await joinAll(court, jurors.slice(0, 3));
      const p = await hiddenPost(ctx);
      await court.connect(author).openAppeal(p.id, { value: PARAMS.appealStake });
      await time.increase(2 * DAY);
      await expect(court.resolve(1)).to.emit(court, "AppealResolved");
      expect(await court.roundOf(1)).to.equal(0);
      expect((await registry.getPost(p.id)).state).to.equal(State.HiddenFinal);
      expect(await court.credit(author.address)).to.equal(PARAMS.appealStake);
    });

    it("повторний resolve відхиляється з AppealClosed", async function () {
      const { court, appealId } = await loadFixture(openedAppeal);
      await time.increase(2 * DAY);
      await court.resolve(appealId);
      await expect(court.resolve(appealId)).to.be.revertedWithCustomError(court, "AppealClosed").withArgs(appealId);
    });
  });

  describe("жереб присяжних", function () {
    it("з великого пулу обирається maxJurors різних присяжних без автора", async function () {
      const ctx = await loadFixture(deployAll);
      const pool = (await ethers.getSigners()).slice(10, 20);
      await joinAll(ctx.court, [...pool, ctx.author]);
      expect(await ctx.court.poolSize()).to.equal(11n);
      const p = await hiddenPost(ctx);
      await expect(ctx.court.connect(ctx.author).openAppeal(p.id, { value: PARAMS.appealStake })).to.emit(ctx.court, "JurySelected");
      const chosen = await ctx.court.getJurors(1);
      expect(chosen.length).to.equal(5);
      expect(new Set(chosen).size).to.equal(5);
      expect(chosen).to.not.include(ctx.author.address);
      for (const a of chosen) {
        expect(await ctx.court.selected(1, a)).to.equal(true);
        expect((await ctx.court.jurors(a)).activeCases).to.equal(1);
      }
    });

    it("різні апеляції отримують різний склад журі", async function () {
      const ctx = await loadFixture(deployAll);
      await joinAll(ctx.court, (await ethers.getSigners()).slice(10, 20));
      const seen = new Set();
      for (let k = 1; k <= 4; k++) {
        const p = await hiddenPost(ctx, `case ${k}`);
        await ctx.court.connect(ctx.author).openAppeal(p.id, { value: PARAMS.appealStake });
        seen.add([...(await ctx.court.getJurors(k))].sort().join());
      }
      expect(seen.size).to.be.greaterThan(1);
    });

    it("без кворуму в пулі апеляція не відкривається", async function () {
      const ctx = await loadFixture(deployAll);
      await joinAll(ctx.court, ctx.jurors.slice(0, 2));
      await ctx.court.connect(ctx.author).joinJury({ value: PARAMS.jurorBond });
      const p = await hiddenPost(ctx);
      await expect(ctx.court.connect(ctx.author).openAppeal(p.id, { value: PARAMS.appealStake }))
        .to.be.revertedWithCustomError(ctx.court, "NotEnoughJurors")
        .withArgs(2, 3);
    });

    it("присяжний із запасом застави після штрафу лишається в пулі", async function () {
      const ctx = await loadFixture(deployAll);
      await joinAll(ctx.court, ctx.jurors.slice(0, 3));
      await ctx.court.connect(ctx.jurors[0]).joinJury({ value: PARAMS.jurorBond });
      expect(await ctx.court.poolSize()).to.equal(3n);
      const p = await hiddenPost(ctx);
      await ctx.court.connect(ctx.author).openAppeal(p.id, { value: PARAMS.appealStake });
      await time.increase(2 * DAY);
      await ctx.court.resolve(1);
      expect((await ctx.court.jurors(ctx.jurors[0].address)).bond).to.equal(2n * PARAMS.jurorBond - PARAMS.jurorBond / 10n);
      expect(await ctx.court.poolSize()).to.equal(1n);
    });

    it("вихід з журі прибирає присяжного з пулу", async function () {
      const ctx = await loadFixture(deployAll);
      await joinAll(ctx.court, ctx.jurors);
      await ctx.court.connect(ctx.jurors[1]).leaveJury();
      expect(await ctx.court.poolSize()).to.equal(4n);
      const p = await hiddenPost(ctx);
      await ctx.court.connect(ctx.author).openAppeal(p.id, { value: PARAMS.appealStake });
      expect(await ctx.court.getJurors(1)).to.not.include(ctx.jurors[1].address);
    });
  });

  describe("виплати", function () {
    it("withdraw переказує кошти один раз", async function () {
      const { court, jurors } = await loadFixture(deployAll);
      await court.connect(jurors[0]).joinJury({ value: PARAMS.jurorBond });
      await court.connect(jurors[0]).leaveJury();
      await expect(court.connect(jurors[0]).withdraw()).to.changeEtherBalance(jurors[0], PARAMS.jurorBond);
      await expect(court.connect(jurors[0]).withdraw()).to.be.revertedWithCustomError(court, "NothingToWithdraw");
    });

    it("отримувач, що не приймає ETH, отримує TransferFailed, кошти не губляться", async function () {
      const { court } = await loadFixture(deployAll);
      const r = await (await ethers.getContractFactory("RejectEther")).deploy();
      await r.join(await court.getAddress(), { value: PARAMS.jurorBond });
      await expect(r.leaveAndWithdraw(await court.getAddress())).to.be.revertedWithCustomError(court, "TransferFailed");
      expect((await court.jurors(await r.getAddress())).bond).to.equal(PARAMS.jurorBond);
    });

    it("повторний вхід у withdraw блокується", async function () {
      const { court } = await loadFixture(deployAll);
      const atk = await (await ethers.getContractFactory("Reenterer")).deploy();
      await expect(atk.attack(await court.getAddress(), { value: PARAMS.jurorBond })).to.be.revertedWithCustomError(
        court,
        "TransferFailed"
      );
      expect(await ethers.provider.getBalance(await court.getAddress())).to.equal(0n);
    });

    it("отримувача залишків змінює лише адміністратор", async function () {
      const { court, eve } = await loadFixture(deployAll);
      await expect(court.setFeeRecipient(eve.address)).to.emit(court, "FeeRecipientChanged").withArgs(eve.address);
      await expect(court.setFeeRecipient(ethers.ZeroAddress)).to.be.revertedWithCustomError(court, "ZeroAddress");
      await expect(court.connect(eve).setFeeRecipient(eve.address)).to.be.revertedWithCustomError(court, "AccessControlUnauthorizedAccount");
    });

    it("конструктор перевіряє параметри", async function () {
      const { registry, engine, admin } = await loadFixture(deployAll);
      const F = await ethers.getContractFactory("AppealCourt");
      const r = await registry.getAddress();
      const e = await engine.getAddress();
      await expect(F.deploy(admin.address, r, e, { ...PARAMS, quorum: 6 })).to.be.revertedWithCustomError(F, "BadParams");
      await expect(F.deploy(admin.address, r, e, { ...PARAMS, appealStake: 0 })).to.be.revertedWithCustomError(F, "BadParams");
      await expect(F.deploy(ethers.ZeroAddress, r, e, PARAMS)).to.be.revertedWithCustomError(F, "ZeroAddress");
    });
  });
});
