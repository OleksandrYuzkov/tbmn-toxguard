const { expect } = require("chai");
const { ethers } = require("hardhat");
const fs = require("fs");
const path = require("path");
const { MODEL, deployAll, newPost } = require("./helpers");

async function gasOf(txPromise) {
  return (await (await txPromise).wait()).gasUsed;
}

describe("Оптимізації газу @skip-on-coverage", function () {
  it("createPost: упакована структура і посилання в події проти наївної версії", async function () {
    const { registry, author } = await deployAll();
    const naive = await (await ethers.getContractFactory("NaivePostRegistry")).deploy();
    const hash = ethers.id("x");
    const ref = "pg:posts/0f6c2a3e-8a7b-4f0e-9c55-2b4f3c1d9e77";
    await registry.connect(author).createPost(hash, ethers.id(ref));
    await naive.connect(author).createPost(hash, ref);
    const opt = await gasOf(registry.connect(author).createPost(hash, ethers.id(ref)));
    const nai = await gasOf(naive.connect(author).createPost(hash, ref));
    expect(opt).to.be.lessThan(nai);
    this.test.ctx.createPost = { before: Number(nai), after: Number(opt) };
  });

  it("submitDecision: рішення в 3 слотах і маска міток проти 7 слотів і bool[6]", async function () {
    const { registry, engine, oracle, author, admin } = await deployAll();
    const naive = await (await ethers.getContractFactory("NaiveModerationEngine")).deploy(await registry.getAddress(), oracle.address);
    await registry.grantRole(await registry.MODERATOR_ROLE(), await naive.getAddress());
    await naive.registerModel(MODEL, 5000);
    const warm1 = await newPost(registry, author, "w1");
    const warm2 = await newPost(registry, author, "w2");
    await engine.connect(oracle).submitDecision(warm1.id, MODEL, warm1.hash, 9000, 9);
    await naive.connect(oracle).submitDecision(warm2.id, MODEL, warm2.hash, 9000, [true, false, false, true, false, false]);
    const p1 = await newPost(registry, author, "a");
    const p2 = await newPost(registry, author, "b");
    const opt = await gasOf(engine.connect(oracle).submitDecision(p1.id, MODEL, p1.hash, 9000, 9));
    const nai = await gasOf(naive.connect(oracle).submitDecision(p2.id, MODEL, p2.hash, 9000, [true, false, false, true, false, false]));
    expect(opt).to.be.lessThan(nai);
    this.test.ctx.submitDecision = { before: Number(nai), after: Number(opt) };
  });

  after(function () {
    const out = { createPost: this.createPost, submitDecision: this.submitDecision };
    for (const k of Object.keys(out)) out[k].savedPct = +((1 - out[k].after / out[k].before) * 100).toFixed(1);
    fs.mkdirSync(path.join(__dirname, "..", "reports"), { recursive: true });
    fs.writeFileSync(path.join(__dirname, "..", "reports", "gas_compare.json"), JSON.stringify(out, null, 2));
    console.log(JSON.stringify(out));
  });
});
