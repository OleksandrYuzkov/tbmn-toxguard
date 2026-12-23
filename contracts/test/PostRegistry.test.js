const { expect } = require("chai");
const { ethers } = require("hardhat");
const { loadFixture, time } = require("@nomicfoundation/hardhat-toolbox/network-helpers");
const { DAY, State, contentHash, deployAll, newPost, hiddenPost } = require("./helpers");

describe("PostRegistry", function () {
  it("створює допис у стані Pending і випускає події", async function () {
    const { registry, author } = await loadFixture(deployAll);
    const salt = ethers.hexlify(ethers.randomBytes(32));
    const hash = contentHash(salt, "перший допис");
    const ref = ethers.id("db:1");
    await expect(registry.connect(author).createPost(hash, ref))
      .to.emit(registry, "PostCreated")
      .withArgs(1n, author.address, hash, ref)
      .and.to.emit(registry, "PostStateChanged")
      .withArgs(1n, State.None, State.Pending);
    const p = await registry.getPost(1);
    expect(p.author).to.equal(author.address);
    expect(p.state).to.equal(State.Pending);
    expect(p.contentHash).to.equal(hash);
  });

  it("відхиляє порожній хеш", async function () {
    const { registry, author } = await loadFixture(deployAll);
    await expect(registry.connect(author).createPost(ethers.ZeroHash, ethers.ZeroHash)).to.be.revertedWithCustomError(
      registry,
      "EmptyHash"
    );
  });

  it("getPost відхиляє неіснуючий допис", async function () {
    const { registry } = await loadFixture(deployAll);
    await expect(registry.getPost(42)).to.be.revertedWithCustomError(registry, "UnknownPost").withArgs(42n);
  });

  it("verifyContent приймає справжній текст і відхиляє підмінений", async function () {
    const { registry, author } = await loadFixture(deployAll);
    const p = await newPost(registry, author, "чесний текст");
    expect(await registry.verifyContent(p.id, p.salt, "чесний текст")).to.equal(true);
    expect(await registry.verifyContent(p.id, p.salt, "чесний текст!")).to.equal(false);
    expect(await registry.verifyContent(p.id, ethers.ZeroHash, "чесний текст")).to.equal(false);
  });

  it("сторінки дописів автора повертаються з обмеженням", async function () {
    const { registry, author } = await loadFixture(deployAll);
    for (let i = 0; i < 5; i++) await newPost(registry, author, `post ${i}`);
    expect(await registry.postCountOf(author.address)).to.equal(5n);
    expect(await registry.getPostsByAuthor(author.address, 0, 2)).to.deep.equal([1n, 2n]);
    expect(await registry.getPostsByAuthor(author.address, 3, 10)).to.deep.equal([4n, 5n]);
    expect(await registry.getPostsByAuthor(author.address, 9, 10)).to.deep.equal([]);
  });

  it("setState без MODERATOR_ROLE відхиляється", async function () {
    const { registry, author, eve } = await loadFixture(deployAll);
    const p = await newPost(registry, author);
    await expect(registry.connect(eve).setState(p.id, State.Published))
      .to.be.revertedWithCustomError(registry, "AccessControlUnauthorizedAccount")
      .withArgs(eve.address, await registry.MODERATOR_ROLE());
  });

  it("adjustReputation без ролі відхиляється", async function () {
    const { registry, eve } = await loadFixture(deployAll);
    await expect(registry.connect(eve).adjustReputation(eve.address, 100)).to.be.revertedWithCustomError(
      registry,
      "AccessControlUnauthorizedAccount"
    );
  });

  it("модератор змінює репутацію з подією", async function () {
    const { registry, admin, author } = await loadFixture(deployAll);
    await registry.grantRole(await registry.MODERATOR_ROLE(), admin.address);
    await expect(registry.adjustReputation(author.address, 3)).to.emit(registry, "ReputationChanged").withArgs(author.address, 3, 3);
    await registry.adjustReputation(author.address, -5);
    expect(await registry.reputation(author.address)).to.equal(-2n);
  });

  describe("скінченний автомат", function () {
    it("таблиця дозволених переходів", async function () {
      const { registry } = await loadFixture(deployAll);
      const allowed = new Set(["1-2", "1-3", "3-4", "3-6", "4-5", "4-6"]);
      for (let from = 0; from <= 6; from++) {
        for (let to = 0; to <= 6; to++) {
          expect(await registry.isAllowed(from, to)).to.equal(allowed.has(`${from}-${to}`), `${from}->${to}`);
        }
      }
    });

    it("неприпустимий перехід Pending -> Restored відхиляється з BadTransition", async function () {
      const { registry, admin, author } = await loadFixture(deployAll);
      await registry.grantRole(await registry.MODERATOR_ROLE(), admin.address);
      const p = await newPost(registry, author);
      await expect(registry.setState(p.id, State.Restored))
        .to.be.revertedWithCustomError(registry, "BadTransition")
        .withArgs(State.Pending, State.Restored);
    });

    it("з кінцевого стану Published переходів немає", async function () {
      const { registry, admin, author } = await loadFixture(deployAll);
      await registry.grantRole(await registry.MODERATOR_ROLE(), admin.address);
      const p = await newPost(registry, author);
      await registry.setState(p.id, State.Published);
      for (const to of [State.Pending, State.Hidden, State.UnderAppeal, State.HiddenFinal]) {
        await expect(registry.setState(p.id, to)).to.be.revertedWithCustomError(registry, "BadTransition");
      }
    });

    it("setState неіснуючого допису відхиляється", async function () {
      const { registry, admin } = await loadFixture(deployAll);
      await registry.grantRole(await registry.MODERATOR_ROLE(), admin.address);
      await expect(registry.setState(7, State.Published)).to.be.revertedWithCustomError(registry, "UnknownPost");
    });
  });

  describe("строк апеляції", function () {
    it("finalizeExpired до закінчення 7 днів відхиляється", async function () {
      const ctx = await loadFixture(deployAll);
      const p = await hiddenPost(ctx);
      const deadline = await ctx.registry.appealDeadline(p.id);
      await expect(ctx.registry.finalizeExpired(p.id))
        .to.be.revertedWithCustomError(ctx.registry, "AppealWindowOpen")
        .withArgs(deadline);
    });

    it("після 7 днів будь-хто остаточно приховує допис", async function () {
      const ctx = await loadFixture(deployAll);
      const p = await hiddenPost(ctx);
      await time.increase(7 * DAY + 1);
      await expect(ctx.registry.connect(ctx.eve).finalizeExpired(p.id))
        .to.emit(ctx.registry, "PostStateChanged")
        .withArgs(p.id, State.Hidden, State.HiddenFinal);
    });

    it("appealDeadline для не прихованого допису відхиляється", async function () {
      const { registry, author } = await loadFixture(deployAll);
      const p = await newPost(registry, author);
      await expect(registry.appealDeadline(p.id)).to.be.revertedWithCustomError(registry, "NotHidden").withArgs(State.Pending);
    });
  });

  describe("пауза", function () {
    it("на паузі createPost відхиляється, після зняття працює", async function () {
      const { registry, author } = await loadFixture(deployAll);
      await registry.pause();
      await expect(newPost(registry, author)).to.be.revertedWithCustomError(registry, "EnforcedPause");
      await registry.unpause();
      await newPost(registry, author);
      expect(await registry.postCount()).to.equal(1n);
    });

    it("pause без PAUSER_ROLE відхиляється", async function () {
      const { registry, eve } = await loadFixture(deployAll);
      await expect(registry.connect(eve).pause()).to.be.revertedWithCustomError(registry, "AccessControlUnauthorizedAccount");
      await expect(registry.connect(eve).unpause()).to.be.revertedWithCustomError(registry, "AccessControlUnauthorizedAccount");
    });
  });
});
