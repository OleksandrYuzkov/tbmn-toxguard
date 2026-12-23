require("@nomicfoundation/hardhat-toolbox");
require("dotenv").config({ path: require("path").join(__dirname, "..", ".env"), quiet: true });

const { SEPOLIA_RPC_URL, DEPLOYER_PRIVATE_KEY, ORACLE_PRIVATE_KEY, ETHERSCAN_API_KEY, REPORT_GAS } = process.env;
const keys = [DEPLOYER_PRIVATE_KEY, ORACLE_PRIVATE_KEY].filter(Boolean);

module.exports = {
  solidity: {
    version: "0.8.28",
    settings: { optimizer: { enabled: true, runs: 200 }, evmVersion: "cancun" },
  },
  networks: {
    hardhat: { chainId: 31337 },
    localhost: { url: process.env.CHAIN_URL || "http://127.0.0.1:8545", chainId: 31337 },
    ...(SEPOLIA_RPC_URL && keys.length ? { sepolia: { url: SEPOLIA_RPC_URL, accounts: keys, chainId: 11155111, gasPrice: Number(process.env.SEPOLIA_GAS_PRICE_WEI || 1e7) } } : {}),
  },
  etherscan: { apiKey: ETHERSCAN_API_KEY || "" },
  sourcify: { enabled: true },
  gasReporter: {
    enabled: REPORT_GAS === "1",
    currency: "USD",
    outputFile: REPORT_GAS === "1" ? "reports/gas.txt" : undefined,
    noColors: true,
    excludeContracts: ["gas/", "test/"],
  },
  mocha: { timeout: 120000 },
};
