const { run } = require("hardhat");
const { loadDeployment } = require("./common");

async function main() {
  const d = loadDeployment();
  const params = [
    d.params.appealStake,
    d.params.jurorBond,
    d.params.commitPeriod,
    d.params.revealPeriod,
    Number(d.params.maxJurors),
    Number(d.params.quorum),
    Number(d.params.minReputation),
  ];
  const jobs = [
    [d.PostRegistry, [d.deployer]],
    [d.ModerationEngine, [d.deployer, d.oracle, d.PostRegistry]],
    [d.AppealCourt, [d.deployer, d.PostRegistry, d.ModerationEngine, params]],
  ];
  for (const [address, constructorArguments] of jobs) {
    try {
      if (process.env.ETHERSCAN_API_KEY) await run("verify:verify", { address, constructorArguments });
      else await run("verify:sourcify", { address });
    } catch (e) {
      console.log(`${address}: ${e.message.split("\n")[0]}`);
    }
  }
}

main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
