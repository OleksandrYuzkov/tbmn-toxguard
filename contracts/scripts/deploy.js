const fs = require("fs");
const path = require("path");
const { ethers, network } = require("hardhat");
const { DEPLOY_DIR, STUB_MODEL } = require("./common");

async function main() {
  const signers = await ethers.getSigners();
  const deployer = signers[0];
  const live = network.name === "sepolia";
  const oracle = process.env.ORACLE_ADDRESS || (signers[1] || deployer).address;
  const params = {
    appealStake: ethers.parseEther(process.env.APPEAL_STAKE || (live ? "0.001" : "0.01")),
    jurorBond: ethers.parseEther(process.env.JUROR_BOND || (live ? "0.002" : "0.05")),
    commitPeriod: Number(process.env.COMMIT_PERIOD || (live ? 300 : 86400)),
    revealPeriod: Number(process.env.REVEAL_PERIOD || (live ? 300 : 86400)),
    maxJurors: Number(process.env.MAX_JURORS || 5),
    quorum: Number(process.env.QUORUM || 3),
    minReputation: Number(process.env.MIN_REPUTATION || 0),
  };
  const startBlock = await ethers.provider.getBlockNumber();
  console.log(`мережа ${network.name}, деплоєр ${deployer.address}, оракул ${oracle}`);

  const registry = await (await ethers.getContractFactory("PostRegistry")).deploy(deployer.address);
  await registry.waitForDeployment();
  const engine = await (await ethers.getContractFactory("ModerationEngine")).deploy(
    deployer.address,
    oracle,
    await registry.getAddress()
  );
  await engine.waitForDeployment();
  const court = await (await ethers.getContractFactory("AppealCourt")).deploy(
    deployer.address,
    await registry.getAddress(),
    await engine.getAddress(),
    params
  );
  await court.waitForDeployment();

  const MOD = await registry.MODERATOR_ROLE();
  await (await registry.grantRole(MOD, await engine.getAddress())).wait();
  await (await registry.grantRole(MOD, await court.getAddress())).wait();
  await (await engine.grantRole(await engine.APPEALS_ROLE(), await court.getAddress())).wait();
  await (await engine.registerModel(STUB_MODEL, 5000, "stub://keyword-oracle-v1 (замінюється моделлю ЛР3)")).wait();

  const out = {
    network: network.name,
    chainId: Number((await ethers.provider.getNetwork()).chainId),
    deployer: deployer.address,
    oracle,
    PostRegistry: await registry.getAddress(),
    ModerationEngine: await engine.getAddress(),
    AppealCourt: await court.getAddress(),
    stubModelId: STUB_MODEL,
    params: Object.fromEntries(Object.entries(params).map(([k, v]) => [k, v.toString()])),
    startBlock,
    deployedAt: new Date().toISOString(),
    deployTx: {
      PostRegistry: registry.deploymentTransaction().hash,
      ModerationEngine: engine.deploymentTransaction().hash,
      AppealCourt: court.deploymentTransaction().hash,
    },
  };
  fs.mkdirSync(DEPLOY_DIR, { recursive: true });
  fs.writeFileSync(path.join(DEPLOY_DIR, `${network.name}.json`), JSON.stringify(out, null, 2));
  console.log(JSON.stringify(out, null, 2));
}

main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
