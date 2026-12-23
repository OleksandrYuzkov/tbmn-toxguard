const { expect } = require("chai");
const { ethers } = require("hardhat");
const { loadFixture, time } = require("@nomicfoundation/hardhat-toolbox/network-helpers");
const { MODEL, MODEL2, State, deployAll, newPost } = require("./helpers");

async function signDecision(engine, signer, d) {
  const { chainId } = await ethers.provider.getNetwork();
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
  return signer.signTypedData(domain, types, d);
}

describe("ModerationEngine", function () {
  describe("реєстр моделей", function () {
    it("реєструє модель з подією і model card", async function () {
      const { engine } = await loadFixture(deployAll);
      await expect(engine.registerModel(MODEL2, 6000, "ipfs://bilstm"))
        .to.emit(engine, "ModelRegistered")
        .withArgs(MODEL2, 6000, "ipfs://bilstm");
      const m = await engine.models(MODEL2);
      expect(m.thresholdBps).to.equal(6000n);
      expect(m.active).to.equal(true);
      expect(await engine.modelCards(MODEL2)).to.equal("ipfs://bilstm");
    });

    it("повторна реєстрація тієї самої моделі відхиляється", async function () {
      const { engine } = await loadFixture(deployAll);
      await expect(engine.registerModel(MODEL, 5000, "x")).to.be.revertedWithCustomError(engine, "ModelExists");
    });

    it("поріг 0 і 10000 відхиляються", async function () {
      const { engine } = await loadFixture(deployAll);
      await expect(engine.registerModel(MODEL2, 0, "x")).to.be.revertedWithCustomError(engine, "BadThreshold").withArgs(0);
      await expect(engine.registerModel(MODEL2, 10000, "x")).to.be.revertedWithCustomError(engine, "BadThreshold");
    });

    it("реєструвати модель може лише адміністратор", async function () {
      const { engine, oracle } = await loadFixture(deployAll);
      await expect(engine.connect(oracle).registerModel(MODEL2, 5000, "x")).to.be.revertedWithCustomError(
        engine,
        "AccessControlUnauthorizedAccount"
      );
    });

    it("вимкнена модель більше не приймає рішень", async function () {
      const { engine, registry, oracle, author } = await loadFixture(deployAll);
      await expect(engine.deactivateModel(MODEL)).to.emit(engine, "ModelDeactivated").withArgs(MODEL);
      await expect(engine.deactivateModel(MODEL)).to.be.revertedWithCustomError(engine, "UnknownModel");
      const p = await newPost(registry, author);
      await expect(engine.connect(oracle).submitDecision(p.id, MODEL, p.hash, 100, 0)).to.be.revertedWithCustomError(
        engine,
        "UnknownModel"
      );
    });
  });

  describe("submitDecision", function () {
    it("низька ймовірність публікує допис і зберігає рішення", async function () {
      const { engine, registry, oracle, author } = await loadFixture(deployAll);
      const p = await newPost(registry, author, "nice post");
      await expect(engine.connect(oracle).submitDecision(p.id, MODEL, p.hash, 1200, 0))
        .to.emit(engine, "DecisionRecorded")
        .withArgs(p.id, MODEL, p.hash, 1200, 0, false, oracle.address)
        .and.to.emit(registry, "PostStateChanged")
        .withArgs(p.id, State.Pending, State.Published);
      const d = await engine.getDecision(p.id);
      expect(d.modelId).to.equal(MODEL);
      expect(d.inputHash).to.equal(p.hash);
      expect(d.scoreBps).to.equal(1200n);
      expect(d.toxic).to.equal(false);
      expect(d.oracle).to.equal(oracle.address);
    });

    it("ймовірність не нижче порогу приховує допис і оновлює статистику", async function () {
      const { engine, registry, oracle, author } = await loadFixture(deployAll);
      const p = await newPost(registry, author);
      await engine.connect(oracle).submitDecision(p.id, MODEL, p.hash, 5000, 0b101);
      expect((await registry.getPost(p.id)).state).to.equal(State.Hidden);
      expect(await engine.modelStats(MODEL)).to.deep.equal([1n, 1n, 0n]);
      expect((await engine.getDecision(p.id)).labels).to.equal(5n);
    });

    it("виклик без ORACLE_ROLE відхиляється", async function () {
      const { engine, registry, author, eve } = await loadFixture(deployAll);
      const p = await newPost(registry, author);
      await expect(engine.connect(eve).submitDecision(p.id, MODEL, p.hash, 9000, 1))
        .to.be.revertedWithCustomError(engine, "AccessControlUnauthorizedAccount")
        .withArgs(eve.address, await engine.ORACLE_ROLE());
    });

    it("хеш входу, що не збігається з хешем допису, відхиляється", async function () {
      const { engine, registry, oracle, author } = await loadFixture(deployAll);
      const p = await newPost(registry, author);
      const fake = ethers.id("інший текст");
      await expect(engine.connect(oracle).submitDecision(p.id, MODEL, fake, 9000, 1))
        .to.be.revertedWithCustomError(engine, "HashMismatch")
        .withArgs(p.hash, fake);
    });

    it("повторне рішення щодо того самого допису відхиляється", async function () {
      const { engine, registry, oracle, author } = await loadFixture(deployAll);
      const p = await newPost(registry, author);
      await engine.connect(oracle).submitDecision(p.id, MODEL, p.hash, 100, 0);
      await expect(engine.connect(oracle).submitDecision(p.id, MODEL, p.hash, 9000, 1))
        .to.be.revertedWithCustomError(engine, "NotPending")
        .withArgs(p.id);
    });

    it("ймовірність понад 10000 і зайві біти міток відхиляються", async function () {
      const { engine, registry, oracle, author } = await loadFixture(deployAll);
      const p = await newPost(registry, author);
      await expect(engine.connect(oracle).submitDecision(p.id, MODEL, p.hash, 10001, 0)).to.be.revertedWithCustomError(
        engine,
        "BadScore"
      );
      await expect(engine.connect(oracle).submitDecision(p.id, MODEL, p.hash, 100, 0x40)).to.be.revertedWithCustomError(
        engine,
        "BadLabels"
      );
    });

    it("незареєстрована модель відхиляється", async function () {
      const { engine, registry, oracle, author } = await loadFixture(deployAll);
      const p = await newPost(registry, author);
      await expect(engine.connect(oracle).submitDecision(p.id, MODEL2, p.hash, 100, 0))
        .to.be.revertedWithCustomError(engine, "UnknownModel")
        .withArgs(MODEL2);
    });

    it("getDecision для допису без рішення відхиляється", async function () {
      const { engine } = await loadFixture(deployAll);
      await expect(engine.getDecision(1)).to.be.revertedWithCustomError(engine, "NoDecision");
    });
  });

  describe("заміна оракула і пауза", function () {
    it("старий ключ втрачає права, новий отримує", async function () {
      const { engine, registry, oracle, author, eve } = await loadFixture(deployAll);
      await expect(engine.setOracle(oracle.address, eve.address))
        .to.emit(engine, "OracleReplaced")
        .withArgs(oracle.address, eve.address);
      const p = await newPost(registry, author);
      await expect(engine.connect(oracle).submitDecision(p.id, MODEL, p.hash, 100, 0)).to.be.revertedWithCustomError(
        engine,
        "AccessControlUnauthorizedAccount"
      );
      await engine.connect(eve).submitDecision(p.id, MODEL, p.hash, 100, 0);
    });

    it("setOracle відхиляє нульову адресу, чужу стару адресу і виклик не адміністратором", async function () {
      const { engine, oracle, eve } = await loadFixture(deployAll);
      await expect(engine.setOracle(oracle.address, ethers.ZeroAddress)).to.be.revertedWithCustomError(engine, "ZeroAddress");
      await expect(engine.setOracle(eve.address, eve.address)).to.be.revertedWithCustomError(engine, "NotOracle").withArgs(eve.address);
      await expect(engine.connect(oracle).setOracle(oracle.address, eve.address)).to.be.revertedWithCustomError(
        engine,
        "AccessControlUnauthorizedAccount"
      );
    });

    it("на паузі рішення не приймаються, після зняття приймаються", async function () {
      const { engine, registry, oracle, author, eve } = await loadFixture(deployAll);
      await expect(engine.connect(eve).pause()).to.be.revertedWithCustomError(engine, "AccessControlUnauthorizedAccount");
      await engine.pause();
      const p = await newPost(registry, author);
      await expect(engine.connect(oracle).submitDecision(p.id, MODEL, p.hash, 100, 0)).to.be.revertedWithCustomError(
        engine,
        "EnforcedPause"
      );
      await expect(engine.connect(eve).unpause()).to.be.revertedWithCustomError(engine, "AccessControlUnauthorizedAccount");
      await engine.unpause();
      await engine.connect(oracle).submitDecision(p.id, MODEL, p.hash, 100, 0);
    });

    it("конструктор відхиляє нульові адреси", async function () {
      const { registry, admin } = await loadFixture(deployAll);
      const F = await ethers.getContractFactory("ModerationEngine");
      await expect(F.deploy(admin.address, ethers.ZeroAddress, await registry.getAddress())).to.be.revertedWithCustomError(
        F,
        "ZeroAddress"
      );
    });

    it("markOverturned доступний лише контракту апеляцій", async function () {
      const { engine, admin } = await loadFixture(deployAll);
      await expect(engine.markOverturned(1)).to.be.revertedWithCustomError(engine, "AccessControlUnauthorizedAccount");
      await engine.grantRole(await engine.APPEALS_ROLE(), admin.address);
      await expect(engine.markOverturned(1)).to.be.revertedWithCustomError(engine, "NoDecision");
    });
  });

  describe("підпис оракула EIP-712", function () {
    it("будь-хто подає рішення, підписане оракулом", async function () {
      const { engine, registry, oracle, author, eve } = await loadFixture(deployAll);
      const p = await newPost(registry, author);
      const d = { postId: p.id, modelId: MODEL, inputHash: p.hash, scoreBps: 8000, labels: 1, deadline: (await time.latest()) + 600 };
      const sig = await signDecision(engine, oracle, d);
      await expect(engine.connect(eve).submitDecisionBySig(d.postId, d.modelId, d.inputHash, d.scoreBps, d.labels, d.deadline, sig))
        .to.emit(engine, "DecisionRecorded")
        .withArgs(p.id, MODEL, p.hash, 8000, 1, true, oracle.address);
    });

    it("підпис не оракула відхиляється", async function () {
      const { engine, registry, author, eve } = await loadFixture(deployAll);
      const p = await newPost(registry, author);
      const d = { postId: p.id, modelId: MODEL, inputHash: p.hash, scoreBps: 100, labels: 0, deadline: (await time.latest()) + 600 };
      const sig = await signDecision(engine, eve, d);
      await expect(engine.submitDecisionBySig(d.postId, d.modelId, d.inputHash, d.scoreBps, d.labels, d.deadline, sig))
        .to.be.revertedWithCustomError(engine, "NotOracle")
        .withArgs(eve.address);
    });

    it("змінене після підпису значення дає іншого підписанта", async function () {
      const { engine, registry, oracle, author } = await loadFixture(deployAll);
      const p = await newPost(registry, author);
      const d = { postId: p.id, modelId: MODEL, inputHash: p.hash, scoreBps: 9000, labels: 1, deadline: (await time.latest()) + 600 };
      const sig = await signDecision(engine, oracle, d);
      await expect(
        engine.submitDecisionBySig(d.postId, d.modelId, d.inputHash, 100, d.labels, d.deadline, sig)
      ).to.be.revertedWithCustomError(engine, "NotOracle");
    });

    it("прострочений підпис відхиляється", async function () {
      const { engine, registry, oracle, author } = await loadFixture(deployAll);
      const p = await newPost(registry, author);
      const d = { postId: p.id, modelId: MODEL, inputHash: p.hash, scoreBps: 100, labels: 0, deadline: (await time.latest()) + 60 };
      const sig = await signDecision(engine, oracle, d);
      await time.increase(120);
      await expect(engine.submitDecisionBySig(d.postId, d.modelId, d.inputHash, d.scoreBps, d.labels, d.deadline, sig))
        .to.be.revertedWithCustomError(engine, "SignatureExpired")
        .withArgs(d.deadline);
    });

    it("повторне використання підпису відхиляється", async function () {
      const { engine, registry, oracle, author } = await loadFixture(deployAll);
      const p = await newPost(registry, author);
      const d = { postId: p.id, modelId: MODEL, inputHash: p.hash, scoreBps: 100, labels: 0, deadline: (await time.latest()) + 600 };
      const sig = await signDecision(engine, oracle, d);
      const args = [d.postId, d.modelId, d.inputHash, d.scoreBps, d.labels, d.deadline, sig];
      await engine.submitDecisionBySig(...args);
      await expect(engine.submitDecisionBySig(...args)).to.be.revertedWithCustomError(engine, "NotPending");
    });

    it("на паузі підписане рішення теж не приймається", async function () {
      const { engine, registry, oracle, author } = await loadFixture(deployAll);
      const p = await newPost(registry, author);
      const d = { postId: p.id, modelId: MODEL, inputHash: p.hash, scoreBps: 100, labels: 0, deadline: (await time.latest()) + 600 };
      const sig = await signDecision(engine, oracle, d);
      await engine.pause();
      await expect(
        engine.submitDecisionBySig(d.postId, d.modelId, d.inputHash, d.scoreBps, d.labels, d.deadline, sig)
      ).to.be.revertedWithCustomError(engine, "EnforcedPause");
      expect(await engine.domainSeparator()).to.not.equal(ethers.ZeroHash);
    });
  });
});

