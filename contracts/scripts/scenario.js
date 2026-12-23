const { ethers, network } = require("hardhat");
const store = require("../offchain/store");
const { contracts, send, saveReport, warp, explorer } = require("./common");
const { processPost } = require("./oracle-lib");

const STATE = ["None", "Pending", "Published", "Hidden", "UnderAppeal", "Restored", "HiddenFinal"];

async function participants(deployer) {
  const signers = await ethers.getSigners();
  if (network.name !== "sepolia") return { author: signers[2], jurors: signers.slice(5, 8), oracle: signers[1], temp: false };
  const fund = [ethers.parseEther("0.0015"), ethers.parseEther("0.0025"), ethers.parseEther("0.0025"), ethers.parseEther("0.0025")];
  const wallets = fund.map(() => ethers.Wallet.createRandom().connect(ethers.provider));
  for (let i = 0; i < wallets.length; i++) {
    await (await deployer.sendTransaction({ to: wallets[i].address, value: fund[i] })).wait();
  }
  const oracle = signers.length > 1 ? signers[1] : signers[0];
  return { author: wallets[0], jurors: wallets.slice(1), oracle, temp: true };
}

async function main() {
  const { registry, engine, court, d } = await contracts();
  const [deployer] = await ethers.getSigners();
  const { author, jurors, oracle, temp } = await participants(deployer);
  const log = [];
  const stake = BigInt(d.params.appealStake);
  const bond = BigInt(d.params.jurorBond);
  const state = async (id) => STATE[Number((await registry.getPost(id)).state)];

  for (const j of jurors) {
    if (!(await court.jurors(j.address)).active) await send("joinJury", court.connect(j).joinJury({ value: bond }), log);
  }

  const text = "Shut up, you stupid idiot, your edits are trash.";
  const rec = store.save(text, author.address);
  const rc = await send("createPost", registry.connect(author).createPost(rec.hash, rec.ref), log);
  const ev = rc.logs.map((l) => registry.interface.parseLog(l)).find((e) => e && e.name === "PostCreated");
  const postId = ev.args.postId;
  console.log(`допис ${postId}: ${await state(postId)}, у сховищі ${rec.id}`);
  console.log(`перевірка цілісності в контракті: ${await registry.verifyContent(postId, rec.salt, text)}`);

  await processPost({ registry, engine, oracle, modelId: d.stubModelId, postId, storageRef: rec.ref, log });
  console.log(`допис ${postId}: ${await state(postId)}`);

  const ro = await send("openAppeal", court.connect(author).openAppeal(postId, { value: stake }), log);
  const appealId = ro.logs.map((l) => court.interface.parseLog(l)).find((e) => e && e.name === "AppealOpened").args.appealId;
  console.log(`апеляція ${appealId}, допис ${postId}: ${await state(postId)}`);

  const known = new Map([...(await ethers.getSigners()), ...jurors].map((s) => [s.address, s]));
  const jury = (await court.getJurors(appealId)).map((a) => known.get(a)).filter(Boolean);
  console.log(`журі за жеребом: ${jury.map((j) => j.address.slice(0, 8)).join(", ")}`);
  const votes = jury.map((_, i) => i % 3 !== 2);
  const salts = jury.map(() => ethers.hexlify(ethers.randomBytes(32)));
  for (let i = 0; i < jury.length; i++) {
    const c = await court.commitmentOf(appealId, votes[i], salts[i], jury[i].address);
    await send(`commitVote (присяжний ${i + 1})`, court.connect(jury[i]).commitVote(appealId, c), log);
  }
  await warp(Number(d.params.commitPeriod));
  for (let i = 0; i < jury.length; i++) {
    await send(`revealVote (присяжний ${i + 1}: ${votes[i] ? "за автора" : "проти"})`, court.connect(jury[i]).revealVote(appealId, votes[i], salts[i]), log);
  }
  await warp(Number(d.params.revealPeriod));
  await send("resolve", court.connect(jury[0]).resolve(appealId), log);
  const dec = await engine.getDecision(postId);
  console.log(`допис ${postId}: ${await state(postId)}, рішення моделі overturned=${dec.overturned}`);
  console.log(`репутація автора: ${await registry.reputation(author.address)}, до виведення: ${ethers.formatEther(await court.credit(author.address))} ETH`);
  await send("withdraw (автор)", court.connect(author).withdraw(), log);
  const [dc, hd, ov] = await engine.modelStats(d.stubModelId);
  console.log(`статистика моделі: рішень ${dc}, приховано ${hd}, скасовано ${ov}`);

  const main = log.filter((r) => r.step !== "joinJury");
  const total = main.reduce((s, r) => s + r.gasUsed, 0);
  console.log(`газ головного сценарію без реєстрації присяжних: ${total}`);
  saveReport("scenario", { network: network.name, postId: Number(postId), appealId: Number(appealId), storeId: rec.id, totalGas: total, steps: log });

  if (temp) {
    for (const j of jurors) {
      await (await court.connect(j).leaveJury()).wait();
      if ((await court.credit(j.address)) > 0n) await (await court.connect(j).withdraw()).wait();
    }
    for (const w of [author, ...jurors]) {
      const bal = await ethers.provider.getBalance(w.address);
      const fee = (await ethers.provider.getFeeData()).maxFeePerGas * 21000n;
      if (bal > fee) await (await w.sendTransaction({ to: deployer.address, value: bal - fee, gasLimit: 21000 })).wait();
    }
    console.log("тимчасові гаманці повернули залишок деплоєру");
  }
  console.log(`деталі: ${explorer(log[log.length - 1].hash)}`);
}

main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
